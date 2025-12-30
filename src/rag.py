def chunk_text_simple(text: str, chunk_chars: int = 1000, overlap: int = 150) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    chunks = []
    i = 0
    while i < len(text):
        j = min(len(text), i + chunk_chars)
        chunks.append(text[i:j])
        if j == len(text):
            break
        i = max(0, j - overlap)
    return chunks


def build_prompt(question: str, hits: list[dict]) -> str:
    blocks = []
    for i, h in enumerate(hits, start=1):
        meta = h.get("metadata", {}) or {}
        doc = h.get("document", "") or ""
        blocks.append(
            f"[{i}] Subject: {meta.get('subject')}\n"
            f"From: {meta.get('sender')}\n"
            f"Sent: {meta.get('timestamp')}\n"
            f"Link: {meta.get('source_link')}\n"
            f"Excerpt:\n{doc}\n"
        )

    context = "\n\n".join(blocks) if blocks else "(no results)"

    return f"""You are an email assistant. Use ONLY the retrieved excerpts to answer.

Non-negotiable rules:
- Do NOT output your reasoning or chain-of-thought. Only output the final answer in the required format.
- If the excerpts do not contain the answer, respond exactly with:
  I don't have enough information in the retrieved emails to answer that.
- Do not guess. Do not use outside knowledge.
- Every claim must have citations like [1], [2]. If you refuse, citations must be "none".

Output format:
Answer: ...
Citations: ...

Question: {question}

Retrieved excerpts:
{context}
"""


def _clean_excerpt(text: str) -> str:
    # Collapse whitespace to make the fallback easy to scan
    return " ".join((text or "").split()).strip()


def fallback_summary(question: str, hits: list[dict], max_chars: int = 220, max_items: int = 5) -> str:
    """
    Deterministic fallback when the local LLM is unavailable.
    This exists because I had trouble getting Ollama to run reliably earlier on.
    I don't expect this to be used ever.
    Returns top excerpts with citation indices that match the Evidence section.
    """
    if not hits:
        return (
            "LLM unavailable (or not configured). No relevant emails were retrieved.\n"
            "Try rephrasing your question or ingest more emails."
        )

    lines = []
    for i, h in enumerate(hits[:max_items], start=1):
        meta = h.get("metadata", {}) or {}
        subject = meta.get("subject") or "(no subject)"
        excerpt = _clean_excerpt(h.get("document", ""))

        if len(excerpt) > max_chars:
            excerpt = excerpt[:max_chars].rstrip() + "..."

        lines.append(f"[{i}] {subject} — {excerpt}")

    return (
        "LLM unavailable (or not configured). Showing top relevant excerpts instead:\n\n"
        + "\n".join(lines)
    )
