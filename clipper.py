"""YouTube link in -> best moments out as vertical, captioned Shorts.

    python clipper.py "https://www.youtube.com/watch?v=..."
    python clipper.py "D:\\footage\\podcast.mp4" --clips 5 --max 45
"""
import argparse
import os
import re
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

from clipkit import captions, download, edit, music, picker, reframe, render, review, tighten  # noqa: E402


def slug(text, n=40):
    text = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE).strip().lower()
    return re.sub(r"[\s_-]+", "-", text)[:n].strip("-") or "clip"


def make_clip(idx, clip, source, transcript, clips_dir, finder, args, playlist=None, sfxlib=None):
    base = f"{idx:02d}-{slug(clip['title'])}"
    raw = clips_dir / f"{base}_raw.mp4"
    out = clips_dir / f"{base}.mp4"

    words = captions.clip_words(transcript, clip["start"], clip["end"])
    segs = None
    if not args.keep_pauses:
        segs = tighten.keep_segments(source, clip["start"], clip["end"], words, min_pause=args.pause)
    render.cut(source, clip["start"], clip["end"], raw, segs)
    removed = (clip["end"] - clip["start"]) - sum(b - a for a, b in segs) if segs else 0.0
    if removed:
        print(f"      removed {removed:.1f}s of pauses ({len(segs) - 1} jump cuts)")

    ass_name = None
    words = tighten.remap_words(words, segs)
    srt = clips_dir / f"{base}.srt"
    ass = clips_dir / f"{base}.ass"
    captions.write(words, ass, srt, color=args.caption_color, font=args.font,
                   upper=not args.no_upper)
    if not args.no_captions:
        ass_name = ass.name

    track = playlist.next(clip.get("mood")) if playlist else None
    if track:
        mood = f" ({clip['mood']})" if clip.get("mood") else ""
        print(f"      music{mood}: {track.name}")
    plan = reframe.plan(raw, finder, args.reframe)
    dur = render.duration(raw)
    zooms, fx = None, None
    if not args.no_zoom:
        zooms = edit.plan_zooms(words, segs, dur)
        print(f"      {len(zooms) - 1} punch-in zoom cuts")
    if sfxlib and not args.no_sfx and zooms:
        fx = sfxlib.build_track(dur, edit.sfx_events(zooms, args.sfx_volume / 100),
                                clips_dir / f"{base}_sfx.wav")
    render.vertical(raw, plan, out, ass_name, music=track, music_volume=args.music_volume / 100,
                    zooms=zooms, sfx=fx)
    if fx:
        fx.unlink(missing_ok=True)
    if not args.keep_raw:
        raw.unlink(missing_ok=True)
    return {**clip, "file": out.name, "mode": plan["mode"], "removed": round(removed, 1),
            "music": track.name if track else None}


def main():
    p = argparse.ArgumentParser(description="Find viral moments and cut them into vertical Shorts.")
    p.add_argument("source", help="YouTube link or path to a local video file")
    p.add_argument("--clips", type=int, default=8, help="how many clips to make (default 8)")
    p.add_argument("--min", type=int, default=20, help="min clip length in seconds")
    p.add_argument("--max", type=int, default=None,
                   help="max clip length in seconds (default 60, or 40 when posting to Instagram)")
    p.add_argument("--llm", default=None, choices=["claude", "gemini"],
                   help="which AI picks the clips (default: whichever key is in .env)")
    p.add_argument("--whisper", default="large-v3", help="whisper model: large-v3, medium, small...")
    p.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"])
    p.add_argument("--language", default=None, help="force language code, e.g. hi or en")
    p.add_argument("--reframe", default="auto", choices=["auto", "track", "fit", "center"])
    p.add_argument("--no-captions", action="store_true", help="don't burn captions (SRT still written)")
    p.add_argument("--caption-color", default="yellow",
                   help="highlight colour: yellow green cyan pink orange white")
    p.add_argument("--font", default="Arial Black")
    p.add_argument("--no-upper", action="store_true", help="keep caption case as spoken")
    p.add_argument("--keep-pauses", action="store_true", help="don't cut out silent pauses")
    p.add_argument("--pause", type=float, default=0.45,
                   help="cut silences longer than this many seconds (default 0.45)")
    p.add_argument("--no-music", action="store_true", help="skip background music")
    p.add_argument("--music-volume", type=float, default=15,
                   help="music level in percent of the voice (default 15; it dips a bit while people talk)")
    p.add_argument("--no-zoom", action="store_true", help="no punch-in zooms")
    p.add_argument("--sfx", action="store_true", help="add sound effects from the sfx folder (off by default)")
    p.add_argument("--no-sfx", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--sfx-volume", type=float, default=100, help="sound effects level in percent (default 100)")
    p.add_argument("--max-height", type=int, default=1080, help="download resolution cap")
    p.add_argument("--keep-raw", action="store_true", help="also keep the horizontal cut of each clip")
    p.add_argument("--upload", action="store_true", help="upload every clip to YouTube after rendering")
    p.add_argument("--instagram", action="store_true",
                   help="post every clip to Instagram as a Reel (on by default if INSTAGRAM_AUTOPOST=true in .env)")
    p.add_argument("--no-instagram", action="store_true", help="don't post to Instagram this run")
    p.add_argument("--gap", type=float, default=None,
                   help="minutes to wait between Instagram posts (0 = post all at once)")
    p.add_argument("--privacy", default="private", choices=["private", "unlisted", "public"])
    p.add_argument("--no-open", action="store_true", help="don't open the review page")
    args = p.parse_args()

    autopost = os.getenv("INSTAGRAM_AUTOPOST", "").strip().lower() in ("1", "true", "yes", "on")
    posting_ig = (args.instagram or autopost) and not args.no_instagram
    if args.max is None:  # Instagram's API refuses Reels over ~40 s, so pick shorter clips then
        args.max = 60
        if posting_ig:
            from clipkit.instagram import max_seconds
            args.max = int(max_seconds()) - 2  # headroom for the cut padding

    t_start = time.time()
    workroot = ROOT / "work"

    print("[1/5] Getting video")
    src = download.fetch(args.source, workroot, args.max_height)
    workdir = src["workdir"]

    print("[2/5] Transcribing")
    from clipkit import transcribe
    transcript = transcribe.transcribe(src["path"], workdir, args.whisper, args.language, args.device)

    print("[3/5] Finding the best moments")
    clips = picker.pick(transcript, src["title"], workdir, args.clips, args.min, args.max,
                        provider=args.llm)
    if not clips:
        sys.exit("No usable clips were found.")
    for c in clips:
        print(f"   {c['score']:3d}  {c['start']:7.1f}s  {c['title']}")

    print(f"[4/5] Rendering {len(clips)} vertical clips")
    clips_dir = workdir / "clips"
    clips_dir.mkdir(exist_ok=True)
    finder = reframe.FaceFinder(ROOT / "models")
    playlist = None if args.no_music else music.Playlist(ROOT / "music")
    sfxlib = edit.SfxLibrary(ROOT / "sfx") if args.sfx and not args.no_sfx else None
    if sfxlib is not None and not sfxlib:
        print("   (no sound effects: put your whoosh/impact files in the 'sfx' folders to add them)")
    if playlist is not None and not playlist:
        print("   (no music: put royalty-free MP3s in the 'music' folder to add background music)")
    done = []
    for i, c in enumerate(clips, 1):
        print(f"   ({i}/{len(clips)}) {c['title']}")
        try:
            done.append(make_clip(i, c, src["path"], transcript, clips_dir, finder, args, playlist, sfxlib))
        except Exception as e:
            print(f"      failed: {e}")

    print("[5/5] Writing review page")
    review.write(clips_dir, src["title"], done)
    index = clips_dir / "index.html"
    print(f"\nDone in {(time.time() - t_start) / 60:.1f} min -> {clips_dir}")

    # open the review page first, so the clips can be watched while posts go out
    if not args.no_open:
        webbrowser.open(index.resolve().as_uri())

    if posting_ig and done:
        print("[+] Posting to Instagram")
        from clipkit import instagram
        gap = args.gap if args.gap is not None else float(os.getenv("INSTAGRAM_GAP_MINUTES", "0") or 0)
        try:
            instagram.post_clips(clips_dir, done, gap)
        except KeyboardInterrupt:
            print("\n   stopped. Run the same link again to post the clips that are left.")

    if args.upload:
        from clipkit import youtube
        for c in done:
            youtube.upload(clips_dir / c["file"], c["title"], c.get("hook", ""), privacy=args.privacy)


if __name__ == "__main__":
    main()
