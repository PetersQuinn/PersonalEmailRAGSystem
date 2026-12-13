# Personal Email RAG System

## Overview

This project implements a fully local Retrieval-Augmented Generation (RAG) system for querying personal or organizational email data. The system ingests emails from Gmail accounts, parses both email bodies and supported attachments, stores them in a vector database, and allows users to query their own data using a locally running open-source LLM.

All components run locally: embeddings, vector storage, retrieval, and LLM inference. No calls are made to OpenAI, Claude, or any external LLM APIs.

---

## High-Level Architecture

* **Email Ingestion**: Emails are pulled directly from Gmail via the Gmail API using OAuth authentication.
* **Parsing**: Email bodies are parsed as text. Attachments are parsed if they are **PDF** or **DOCX** files.
* **Embeddings**: Text is embedded using a local HuggingFace sentence-transformer model.
* **Vector Store**: Embeddings are stored in a persistent ChromaDB instance.
* **Retrieval + Generation**: Relevant email chunks are retrieved and passed into a local LLM (via Ollama) to generate answers with citations.
* **UI**: A Streamlit app provides a simple authenticated chat interface.

---

## User Accounts

This system is configured with **two separate users**, each with isolated data and credentials.

### Streamlit Login Credentials

| User   | Username | Password |
| ------ | -------- | -------- |
| User A | `userA`  | set `DEMO_USERA_PASSWORD` in `.env` |
| User B | `userB`  | set `DEMO_USERB_PASSWORD` in `.env` |

### Gmail Accounts

Each Streamlit user maps directly to a dedicated Gmail inbox:

| User   | Gmail Address               |
| ------ | --------------------------- |
| User A | `useraottometric@gmail.com` |
| User B | `userbottometric@gmail.com` |

Gmail access uses Google OAuth (see below), so no Gmail password is stored in this project.

You may send emails to these inboxes from any external account. Emails can include arbitrary text content and attachments.

> **Supported attachments**: PDF (`.pdf`) and Word documents (`.docx`).
> Other attachment types are ignored.

---

## Authentication & Google Cloud

* Gmail access is handled via OAuth 2.0 using the Gmail API.
* The Google Cloud project and OAuth application are owned by **User A’s Google account**.
* The OAuth client credentials are included locally for demo purposes.

These Gmail accounts and credentials were created specifically for this assessment and contain **no private or sensitive information**. Evaluators are welcome to inspect them if desired.

---

## How to Use

### Recommended: Streamlit UI

The Streamlit interface provides:

* Login-protected access
* A chat-style query interface
* A "Refresh Mailbox" button to pull new emails
* Visibility into how many indexed email entries exist for the logged-in user

Start the app:

```bash
streamlit run src/ui/app.py
```

Log in using one of the credentials listed above and begin querying immediately.

### Alternative: Terminal Interface

All functionality is also available via the command line:

```bash
python -m src.app query --user userA "What did Sarah say about the Q4 budget?"
```

However, exploring the system through Streamlit is recommended for evaluation.

---

## Notes

* Multi-user isolation is enforced at the vector store level; users cannot retrieve each other’s emails.
* If a question cannot be answered from the retrieved context, the system explicitly refuses.
* All processing (embeddings, retrieval, inference) runs locally.

---

## Final Note

This project is designed to be transparent, inspectable, and easy to evaluate. All credentials, inboxes, and configurations were created solely for this assessment and may be freely explored.
