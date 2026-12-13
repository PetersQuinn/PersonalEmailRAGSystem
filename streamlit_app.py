import hmac
import os
import time
from pathlib import Path
import streamlit as st

from src.config import EMBED_MODEL, OLLAMA_MODEL, OLLAMA_URL, TOP_K
from src.embedder import Embedder
from src.llm import ollama_generate, LLMUnavailable
from src.rag import build_prompt
from src.store_chroma import get_user_collection
from src.gmail_ingest import get_gmail_service, ingest_gmail_to_chroma


# -----------------------------
# Demo login
# Passwords come from the environment (.env), never from source control.
# Set DEMO_USERA_PASSWORD and DEMO_USERB_PASSWORD; a user with no password set cannot log in.
# -----------------------------
CREDENTIALS = {
    "UserA": {"password_env": "DEMO_USERA_PASSWORD", "user_id": "userA"},
    "UserB": {"password_env": "DEMO_USERB_PASSWORD", "user_id": "userB"},
}


def check_password(username: str, password: str) -> bool:
    entry = CREDENTIALS.get(username)
    if not entry:
        return False
    expected = os.getenv(entry["password_env"], "")
    if not expected:
        return False
    return hmac.compare_digest(expected.encode(), password.encode())


def require_login():
    """Simple login gate using st.session_state."""
    if st.session_state.get("logged_in"):
        return True

    st.title("Personal Email RAG System — Login")

    with st.form("login_form", clear_on_submit=False):
        username = st.text_input("Username", placeholder="UserA or UserB")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Log in")

    if submitted:
        u = (username or "").strip()
        p = (password or "").strip()
        if check_password(u, p):
            st.session_state.logged_in = True
            st.session_state.username = u
            st.session_state.user_id = CREDENTIALS[u]["user_id"]
            st.session_state.messages = []  # chat history
            st.success("Logged in.")
            st.rerun()
        else:
            st.error("Invalid username or password.")

    st.caption("Demo login only. Passwords are read from environment variables; in production I would use proper auth.")
    return False


def get_counts(user_id: str):
    """Show basic stats. Total chunks is cheap. Unique messages is optional."""
    col = get_user_collection(user_id)
    total_chunks = col.count()

    # Optional unique messages count
    unique_messages = None
    if total_chunks and total_chunks <= 5000:
        try:
            all_meta = col.get(include=["metadatas"])["metadatas"]
            msg_ids = set()
            for m in all_meta:
                mid = (m or {}).get("message_id")
                if mid:
                    msg_ids.add(mid)
            unique_messages = len(msg_ids) if msg_ids else None
        except Exception:
            unique_messages = None

    return total_chunks, unique_messages


def refresh_mailbox(user_id: str, max_results: int, gmail_query: str):
    """Pull new Gmail messages + attachments for this user and upsert into Chroma."""
    client_secret_path = Path("secrets") / "google_oauth_client.json"
    token_path = Path("secrets") / user_id / "token.json"

    if not client_secret_path.exists():
        raise FileNotFoundError(f"Missing OAuth client file: {client_secret_path}")

    service = get_gmail_service(token_path, client_secret_path)

    embedder = Embedder(EMBED_MODEL)
    col = get_user_collection(user_id)

    stats = ingest_gmail_to_chroma(
        user_id=user_id,
        service=service,
        embedder=embedder,
        collection=col,
        max_results=max_results,
        query=gmail_query,
        attachments_dir=Path("data") / "attachments" / user_id,
    )
    return stats


def run_query(user_id: str, question: str):
    embedder = Embedder(EMBED_MODEL)
    col = get_user_collection(user_id)

    # Embed question
    q_emb = embedder.embed_one(question)

    # Retrieve top-k (bounded by available)
    count = col.count()
    k = min(TOP_K, count) if count else 0
    if k == 0:
        return {
            "answer": "I don't have enough information in the retrieved emails to answer that.\nCitations: none",
            "hits": [],
        }

    res = col.query(
        query_embeddings=[q_emb],
        n_results=k,
        include=["documents", "metadatas", "distances"],
    )

    docs = res.get("documents", [[]])[0] or []
    metas = res.get("metadatas", [[]])[0] or []
    dists = res.get("distances", [[]])[0] or []

    hits = []
    for doc, meta, dist in zip(docs, metas, dists):
        hits.append({"document": doc, "metadata": meta, "distance": dist})

    prompt = build_prompt(question, hits)

    # Call LLM
    answer = ollama_generate(OLLAMA_URL, OLLAMA_MODEL, prompt, timeout_s=180)

    return {"answer": answer, "hits": hits}


def main_app():
    st.set_page_config(page_title="Personal Email RAG", layout="wide")

    if not require_login():
        return

    user_id = st.session_state.user_id
    username = st.session_state.username

    st.title(f"Personal Email RAG — {username}")
    st.caption(f"Vector namespace: {user_id} | LLM: {OLLAMA_MODEL} | Embeddings: {EMBED_MODEL}")

    # Sidebar controls
    with st.sidebar:
        st.subheader("Mailbox")
        max_results = st.slider("Max emails to pull per refresh", min_value=10, max_value=300, value=50, step=10)
        gmail_query = st.text_input("Gmail query (optional)", value="newer_than:14d")

        if st.button("🔄 Refresh mailbox", use_container_width=True):
            with st.spinner("Refreshing Gmail + indexing attachments..."):
                t0 = time.perf_counter()
                stats = refresh_mailbox(user_id, max_results=max_results, gmail_query=gmail_query)
                dt = (time.perf_counter() - t0) * 1000.0
            st.success(
                f"Done. fetched={stats.get('messages_fetched')} "
                f"emails_indexed={stats.get('emails_indexed')} "
                f"attachments_indexed={stats.get('attachments_indexed')} "
                f"chunks_indexed={stats.get('chunks_indexed')} "
                f"({dt:.0f} ms)"
            )

        st.divider()
        st.subheader("Index stats")
        total_chunks, unique_messages = get_counts(user_id)
        st.metric("Total vector entries (chunks)", total_chunks)
        if unique_messages is not None:
            st.metric("Unique Gmail messages (approx.)", unique_messages)

        st.divider()
        if st.button("Log out", use_container_width=True):
            st.session_state.clear()
            st.rerun()

    # Chat UI
    st.subheader("Chat")

    # Show history
    if "messages" not in st.session_state:
        st.session_state.messages = []

    for m in st.session_state.messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])

            # If assistant message has evidence, show it
            if m["role"] == "assistant" and m.get("hits"):
                with st.expander("Evidence"):
                    for i, h in enumerate(m["hits"], start=1):
                        meta = h.get("metadata", {}) or {}
                        subject = meta.get("subject") or "(no subject)"
                        sender = meta.get("sender") or ""
                        ts = meta.get("timestamp") or ""
                        link = meta.get("source_link") or ""
                        src_type = meta.get("source_type") or ""
                        src_name = meta.get("source_name") or ""
                        st.markdown(f"**[{i}] {subject}**  \nFrom: {sender}  \nSent: {ts}  \nType: {src_type}:{src_name}  \nLink: {link}")

    # Input
    user_msg = st.chat_input("Ask about emails and attachments...")
    if user_msg:
        st.session_state.messages.append({"role": "user", "content": user_msg})

        with st.chat_message("user"):
            st.markdown(user_msg)

        with st.chat_message("assistant"):
            with st.spinner("Thinking..."):
                try:
                    out = run_query(user_id, user_msg)
                    answer = out["answer"]
                    hits = out["hits"]
                except Exception as e:
                    answer = f"Error: {type(e).__name__}: {e}"
                    hits = []

            st.markdown(answer)

            if hits:
                with st.expander("Evidence"):
                    for i, h in enumerate(hits, start=1):
                        meta = h.get("metadata", {}) or {}
                        subject = meta.get("subject") or "(no subject)"
                        sender = meta.get("sender") or ""
                        ts = meta.get("timestamp") or ""
                        link = meta.get("source_link") or ""
                        src_type = meta.get("source_type") or ""
                        src_name = meta.get("source_name") or ""
                        st.markdown(f"**[{i}] {subject}**  \nFrom: {sender}  \nSent: {ts}  \nType: {src_type}:{src_name}  \nLink: {link}")

        st.session_state.messages.append({"role": "assistant", "content": answer, "hits": hits})


if __name__ == "__main__":
    main_app()
