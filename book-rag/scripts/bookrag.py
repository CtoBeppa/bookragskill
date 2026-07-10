#!/usr/bin/env python3
"""bookrag.py — deterministic toolbox for the book-rag agent skill.

This script ports the deterministic phases of a book RAG ingestion
pipeline (triage, extraction, cleaning, chunking, quality checks) into a
single standalone file. The AI phases — contextual enrichment, querying,
study sheets, book skills — are performed by the agent (Claude Code or
Codex) following the skill's reference guides: this script NEVER calls
an LLM.

Commands
  prepare <book.pdf|book.epub>    phases 1-4: triage, extract, clean, chunk
  status                          list prepared books in the export folder
  toc <slug>                      section outline with chunk id ranges
  pending <slug>                  next batch of chunks awaiting enrichment
  apply-contexts <slug> <file>    merge enrichment contexts into chunks.jsonl
  search <slug|all> <terms...>    keyword search over chunks (retrieval aid)
  get <slug> <chunk_id...>        print specific chunks (with neighbors)

Everything is written to ``export/<slug>/`` in the current working
directory (override with --out):
  libro.md          clean markdown text of the whole book
  chunks.jsonl      one chunk per line: chunk_id, order, section, text, context
  info.json         book and processing metadata
  index.md          section outline (the agent appends chapter summaries)
  lavorazione/      intermediate artifacts (raw extraction)

Dependencies: pymupdf (triage + fallback extraction), docling (best PDF
extraction, optional but recommended, required for OCR on scans),
beautifulsoup4 (EPUB). See requirements.txt.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

CHARS_PER_TOKEN = 4  # rough estimate; enough to decide where to cut

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // CHARS_PER_TOKEN)


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:60] or "book"


def book_title_from_path(path: Path) -> str:
    return re.sub(r"[_]+", " ", path.stem).strip()


def unique_slug(export_root: Path, stem: str, source_name: str) -> str:
    """Book slug, with a numeric suffix if a DIFFERENT file already uses it."""
    base = slugify(stem)
    slug, n = base, 2
    while True:
        info = export_root / slug / "info.json"
        if not info.exists():
            return slug
        try:
            data = json.loads(info.read_text(encoding="utf-8"))
            origin = data.get("sorgente") or data.get("pdf_originale")
        except Exception:
            return slug
        if origin in (None, "", source_name):
            return slug
        slug = f"{base}-{n}"
        n += 1


# ---------------------------------------------------------------------------
# Phase 1 — triage (deterministic, no AI)
# ---------------------------------------------------------------------------

MIN_CHARS_NATIVE_PAGE = 100    # below this a page counts as "textless"
SCAN_PAGE_FRACTION = 0.60      # fraction of textless pages to call it a scan
TABLE_PAGE_FRACTION = 0.15     # fraction of pages with tables to call them relevant
MULTICOL_PAGE_FRACTION = 0.30  # fraction of multi-column pages to call it multi-column
MAX_SAMPLED_PAGES = 40         # sampling for long PDFs


@dataclass
class Profile:
    pages: int
    is_scanned: bool
    multi_column: bool
    has_tables: bool
    category: str  # libro_testuale | documento_generale | pdf_complesso | epub

    def describe(self) -> str:
        if self.category == "epub":
            return f"EPUB, {self.pages} spine documents, born digital -> category: epub"
        nature = "scanned" if self.is_scanned else "born digital"
        cols = "multi-column" if self.multi_column else "single column"
        tables = "relevant tables" if self.has_tables else "no relevant tables"
        return (f"{self.pages} pages, {nature}, {cols}, {tables} "
                f"-> category: {self.category}")


def _sample_indices(total: int) -> list[int]:
    if total <= MAX_SAMPLED_PAGES:
        return list(range(total))
    step = total / MAX_SAMPLED_PAGES
    return sorted({int(i * step) for i in range(MAX_SAMPLED_PAGES)})


def _page_is_multicolumn(page) -> bool:
    """Heuristic: text blocks distributed in two disjoint horizontal bands."""
    blocks = [b for b in page.get_text("blocks") if b[6] == 0 and (b[4] or "").strip()]
    if len(blocks) < 4:
        return False
    mid = page.rect.width / 2
    left = sum(1 for b in blocks if b[2] < mid + 10)
    right = sum(1 for b in blocks if b[0] > mid - 10)
    return left >= len(blocks) * 0.3 and right >= len(blocks) * 0.3


def classify(path: Path) -> Profile:
    if path.suffix.lower() == ".epub":
        return Profile(
            pages=len(epub_spine(path)), is_scanned=False,
            multi_column=False, has_tables=False, category="epub",
        )
    try:
        import pymupdf
    except ImportError:
        sys.exit("ERROR: PyMuPDF is required for triage. Install it with: "
                 "pip install pymupdf")

    doc = pymupdf.open(path)
    try:
        total = doc.page_count
        indices = _sample_indices(total)
        textless = tables = multicol = 0
        for i in indices:
            page = doc[i]
            n_chars = len(page.get_text("text").strip())
            if n_chars < MIN_CHARS_NATIVE_PAGE:
                textless += 1
                continue  # columns/tables not measurable on textless pages
            try:
                if page.find_tables().tables:
                    tables += 1
            except Exception:
                pass  # find_tables may fail on odd pages: not blocking
            if _page_is_multicolumn(page):
                multicol += 1

        sampled = len(indices)
        is_scanned = sampled > 0 and (textless / sampled) >= SCAN_PAGE_FRACTION
        text_pages = max(sampled - textless, 1)
        has_tables = (tables / text_pages) >= TABLE_PAGE_FRACTION
        multi_column = (multicol / text_pages) >= MULTICOL_PAGE_FRACTION

        if has_tables or multi_column:
            category = "pdf_complesso"
        elif is_scanned:
            category = "documento_generale"
        else:
            category = "libro_testuale"
        return Profile(total, is_scanned, multi_column, has_tables, category)
    finally:
        doc.close()


# ---------------------------------------------------------------------------
# Phase 2 — extraction (deterministic, no AI)
# ---------------------------------------------------------------------------

@dataclass
class Extraction:
    extractor: str
    markdown: str
    meta: dict


def docling_available() -> bool:
    try:
        import docling  # noqa: F401
        return True
    except ImportError:
        return False


def extract_docling(path: Path, ocr: bool) -> Extraction:
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions()
    options.do_ocr = ocr
    options.do_table_structure = True
    if ocr:
        # RapidOCR with the onnxruntime backend: docling's "auto" default can
        # pick a torch backend whose PP-OCRv6 models don't exist. Guarded:
        # docling API details change between versions.
        try:
            from docling.datamodel.pipeline_options import RapidOcrOptions
            options.ocr_options = RapidOcrOptions(
                backend="onnxruntime", lang=["it", "en"],
                rapidocr_params={"Rec.lang_type": "it"},
            )
        except Exception:
            pass

    converter = DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )
    result = converter.convert(str(path))
    return Extraction(
        extractor="docling",
        markdown=result.document.export_to_markdown(),
        meta={"ocr": ocr, "pages": len(result.document.pages)},
    )


def extract_pymupdf(path: Path) -> Extraction:
    """Fallback extractor: text with a font-size heading heuristic.

    Less accurate than docling (no OCR, no table structure), but has no
    heavy dependencies. Heading levels are inferred from font sizes.
    """
    import pymupdf

    Block = list[tuple[str, float]]  # (line text, max font size)
    blocks: list[Block] = []
    size_weight: Counter = Counter()

    doc = pymupdf.open(path)
    try:
        pages = doc.page_count
        for page in doc:
            for block in page.get_text("dict").get("blocks", []):
                if block.get("type") != 0:
                    continue
                lines: Block = []
                for line in block.get("lines", []):
                    text = "".join(s.get("text", "") for s in line.get("spans", [])).strip()
                    if not text:
                        continue
                    size = max((s.get("size", 0.0) for s in line.get("spans", [])),
                               default=0.0)
                    lines.append((text, size))
                    size_weight[round(size)] += len(text)
                if lines:
                    blocks.append(lines)
    finally:
        doc.close()

    body_size = size_weight.most_common(1)[0][0] if size_weight else 0
    heading_sizes = sorted(
        {round(s) for b in blocks for _, s in b if round(s) >= body_size + 2},
        reverse=True,
    )[:3]
    level_of = {s: i + 1 for i, s in enumerate(heading_sizes)}

    parts: list[str] = []
    for lines in blocks:
        text0, size0 = lines[0]
        level = level_of.get(round(size0))
        if level and len(lines) == 1 and len(text0) <= 90 and text0[-1] not in ".,;:":
            parts.append("#" * level + " " + text0)
        else:
            # newline-joined so the cleaner can re-join hyphenated line breaks
            parts.append("\n".join(t for t, _ in lines))
    return Extraction(
        extractor="pymupdf",
        markdown="\n\n".join(parts),
        meta={"ocr": False, "pages": pages},
    )


# --- EPUB ------------------------------------------------------------------

_EPUB_NS = {
    "cnt": "urn:oasis:names:tc:opendocument:xmlns:container",
    "opf": "http://www.idpf.org/2007/opf",
}
_HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}


def epub_spine(epub_path: Path) -> list[str]:
    """Paths (inside the ZIP) of the XHTML documents in reading order."""
    import posixpath
    from urllib.parse import unquote
    from xml.etree import ElementTree

    with zipfile.ZipFile(epub_path) as zf:
        container = ElementTree.fromstring(zf.read("META-INF/container.xml"))
        rootfile = container.find(".//cnt:rootfile", _EPUB_NS)
        if rootfile is None:
            raise ValueError("EPUB without rootfile in META-INF/container.xml")
        opf_path = rootfile.attrib["full-path"]
        opf = ElementTree.fromstring(zf.read(opf_path))
        base = posixpath.dirname(opf_path)

        manifest = {
            item.attrib["id"]: (item.attrib.get("href", ""),
                                item.attrib.get("media-type", ""))
            for item in opf.findall(".//opf:manifest/opf:item", _EPUB_NS)
        }
        docs: list[str] = []
        for ref in opf.findall(".//opf:spine/opf:itemref", _EPUB_NS):
            href, media = manifest.get(ref.attrib.get("idref", ""), ("", ""))
            if not href or ("html" not in media and "xhtml" not in media):
                continue
            full = posixpath.normpath(posixpath.join(base, href)) if base else href
            docs.append(unquote(full))
        return docs


def _html_to_markdown(html: str) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav"]):
        tag.decompose()
    body = soup.body or soup

    rows: list[str] = []
    for el in body.find_all(list(_HEADINGS) + ["p", "li", "blockquote"]):
        # a block nested in an already-collected one (p inside blockquote,
        # li inside li) is emitted with its container's text: skip it
        if el.find_parent(["p", "li", "blockquote"]) is not None:
            continue
        text = " ".join(el.get_text(" ", strip=True).split())
        if not text:
            continue
        if el.name in _HEADINGS:
            rows.append("#" * _HEADINGS[el.name] + " " + text)
        elif el.name == "li":
            rows.append("- " + text)
        elif el.name == "blockquote":
            rows.append("> " + text)
        else:
            rows.append(text)
    return "\n\n".join(rows)


def extract_epub(path: Path) -> Extraction:
    try:
        import bs4  # noqa: F401
    except ImportError:
        sys.exit("ERROR: beautifulsoup4 is required for EPUB. Install it with: "
                 "pip install beautifulsoup4")

    docs = epub_spine(path)
    if not docs:
        sys.exit(f"ERROR: no readable document in the spine of {path.name}")

    parts: list[str] = []
    with zipfile.ZipFile(path) as zf:
        for inner in docs:
            try:
                html = zf.read(inner).decode("utf-8", errors="replace")
            except KeyError:
                continue  # spine pointing to a missing file: not blocking
            md = _html_to_markdown(html)
            if md.strip():
                parts.append(md)
    return Extraction(
        extractor="epub",
        markdown="\n\n".join(parts),
        meta={"ocr": False, "spine_documents": len(docs)},
    )


# ---------------------------------------------------------------------------
# Phase 3 — cleaning (deterministic, no AI)
# ---------------------------------------------------------------------------

LIGATURES = {
    "ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl",
    "­": "",     # soft hyphen
    "’": "'",    # typographic apostrophe -> straight (keyword-search friendly)
    " ": " ",    # non-breaking space
}

PAGE_NUMBER_RE = re.compile(r"^\s*(?:\d{1,4}|[ivxlcdm]{1,7})\s*$", re.IGNORECASE)

# Detached apostrophe: "L ' impulso" -> "L'impulso". The two words are joined
# only when the left part is an Italian elidable prefix; otherwise it is a
# truncation ("un po ' di" -> "po' di").
APOSTROPHE_RE = re.compile(r"(\w+) ' (\w+)")
ELISION_PREFIXES = {
    "l", "c", "d", "s", "m", "t", "v", "n", "un", "gl", "st",
    "dell", "nell", "all", "sull", "dall", "coll", "dagl", "degl", "negl",
    "quest", "quell", "qual", "anch", "senz", "tutt", "com", "dov", "cos",
}

# Detached accented vowel: "pu ò" -> "può" ("è" excluded: it is a word).
DETACHED_ACCENT_RE = re.compile(r"([A-Za-zÀ-Úà-ú]) ([àéìíòóùú])(?![A-Za-zÀ-Úà-ú])")

# Detached "z" inside a word (stylized fonts): "comunica z ione" -> "comunicazione".
DETACHED_Z_RE = re.compile(r"([A-Za-zÀ-Úà-ú]{2,}) (z{1,2}) ([A-Za-zà-ú]+)")

QUOTE_SPACING_RE = re.compile(r'" ([^"\n]+?) "')

# Word broken at end of line: letter + hyphen + newline(s) + LOWERCASE letter.
# Up to two newlines: some extractors emit each source line as its own block.
HYPHEN_BREAK_RE = re.compile(r"([A-Za-zÀ-Úà-ú])-\n{1,2}([a-zà-ú])")

MIN_HEADER_REPEATS = 5   # repetitions needed to call a line a running header
MAX_HEADER_LEN = 80      # running headers are short lines


def _fix_encoding(text: str) -> str:
    for bad, good in LIGATURES.items():
        text = text.replace(bad, good)
    return text


def _fix_extraction_artifacts(text: str) -> str:
    def join_apostrophe(m: re.Match) -> str:
        left, right = m.group(1), m.group(2)
        if left.lower() in ELISION_PREFIXES:
            return f"{left}'{right}"
        return f"{left}' {right}"

    text = APOSTROPHE_RE.sub(join_apostrophe, text)
    text = DETACHED_Z_RE.sub(r"\1\2\3", text)
    text = DETACHED_ACCENT_RE.sub(r"\1\2", text)
    text = QUOTE_SPACING_RE.sub(r'"\1"', text)
    return text


def _remove_page_numbers(lines: list[str]) -> tuple[list[str], int]:
    kept, removed = [], 0
    for i, line in enumerate(lines):
        prev_blank = i == 0 or not lines[i - 1].strip()
        next_blank = i == len(lines) - 1 or not lines[i + 1].strip()
        if prev_blank and next_blank and PAGE_NUMBER_RE.match(line):
            removed += 1
            continue
        kept.append(line)
    return kept, removed


def _remove_running_headers(lines: list[str]) -> tuple[list[str], int]:
    counts = Counter(
        line.strip() for line in lines
        if line.strip() and len(line.strip()) <= MAX_HEADER_LEN
        and not line.lstrip().startswith(("#", "-", "*", "|", ">"))
    )
    headers = {text for text, n in counts.items() if n >= MIN_HEADER_REPEATS}
    if not headers:
        return lines, 0
    kept, removed = [], 0
    for line in lines:
        if line.strip() in headers:
            removed += 1
            continue
        kept.append(line)
    return kept, removed


def clean_markdown(text: str) -> tuple[str, dict]:
    """Cleans the extracted markdown. Returns (clean text, statistics)."""
    stats: dict = {"chars_in": len(text)}

    text = _fix_encoding(text)
    text = _fix_extraction_artifacts(text)

    lines = text.split("\n")
    lines, stats["page_numbers_removed"] = _remove_page_numbers(lines)
    lines, stats["running_headers_removed"] = _remove_running_headers(lines)
    text = "\n".join(lines)

    text, stats["hyphen_breaks_joined"] = HYPHEN_BREAK_RE.subn(r"\1\2", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"

    stats["chars_out"] = len(text)
    return text, stats


# ---------------------------------------------------------------------------
# Phase 4 — chunking (deterministic, no AI)
# ---------------------------------------------------------------------------

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")


@dataclass
class Chunk:
    chunk_id: str
    text: str
    heading_path: list[str] = field(default_factory=list)
    order: int = 0

    @property
    def section(self) -> str:
        return " > ".join(self.heading_path) if self.heading_path else "(document start)"


@dataclass
class _Section:
    heading_path: list[str]
    paragraphs: list[str]


def _parse_sections(markdown: str) -> list[_Section]:
    """Splits the markdown into sections delimited by headings."""
    stack: list[tuple[int, str]] = []
    sections: list[_Section] = [_Section(heading_path=[], paragraphs=[])]

    for block in re.split(r"\n\s*\n", markdown):
        block = block.strip()
        if not block:
            continue
        match = HEADING_RE.match(block.split("\n", 1)[0])
        if match and "\n" not in block:
            level, title = len(match.group(1)), match.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            sections.append(_Section(heading_path=[t for _, t in stack], paragraphs=[]))
        else:
            sections[-1].paragraphs.append(block)

    return [s for s in sections if s.paragraphs]


def _split_long_paragraph(paragraph: str, target_tokens: int) -> list[str]:
    if estimate_tokens(paragraph) <= target_tokens:
        return [paragraph]
    parts, current = [], ""
    for sentence in SENTENCE_SPLIT_RE.split(paragraph):
        candidate = f"{current} {sentence}".strip()
        if current and estimate_tokens(candidate) > target_tokens:
            parts.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        parts.append(current)
    return parts


def _tail(text: str, overlap_tokens: int) -> str:
    overlap_chars = overlap_tokens * CHARS_PER_TOKEN
    if len(text) <= overlap_chars:
        return text
    tail = text[-overlap_chars:]
    sentences = SENTENCE_SPLIT_RE.split(tail)
    return sentences[-1] if len(sentences) > 1 else tail


def chunk_markdown(markdown: str, book_slug: str,
                   target_tokens: int = 400, overlap_tokens: int = 50) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section in _parse_sections(markdown):
        pieces: list[str] = []
        for paragraph in section.paragraphs:
            pieces.extend(_split_long_paragraph(paragraph, target_tokens))

        current: list[str] = []
        current_tokens = 0
        section_chunks: list[str] = []
        for piece in pieces:
            piece_tokens = estimate_tokens(piece)
            if current and current_tokens + piece_tokens > target_tokens:
                section_chunks.append("\n\n".join(current))
                current, current_tokens = [], 0
            current.append(piece)
            current_tokens += piece_tokens
        if current:
            section_chunks.append("\n\n".join(current))

        for i, text in enumerate(section_chunks):
            if i > 0 and overlap_tokens > 0:
                overlap = _tail(section_chunks[i - 1], overlap_tokens)
                text = f"[...] {overlap}\n\n{text}"
            chunks.append(Chunk(
                chunk_id=f"{book_slug}-{len(chunks):05d}",
                text=text,
                heading_path=list(section.heading_path),
                order=len(chunks),
            ))
    return chunks


# ---------------------------------------------------------------------------
# Verification — automatic quality checks (deterministic, no AI)
# ---------------------------------------------------------------------------

def _source_text_chars(path: Path) -> int | None:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        try:
            import pymupdf
        except ImportError:
            return None
        doc = pymupdf.open(path)
        try:
            return sum(len(page.get_text("text")) for page in doc)
        finally:
            doc.close()
    if suffix == ".epub":
        try:
            from bs4 import BeautifulSoup
        except ImportError:
            return None
        total = 0
        with zipfile.ZipFile(path) as zf:
            for inner in epub_spine(path):
                try:
                    html = zf.read(inner).decode("utf-8", errors="replace")
                except KeyError:
                    continue
                soup = BeautifulSoup(html, "html.parser")
                for tag in soup(["script", "style"]):
                    tag.decompose()
                total += len(" ".join(soup.get_text(" ").split()))
        return total
    return None


def quality_checks(source: Path, cleaned: str, chunks: list[Chunk],
                   target_tokens: int, is_scanned: bool) -> list[tuple[str, str]]:
    """Returns a list of (level, message), level in ok | warn | error."""
    results: list[tuple[str, str]] = []

    # 1. Text coverage vs the source text layer (no comparison for scans).
    if not is_scanned:
        source_chars = _source_text_chars(source)
        if source_chars:
            ratio = len(cleaned) / source_chars
            msg = (f"text coverage: markdown/source = {ratio:.2f} "
                   f"({len(cleaned)}/{source_chars} chars)")
            results.append(("ok" if 0.60 <= ratio <= 1.30 else "warn",
                            msg if 0.60 <= ratio <= 1.30 else msg + " - spot-check"))

    # 2. Structure: the book should have headings (chapters/sections).
    headings = re.findall(r"^#{1,6}\s+.+$", cleaned, re.MULTILINE)
    if len(headings) >= 3:
        results.append(("ok", f"structure: {len(headings)} headings found"))
    else:
        results.append(("warn", f"structure: only {len(headings)} headings "
                                "- chunking will be less semantic"))

    # 3. Tables present in the markdown must be well formed.
    table_rows = [l for l in cleaned.splitlines() if l.lstrip().startswith("|")]
    broken = [l for l in table_rows if not l.rstrip().endswith("|")]
    if table_rows:
        results.append(("warn", f"tables: {len(broken)} truncated rows") if broken
                       else ("ok", f"tables: {len(table_rows)} rows intact"))

    # 4. Chunks: none empty, none oversized, coverage of the clean text.
    if not chunks:
        results.append(("error", "chunking: no chunks produced"))
        return results
    empty = [c for c in chunks if not c.text.strip()]
    oversized = [c for c in chunks if estimate_tokens(c.text) > target_tokens * 2]
    if empty:
        results.append(("error", f"chunking: {len(empty)} empty chunks"))
    if oversized:
        results.append(("warn", f"chunking: {len(oversized)} chunks over 2x target"))

    coverage = sum(len(c.text) for c in chunks) / max(len(cleaned), 1)
    msg = f"chunking: {len(chunks)} chunks, coverage {coverage:.2f} of clean text"
    results.append(("ok", msg) if coverage >= 0.85
                   else ("warn", msg + " - possible lost text"))
    return results


def print_checks(checks: list[tuple[str, str]]) -> None:
    symbols = {"ok": "[ok]  ", "warn": "[!]   ", "error": "[ERR] "}
    for level, message in checks:
        print(f"   {symbols[level]}{message}")


# ---------------------------------------------------------------------------
# Export folder I/O
# ---------------------------------------------------------------------------

def book_dir(export_root: Path, slug: str) -> Path:
    d = export_root / slug
    if not (d / "chunks.jsonl").exists():
        sys.exit(f"ERROR: no book '{slug}' in {export_root} "
                 "(missing chunks.jsonl). Run: bookrag.py status")
    return d


def read_chunks(d: Path) -> list[dict]:
    rows = []
    with open(d / "chunks.jsonl", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def write_chunks(d: Path, rows: list[dict]) -> None:
    with open(d / "chunks.jsonl", "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_info(d: Path) -> dict:
    info = d / "info.json"
    if info.exists():
        return json.loads(info.read_text(encoding="utf-8"))
    return {}


def write_info(d: Path, info: dict) -> None:
    (d / "info.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")


def section_ranges(rows: list[dict]) -> list[tuple[str, int, int, int]]:
    """Consecutive chunks grouped by section: (section, first, last, ~tokens)."""
    ranges: list[tuple[str, int, int, int]] = []
    for row in rows:
        section = row.get("section", "")
        tokens = estimate_tokens(row.get("text", ""))
        if ranges and ranges[-1][0] == section:
            s, first, _, t = ranges[-1]
            ranges[-1] = (s, first, row["order"], t + tokens)
        else:
            ranges.append((section, row["order"], row["order"], tokens))
    return ranges


def write_index(d: Path, title: str, rows: list[dict]) -> None:
    lines = [
        f"# Index — {title}",
        "",
        "Section outline with chunk id ranges. Chunk ids are "
        f"`{d.name}-NNNNN` (zero-padded `order`).",
        "",
        "| Chunks | Section | ~tokens |",
        "|---|---|---|",
    ]
    for section, first, last, tokens in section_ranges(rows):
        rng = f"{first:05d}" if first == last else f"{first:05d}–{last:05d}"
        lines.append(f"| {rng} | {section} | {tokens} |")
    lines += [
        "",
        "## Chapter summaries",
        "",
        "(filled in by the agent during enrichment: 1-2 lines per chapter, "
        "in the language of the book)",
        "",
    ]
    (d / "index.md").write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_prepare(args) -> None:
    source = Path(args.file)
    if not source.exists():
        sys.exit(f"ERROR: file not found: {source}")
    if source.suffix.lower() not in (".pdf", ".epub"):
        sys.exit("ERROR: only .pdf and .epub are supported")

    export_root = Path(args.out)
    title = book_title_from_path(source)
    slug = unique_slug(export_root, source.stem, source.name)
    d = export_root / slug
    if (d / "chunks.jsonl").exists() and not args.force:
        sys.exit(f"'{slug}' is already prepared in {d}. Use --force to redo "
                 "(existing enrichment contexts will be lost).")

    # Phase 1: triage
    print(f"== Phase 1, triage: {source.name}")
    profile = classify(source)
    print(f"   {profile.describe()}")

    # Phase 2: extraction (extractor chosen by triage, overridable)
    if profile.category == "epub":
        extractor_name = "epub"
    elif args.extractor != "auto":
        extractor_name = args.extractor
    elif docling_available():
        extractor_name = "docling"
    else:
        extractor_name = "pymupdf"
        print("   [!] docling not installed: falling back to pymupdf "
              "(no OCR, no table structure). For best quality: pip install docling")

    ocr = bool(profile.is_scanned and not args.no_ocr)
    if profile.is_scanned and extractor_name != "docling":
        sys.exit("ERROR: this PDF is a scan and needs OCR, which requires "
                 "docling. Install it with: pip install docling")

    print(f"== Phase 2, extraction with {extractor_name} (ocr={'yes' if ocr else 'no'})")
    if extractor_name == "epub":
        extraction = extract_epub(source)
    elif extractor_name == "docling":
        extraction = extract_docling(source, ocr)
    else:
        extraction = extract_pymupdf(source)
    print(f"   raw markdown: {len(extraction.markdown)} chars")
    (d / "lavorazione").mkdir(parents=True, exist_ok=True)
    (d / "lavorazione" / "estrazione-grezza.md").write_text(
        extraction.markdown, encoding="utf-8")

    # Phase 3: cleaning
    print("== Phase 3, cleaning")
    cleaned, clean_stats = clean_markdown(extraction.markdown)
    print(f"   {clean_stats['page_numbers_removed']} page numbers, "
          f"{clean_stats['running_headers_removed']} running headers, "
          f"{clean_stats['hyphen_breaks_joined']} hyphen breaks joined")
    (d / "libro.md").write_text(cleaned, encoding="utf-8")

    # Phase 4: chunking
    print("== Phase 4, chunking")
    chunks = chunk_markdown(cleaned, slug,
                            target_tokens=args.target_tokens,
                            overlap_tokens=args.overlap_tokens)
    print(f"   {len(chunks)} chunks (target {args.target_tokens} tokens)")
    rows = [
        {"chunk_id": c.chunk_id, "order": c.order, "section": c.section,
         "text": c.text, "context": ""}
        for c in chunks
    ]
    write_chunks(d, rows)
    write_index(d, title, rows)

    # Verification
    print("== Verification")
    checks = quality_checks(source, cleaned, chunks, args.target_tokens,
                            profile.is_scanned)
    print_checks(checks)

    write_info(d, {
        "titolo": title,
        "slug": slug,
        "sorgente": source.name,
        "pagine": profile.pages,
        "triage": profile.describe(),
        "estrattore": extraction.extractor,
        "ocr": ocr,
        "chunk_totali": len(chunks),
        "arricchito": False,
        "modello_arricchimento": None,
        "chunking": {"target_tokens": args.target_tokens,
                     "overlap_tokens": args.overlap_tokens},
        "data_lavorazione": date.today().isoformat(),
        "verifica": [f"[{lvl}] {msg}" for lvl, msg in checks],
        "generatore": "book-rag skill",
    })

    print(f"\nBook prepared in {d}")
    print(f"Next: enrichment (phase 5). {len(chunks)} chunks are pending — "
          f"run: bookrag.py pending {slug}")


def cmd_status(args) -> None:
    export_root = Path(args.out)
    if not export_root.exists():
        print(f"No export folder at {export_root}.")
        return
    found = False
    for d in sorted(export_root.iterdir()):
        if not (d / "chunks.jsonl").exists():
            continue
        found = True
        info = read_info(d)
        rows = read_chunks(d)
        enriched = sum(1 for r in rows if r.get("context"))
        extras = [name for name, f in
                  [("study sheet", d / "scheda-studio.md"),
                   ("book skill", d / "skill")] if f.exists()]
        print(f"- {info.get('titolo', d.name)}  [{d.name}]")
        print(f"    chunks: {len(rows)}  enriched: {enriched}/{len(rows)}"
              f"  date: {info.get('data_lavorazione', '?')}"
              + (f"  extras: {', '.join(extras)}" if extras else ""))
    if not found:
        print(f"No prepared books in {export_root}.")


def cmd_toc(args) -> None:
    d = book_dir(Path(args.out), args.slug)
    rows = read_chunks(d)
    info = read_info(d)
    print(f"{info.get('titolo', args.slug)} — {len(rows)} chunks")
    for section, first, last, tokens in section_ranges(rows):
        rng = f"{first:05d}" if first == last else f"{first:05d}-{last:05d}"
        print(f"  {rng}  {section}  (~{tokens} tokens)")


def cmd_pending(args) -> None:
    d = book_dir(Path(args.out), args.slug)
    rows = read_chunks(d)
    todo = [r for r in rows if not r.get("context")]
    batch = todo if args.all else todo[:args.batch]
    print(json.dumps(
        [{"chunk_id": r["chunk_id"], "section": r["section"], "text": r["text"]}
         for r in batch],
        ensure_ascii=False, indent=1))
    print(f"pending: {len(todo)} of {len(rows)} chunks "
          f"(showing {len(batch)})", file=sys.stderr)


def cmd_apply_contexts(args) -> None:
    d = book_dir(Path(args.out), args.slug)
    payload = json.loads(Path(args.contexts_file).read_text(encoding="utf-8"))
    if isinstance(payload, list):
        payload = {item["chunk_id"]: item["context"] for item in payload}

    rows = read_chunks(d)
    known = {r["chunk_id"] for r in rows}
    unknown = [cid for cid in payload if cid not in known]
    applied = 0
    for row in rows:
        context = payload.get(row["chunk_id"])
        if context and str(context).strip():
            row["context"] = str(context).strip()
            applied += 1
    write_chunks(d, rows)

    remaining = sum(1 for r in rows if not r.get("context"))
    print(f"applied {applied} contexts, {remaining} chunks still pending")
    if unknown:
        print(f"[!] {len(unknown)} unknown chunk ids ignored: {unknown[:5]}")
    if remaining == 0:
        info = read_info(d)
        info["arricchito"] = True
        info["modello_arricchimento"] = args.model
        write_info(d, info)
        print("enrichment complete: info.json updated (arricchito=true)")


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def cmd_search(args) -> None:
    export_root = Path(args.out)
    if args.slug == "all":
        dirs = [d for d in sorted(export_root.iterdir())
                if (d / "chunks.jsonl").exists()] if export_root.exists() else []
        if not dirs:
            sys.exit(f"ERROR: no prepared books in {export_root}")
    else:
        dirs = [book_dir(export_root, s.strip())
                for s in args.slug.split(",") if s.strip()]

    terms = [_normalize(t) for t in args.terms if t.strip()]
    scored: list[tuple[float, dict, str]] = []
    for d in dirs:
        for row in read_chunks(d):
            text = _normalize(row.get("text", ""))
            context = _normalize(row.get("context", ""))
            section = _normalize(row.get("section", ""))
            score = 0.0
            for term in terms:
                pattern = re.escape(term)
                score += len(re.findall(pattern, text))
                score += 2 * len(re.findall(pattern, context))
                score += 3 * len(re.findall(pattern, section))
            if score > 0:
                scored.append((score, row, d.name))

    scored.sort(key=lambda item: -item[0])
    if not scored:
        print("no chunks match; try other terms, synonyms, or grep chunks.jsonl")
        return
    for score, row, book in scored[:args.top]:
        snippet = " ".join(row["text"].split())
        if len(snippet) > args.snippet:
            # center the snippet on the first matching term when possible
            pos = min((p for t in terms
                       if (p := _normalize(snippet).find(t)) >= 0), default=0)
            start = max(0, pos - args.snippet // 3)
            snippet = ("..." if start else "") + snippet[start:start + args.snippet] + "..."
        print(f"[{score:.0f}] {row['chunk_id']}  ({book} · {row['section']})")
        if row.get("context"):
            print(f"      ctx: {row['context']}")
        print(f"      {snippet}\n")


def cmd_get(args) -> None:
    d = book_dir(Path(args.out), args.slug)
    rows = read_chunks(d)
    by_order = {r["order"]: r for r in rows}
    wanted: set[int] = set()
    for cid in args.chunk_ids:
        match = next((r for r in rows if r["chunk_id"] == cid), None)
        if match is None and cid.isdigit():
            match = by_order.get(int(cid))
        if match is None:
            print(f"[!] unknown chunk: {cid}", file=sys.stderr)
            continue
        for n in range(match["order"] - args.neighbors,
                       match["order"] + args.neighbors + 1):
            if n in by_order:
                wanted.add(n)
    for n in sorted(wanted):
        row = by_order[n]
        print(f"--- {row['chunk_id']}  ({row['section']})")
        if row.get("context"):
            print(f"    ctx: {row['context']}")
        print(row["text"])
        print()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="bookrag.py",
        description="Deterministic toolbox for the book-rag skill "
                    "(the AI phases are done by the agent).",
    )
    parser.add_argument("--out", default="./export",
                        help="export folder (default: ./export)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("prepare", help="phases 1-4: triage, extract, clean, chunk")
    p.add_argument("file", help="book file (.pdf or .epub)")
    p.add_argument("--extractor", choices=["auto", "docling", "pymupdf"],
                   default="auto", help="PDF extractor (default: auto)")
    p.add_argument("--target-tokens", type=int, default=400)
    p.add_argument("--overlap-tokens", type=int, default=50)
    p.add_argument("--no-ocr", action="store_true",
                   help="skip OCR even if the PDF looks scanned")
    p.add_argument("--force", action="store_true",
                   help="redo an already prepared book")
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("status", help="list prepared books")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("toc", help="section outline with chunk ranges")
    p.add_argument("slug")
    p.set_defaults(func=cmd_toc)

    p = sub.add_parser("pending", help="chunks awaiting enrichment (JSON)")
    p.add_argument("slug")
    p.add_argument("--batch", type=int, default=25)
    p.add_argument("--all", action="store_true", help="show all pending chunks")
    p.set_defaults(func=cmd_pending)

    p = sub.add_parser("apply-contexts",
                       help="merge {chunk_id: context} JSON into chunks.jsonl")
    p.add_argument("slug")
    p.add_argument("contexts_file")
    p.add_argument("--model", default="claude",
                   help="name recorded as enrichment model (default: claude)")
    p.set_defaults(func=cmd_apply_contexts)

    p = sub.add_parser("search", help="keyword search over chunks")
    p.add_argument("slug", help="book slug, comma-separated slugs, or 'all'")
    p.add_argument("terms", nargs="+")
    p.add_argument("--top", type=int, default=8)
    p.add_argument("--snippet", type=int, default=300)
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("get", help="print chunks by id (or order number)")
    p.add_argument("slug")
    p.add_argument("chunk_ids", nargs="+")
    p.add_argument("--neighbors", type=int, default=0,
                   help="also print N chunks before/after each")
    p.set_defaults(func=cmd_get)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
