# book-rag — a book Q&A skill for Claude Code and Codex

Turn PDF/EPUB books into a local, agent-readable knowledge base, then ask
questions **grounded exclusively in the book's text** — no embeddings, no
vector database, no local LLM server.

The classic RAG ingestion pipeline (triage → extraction → cleaning →
chunking → enrichment → retrieval) is preserved, but the roles are split:

| Phase | Who does it |
|---|---|
| 1. Triage (scan? columns? tables?) | `bookrag.py` (deterministic) |
| 2. Extraction to Markdown (docling / pymupdf / EPUB) | `bookrag.py` |
| 3. Cleaning (headers, page numbers, hyphenation, ligatures) | `bookrag.py` |
| 4. Semantic chunking on heading boundaries, with overlap | `bookrag.py` |
| 5. Contextual enrichment (one locating sentence per chunk) | **the agent** (Claude / Codex) |
| 6-7. Embedding + vector store | *replaced by agentic retrieval* |
| 8-9. Retrieval + reranking | **the agent**: keyword search + index + judgement |
| Verification (coverage, structure, tables, chunks) | `bookrag.py` |

Everything a book produces lives in a portable folder `export/<slug>/`:
`libro.md` (clean full text), `chunks.jsonl` (chunks with contexts),
`index.md` (outline + chapter summaries), `info.json`, `lavorazione/`.

## Commands

Once installed, inside your agent:

```
/book-rag ingest <book.pdf|book.epub>   index a book (phases 1-5)
/book-rag ask <question> [--book a,b]   ask one, several, or all books
/book-rag compare <topic> [--books all] compare what the books say
/book-rag study-sheet <slug>            full study sheet of a book
/book-rag book-skill <slug>             distill the book into its own agent skill
/book-rag status                        list indexed books
```

Answers cite their sources (`slug · section · chunk_id`) and the agent is
instructed to refuse to answer from outside the exported material. Generated
artifacts (contexts, study sheets, book skills) are written in the language
of the book; answers follow the language of your question.

## Install

**Claude Code** — copy (or symlink) the skill folder:

```bash
git clone https://github.com/<you>/book-rag-skill
cp -r book-rag-skill/book-rag ~/.claude/skills/book-rag
```

**Codex** — Codex supports the same Agent Skills format (SKILL.md); place
the folder where your Codex version discovers skills, e.g.:

```bash
cp -r book-rag-skill/book-rag ~/.codex/skills/book-rag
```

**Python dependencies** (the agent will offer to install them on first use):

```bash
pip install -r book-rag/scripts/requirements.txt   # pymupdf + beautifulsoup4
pip install docling   # optional but recommended; required for scanned PDFs (OCR)
```

## Typical session

```
> /book-rag ingest "libri/Il nome della rosa.epub"
  == Phase 1, triage: EPUB, 54 spine documents ...
  == Phase 4, chunking: 611 chunks (target 400 tokens)
  [agent enriches chunks in batches, fills index.md summaries]

> /book-rag ask "come viene descritta la biblioteca?"
  [agent searches chunks, reads candidates, answers with citations]

> /book-rag study-sheet il-nome-della-rosa
  -> export/il-nome-della-rosa/scheda-studio.md
```

## Design notes

- **Deterministic core, AI at the edges.** The mechanical work (extraction,
  cleaning, chunking, search scoring) is one dependency-light Python script;
  the agent only does what needs understanding. The agent never
  reimplements the deterministic phases.
- **Idempotent enrichment.** Contexts are saved to `chunks.jsonl` after every
  batch; an interrupted ingestion resumes where it stopped.
- **No index to rebuild.** Retrieval is agentic (keyword search + section
  index + the agent's judgement as reranker), so there is no embedding model
  to keep in sync and the export folder is fully portable.
- **Compatible exports.** The `export/<slug>/` layout (`libro.md`,
  `chunks.jsonl`, `info.json`) matches the author's original local-LLM
  pipeline, so books exported there can be queried by this skill as-is.

## Credits

Derived from a personal local-RAG ingestion pipeline (docling, BGE-M3,
Qdrant, Ollama). The `book-skill` command is inspired by
[book-to-skill](https://github.com/virgiliojr94/book-to-skill).

## License

MIT — see [LICENSE](LICENSE).
