# Ingest a book (`/book-rag ingest <file>`)

Runs the full ingestion: deterministic phases 1-4 via the script, then
phase 5 (contextual enrichment) done by you. Work autonomously; only stop
for the decisions listed below.

## 0. Locate the book

- If a file was given, use it. Otherwise look for `*.pdf` / `*.epub` in the
  working folder: exactly one → use it; several → ask the user which one.

## 1. Check dependencies

Run `python -c "import pymupdf"` (and `import bs4` for EPUB). If missing:
`pip install -r <skill>/scripts/requirements.txt`.

- **docling** gives the best PDF extraction and is **required for scanned
  PDFs (OCR)**. If it's not installed the script falls back to pymupdf for
  born-digital PDFs (acceptable) and refuses scans (tell the user to
  `pip install docling`, then retry).

## 2. Phases 1-4 + verification (deterministic)

```
python <skill>/scripts/bookrag.py prepare <file>
```

Report to the user: triage profile, extractor used, cleaning stats, chunk
count, and the verification results. If a check reports `[!]` or `[ERR]`,
explain what it means before continuing. Optionally spot-check
`export/<slug>/libro.md` (start, middle, end) to confirm extraction quality —
if it's garbage, stop and discuss extractor options with the user
(`--extractor docling|pymupdf`, `--force` to redo).

## 3. Phase 5 — contextual enrichment (you are the LLM)

Purpose: each chunk gets one sentence locating it in the book, which makes
keyword retrieval far more precise.

**Before starting, check the size.** If the book has more than ~300 chunks,
ask the user to choose:
1. **Full enrichment** — best retrieval quality, but a long run;
2. **Index-only** — skip per-chunk contexts, write only the chapter summaries
   in `index.md` (step 4). Retrieval still works via keyword search;
3. **Skip** — ingestion ends after step 2.

For full enrichment, loop until done:

1. `python <skill>/scripts/bookrag.py pending <slug> --batch 30`
   → JSON array of `{chunk_id, section, text}`.
2. For each chunk write ONE sentence (max 40 words), **in the language of the
   book**, that locates the excerpt in the book: where it sits and what it
   discusses. Use the key terms of the excerpt (it serves retrieval). Do not
   open with "This excerpt…" / "Questo estratto…" — start directly, e.g.
   "Nel capitolo sulla rabbia, l'autore spiega come…".
3. Write a JSON object `{ "chunk_id": "context sentence", ... }` to a temp
   file, then:
   `python <skill>/scripts/bookrag.py apply-contexts <slug> <file>`
4. Repeat while the script reports chunks still pending. Progress is saved
   after every batch: an interrupted run resumes where it stopped, and
   already-applied contexts are never regenerated.

When the last batch is applied the script marks the book as enriched in
`info.json`.

## 4. Chapter summaries in index.md

Fill the "Chapter summaries" section of `export/<slug>/index.md`: 1-2 lines
per top-level section, in the language of the book. You already know the
content from enrichment; otherwise skim `libro.md` per section. These
summaries are the map used by future queries — make them descriptive
(topics, key terms), not promotional.

## 5. Final report

Tell the user: book title and slug, chunks (total / enriched), verification
results, where everything lives (`export/<slug>/`), and what they can do now
(`/book-rag ask`, `study-sheet`, `book-skill`, `status`).
