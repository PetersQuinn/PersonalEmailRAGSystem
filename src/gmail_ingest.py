from __future__ import annotations

import base64
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path
from typing import Any, Optional

from bs4 import BeautifulSoup
from dateutil import tz
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from .rag import chunk_text_simple

# Minimal read-only scope for Gmail API
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


@dataclass
class GmailMessage:
    sender: str
    recipients: str
    subject: str
    timestamp: str  # ISO string
    body: str
    source_link: str
    message_id: str


def _ensure_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def _read_header(headers: list[dict], name: str) -> str:
    name_l = name.lower()
    for h in headers or []:
        if (h.get("name") or "").lower() == name_l:
            return (h.get("value") or "").strip()
    return ""


def _normalize_email_list(raw: str) -> str:
    # "Name <a@b.com>, c@d.com" -> "Name <a@b.com>, c@d.com"
    pairs = getaddresses([raw or ""])
    cleaned = []
    for name, addr in pairs:
        name = (name or "").strip()
        addr = (addr or "").strip()
        if not addr:
            continue
        cleaned.append(f"{name} <{addr}>" if name else addr)
    return ", ".join(cleaned)


def _parse_date_to_iso(raw_date: str) -> str:
    if not raw_date:
        return ""
    try:
        dt = parsedate_to_datetime(raw_date)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except Exception:
        return raw_date


def _b64url_decode(data: str) -> bytes:
    return base64.urlsafe_b64decode(data.encode("utf-8"))


def _html_to_text(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    # Remove scripts/styles
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    # Cleanup excessive whitespace
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_text_from_payload(payload: dict) -> str:
    """
    Prefer text/plain; fallback to text/html; handle multipart.
    """
    if not payload:
        return ""

    mime = (payload.get("mimeType") or "").lower()
    body = payload.get("body") or {}
    data = body.get("data")

    if mime == "text/plain" and data:
        try:
            return _b64url_decode(data).decode("utf-8", errors="replace").strip()
        except Exception:
            return ""

    if mime == "text/html" and data:
        try:
            html = _b64url_decode(data).decode("utf-8", errors="replace")
            return _html_to_text(html)
        except Exception:
            return ""

    # Multipart: recurse through parts
    parts = payload.get("parts") or []
    # First pass: look for text/plain
    for p in parts:
        if (p.get("mimeType") or "").lower() == "text/plain":
            txt = _extract_text_from_payload(p)
            if txt:
                return txt
    # Second pass: look for text/html
    for p in parts:
        if (p.get("mimeType") or "").lower() == "text/html":
            txt = _extract_text_from_payload(p)
            if txt:
                return txt
    # Otherwise recurse
    for p in parts:
        txt = _extract_text_from_payload(p)
        if txt:
            return txt

    return ""


def _list_attachments(payload: dict) -> list[dict]:
    """
    Returns a list of dicts:
    { filename, mimeType, attachmentId, partId, size }
    """
    out = []
    if not payload:
        return out

    def walk(part: dict):
        if not part:
            return
        filename = (part.get("filename") or "").strip()
        body = part.get("body") or {}
        att_id = body.get("attachmentId")
        mime = (part.get("mimeType") or "").strip()
        if filename and att_id:
            out.append(
                {
                    "filename": filename,
                    "mimeType": mime,
                    "attachmentId": att_id,
                    "size": body.get("size"),
                }
            )
        for child in part.get("parts") or []:
            walk(child)

    walk(payload)
    return out


def _safe_filename(name: str) -> str:
    name = name.replace("\\", "_").replace("/", "_")
    name = re.sub(r"[^A-Za-z0-9._ -]+", "_", name)
    return name[:200] if len(name) > 200 else name


def _extract_attachment_text(path: Path) -> str:
    ext = path.suffix.lower()

    if ext == ".txt":
        try:
            return path.read_text(encoding="utf-8", errors="replace").strip()
        except Exception:
            return ""

    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            texts = []
            for page in reader.pages:
                t = page.extract_text() or ""
                if t.strip():
                    texts.append(t)
            return "\n\n".join(texts).strip()
        except Exception:
            return ""

    if ext == ".docx":
        try:
            import docx
            d = docx.Document(str(path))
            paras = [p.text for p in d.paragraphs if (p.text or "").strip()]
            return "\n".join(paras).strip()
        except Exception:
            return ""

    # Unsupported types -> skip for now
    return ""


def get_gmail_service(user_token_path: Path, client_secret_path: Path):
    """
    user_token_path: secrets/<user_id>/token.json
    client_secret_path: secrets/google_oauth_client.json
    """
    _ensure_dir(user_token_path.parent)

    creds: Optional[Credentials] = None
    if user_token_path.exists():
        creds = Credentials.from_authorized_user_file(str(user_token_path), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secret_path), SCOPES)
            # This opens the browser login once per user
            creds = flow.run_local_server(port=0)
        user_token_path.write_text(creds.to_json(), encoding="utf-8")

    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    return service


def fetch_recent_messages(
    service,
    max_results: int = 50,
    query: str = "",
) -> list[dict]:
    """
    Returns a list of message metadata dicts with 'id' and 'threadId'.
    """
    resp = service.users().messages().list(userId="me", maxResults=max_results, q=query).execute()
    return resp.get("messages", []) or []


def fetch_full_message(service, msg_id: str) -> dict:
    return service.users().messages().get(userId="me", id=msg_id, format="full").execute()


def download_attachment(service, msg_id: str, attachment_id: str) -> bytes:
    att = (
        service.users()
        .messages()
        .attachments()
        .get(userId="me", messageId=msg_id, id=attachment_id)
        .execute()
    )
    data = att.get("data") or ""
    return _b64url_decode(data)


def message_to_structured(
    full_msg: dict,
    user_id: str,
) -> GmailMessage:
    payload = full_msg.get("payload") or {}
    headers = payload.get("headers") or []

    raw_from = _read_header(headers, "From")
    raw_to = _read_header(headers, "To")
    subject = _read_header(headers, "Subject")
    date_raw = _read_header(headers, "Date")

    sender = _normalize_email_list(raw_from)
    recipients = _normalize_email_list(raw_to)

    # Prefer header date; fallback to internalDate (ms since epoch)
    timestamp = _parse_date_to_iso(date_raw)
    if not timestamp:
        internal = full_msg.get("internalDate")
        if internal:
            try:
                dt = datetime.fromtimestamp(int(internal) / 1000.0, tz=timezone.utc)
                timestamp = dt.isoformat().replace("+00:00", "Z")
            except Exception:
                timestamp = ""

    body = _extract_text_from_payload(payload)

    msg_id = full_msg.get("id") or ""
    # referenceable link in Gmail UI
    source_link = f"https://mail.google.com/mail/u/0/#all/{msg_id}" if msg_id else f"gmail://{user_id}/{msg_id}"

    return GmailMessage(
        sender=sender,
        recipients=recipients,
        subject=subject,
        timestamp=timestamp,
        body=body,
        source_link=source_link,
        message_id=msg_id,
    )


def ingest_gmail_to_chroma(
    user_id: str,
    service,
    embedder,
    collection,
    max_results: int = 50,
    query: str = "",
    attachments_dir: Path | None = None,
) -> dict:
    """
    Pull recent messages, parse, chunk+embed, upsert into Chroma.
    Also downloads & indexes supported attachment text (pdf/docx/txt).
    """
    attachments_dir = attachments_dir or Path("data") / "attachments" / user_id
    _ensure_dir(attachments_dir)

    msgs = fetch_recent_messages(service, max_results=max_results, query=query)

    ids: list[str] = []
    docs: list[str] = []
    metas: list[dict] = []
    embs: list[list[float]] = []

    inserted_emails = 0
    inserted_chunks = 0
    inserted_attachments = 0

    for m in msgs:
        msg_id = m.get("id")
        if not msg_id:
            continue

        full_msg = fetch_full_message(service, msg_id)
        gm = message_to_structured(full_msg, user_id=user_id)

        # Index email body
        body_chunks = chunk_text_simple(gm.body)
        if body_chunks:
            inserted_emails += 1
            chunk_embs = embedder.embed_many(body_chunks)

            for idx, (chunk_text, emb) in enumerate(zip(body_chunks, chunk_embs)):
                doc_id = f"gmail:{user_id}:{gm.message_id}:body:{idx}"
                ids.append(doc_id)
                docs.append(chunk_text)
                metas.append(
                    {
                        "user_id": user_id,
                        "sender": gm.sender,
                        "recipients": gm.recipients,
                        "subject": gm.subject,
                        "timestamp": gm.timestamp,
                        "source_link": gm.source_link,
                        "source_type": "email_body",
                        "source_name": "body",
                        "chunk_index": idx,
                        "message_id": gm.message_id,
                    }
                )
                embs.append(emb)
                inserted_chunks += 1

        # Index attachments
        payload = (full_msg.get("payload") or {})
        atts = _list_attachments(payload)
        for att in atts:
            filename = _safe_filename(att.get("filename") or "attachment")
            attachment_id = att.get("attachmentId")
            if not attachment_id:
                continue

            # download
            raw = download_attachment(service, msg_id=gm.message_id, attachment_id=attachment_id)
            out_path = attachments_dir / filename
            out_path.write_bytes(raw)

            # extract text (pdf/docx/txt only)
            att_text = _extract_attachment_text(out_path)
            if not att_text.strip():
                continue

            att_chunks = chunk_text_simple(att_text)
            if not att_chunks:
                continue

            inserted_attachments += 1
            chunk_embs = embedder.embed_many(att_chunks)

            for idx, (chunk_text, emb) in enumerate(zip(att_chunks, chunk_embs)):
                doc_id = f"gmail:{user_id}:{gm.message_id}:att:{filename}:{idx}"
                ids.append(doc_id)
                docs.append(chunk_text)
                metas.append(
                    {
                        "user_id": user_id,
                        "sender": gm.sender,
                        "recipients": gm.recipients,
                        "subject": gm.subject,
                        "timestamp": gm.timestamp,
                        "source_link": gm.source_link,
                        "source_type": "attachment",
                        "source_name": filename,
                        "chunk_index": idx,
                        "message_id": gm.message_id,
                    }
                )
                embs.append(emb)
                inserted_chunks += 1

    if ids:
        collection.upsert(ids=ids, documents=docs, metadatas=metas, embeddings=embs)

    return {
        "emails_indexed": inserted_emails,
        "attachments_indexed": inserted_attachments,
        "chunks_indexed": inserted_chunks,
        "messages_fetched": len(msgs),
    }
