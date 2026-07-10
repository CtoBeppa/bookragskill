---
name: book-rag
description: Turn PDF/EPUB books into a searchable local knowledge base (RAG-style ingestion, no embeddings) and work with it. Use when the user asks to ingest or index a book, ask questions about an ingested book (one, several, or all), compare books on a topic, create a study sheet, generate a book skill, or list indexed books. Commands: ingest, ask, compare, study-sheet, book-skill, status.
---

# book-rag

A fixed-order pipeline that turns books into agent-readable material, then
answers questions **grounded exclusively in that material**.

Division of labour — never blur it:

- **Deterministic phases** (triage, extraction, cleaning, chunking, quality
  checks, keyword search) run through `scripts/bookrag.py`. Never reimplement
  or approximate them yourself.
- **AI phases** (contextual enrichment, answering questions, study sheets,
  book skills) are done by you, following the reference guide for the command.

All material lives in `export/<slug>/` inside the current working directory:

| File | Content |
|---|---|
| `libro.md` | full clean text of the book, markdown with heading hierarchy |
| `chunks.jsonl` | one chunk per line: `chunk_id`, `order`, `section`, `text`, `context` |
| `index.md` | section outline with chunk ranges + chapter summaries |
| `info.json` | book metadata and processing record |
| `lavorazione/` | intermediate artifacts (raw extraction) |

## Commands

The user invokes `/book-rag <command> [args]`. Route as follows:

| Command | Action |
|---|---|
| `ingest <file>` | Read [references/ingest.md](references/ingest.md) and follow it end to end. |
| `ask <question> [--book slug,slug]` | Read [references/query.md](references/query.md). No `--book` and one book exported → use it; several → ask which (or all). |
| `compare <topic> [--books a,b\|all]` | Read [references/query.md](references/query.md), section "Compare". |
| `study-sheet <slug>` | Read [references/study-sheet.md](references/study-sheet.md). |
| `book-skill <slug>` | Read [references/book-skill.md](references/book-skill.md). |
| `status` | Run `python scripts/bookrag.py status` and report. |

If the command is ambiguous or the slug doesn't exist, run `status` first and
ask the user to pick.

## Hard rules

1. **Grounding.** Everything you state about a book must come from files under
   `export/<slug>/`. Never use prior knowledge about the book, its author, or
   its topic to fill gaps. If the exported material doesn't cover the
   question, say so explicitly.
2. **Citations.** Every claim in an answer cites its source inline:
   `(slug · section · chunk_id)`. Verbatim quotes must exist verbatim in
   `libro.md` or `chunks.jsonl` — verify with grep before quoting.
3. **Language.** Written artifacts (contexts, index summaries, study sheets,
   book skills) are in the **language of the book**. Conversational answers
   follow the **language of the user's question**.
4. **Scope.** Only ever read or write inside the working folder's `export/`
   (plus installing generated book skills where the user asks).
5. **Python.** Invoke the script with the interpreter available on the system
   (`python`, `py`, or `python3`). Script paths are relative to this skill's
   folder.

## Script quick reference

```
python scripts/bookrag.py prepare <file.pdf|.epub>   # phases 1-4 + checks
python scripts/bookrag.py status                     # list prepared books
python scripts/bookrag.py toc <slug>                 # outline + chunk ranges
python scripts/bookrag.py pending <slug> [--batch N] # chunks to enrich (JSON)
python scripts/bookrag.py apply-contexts <slug> <f>  # merge contexts JSON
python scripts/bookrag.py search <slug|all> <terms>  # keyword search
python scripts/bookrag.py get <slug> <ids> [--neighbors N]  # print chunks
```

All commands accept `--out <dir>` before the subcommand if the export folder
is not `./export`.
