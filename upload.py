"""Upload one clip to your YouTube channel.

    python upload.py "work/<video>/clips/01-some-title.mp4"
    python upload.py "...mp4" --title "Better title" --privacy public
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from clipkit import youtube  # noqa: E402

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass


def main():
    p = argparse.ArgumentParser()
    p.add_argument("file")
    p.add_argument("--title", help="defaults to the title Claude wrote for this clip")
    p.add_argument("--description", default="")
    p.add_argument("--privacy", default="private", choices=["private", "unlisted", "public"])
    p.add_argument("--instagram", action="store_true", help="post to Instagram as a Reel instead of YouTube")
    args = p.parse_args()

    path = Path(args.file)
    title, desc = args.title, args.description
    meta = path.parent / "clips.json"
    clip = {}
    if meta.exists():
        for c in json.loads(meta.read_text(encoding="utf-8")):
            if c["file"] == path.name:
                clip = c
                title = title or c["title"]
                desc = desc or c.get("hook", "")
    if args.instagram:
        from clipkit import instagram
        secs = instagram.video_seconds(path)
        if secs > instagram.max_seconds() + 0.5:
            print(f"  This clip is {secs:.0f}s. Instagram's API currently refuses Reels longer than "
                  f"about {instagram.max_seconds():.0f}s, so post it in the Instagram app instead.")
            return
        if clip:  # a Clipper clip: post it and log it, so later runs never post it twice
            instagram.post_clips(path.parent, [{**clip, "title": title or clip["title"],
                                                "hook": desc or clip.get("hook", "")}])
        else:
            cap = instagram.caption_for({"title": title or path.stem, "hook": desc})
            print(f"  live: {instagram.publish_reel(path, cap)}")
        return
    youtube.upload(path, title or path.stem, desc, privacy=args.privacy)


if __name__ == "__main__":
    main()
