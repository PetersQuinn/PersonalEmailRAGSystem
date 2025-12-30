# Architecture Document — Personal Email RAG System

## 1. System Overview

This project implements a fully local Retrieval-Augmented Generation (RAG) system designed to ingest personal and organizational email data, index it in a vector database, and answer natural-language questions using an open-source large language model (LLM). The system supports multiple users with strict data isolation and runs entirely on local infrastructure with no calls to proprietary cloud LLM APIs.

At a high level, the pipeline consists of:

1. **Email ingestion** from Gmail accounts (via OAuth) including bodies and attachments
2. **Text normalization and chunking**
3. **Embedding generation** using a local sentence transformer
4. **Vector storage and retrieval** using ChromaDB
5. **Prompt construction** using retrieved context
6. **Answer generation** using a locally hosted LLM via Ollama

The system is implemented in Python and exposed through both a CLI interface and a Streamlit UI.

---

## 2. System Design & Component Choices

### 2.1 High-Level Architecture

```
Gmail Accounts (User A / User B)
        │
        ▼
Gmail API (OAuth)
        │
        ▼
Email + Attachment Parser
        │
        ▼
Text Chunking + Metadata Enrichment
        │
        ▼
Embedding Model (Sentence Transformers)
        │
        ▼
Vector DB (ChromaDB — per-user collections)
        │
        ▼
Similarity Retrieval (Top-K)
        │
        ▼
Prompt Builder
        │
        ▼
Local LLM (Ollama)
        │
        ▼
Final Answer + Evidence
```

The design intentionally keeps each stage modular so components (e.g., vector DB or LLM) can be swapped with minimal refactoring.

---

## 3. Embedding Model Selection Rationale

**Model used:** `BAAI/bge-small-en-v1.5`

### Why this model:

* Strong semantic retrieval performance for short- and medium-length text
* Lightweight and fast on CPU-only systems
* Well-suited for sentence- and paragraph-level embeddings
* Open-source and widely adopted

The model produces fixed-size dense vectors (384 dimensions) that balance retrieval quality and storage efficiency. Embeddings are computed locally using the `sentence-transformers` library.

Chunking is performed using a character-based sliding window with overlap to preserve context across boundaries while avoiding overly long inputs.

---

## 4. LLM Selection & Inference Strategy

**LLM used:** `Qwen3 8B` via **Ollama**

### Selection rationale:

* Fully local deployment (no external API calls)
* Strong instruction-following behavior
* Good performance on summarization and QA tasks
* Compatible with Ollama’s lightweight runtime

### Quantization & Runtime

The model is pulled and managed directly by Ollama. Ollama handles quantization internally, allowing the 8B model to run on consumer hardware with acceptable latency. Context length is explicitly configured to avoid truncation of retrieved excerpts.

### Chain-of-Thought Control

Prompting is designed to suppress internal reasoning artifacts (e.g., "thinking" tokens). Output is constrained to:

* Answer text
* Explicit citations
* Deterministic refusal when information is missing

If the LLM fails or returns an empty response, the system deterministically falls back to showing the top retrieved excerpts.

---

## 5. Vector Database Choice & Configuration

**Vector DB:** ChromaDB

### Why ChromaDB:

* Fully local and lightweight
* Simple persistent storage
* No external services required
* Easy per-user collection isolation

### Configuration Details:

* Persistent directory-backed storage (`./chroma_data`)
* One collection per user
* Metadata stored alongside each vector:

  * user_id
  * sender
  * recipients
  * subject
  * timestamp
  * source link
  * source type (email body vs attachment)

Top-K retrieval is used without hard distance thresholds. Instead, the LLM is responsible for determining whether retrieved context is sufficient to answer the question.

---

## 6. Multi-User Implementation & Isolation

Multi-user support is implemented using **strict namespace separation** at the vector database layer.

### Approach:

* Each user has a **dedicated ChromaDB collection**
* All queries are executed against the authenticated user’s collection only
* No cross-user metadata filtering is relied upon

### Authentication Model

In the Streamlit UI, a simple username/password login gates access to:

* User-specific Gmail ingestion
* User-specific vector collections
* User-specific query interface

This ensures:

* No accidental cross-user leakage
* Clear auditability
* Easy extension to OAuth-based identity in the future

### Security Outcome

Cross-user queries reliably fail or return refusal responses when information is not present in the authenticated user’s dataset.

---

## 7. Attachment Handling

The ingestion pipeline supports:

* **PDF attachments** via `pypdf`
* **DOCX attachments** via `python-docx`

Attachments are:

1. Extracted from Gmail messages
2. Converted to plain text
3. Embedded and indexed alongside email bodies
4. Linked back to the original Gmail message for verification

This allows document-specific questions to be answered using the same RAG pipeline.

---

## 8. Design Tradeoffs & Future Extensions

### Current Tradeoffs

* ChromaDB chosen over pgvector to avoid Docker dependency issues
* Gmail ingestion prioritized over Drive ingestion for scope control
* Simple auth model used instead of OAuth-based user login

### Planned Extensions

* Google Drive document ingestion
* pgvector-backed Postgres for scalability
* Incremental background ingestion jobs
* Fine-grained permission models
* Streaming LLM responses

---

## 9. Summary

This architecture demonstrates a robust, local-first RAG system with strong multi-user isolation, attachment-aware retrieval, and deterministic answer behavior. The modular design allows easy extension while maintaining strict privacy guarantees and full offline control over data and inference.
