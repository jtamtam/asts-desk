"""The transcript index behind search_videos (TODO 2).

    python video_index.py                 build the index from data/videos/*.json (run again after adding videos)
    python video_index.py "your query"    try a search from the command line

Where the transcripts come from
  data/videos/<id>.json, one per line of videos.txt: earnings calls (Q2 2024 to Q3 2026), AST's own YouTube
  channel, and the independent AST SpaceMobile Podcast. Most were transcribed with OpenAI whisper-1
  (transcribe_whisper.py) because YouTube blocked caption downloads; the rest are YouTube captions
  (fetch_transcripts.py). Each window records which, so the agent knows how far to trust a name.

How transcripts are chunked, and why
  * Transcript lines are 2-5 seconds long (whisper segments a little longer): too short to hold an idea, so
    they are grouped into windows of 45-75 seconds, about one spoken paragraph or one analyst question and its
    answer. A window ends on a line that ends a sentence (after 45 s), or at 75 s if the speaker never stops.
    Starting and ending on sentences keeps a quotable sentence whole.
  * Windows overlap by about half: the next window starts at the first sentence after the middle of the
    previous one. A sentence that straddles a boundary is still whole in one of the two windows.
  * A window never spans more than 30 s of silence (a break in a call or a webcast).
  * Each window keeps the start time of its first line, and its link opens there: youtu.be/<id>?t=<seconds>.
  * A window is about a minute long, so its start can be 20-30 s before the sentence that answers. Search results
    therefore mark where each sentence starts ([hh:mm:ss link]) and the answer links to the quoted sentence.
  * The words are returned exactly as transcribed, so the agent can quote one sentence word for word.

How search works
  Same hybrid as the documents: embeddings (text-embedding-3-large, local Qdrant) plus BM25 keywords, merged by
  reciprocal rank fusion over the top 50 of each; near-duplicate windows (same video, within a minute) are
  dropped, top 8 returned. Speech-to-text garbles names (BlueBird becomes "BlueBear", low Earth orbit "loaded
  orbit", Blacklift "Blackleaf", DPAS-rated "D-pad rated"), so each window is indexed together with its video's
  title, which carries the right company, quarter and speaker.
"""

import atexit
import glob
import json
import os
import re
import sys

from docs_index import INDEX, embed, tokens

HERE = os.path.dirname(os.path.abspath(__file__))
VIDEOS = os.path.join(HERE, "data", "videos")
WINDOWS_FILE = os.path.join(INDEX, "windows.jsonl")
QDRANT_PATH = os.path.join(INDEX, "qdrant_videos")  # separate folder: local Qdrant allows one client per folder
COLLECTION = "videos"
# The large model: on our graded video questions it found the right moment in 13 of 18 test queries, the small
# one in 9. Garbled auto-captions need the stronger model; documents are clean text and do fine with the small one.
EMBED_MODEL = os.environ.get("VIDEO_EMBED_MODEL", "text-embedding-3-large")

MIN_SECONDS, MAX_SECONDS = 45, 75
SENTENCE_END = re.compile(r"[.?!][\"')\]]*$")


def hms(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def ends_sentence(text: str) -> bool:
    return bool(SENTENCE_END.search(text.strip()))


def windows_for(doc: dict) -> list[dict]:
    segs = [s for s in doc["segments"] if s["text"].strip()]
    link = doc.get("link", "https://youtu.be/{video_id}?t={seconds}")
    out, start = [], 0
    while start < len(segs):
        t0, end = segs[start]["start"], start
        while end + 1 < len(segs):
            length = segs[end]["start"] + min(segs[end]["duration"], 10) - t0
            if (length >= MIN_SECONDS and ends_sentence(segs[end]["text"])) or length >= MAX_SECONDS:
                break
            if segs[end + 1]["start"] - (segs[end]["start"] + min(segs[end]["duration"], 10)) > 30:
                break  # silence (a break in the meeting): don't let one window span it
            end += 1
        text = " ".join(" ".join(s["text"].split()) for s in segs[start:end + 1])
        out.append({"video_id": doc["video_id"], "title": doc["title"], "start": t0,
                    "end": segs[end]["start"] + min(segs[end]["duration"], 10),  # a caption shown over a break can "last" an hour
                    "link": link.format(video_id=doc["video_id"], seconds=int(t0)),
                    "auto_generated": doc.get("auto_generated", True), "text": text,
                    "captions": ("whisper transcript: names usually right, can still be misheard" if doc.get("transcribed_by")
                                 else "auto-captions: names may be misspelled" if doc.get("auto_generated", True)
                                 else "human captions")})
        if end + 1 >= len(segs):
            break
        # next window: first sentence start after the middle of this one (about half overlap)
        middle = t0 + (segs[end]["start"] - t0) / 2
        nxt = next((i for i in range(start + 1, end + 1)
                    if segs[i]["start"] >= middle and ends_sentence(segs[i - 1]["text"])), None)
        start = nxt if nxt is not None else next((i for i in range(start + 1, end + 1) if segs[i]["start"] >= middle), end + 1)
    return out


def all_windows() -> list[dict]:
    windows = []
    for path in sorted(glob.glob(os.path.join(VIDEOS, "*.json"))):
        doc = json.load(open(path, encoding="utf-8"))
        found = windows_for(doc)
        print(f"  {len(found):5d} windows  {doc['title'][:80]}")
        windows.extend(found)
    for i, w in enumerate(windows):
        w["id"] = i
    return windows


def embed_text(w: dict) -> str:
    return f"{w['title']}\n{w['text']}"


def build():
    from qdrant_client import QdrantClient
    from qdrant_client.models import Distance, PointStruct, VectorParams

    print(f"Windowing transcripts in {VIDEOS}")
    windows = all_windows()
    print(f"Embedding {len(windows)} windows with {EMBED_MODEL}")
    vectors = embed([embed_text(w) for w in windows], EMBED_MODEL)
    os.makedirs(INDEX, exist_ok=True)
    with open(WINDOWS_FILE, "w", encoding="utf-8") as f:
        for w in windows:
            f.write(json.dumps(w, ensure_ascii=False) + "\n")
    client = QdrantClient(path=QDRANT_PATH)
    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    client.create_collection(COLLECTION, vectors_config=VectorParams(size=len(vectors[0]), distance=Distance.COSINE))
    for start in range(0, len(windows), 256):
        client.upsert(COLLECTION, points=[PointStruct(id=w["id"], vector=v, payload={"video_id": w["video_id"]})
                                          for w, v in zip(windows[start:start + 256], vectors[start:start + 256])])
    client.close()
    print(f"Index written to {INDEX}")


_state = {}


def _load():
    if not _state:
        from qdrant_client import QdrantClient
        from rank_bm25 import BM25Okapi
        if not os.path.exists(WINDOWS_FILE):
            raise FileNotFoundError("the video index is not built: run python video_index.py")
        windows = [json.loads(line) for line in open(WINDOWS_FILE, encoding="utf-8")]
        _state["windows"] = windows
        _state["bm25"] = BM25Okapi([tokens(embed_text(w)) for w in windows])
        _state["qdrant"] = QdrantClient(path=QDRANT_PATH)
        atexit.register(_state["qdrant"].close)
    return _state


def search(query: str, k: int = 8, pool: int = 50) -> list[dict]:
    state = _load()
    vector_ranked = [p.id for p in state["qdrant"].query_points(COLLECTION, query=embed([query], EMBED_MODEL)[0], limit=pool).points]
    scores = state["bm25"].get_scores(tokens(query))
    keyword_ranked = [i for i in sorted(range(len(scores)), key=lambda i: -scores[i])[:pool] if scores[i] > 0]
    fused = {}
    for ranking in (vector_ranked, keyword_ranked):
        for rank, window_id in enumerate(ranking):
            fused[window_id] = fused.get(window_id, 0) + 1 / (60 + rank)  # reciprocal rank fusion
    best = []
    for i in sorted(fused, key=lambda i: -fused[i]):
        w = state["windows"][i]
        # windows overlap by half: skip one that repeats a moment already chosen
        if not any(b["video_id"] == w["video_id"] and abs(b["start"] - w["start"]) < 60 for b in best):
            best.append(w)
        if len(best) == k:
            break
    return best


_transcripts = {}


def with_sentence_times(w: dict) -> str:
    """The window's words with a [hh:mm:ss link] marker where each sentence starts, so an answer can link to the
    second its quoted sentence is said, not to the window's start (in run 1 links opened up to 25 s early).
    Markers only go where a caption line starts a new sentence, so one quoted sentence never contains a marker.
    Falls back to the plain words if the transcript file no longer matches the index."""
    if w["video_id"] not in _transcripts:
        path = os.path.join(VIDEOS, f"{w['video_id']}.json")
        _transcripts[w["video_id"]] = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else None
    doc = _transcripts[w["video_id"]]
    if not doc:
        return w["text"]
    segs = [s for s in doc["segments"] if s["text"].strip()]
    first = next((i for i, s in enumerate(segs) if s["start"] == w["start"]), None)
    if first is None:
        return w["text"]
    template = doc.get("link", "https://youtu.be/{video_id}?t={seconds}")
    plain, marked = [], []
    for i in range(first, len(segs)):
        line = " ".join(segs[i]["text"].split())
        if i == first or ends_sentence(segs[i - 1]["text"]):
            t = segs[i]["start"]
            marked.append(f"[{hms(t)} {template.format(video_id=w['video_id'], seconds=int(t))}]")
        plain.append(line)
        marked.append(line)
        if len(" ".join(plain)) >= len(w["text"]):
            break
    return " ".join(marked) if " ".join(plain) == w["text"] else w["text"]


def format_hits(hits: list[dict]) -> str:
    out = []
    for n, w in enumerate(hits, start=1):
        captions = w.get("captions") or ("auto-captions: names may be misspelled" if w["auto_generated"] else "human captions")
        out.append(f"[{n}] video: {w['title']} | start: {hms(w['start'])} | end: {hms(w['end'])} | "
                   f"link: {w['link']} | {captions}\nExact words (each sentence starts with its time and link): "
                   f"\"{with_sentence_times(w)}\"")
    return "\n\n".join(out)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(format_hits(search(" ".join(sys.argv[1:]))))
    else:
        build()
