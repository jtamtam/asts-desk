"""Find where something is said in your transcripts, to fill in the video questions.

    python find_moment.py "fully funded"
    python find_moment.py "six satellites per month" --context 2

Prints the video, hh:mm:ss, a link that opens at that second, and the words around the hit.
Matching is case-insensitive and ignores line breaks between caption segments.
"""

import argparse
import glob
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def hms(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("phrase")
    p.add_argument("--context", type=int, default=1, help="segments to show before and after")
    args = p.parse_args()
    needle = " ".join(args.phrase.lower().split())
    hits = 0
    for path in sorted(glob.glob(os.path.join(HERE, "data", "videos", "*.json"))):
        doc = json.load(open(path, encoding="utf-8"))
        segs = doc["segments"]
        texts = [" ".join(s["text"].split()) for s in segs]
        for i in range(len(segs)):
            # look across this segment and the next two, since captions split sentences
            window = " ".join(texts[i:i + 3]).lower()
            if needle in window and needle not in " ".join(texts[i + 1:i + 3]).lower():
                hits += 1
                start = segs[i]["start"]
                lo, hi = max(0, i - args.context), min(len(segs), i + 3 + args.context)
                link = doc.get("link", "https://youtu.be/{video_id}?t={seconds}")  # a transcript can carry its own link format
                url = link.format(video_id=doc["video_id"], seconds=int(start))
                print(f"\n{doc['title']}  [{hms(start)}]  {url}")
                print("   " + " ".join(texts[lo:hi]))
    print(f"\n{hits} hit(s) for '{args.phrase}'")


if __name__ == "__main__":
    main()
