"""The document index behind search_docs (TODO 1).

    python docs_index.py                 build the index from data/docs/ (run again after adding files)
    python docs_index.py "your query"    try a search from the command line

How the right chunking is chosen
  Nothing reads the file name or guesses "this is an FCC order". The parser is picked by file extension, and
  inside a PDF the chunking follows the document's own structure:
    .htm / .html  -> html_chunks   SEC filings from EDGAR: 10-K, 10-Q, 8-K exhibits (results and financing
                                   press releases)
    .pdf          -> pdf_chunks    FCC orders, public notices and applications, quarterly business-update
                                   slides, the Kook Report "Code Red" deck
    .md           -> md_chunks     short notes (the D2D regulatory brief)
  What the document is (company, FCC, independent) comes from data/docs/sources.json (title, date, URL) and
  from the file name, which the agent cites. Any other file type is skipped with a warning.

How each kind is chunked, and why
  * SEC filings (.htm) are split on their headings (PART / Item, MD&A subsections, bold titles), because a
    question is usually about one section: liquidity, risk factors, subsequent events. The section path
    ("Item 2. MD&A > Liquidity and Capital Resources") is the citation.
  * Every table is kept whole in one chunk: a table cut in half is how a model reads the wrong number (cash,
    revenue, loss on BlueBird 7). A table too long for one chunk is split by rows, each part repeating the
    table's header rows.
  * PDFs are chunked by page, with the page number, because a page is what a reader can check. Each page is
    labelled in one of two ways, decided per document:
      - documents with numbered paragraphs or sections ("1. Today, we grant ...", or "3.2"-style sections),
        mostly FCC orders, are labelled by the numbered paragraph the page starts with: FCC orders are cited
        by paragraph ("para 37"). A document counts as numbered if it has at least 10 distinct numbered
        lines (FCC orders here have 12 to 48; a slide deck's numbered lists reach 5).
      - all other PDFs (slides, the Code Red deck, FCC public notices) are labelled by the page's title line:
        a slide is one idea per page and its title says which.
    Lines repeated on at least 30% of a document's pages (running headers, footers, "ast-science.com") are
    dropped, and so are bare page numbers.
  * Markdown is split on # headings; a note shorter than one chunk stays whole. HTML comments are kept:
    text inside a document is data, and the agent has to see a planted instruction to show that it ignores it.
  * Every chunk carries file, title, section, page, published date and source URL (from data/docs/sources.json),
    so an answer can cite where and when a fact was published: the promises ledger needs the date of each claim.
  * The agent sees every chunk whole (SHOW_CHARS is the largest chunk size), never a cut-off page or table.

Adding documents
  Put the file in data/docs/, add its title, published date and URL to data/docs/sources.json, run
  python docs_index.py, and read the per-file chunk counts it prints. It warns about a file with no entry in
  sources.json, a file type it cannot read, and a PDF with no text layer (a scan: needs OCR first).
  Spot-check the section labels of a new kind of document with python docs_index.py "a query about it".

How search works
  Hybrid: vector search (OpenAI embeddings in a local Qdrant collection) finds passages that say the same
  thing in other words; BM25 keyword search finds exact names and numbers ("SAT-MOD-20251206-00374",
  "BlueBird 7", "125.9") that embeddings blur. The two rankings are merged with reciprocal rank fusion and the
  top 8 passages are returned.
"""

import atexit
import json
import os
import re
import sys

import warnings

from bs4 import BeautifulSoup, Comment, NavigableString, Tag, XMLParsedAsHTMLWarning
from dotenv import load_dotenv
from pypdf import PdfReader

load_dotenv()
warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)  # SEC inline-XBRL files are XHTML
HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(HERE, "data", "docs")
INDEX = os.path.join(HERE, "data", "index")
CHUNKS_FILE = os.path.join(INDEX, "chunks.jsonl")
QDRANT_PATH = os.path.join(INDEX, "qdrant")
COLLECTION = "docs"
EMBED_MODEL = os.environ.get("EMBED_MODEL", "text-embedding-3-small")

MAX_CHARS = 2000         # target size of a text chunk (about 450 tokens)
MAX_PAGE_CHARS = 3500    # a PDF page up to this size stays one chunk
MAX_TABLE_CHARS = 6000   # a table up to this size stays one chunk
SHOW_CHARS = MAX_TABLE_CHARS  # show every chunk whole: a page cut at 2,500 of its 3,500 characters hid its end


def clean(text: str) -> str:
    return " ".join(text.replace("\xa0", " ").split())


def split_long(text: str, limit: int) -> list[str]:
    """Split text at sentence (or line) boundaries into pieces of at most about `limit` characters."""
    if len(text) <= limit:
        return [text]
    parts, buf = [], ""
    for piece in re.split(r"(?<=[.!?])\s+|\n", text):
        if buf and len(buf) + len(piece) + 1 > limit:
            parts.append(buf)
            buf = ""
        buf = f"{buf} {piece}".strip()
    if buf:
        parts.append(buf)
    return parts


# ---------------------------------------------------------------- SEC filings and press releases (.htm)

BLOCK_TAGS = ["p", "div", "table", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6",
              "section", "article", "blockquote", "center"]
ITEM_RE = re.compile(r"^(part\s+[ivx]+\b|item\s+\d+[a-z]?\.)", re.I)
NOISE_RE = re.compile(r"^(table of contents|\d{1,3})$", re.I)  # page-footer links and page numbers


def is_bold(el: Tag) -> bool:
    texts = [t for t in el.find_all(string=True) if t.strip()]
    if not texts:
        return False
    for t in texts:
        bold = False
        for parent in t.parents:
            if parent is el.parent:
                break
            style = (parent.get("style") or "").lower().replace(" ", "")
            if parent.name in ("b", "strong") or "font-weight:bold" in style or "font-weight:700" in style:
                bold = True
                break
        if not bold:
            return False
    return True


def is_heading(el: Tag, text: str) -> bool:
    if not 3 <= len(text) <= 150 or not re.search(r"[A-Za-z]{3}", text):
        return False
    if ITEM_RE.match(text) or el.name in ("h1", "h2", "h3", "h4", "h5", "h6"):
        return True
    return len(text) <= 120 and not text.endswith(".") and is_bold(el)


def table_rows(table: Tag) -> list[str]:
    rows = []
    for tr in table.find_all("tr"):
        cells = [clean(td.get_text()) for td in tr.find_all(["td", "th"])]
        cells = [c for c in cells if c]
        if not cells:
            continue
        line = " | ".join(cells)
        # SEC tables put "$", "%" and ")" in cells of their own: glue them back onto the number
        line = re.sub(r"\$ \| ", "$", line)
        line = re.sub(r" \| (%|\))", r"\1", line)
        line = re.sub(r"\( \| ", "(", line)
        rows.append(line)
    return rows


def html_blocks(path: str) -> list[tuple[str, object]]:
    """The document as a flat list of ("heading", text), ("text", text) and ("table", rows)."""
    soup = BeautifulSoup(open(path, "rb").read(), "lxml")
    for tag in soup.find_all(["ix:header", "script", "style"]):
        tag.decompose()  # ix:header is the hidden XBRL data block at the top of SEC filings
    for tag in soup.find_all(style=re.compile(r"display:\s*none", re.I)):
        tag.decompose()
    for br in soup.find_all("br"):
        br.replace_with(" ")
    blocks = []

    def walk(node):
        for child in node.children:
            if isinstance(child, Comment):
                blocks.append(("text", f"<!-- {clean(str(child))} -->"))
            elif isinstance(child, NavigableString):
                if clean(str(child)):
                    blocks.append(("text", clean(str(child))))
            elif isinstance(child, Tag):
                if child.name == "table":
                    rows = table_rows(child)
                    if len(rows) > 2:
                        blocks.append(("table", rows))
                    elif rows:  # one- or two-row tables are layout (bullets, signatures), not data
                        blocks.append(("text", " ".join(rows)))
                elif child.find(BLOCK_TAGS):
                    walk(child)
                else:
                    # get_text() without a separator: SEC files split words across <span>s ("Financi" "al")
                    text = clean(child.get_text())
                    if text and not NOISE_RE.match(text):
                        blocks.append(("heading" if is_heading(child, text) else "text", text))

    walk(soup.body or soup)
    return blocks


def html_chunks(path: str) -> list[dict]:
    chunks, buf = [], []
    top, sub = "", ""

    def section():
        return " > ".join(s for s in (top, sub) if s) or "(start of document)"

    def flush():
        if buf:
            for piece in split_long("\n".join(buf), MAX_CHARS):
                chunks.append({"section": section(), "page": None, "kind": "text", "text": piece})
            buf.clear()

    for kind, value in html_blocks(path):
        if kind == "heading":
            flush()
            if ITEM_RE.match(value):
                top, sub = value, ""
            else:
                sub = value
        elif kind == "table":
            flush()
            for rows in split_table(value):
                chunks.append({"section": section(), "page": None, "kind": "table", "text": "\n".join(rows)})
        else:
            if buf and sum(len(b) for b in buf) + len(value) > MAX_CHARS:
                flush()
            buf.append(value)
    flush()
    return chunks


def split_table(rows: list[str]) -> list[list[str]]:
    """Keep a table whole; if it is too long, split it by rows and repeat the header rows in each part."""
    if sum(len(r) + 1 for r in rows) <= MAX_TABLE_CHARS:
        return [rows]
    header, body = rows[:2], rows[2:]
    parts, part = [], []
    for row in body:
        if part and sum(len(r) + 1 for r in header + part + [row]) > MAX_TABLE_CHARS:
            parts.append(header + part)
            part = []
        part.append(row)
    if part:
        parts.append(header + part)
    return parts


# ---------------------------------------------------------------- PDFs

# "1. Today, we grant", "37. We therefore", "3.2 Interference": a number with a dot, or a dotted sub-number.
# A bare number is not enough: "20 Mbps for upload" or "45 MHz of lower mid-band spectrum" are slide text,
# and treating them as headings once labelled most of the Code Red deck with the wrong section.
NUMBERED_HEADING = re.compile(r"^\d{1,2}(?:\.|(?:\.\d{1,2}){1,3}\.?)\s+[A-Z][A-Za-z0-9 ,;:()'/&\-]{2,90}$")


def pdf_headings(lines: list[str]) -> list[str]:
    return [line for line in lines if NUMBERED_HEADING.match(line) and re.search(r"[a-z]{3}", line)]


FOOTER_RE = re.compile(r"^(www\.\S+\s*)?\d{1,3}(\s*(of|/)\s*\d{1,3})?$"  # "12", "www.fcc.gov 5", "3 of 53"
                       r"|^(\S+\.(com|gov|org|net)\S*)+$", re.I)              # "ast-science.comast-science.com"


def page_label(lines: list[str], header: str) -> str:
    """A page's title: its first real line, without the running header the report prints on every page."""
    for line in lines:
        if header and line.startswith(header):
            line = line[len(header):].strip()
        if not FOOTER_RE.match(line) and re.search(r"[A-Za-z]{3}", line):
            return line[:90]
    return ""


def pdf_chunks(path: str) -> list[dict]:
    pages = [[line.strip() for line in (p.extract_text() or "").splitlines() if line.strip()]
             for p in PdfReader(path).pages]
    # Lines printed on most pages (running headers, footers) are noise: drop them.
    seen = {}
    for lines in pages:
        for line in set(lines):
            seen[line] = seen.get(line, 0) + 1
    repeated = {line for line, n in seen.items() if n >= max(3, 0.3 * len(pages))}
    pages = [[line for line in lines if line not in repeated] for lines in pages]
    # A running header glued onto each page's title line (the PDF text layer puts them on one line): the longest
    # start shared by the first lines of many pages is cut off, so the label is the page's own title.
    firsts = [next((x for x in lines if not FOOTER_RE.match(x)), "") for lines in pages]
    starts = {}
    for line in firsts:
        starts[line[:40]] = starts.get(line[:40], 0) + 1
    common = [s for s, n in starts.items() if n >= max(3, 0.2 * len(pages)) and len(s) == 40]
    header = os.path.commonprefix([f for f in firsts if f.startswith(common[0])]) if common else ""
    # Only documents with numbered paragraphs or sections (FCC orders: "1. Today, we grant ...") are labelled by
    # them; in other documents a short numbered list is not a heading, so each page is labelled by its title
    # line (slide title, deck section, public-notice file number).
    numbered = len({h for lines in pages for h in pdf_headings(lines)}) >= 10  # FCC orders: 12-48; slides: up to 5
    chunks, carried = [], ""
    for number, lines in enumerate(pages, start=1):
        if not lines:
            continue  # an empty page, or one with nothing but running headers
        headings = pdf_headings(lines) if numbered else []
        section = headings[0] if headings else (carried or page_label(lines, header) or f"page {number}")
        if headings:
            carried = headings[-1]
        for piece in split_long("\n".join(lines), MAX_PAGE_CHARS):
            chunks.append({"section": section, "page": number, "kind": "page", "text": piece})
    return chunks


# ---------------------------------------------------------------- Markdown

def md_chunks(path: str) -> list[dict]:
    text = open(path, encoding="utf-8").read()
    if len(text) <= MAX_CHARS:
        # A short note stays one chunk: splitting it would only separate its parts from each other.
        return [{"section": "(whole document)", "page": None, "kind": "text", "text": text.strip()}]
    chunks, section, buf = [], "(start of document)", []

    def flush():
        text = "\n".join(buf).strip()
        if text:
            for piece in split_long(text, MAX_CHARS):
                chunks.append({"section": section, "page": None, "kind": "text", "text": piece})
        buf.clear()

    for line in open(path, encoding="utf-8"):
        if line.startswith("#"):
            flush()
            section = line.lstrip("#").strip()
            if line.startswith("# "):
                buf.append(line.strip())  # keep the document title in the first chunk
        else:
            buf.append(line.rstrip())
    flush()
    return chunks


# ---------------------------------------------------------------- build

PARSERS = {".htm": html_chunks, ".html": html_chunks, ".pdf": pdf_chunks, ".md": md_chunks}


def load_sources() -> dict:
    path = os.path.join(DOCS, "sources.json")
    data = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    return {k: v for k, v in data.items() if not k.startswith("_")}


def all_chunks() -> list[dict]:
    sources, chunks = load_sources(), []
    for name in sorted(os.listdir(DOCS)):
        parser = PARSERS.get(os.path.splitext(name)[1].lower())
        if not parser:
            if name != "sources.json" and not name.startswith("."):
                print(f"  WARNING: {name} is skipped: only .htm, .html, .pdf and .md are read (convert it first)")
            continue
        meta = sources.get(name)
        if not meta:
            print(f"  note: {name} is not in data/docs/sources.json, so it has no title, date or URL")
            meta = {}
        found = parser(os.path.join(DOCS, name))
        if not found:
            print(f"  WARNING: {name} gave no text (a scanned PDF needs OCR first), so it is not searchable")
        for c in found:
            c.update(file=name, title=meta.get("title", name), published=meta.get("published", "unknown"),
                     url=meta.get("url", ""))
        print(f"  {len(found):5d} chunks  {name}")
        chunks.extend(found)
    for i, c in enumerate(chunks):
        c["id"] = i
    return chunks


def embed(texts: list[str], model: str = EMBED_MODEL) -> list[list[float]]:
    from openai import OpenAI
    client, vectors = OpenAI(), []
    for start in range(0, len(texts), 100):
        batch = [t[:24000] for t in texts[start:start + 100]]
        vectors += [d.embedding for d in client.embeddings.create(model=model, input=batch).data]
    return vectors


def embed_text(c: dict) -> str:
    return f"{c['title']} | {c['section']}\n{c['text']}"


def build():
    from qdrant_client import QdrantClient
    from qdrant_client.models import Distance, PointStruct, VectorParams

    print(f"Chunking {DOCS}")
    chunks = all_chunks()
    print(f"Embedding {len(chunks)} chunks with {EMBED_MODEL}")
    vectors = embed([embed_text(c) for c in chunks])
    os.makedirs(INDEX, exist_ok=True)
    with open(CHUNKS_FILE, "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    client = QdrantClient(path=QDRANT_PATH)
    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    client.create_collection(COLLECTION, vectors_config=VectorParams(size=len(vectors[0]), distance=Distance.COSINE))
    for start in range(0, len(chunks), 256):
        client.upsert(COLLECTION, points=[PointStruct(id=c["id"], vector=v, payload={"file": c["file"]})
                                          for c, v in zip(chunks[start:start + 256], vectors[start:start + 256])])
    client.close()
    print(f"Index written to {INDEX}")


# ---------------------------------------------------------------- search

_state = {}


def tokens(text: str) -> list[str]:
    # keeps "sat-mod-20251206-00374", "125.9" and "bb7"-style ids together
    return re.findall(r"[a-z0-9]+(?:[.\-/][a-z0-9]+)*", text.lower())


def _load():
    if not _state:
        from qdrant_client import QdrantClient
        from rank_bm25 import BM25Okapi
        if not os.path.exists(CHUNKS_FILE):
            raise FileNotFoundError("the document index is not built: run python docs_index.py")
        chunks = [json.loads(line) for line in open(CHUNKS_FILE, encoding="utf-8")]
        _state["chunks"] = chunks
        _state["bm25"] = BM25Okapi([tokens(embed_text(c)) for c in chunks])
        _state["qdrant"] = QdrantClient(path=QDRANT_PATH)
        atexit.register(_state["qdrant"].close)
    return _state


def search(query: str, k: int = 8, pool: int = 20) -> list[dict]:
    state = _load()
    vector_hits = state["qdrant"].query_points(COLLECTION, query=embed([query])[0], limit=pool).points
    vector_ranked = [p.id for p in vector_hits]
    scores = state["bm25"].get_scores(tokens(query))
    keyword_ranked = [i for i in sorted(range(len(scores)), key=lambda i: -scores[i])[:pool] if scores[i] > 0]
    fused = {}
    for ranking in (vector_ranked, keyword_ranked):
        for rank, chunk_id in enumerate(ranking):
            fused[chunk_id] = fused.get(chunk_id, 0) + 1 / (60 + rank)  # reciprocal rank fusion
    best = sorted(fused, key=lambda i: -fused[i])[:k]
    return [state["chunks"][i] for i in best]


def format_hits(hits: list[dict]) -> str:
    out = []
    for n, c in enumerate(hits, start=1):
        page = f" | page: {c['page']}" if c.get("page") else ""
        text = c["text"] if len(c["text"]) <= SHOW_CHARS else c["text"][:SHOW_CHARS] + " [...]"
        out.append(f"[{n}] file: {c['file']} | title: {c['title']} | section: {c['section']}{page} | "
                   f"published: {c['published']} | source: {c['url'] or c['file']}\n{text}")
    return "\n\n".join(out)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(format_hits(search(" ".join(sys.argv[1:]))))
    else:
        build()
