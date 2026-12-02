"""Post clips to Instagram as Reels (Instagram Graph API, Facebook Login route).

One-time setup puts three values in .env: META_APP_ID, META_APP_SECRET and a
META_USER_TOKEN copied from Meta's Graph API Explorer. On first use the tool
swaps that short-lived token for a Page token that doesn't expire and saves it,
with your Instagram account id, in instagram.json next to clipper.py.

Videos go straight from your PC to Meta (resumable upload), so nothing has to
be hosted online.
"""
import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "instagram.json"
LOG = ROOT / "instagram_log.txt"


def log(msg: str):
    """Every step goes to instagram_log.txt too, so a closed window doesn't lose the error."""
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass
DEFAULT_TAGS = "#podcast #reels #shorts"
COOLDOWN = 180  # uploads started within ~1 min of the previous post tend to be rejected


def max_seconds() -> float:
    """Meta's API currently refuses directly-uploaded Reels longer than about 40 s
    (they fail with "ProcessingFailedError"). Change INSTAGRAM_MAX_SECONDS in .env
    if that ever changes."""
    try:
        return float(os.getenv("INSTAGRAM_MAX_SECONDS", "40"))
    except ValueError:
        return 40.0


def video_seconds(path: Path) -> float:
    import subprocess
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def _api():
    return os.getenv("META_API_VERSION", "v26.0")


def _graph(path):
    return f"https://graph.facebook.com/{_api()}/{path.lstrip('/')}"


def _check(r):
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 400 or "error" in data:
        err = data.get("error", {})
        msg = err.get("error_user_msg") or err.get("message") or r.text[:300]
        raise RuntimeError(f"Instagram: {msg} (code {err.get('code', r.status_code)})")
    return data


def connect(force=False) -> dict:
    """Return {ig_id, username, token}, creating instagram.json on first use."""
    import requests

    if STATE.exists() and not force:
        return json.loads(STATE.read_text(encoding="utf-8"))
    app_id = os.getenv("META_APP_ID", "").strip()
    secret = os.getenv("META_APP_SECRET", "").strip()
    user_token = os.getenv("META_USER_TOKEN", "").strip()
    if not (app_id and secret and user_token):
        raise SystemExit("Instagram isn't set up yet: META_APP_ID, META_APP_SECRET and "
                         "META_USER_TOKEN are needed in .env (see README, 'Instagram setup').")

    # 1) short-lived user token -> long-lived (60 days)
    long_user = _check(requests.get(_graph("oauth/access_token"), params={
        "grant_type": "fb_exchange_token", "client_id": app_id,
        "client_secret": secret, "fb_exchange_token": user_token}, timeout=30))["access_token"]

    # 2) Pages you manage, with their linked Instagram accounts. A Page token
    #    fetched with a long-lived user token does not expire.
    pages = _check(requests.get(_graph("me/accounts"), params={
        "fields": "name,access_token,instagram_business_account{id,username}",
        "access_token": long_user}, timeout=30)).get("data", [])
    want = os.getenv("INSTAGRAM_USERNAME", "").lstrip("@").lower()
    linked = [p for p in pages if p.get("instagram_business_account")]
    if want:
        linked = [p for p in linked if p["instagram_business_account"].get("username", "").lower() == want]
    if not linked:
        names = ", ".join(p.get("name", "?") for p in pages) or "none"
        raise SystemExit("No Instagram professional account is linked to your Facebook Pages "
                         f"(Pages found: {names}). Link Instagram to the Page, then make a new token.")
    page = linked[0]
    ig = page["instagram_business_account"]
    state = {"ig_id": ig["id"], "username": ig.get("username", ""), "page": page.get("name", ""),
             "token": page["access_token"], "user_token": long_user}
    STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(f"  connected to Instagram @{state['username']} (via Page '{state['page']}')")
    return state


def safe_copy(path: Path) -> Path:
    """Re-encode to Instagram's recommended Reels settings: constant 30 fps,
    2-second keyframes, H.264 High, ~6 Mbps, AAC 128k 48 kHz, moov at the front."""
    import subprocess
    out = path.with_name(path.stem + "_ig.mp4")
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(path),
                        "-c:v", "libx264", "-preset", "fast", "-profile:v", "high", "-level", "4.1",
                        "-pix_fmt", "yuv420p", "-r", "30", "-g", "60", "-keyint_min", "60",
                        "-sc_threshold", "0", "-b:v", "6M", "-maxrate", "8M", "-bufsize", "12M",
                        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
                        "-movflags", "+faststart", str(out)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"couldn't make an Instagram-safe copy: {r.stderr[-300:]}")
    return out


def caption_for(clip: dict) -> str:
    tags = clip.get("hashtags") or DEFAULT_TAGS
    if isinstance(tags, list):
        tags = " ".join(t if t.startswith("#") else f"#{t}" for t in tags)
    parts = [clip.get("title", "").strip(), clip.get("hook", "").strip(), tags.strip()]
    return "\n\n".join(p for p in parts if p)[:2200]


def publish_reel(path: Path, caption: str, share_to_feed: bool = True) -> str:
    """Upload a local video and publish it as a Reel. Returns the post link."""
    import requests

    st = connect()
    ig, tok = st["ig_id"], st["token"]

    # 1) container for a resumable upload
    try:
        c = _check(requests.post(_graph(f"{ig}/media"), data={
            "media_type": "REELS", "upload_type": "resumable", "caption": caption,
            "share_to_feed": "true" if share_to_feed else "false", "access_token": tok}, timeout=60))
    except RuntimeError:
        if st.get("user_token") and st["user_token"] != tok:  # some setups want the user token
            tok = st["user_token"]
            c = _check(requests.post(_graph(f"{ig}/media"), data={
                "media_type": "REELS", "upload_type": "resumable", "caption": caption,
                "share_to_feed": "true" if share_to_feed else "false", "access_token": tok}, timeout=60))
        else:
            raise
    cid = c["id"]
    uri = c.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{_api()}/{cid}"
    log(f"container {cid} created for {path.name} ({path.stat().st_size / 1e6:.1f} MB)")
    print("      uploading video...", flush=True)

    # 2) send the file straight from disk
    size = path.stat().st_size
    with open(path, "rb") as f:
        up = requests.post(uri, data=f, timeout=600, headers={
            "Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(size)})
    if not _check(up).get("success", True):
        raise RuntimeError(f"Instagram upload failed: {up.text[:300]}")
    log(f"upload done: {up.text[:200]}")
    print("      uploaded, Instagram is processing it...", flush=True)

    # 3) wait for Instagram to process the video
    for _ in range(60):  # up to ~5 minutes
        s = _check(requests.get(_graph(cid), params={"fields": "status_code,status",
                                                      "access_token": tok}, timeout=30))
        code = s.get("status_code")
        log(f"status: {code} {s.get('status', '')}")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram couldn't process the video: {s.get('status', code)}")
        time.sleep(5)
    else:
        raise RuntimeError("Instagram is still processing after 5 minutes; try posting again later.")

    # 4) publish
    log("publishing")
    mid = _check(requests.post(_graph(f"{ig}/media_publish"),
                               data={"creation_id": cid, "access_token": tok}, timeout=60))["id"]
    try:
        link = _check(requests.get(_graph(mid), params={"fields": "permalink", "access_token": tok},
                                   timeout=30)).get("permalink")
    except RuntimeError:
        link = None
    link = link or f"https://www.instagram.com/{st.get('username', '')}"
    log(f"LIVE {link}")
    return link


def post_clips(clips_dir: Path, clips: list[dict], gap_minutes: float = 0) -> None:
    """Post every rendered clip that hasn't been posted yet (remembered in posted.json)."""
    log_file = clips_dir / "instagram_posted.json"
    rej_file = clips_dir / "instagram_rejected.json"
    posted = json.loads(log_file.read_text(encoding="utf-8")) if log_file.exists() else {}
    rejected = json.loads(rej_file.read_text(encoding="utf-8")) if rej_file.exists() else {}
    keyof = lambda c: f"{c['start']:.2f}-{c['end']:.2f}"  # noqa: E731
    refused = [c for c in clips if keyof(c) not in posted and rejected.get(keyof(c), {}).get("count", 0) >= 2]
    for c in refused:
        print(f"   not retrying: {c['title']} (Instagram refused it twice). Post it in the Instagram app.")
    todo = [c for c in clips if keyof(c) not in posted and c not in refused]
    if not todo:
        if not refused:
            print("   all clips are already on Instagram")
        return
    for n, c in enumerate(todo, 1):
        key = f"{c['start']:.2f}-{c['end']:.2f}"
        secs = video_seconds(clips_dir / c["file"])
        if secs > max_seconds() + 0.5:
            print(f"   ({n}/{len(todo)}) skipped: {c['title']} is {secs:.0f}s; Instagram's API only "
                  f"takes Reels up to {max_seconds():.0f}s. Post this one in the Instagram app.")
            log(f"--- skipped {c['file']}: {secs:.1f}s is over {max_seconds():.0f}s")
            continue
        print(f"   ({n}/{len(todo)}) posting: {c['title']}", flush=True)
        log(f"--- posting {c['file']} ({secs:.1f}s)")
        try:
            try:
                link = publish_reel(clips_dir / c["file"], caption_for(c))
            except RuntimeError as first:
                if "ProcessingFailedError" not in str(first):
                    raise
                # Meta sometimes rejects a file at processing; a re-encoded copy usually goes through
                log(f"rejected ({first}); retrying with an Instagram-safe copy")
                print("      Instagram rejected it; making an Instagram-safe copy and retrying in 3 min...",
                      flush=True)
                safe = safe_copy(clips_dir / c["file"])
                time.sleep(COOLDOWN)
                link = publish_reel(safe, caption_for(c))
        except SystemExit as e:
            log(f"STOPPED: {e}")
            print(f"      {e}")
            return
        except BaseException as e:  # includes the window being closed / Ctrl+C
            log(f"FAILED: {type(e).__name__}: {e}")
            if isinstance(e, KeyboardInterrupt):
                raise
            print(f"      failed: {e}")
            if "ProcessingFailedError" in str(e):  # remember: after two refusals, stop retrying it
                r = rejected.setdefault(key, {"file": c["file"], "count": 0})
                r["count"] += 1
                r["last"] = time.strftime("%Y-%m-%d %H:%M")
                rej_file.write_text(json.dumps(rejected, indent=2), encoding="utf-8")
                if r["count"] >= 2:
                    print("      Instagram has refused this clip twice now, so it won't be retried. "
                          "Post it in the Instagram app.")
                    continue
            print("      Run the same link again later to retry it, or post it in the Instagram app.")
            continue
        posted[key] = {"file": c["file"], "link": link, "at": time.strftime("%Y-%m-%d %H:%M")}
        log_file.write_text(json.dumps(posted, indent=2), encoding="utf-8")
        print(f"      live: {link}")
        if n < len(todo):
            wait = max(gap_minutes * 60, COOLDOWN)  # Instagram needs a short break between uploads
            print(f"      next post in {wait / 60:g} min (keep this window open)", flush=True)
            time.sleep(wait)
