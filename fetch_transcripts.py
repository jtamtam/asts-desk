"""Save timestamped YouTube captions for every video in videos.txt to data/videos/<id>.json.

    pip install youtube-transcript-api
    python fetch_transcripts.py

videos.txt: one video per line, "<youtube id or url> | <title>"; lines starting with # are skipped.
"""

import json
import os
import re
import sys
import time

from youtube_transcript_api import YouTubeTranscriptApi

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data", "videos")


def video_id(ref: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|/live/|/shorts/)([A-Za-z0-9_-]{11})", ref)
    return m.group(1) if m else ref.strip()


def main():
    os.makedirs(OUT, exist_ok=True)
    api = YouTubeTranscriptApi()
    for line in open(os.path.join(HERE, "videos.txt"), encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        ref, _, title = (part.strip() for part in line.partition("|"))
        vid = video_id(ref)
        if title.startswith("[Earnings call]"):
            continue  # calls are transcribed with whisper (transcribe_whisper.py --earnings): better names
        path = os.path.join(OUT, f"{vid}.json")
        if os.path.exists(path) and "--refresh" not in sys.argv:
            continue  # already saved; re-fetching everything gets the IP rate-limited by YouTube
        time.sleep(5)  # pace requests: 150+ back-to-back fetches get the IP blocked
        try:
            t = api.fetch(vid, languages=["en", "en-US"])
        except Exception as e:  # no captions, private video, wrong id...
            print(f"SKIP {vid} ({title}): {type(e).__name__}: {e}", file=sys.stderr)
            continue
        segments = [{"start": round(s.start, 2), "duration": round(s.duration, 2), "text": s.text}
                    for s in t.snippets]
        doc = {"video_id": vid, "title": title or vid, "url": f"https://youtu.be/{vid}",
               "auto_generated": t.is_generated, "segments": segments}
        json.dump(doc, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"OK   {vid} {len(segments)} segments -> {path}")


if __name__ == "__main__":
    main()
