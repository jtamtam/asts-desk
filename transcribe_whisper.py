"""Transcribe YouTube videos with OpenAI whisper-1 when captions are missing or blocked.

    python transcribe_whisper.py <youtube id> [<youtube id> ...]
    python transcribe_whisper.py --earnings        # every "[Earnings call]" line of videos.txt
    python transcribe_whisper.py --missing         # every video in videos.txt with no transcript yet
    python transcribe_whisper.py --ids-file pick.txt --budget-usd 5   # ids from a file, hard spending cap

For each id: download the audio with yt-dlp (into data/audio/, git-ignored), shrink it to 24 kbps mono mp3
(whisper-1 takes at most 25 MB: about 2 h 15 min at this rate), transcribe with segment timestamps, and save
data/videos/<id>.json in the same shape as fetch_transcripts.py, so video_index.py needs no change.
Skips ids already saved (--refresh to redo). Cost: $0.006 per audio minute (a 70-minute call is about $0.42).
"""

import json
import os
import subprocess
import sys

from dotenv import load_dotenv
from openai import OpenAI

HERE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(HERE, ".env"))
AUDIO = os.path.join(HERE, "data", "audio")
OUT = os.path.join(HERE, "data", "videos")

# Names whisper would otherwise misspell. On a video with no speech whisper can echo this list as the transcript.
VOCAB = ("AST SpaceMobile, ASTS, Abel Avellan, Scott Wisniewski, Andrew Johnson, Chris Ivory, BlueBird, BlueWalker 3, "
         "Block 2, FM1, ASIC, AT&T, Verizon, Vodafone, Vodafone Idea, Rakuten, FirstNet, SpaceMobile, SCS, FCC, "
         "Ligado, L-band, S-band, MSS, EchoStar, Falcon 9, New Glenn, Blue Origin, ISRO, Firefly, Blacklift, "
         "Midland, Barcelona, SDA, Golden Dome, Starlink, T-Mobile, Q&A, EBITDA, capex.")


# Captions turned off on YouTube and only music/launch footage: whisper invents words on music, so skip them.
NO_SPEECH = {"IQNGhbsII3E", "TZpQaXzugGM", "5SHEWwYw7EE", "CrZiLiGZEik"}


def titles():
    out = {}
    for line in open(os.path.join(HERE, "videos.txt"), encoding="utf-8"):
        if line.strip() and not line.startswith("#"):
            vid, _, title = (p.strip() for p in line.partition("|"))
            out[vid] = title
    return out


def audio_for(vid: str) -> str:
    mp3 = os.path.join(AUDIO, f"{vid}.mp3")
    if not os.path.exists(mp3):
        raw = os.path.join(AUDIO, f"{vid}.raw")
        subprocess.run(["uvx", "yt-dlp", "-q", "--no-progress", "-f", "bestaudio", "-o", raw,
                        f"https://www.youtube.com/watch?v={vid}"], check=True)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", raw, "-ac", "1", "-ar", "16000",
                        "-b:a", "24k", mp3], check=True)
        os.remove(raw)
    size = os.path.getsize(mp3) / 1e6
    if size > 25:
        raise ValueError(f"{size:.1f} MB is over whisper's 25 MB limit; split it first")
    return mp3


def seconds(mp3: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", mp3],
                         capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def main():
    os.makedirs(AUDIO, exist_ok=True)
    names = titles()
    flags_with_value = {"--ids-file", "--budget-usd"}
    argv = sys.argv[1:]
    ids = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] not in flags_with_value)]
    if "--ids-file" in argv:
        ids += [l.strip() for l in open(argv[argv.index("--ids-file") + 1]) if l.strip()]
    budget = float(argv[argv.index("--budget-usd") + 1]) if "--budget-usd" in argv else float("inf")
    spent = 0.0
    if "--earnings" in sys.argv:
        ids += [v for v, t in names.items() if t.startswith("[Earnings call]")]
    if "--missing" in sys.argv:
        ids += [v for v in names if v not in NO_SPEECH and not os.path.exists(os.path.join(OUT, f"{v}.json"))]
    client = OpenAI()
    for vid in ids:
        path = os.path.join(OUT, f"{vid}.json")
        if os.path.exists(path) and "--refresh" not in sys.argv:
            print(f"have {vid}")
            continue
        try:
            mp3 = audio_for(vid)
            cost = seconds(mp3) / 60 * 0.006
            if spent + cost > budget:
                print(f"BUDGET skip {vid}: ${cost:.2f} would pass ${budget:.2f} (spent ${spent:.2f})")
                continue
            spent += cost  # counted before the call: a failed request may still be billed
            with open(mp3, "rb") as f:
                r = client.audio.transcriptions.create(model="whisper-1", file=f, response_format="verbose_json",
                                                       timestamp_granularities=["segment"], prompt=VOCAB)
        except Exception as e:  # blocked download, oversize file, API error: note it and go on
            print(f"FAIL {vid} ({names.get(vid, vid)}): {type(e).__name__}: {e}", file=sys.stderr)
            continue
        segments = [{"start": round(s.start, 2), "duration": round(s.end - s.start, 2), "text": s.text.strip()}
                    for s in r.segments]
        doc = {"video_id": vid, "title": names.get(vid, vid), "url": f"https://youtu.be/{vid}",
               "auto_generated": True, "transcribed_by": "openai whisper-1", "segments": segments}
        json.dump(doc, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"OK   {vid} {len(segments)} segments, {r.duration / 60:.0f} min, total ${spent:.2f} -> {path}")


if __name__ == "__main__":
    main()
