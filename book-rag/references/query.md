# Ask questions (`/book-rag ask`) and compare books (`/book-rag compare`)

Retrieval is agentic: you search the exported material, read the relevant
chunks, and answer **only from what you read**. This replaces the
embedding + reranking stages of a classic RAG pipeline.

## Grounding contract (non-negotiable)

- Use ONLY files under `export/<slug>/` of the selected book(s).
- No prior knowledge about the book, the author, or the topic — not even to
  "round out" an answer. If the material doesn't cover the question, say
  exactly that.
- Every claim carries an inline citation `(slug · section · chunk_id)`.
- Verbatim quotes must be verified with grep against `chunks.jsonl` or
  `libro.md` before being presented as quotes.
- Answer in the language of the user's question.

## Retrieval protocol

1. **Resolve the target books.** `--book slug[,slug]` or "all books". If
   unclear, run `bookrag.py status` and ask. Never search books the user
   didn't select.
2. **Load the map.** Read `export/<slug>/index.md` (outline + chapter
   summaries) and `info.json`. Often this alone tells you where the answer
   lives.
3. **Find candidates.** Combine, in the language of the book:
   - `python <skill>/scripts/bookrag.py search <slug|all> <terms>` — run it
     2-3 times with different terms and synonyms (exact terms, names,
     acronyms work best);
   - your own grep over `chunks.jsonl` / `libro.md` for phrasings the
     scorer might miss;
   - the index: if a chapter summary matches, target its chunk range.
4. **Read for real.** Fetch the promising chunks with
   `bookrag.py get <slug> <chunk_id> --neighbors 1` (neighbors give
   continuity across chunk boundaries). For structural questions ("how does
   the book develop X"), read the relevant section directly in `libro.md`.
5. **Judge relevance** (this is the reranking step): discard chunks that
   merely share words with the question. Keep the 3-8 that actually answer it.
6. **Answer.** Synthesize from the kept chunks, cite each claim, and note
   explicitly anything the question asked that the material does not cover.
   When quoting, quote exactly.

If the first pass finds nothing, widen once (synonyms, related sections,
`--top 20`), then report honestly that the book(s) don't seem to cover it —
never pad with outside knowledge.

## Multi-book questions

Run the protocol per book (search supports `all` and comma-separated slugs),
keep the evidence separated per book, then synthesize. Attribute every point
to its book; never blend two books into one unattributed claim.

## Compare (`/book-rag compare <topic> [--books a,b|all]`)

Goal: what each book says about the topic, where they agree, where they
diverge, and what only one of them covers.

1. Retrieval protocol per book, on the same topic.
2. Structure the answer by **theme**, not by book: for each theme give each
   book's position with citations.
3. Include a short "agreements / divergences / unique to X" summary. State
   explicitly when a book is silent on the topic — silence is a finding, not
   a gap to fill.
4. End with a compact table: books × themes, one line each.

Same grounding contract and citations as above.
