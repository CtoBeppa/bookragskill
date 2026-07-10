# Book skill (`/book-rag book-skill <slug>`)

Distill the book into a reusable **agent skill** — not a summary, but
structure: named frameworks, actionable principles, techniques,
anti-patterns. Output goes to `export/<slug>/skill/<slug>/` and can then be
installed for Claude Code (`~/.claude/skills/<slug>/`) or Codex
(`~/.codex/skills/<slug>/`).

All content is written **in the language of the book** and derived
exclusively from the exported material (grounding contract of query.md).
Never copy long passages: synthesize. Write with a practitioner's voice
("Use X when Y", not "The book explains X").

## Method

1. Get the structure: `python <skill>/scripts/bookrag.py toc <slug>` and
   `index.md`. Chapters = top-level sections (if the book has no usable
   structure, split it into 5-10 even portions).
2. **One card per chapter** (read the chapter in `libro.md`, then write
   `chapters/chNN-<short-slug>.md`):

   ```markdown
   # Capitolo N: <title>

   ## Idea centrale
   (1-2 sentences: the most important thing this chapter teaches)

   ## Framework e metodi
   - **Exact name of the framework/method**: the author's precise formulation
     - Quando usarlo: specific situation
     - Come: steps or criteria

   ## Concetti chiave
   - **Term**: precise one-sentence definition
   (the 5-10 most important terms of the chapter)

   ## Modelli mentali
   (2-4 thinking tools, written as "Usa X quando Y" or "Pensa a X come Y")

   ## Anti-pattern
   - **What to avoid**: why it fails

   ## Punti chiave
   1. (actionable insight)
   (3-7 points someone applying the book must remember)
   ```

   Omit a section only if truly empty for that chapter.

3. **Support files**, composed from the chapter cards (not from re-reading
   the whole book):
   - `glossary.md` — every significant term, alphabetical:
     `**Term** — one-sentence definition (cap. N)`; multiple chapters listed
     as `(cap. 2, cap. 5)`.
   - `patterns.md` — only truly operational techniques, each as
     `## Name` + `**Quando usarla**` / `**Come**` / `**Compromessi**`.
   - `cheatsheet.md` — the author's ready-to-use judgement, in priority
     order: decision rules ("Quando X, fai Y, perché Z"), decision trees
     (nested lists), trade-off matrices (compact tables), thresholds the
     author commits to, warning signs ("se vedi X, probabilmente Y").
     Every line must help DECIDE something; no discursive paragraphs.

4. **SKILL.md** of the generated skill:

   ```markdown
   ---
   name: <slug>
   description: "Knowledge base from the book \"<Title>\". Use when applying
   the book's frameworks, studying it, or consulting its concepts:
   <top 5 themes>."
   ---

   # <Title>
   **Chapters**: N | **Generated**: <date> | **Source**: book-rag export

   ## How to use this skill
   - no arguments — load the core frameworks below
   - with a theme — read the right chapter card via the theme index
   - with `chNN` — load that chapter card
   - "what chapters do you have?" — show the chapter index

   ## Core frameworks and mental models
   (the 6-12 most important frameworks of the WHOLE book, most important
   first; for each: exact name, precise formulation, when/how in 2-4
   practitioner-voice sentences)

   ## Chapter index
   | # | Title | Key frameworks |   (link each row to chapters/chNN-*.md)

   ## Theme index
   - **Term** → ch02, ch07   (every glossary/framework term, alphabetical)

   ## Support files
   - [glossary.md] — all key terms · [patterns.md] — operational techniques
     · [cheatsheet.md] — decision rules

   ## Scope and limits
   This skill covers only the content of the book. Generated automatically
   from the book-rag export.
   ```

5. **Install**: copy the folder to `~/.claude/skills/<slug>/` (and/or
   `~/.codex/skills/<slug>/` if the user uses Codex), overwriting a previous
   version of the same skill. Report both paths and how to invoke it
   (`/<slug>` in Claude Code).
