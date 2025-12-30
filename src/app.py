import argparse
import json
import time
from pathlib import Path

from .config import EMBED_MODEL, OLLAMA_MODEL, OLLAMA_URL, TOP_K
from .embedder import Embedder
from .llm import ollama_generate, LLMUnavailable
from .rag import chunk_text_simple, build_prompt, fallback_summary
from .store_chroma import get_user_collection

# Gmail ingestion
from .gmail_ingest import get_gmail_service, ingest_gmail_to_chroma


def cmd_init(_args):
    # Ensures the persistent directory & client work by creating a tiny collection
    col = get_user_collection("sanity")
    col.upsert(
        ids=["ping"],
        documents=["pong"],
        embeddings=[[0.0] * 384],
        metadatas=[{"type": "sanity"}],
    )
    print("✅ Chroma initialized (persistent store ready)")


def ingest_jsonl(user_id: str, path: Path):
    embedder = Embedder(EMBED_MODEL)
    col = get_user_collection(user_id)

    inserted_emails = 0
    inserted_chunks = 0
    embed_ms_total = 0.0
    t0 = time.perf_counter()

    ids: list[str] = []
    docs: list[str] = []
    metas: list[dict] = []
    embs: list[list[float]] = []

    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)

        sender = obj.get("sender", "")
        recipients = obj.get("recipients", "")
        subject = obj.get("subject", "")
        timestamp = obj.get("timestamp", "")
        body = obj.get("body", "")
        source_link = obj.get("source_link", f"synthetic://{user_id}/{inserted_emails+1}")

        chunks = chunk_text_simple(body)
        if not chunks:
            continue

        inserted_emails += 1

        t_emb0 = time.perf_counter()
        chunk_embs = embedder.embed_many(chunks)
        embed_ms_total += (time.perf_counter() - t_emb0) * 1000.0

        for idx, (chunk_text, emb) in enumerate(zip(chunks, chunk_embs)):
            doc_id = f"{user_id}:{inserted_emails}:{idx}"
            ids.append(doc_id)

            # Store with a small header for better retrieval
            docs.append(
                f"Subject: {subject}\n"
                f"From: {sender}\n"
                f"To: {recipients}\n"
                f"Date: {timestamp}\n"
                f"Link: {source_link}\n\n"
                f"{chunk_text}"
            )

            metas.append(
                {
                    "user_id": user_id,
                    "sender": sender,
                    "recipients": recipients,
                    "subject": subject,
                    "timestamp": timestamp,
                    "source_link": source_link,
                    "source_type": "email_body",
                    "source_name": "body",
                    "chunk_index": idx,
                }
            )
            embs.append(emb)
            inserted_chunks += 1

    if ids:
        col.upsert(ids=ids, documents=docs, metadatas=metas, embeddings=embs)

    total_ms = (time.perf_counter() - t0) * 1000.0
    print(f"✅ Ingested JSONL user={user_id} emails={inserted_emails} chunks={inserted_chunks}")
    print(f"⏱️ embed_ms_total={embed_ms_total:.1f} total_ms={total_ms:.1f}")


def cmd_ingest_jsonl(args):
    ingest_jsonl(args.user, Path(args.path))


def cmd_ingest_gmail(args):
    """
    OAuth per user_id:
      secrets/google_oauth_client.json
      secrets/<user_id>/token.json
    Pulls Gmail messages and indexes:
      - email bodies
      - supported attachments (.pdf/.docx/.txt) as separate chunks
    """
    user_id = args.user
    max_results = int(args.max)
    gmail_query = args.gmail_query or ""

    client_secret_path = Path("secrets") / "google_oauth_client.json"
    token_path = Path("secrets") / user_id / "token.json"

    if not client_secret_path.exists():
        raise FileNotFoundError(f"Missing OAuth client file: {client_secret_path}")

    # Build service (will open browser on first run for this user)
    service = get_gmail_service(token_path, client_secret_path)

    embedder = Embedder(EMBED_MODEL)
    col = get_user_collection(user_id)

    t0 = time.perf_counter()
    stats = ingest_gmail_to_chroma(
        user_id=user_id,
        service=service,
        embedder=embedder,
        collection=col,
        max_results=max_results,
        query=gmail_query,
        attachments_dir=Path("data") / "attachments" / user_id,
    )
    total_ms = (time.perf_counter() - t0) * 1000.0

    print(f"✅ Gmail ingest complete for user={user_id}")
    print(
        f"   messages_fetched={stats.get('messages_fetched')} "
        f"emails_indexed={stats.get('emails_indexed')} "
        f"attachments_indexed={stats.get('attachments_indexed')} "
        f"chunks_indexed={stats.get('chunks_indexed')}"
    )
    print(f"⏱️ total_ms={total_ms:.1f}")


def cmd_query(args):
    user_id = args.user
    question = args.question

    embedder = Embedder(EMBED_MODEL)
    col = get_user_collection(user_id)

    t0 = time.perf_counter()
    q_emb = embedder.embed_one(question)
    t_emb = (time.perf_counter() - t0) * 1000.0

    count = col.count()
    k = min(TOP_K, count) if count else 0

    t1 = time.perf_counter()
    if k > 0:
        res = col.query(
            query_embeddings=[q_emb],
            n_results=k,
            include=["documents", "metadatas", "distances"],
        )
    else:
        res = {"documents": [[]], "metadatas": [[]], "distances": [[]]}
    t_ret = (time.perf_counter() - t1) * 1000.0

    hits: list[dict] = []
    docs = res.get("documents", [[]])[0] or []
    metas = res.get("metadatas", [[]])[0] or []
    dists = res.get("distances", [[]])[0] or []

    for doc, meta, dist in zip(docs, metas, dists):
        hits.append({"document": doc, "metadata": meta, "distance": dist})

    prompt = build_prompt(question, hits)

    t2 = time.perf_counter()
    used_llm = False

    try:
        answer = ollama_generate(OLLAMA_URL, OLLAMA_MODEL, prompt, timeout_s=180)
        used_llm = True
    except Exception as e:
        print(f"[LLM ERROR] {type(e).__name__}: {e}")
        answer = fallback_summary(question, hits)

    t_gen = (time.perf_counter() - t2) * 1000.0

    print("\n=== Answer ===\n")
    print(answer.strip())

    print("\n=== Evidence ===\n")
    if hits:
        for i, h in enumerate(hits, start=1):
            m = h.get("metadata", {}) or {}
            print(
                f"[{i}] {m.get('subject')} | {m.get('sender')} | {m.get('timestamp')} | "
                f"{m.get('source_link')} | {m.get('source_type')}:{m.get('source_name')}"
            )
    else:
        print("(no results)")

    print("\n=== Timings (ms) ===")
    label = "llm_ms" if used_llm else "fallback_ms"
    print(f"embed_question_ms={t_emb:.1f}  retrieval_ms={t_ret:.1f}  {label}={t_gen:.1f}  used_llm={used_llm}")


def main():
    p = argparse.ArgumentParser(prog="email-rag")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.set_defaults(func=cmd_init)

    p_ing = sub.add_parser("ingest-jsonl")
    p_ing.add_argument("--user", required=True)
    p_ing.add_argument("--path", required=True)
    p_ing.set_defaults(func=cmd_ingest_jsonl)

    p_g = sub.add_parser("ingest-gmail")
    p_g.add_argument("--user", required=True)
    p_g.add_argument("--max", type=int, default=50)
    p_g.add_argument("--gmail-query", default="")
    p_g.set_defaults(func=cmd_ingest_gmail)

    p_q = sub.add_parser("query")
    p_q.add_argument("--user", required=True)
    p_q.add_argument("question")
    p_q.set_defaults(func=cmd_query)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
