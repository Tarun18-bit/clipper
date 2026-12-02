"""Stage 1: get the source video (YouTube link or a local file)."""
import json
import re
import shutil
from pathlib import Path


def _slug(text: str, maxlen: int = 50) -> str:
    text = re.sub(r"[^\w\s-]", "", text).strip().lower()
    return re.sub(r"[\s_-]+", "-", text)[:maxlen] or "video"


def fetch(source: str, workroot: Path, max_height: int = 1080) -> dict:
    """Return {"id", "title", "path", "workdir"} for a URL or a local file.

    Downloads are cached: running the same link twice reuses the file.
    """
    local = Path(source)
    if local.exists():
        workdir = workroot / _slug(local.stem)
        workdir.mkdir(parents=True, exist_ok=True)
        return {"id": _slug(local.stem), "title": local.stem,
                "path": local.resolve(), "workdir": workdir}

    import yt_dlp

    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
        info = ydl.extract_info(source, download=False)
    vid, title = info["id"], info.get("title") or info["id"]
    workdir = workroot / f"{_slug(title)}-{vid}"
    workdir.mkdir(parents=True, exist_ok=True)
    meta_file = workdir / "source.json"
    out = workdir / "source.mp4"

    if not out.exists():
        print(f"  downloading: {title}")
        opts = {
            "format": f"bv*[height<={max_height}]+ba/b[height<={max_height}]/b",
            "merge_output_format": "mp4",
            "outtmpl": str(workdir / "source.%(ext)s"),
            "quiet": True,
            "no_warnings": True,
            "noprogress": False,
            "concurrent_fragment_downloads": 8,  # fetch several pieces at once
            "retries": 10,
            "fragment_retries": 10,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([source])
        if not out.exists():  # merged into another container; normalise name
            cand = [p for p in workdir.glob("source.*") if p.suffix != ".json"]
            if not cand:
                raise RuntimeError("Download finished but no video file was found.")
            shutil.move(str(cand[0]), out)
    else:
        print(f"  using cached download: {title}")

    meta_file.write_text(json.dumps({"id": vid, "title": title, "url": source}, indent=2))
    return {"id": vid, "title": title, "path": out, "workdir": workdir}
