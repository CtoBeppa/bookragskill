# Study sheet (`/book-rag study-sheet <slug>`)

Produce a complete study sheet of the book, written **in the language of the
book**, saved as `export/<slug>/scheda-studio.md`. The sheet is generated
from the exported text only (`libro.md`, `index.md`, `chunks.jsonl`) — the
grounding contract of query.md applies.

## Method (map-reduce, chapter by chapter)

1. Read `info.json` and `index.md`, then run
   `python <skill>/scripts/bookrag.py toc <slug>` to get the structure.
2. **Map**: read `libro.md` one chapter/section at a time (use the chunk
   ranges as a guide, or `bookrag.py get <slug> <first> --neighbors N`).
   For each chapter take working notes: summary, key concepts, keywords,
   cited authors/works, memorable verbatim quotes.
3. **Reduce**: compose the final sheet from your notes.
4. Verify every quotation with grep against `libro.md` — a quote that isn't
   found verbatim must be dropped or corrected.

## Fixed format

Section headings translated into the book's language (Italian shown here):

```markdown
# Scheda di studio — <Title>
*<slug> · generated <date> · source: export/<slug>/*

## Riassunto del libro
(flowing summary of the whole book, 400-700 words, following the line of
development from start to end)

## Riassunto capitolo per capitolo
### <Chapter title>
(3-5 dense, informative sentences per chapter, no repeated title)

## Schema dei concetti fondamentali
(the 8-15 core concepts, bulleted "- **Concept**: 2-3 sentence explanation")

## Parole chiave
(the 10-20 key terms, bulleted "- **term**: one-sentence definition")

## Riferimenti bibliografici citati
(main authors and works cited, bulleted "- Author, Work: why it is cited";
if none, one line saying the book has no significant references)

## Citazioni essenziali
(the 5-8 most significant verbatim quotations, each in quotes, with the
section it comes from)

## Domande di autoverifica
(8-12 self-check questions, from basic comprehension to connections
between concepts)
```

Report to the user where the sheet was saved and offer a quick look at the
summary.
