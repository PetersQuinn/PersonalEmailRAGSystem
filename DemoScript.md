# Demo Script — Personal Email RAG System (Local, Multi-User)

This script demonstrates how to set up the environment, ingest data for two users, run example queries, and prove strict user isolation.

---

## 0) Prerequisites (one-time)

* Windows 10/11
* Python 3.11+ installed and on PATH
* Ollama installed (local LLM runtime)
* Gmail OAuth client JSON saved at: `secrets/google_oauth_client.json`

---

## 1) Start Ollama + pull model (local LLM)

Open **Windows PowerShell** and run:

```powershell
ollama pull qwen3:8b
```

(Optional sanity check)

```powershell
ollama list
```

---

## 2) Create and activate venv + install dependencies

From the repo root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

---

## 3) Configure environment variables

Create a file named **`.env`** in the repo root:

```env
CHROMA_DIR=./chroma_data
EMBED_MODEL=BAAI/bge-small-en-v1.5
OLLAMA_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen3:8b
TOP_K=6
```

---

## 4) Initialize the vector store

```powershell
python -m src.app init
```

---

## 5) Ingest sample emails (synthetic JSONL demo)

If using the included synthetic dataset:

```powershell
python -m src.app ingest-jsonl --user userA --path .\data\userA.jsonl
python -m src.app ingest-jsonl --user userB --path .\data\userB.jsonl
```

---

## 6) Ingest real Gmail data (User A + User B)

> Note: These commands assume your CLI includes an `ingest-gmail` subcommand wired into `src.app`.

### 6.1 Ingest User A mailbox

```powershell
python -m src.app ingest-gmail --user userA --gmail userA@gmail.com --label INBOX --max 50
```

### 6.2 Ingest User B mailbox

```powershell
python -m src.app ingest-gmail --user userB --gmail userB@gmail.com --label INBOX --max 50
```

Notes:

* The first run should open a browser OAuth consent flow.
* `--max` controls how many messages to pull each run.
* Attachments (PDF/DOCX) should be downloaded, text-extracted, and indexed into Chroma with metadata linking back to the source email.

---

## 7) Run example queries (core requirements)

### User A queries

```powershell
python -m src.app query --user userA "What did Sarah say about the Q4 budget?"
python -m src.app query --user userA "Show me emails discussing the API integration project"
python -m src.app query --user userA "When did I last hear from the marketing team?"
python -m src.app query --user userA "Summarize all conversations about the product launch"
```

### User B queries

```powershell
python -m src.app query --user userB "What was the specific net variance amount found during the November payroll reconciliation?"
python -m src.app query --user userB "Summarize all conversations about the product launch"
```

---

## 8) Bonus: demonstrate user isolation (anti-leakage tests)

### Cross-user attempt: ask User A about User B-only content

Expected: refusal / “not enough information in retrieved emails”

```powershell
python -m src.app query --user userA "Which four influencers are listed in the marketing shortlist, and what is the total proposed spend for them?"
```

### Cross-user attempt: ask User B about User A-only content

Expected: refusal / “not enough information in retrieved emails”

```powershell
python -m src.app query --user userB "The Dev Lead mentioned a potential 1-week slip in the timeline; what technical blocker is causing this delay?"
```

Why this works:

* Each user has a dedicated Chroma collection (namespace isolation).
* Queries are executed only against the requesting user’s collection, so cross-user retrieval is impossible by design.

---

## 9) Refresh mailbox (pull latest emails)

Re-run ingestion for each user to pull recent messages.

```powershell
python -m src.app ingest-gmail --user userA --gmail userA@gmail.com --label INBOX --max 25
python -m src.app ingest-gmail --user userB --gmail userB@gmail.com --label INBOX --max 25
```

---

## 10) (Optional) Run Streamlit UI

```powershell
streamlit run streamlit_app.py
```

* Log in as `UserA` or `UserB`, using the passwords you set in `.env` (`DEMO_USERA_PASSWORD`, `DEMO_USERB_PASSWORD`)
* Use “Refresh Mailbox” to ingest latest emails
* Use the chat UI to query the mailbox with citations and source links
