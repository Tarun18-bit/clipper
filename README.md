# Clipper

Paste a YouTube link (or a local video) and get back the best moments as 1080×1920 Shorts: vertical, captioned word by word, with a review page, and optional upload to your channel.

```
link ─► download (yt-dlp) ─► transcribe (Whisper, GPU) ─► Claude picks the moments
     ─► frame-accurate cut ─► face-tracked 9:16 reframe ─► captions burned in ─► review page ─► upload
```

## One-time setup (Windows)

1. **Python 3.11 or 3.12** from python.org. Tick "Add python.exe to PATH" during install.
2. **FFmpeg**: open PowerShell and run `winget install Gyan.FFmpeg`, then open a new terminal.
3. **Install the tool.** In this folder:
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"
   ```
   The last line lets Whisper use your NVIDIA GPU. If the GPU doesn't work, the tool says so and falls back to CPU on its own (slower, but it still works).
4. **AI key**: copy `.env.example` to `.env` and fill in **one** of these:
   - **Gemini (free):** get a key at aistudio.google.com/apikey (no card needed) and paste it after `GEMINI_API_KEY=`. The free tier is rate limited, but this tool sends only one request per video, so that's fine. If Google says "busy", the tool waits and retries on its own. Note that Google may use free-tier requests to improve its products.
   - **Claude (paid, usually better picks):** get a key at console.anthropic.com and paste it after `ANTHROPIC_API_KEY=`. It costs a few rupees per video.

   The tool uses whichever key you filled in. To compare the two on the same video, add `--llm gemini` or `--llm claude`.

On Mac, the steps are the same, except use `brew install ffmpeg`, `source .venv/bin/activate`, and skip the nvidia line. Transcription runs on CPU there.

## Use it

**Easiest:** double-click `Clipper.bat`. On first run it also puts a Clipper shortcut on your Desktop. Paste a link (or drag in a video file), choose how many clips, and it does the rest. If a run fails while downloading, it offers to update the YouTube downloader for you.

Or from PowerShell:

```
.venv\Scripts\activate
python clipper.py "https://www.youtube.com/watch?v=XXXX"
```

When it finishes, a review page opens in your browser with every clip, its score, why it was picked, and a copyable upload command. Everything lands in `work\<video-name>\clips\`:

| File | What it is |
|---|---|
| `01-title.mp4` | Final vertical clip with captions |
| `01-title.srt` | Captions, to restyle in Premiere instead of burning them |
| `01-title.ass` | The styled caption file used for burn-in |
| `index.html` | Review page |

Useful options:

```
--clips 5                 how many clips (default 8)
--min 15 --max 45         clip length range in seconds (default 20–60)
--language hi             force Hindi (auto-detected otherwise)
--reframe fit             fit | track | center | auto (default auto)
--no-captions             clean vertical clips; the .srt is still written
--caption-color green     yellow green cyan pink orange white
--font "Montserrat Black" any font installed on your PC
--keep-raw                also keep the horizontal cut of each clip
--keep-pauses             don't cut out silent pauses (they're cut by default)
--pause 0.6               only cut silences longer than 0.6 s (default 0.45)
--no-music                skip background music for this run
--no-zoom                 no punch-in zooms
--sfx                     add sound effects (off by default)
--music-volume 25         louder music (default 15 = well under the voice)
--whisper turbo           much faster, nearly as accurate (one-time 1.6 GB download)
--max-height 2160         download 4K for sharper vertical crops
```

Re-running the same link is fast. The download, transcript and clip picks are cached in the `work` folder. To get a fresh set of picks, delete `work\<video>\clips.json`. To re-render with new caption settings, delete the `clips` folder.

**If YouTube downloads start failing**, update the downloader with `pip install -U yt-dlp`. YouTube changes things often, and this fixes most failures. You can also pass a local file instead of a link: `python clipper.py "D:\footage\ep12.mp4"`.

### Pauses and music
- **Pauses:** silences longer than 0.45 s inside a clip (someone thinking, long breaths) are cut out as jump cuts. A gap is only cut when the voice detector and the transcript both agree nobody is talking, so soft words are kept. Captions are re-timed to match.
- **Music:** drop royalty-free tracks (MP3/WAV/M4A) into the `music` folder. Each clip gets a different track. The voice and music are levelled to the same loudness, the music sits well under the voice, dips a little more while people talk, and fades in and out. Final loudness is about -14 LUFS, YouTube's standard. With no files in `music`, clips have no music.

### Punch-in zooms and sound effects
- **Zooms:** the framing punches in and out (wide → 115% → wide → 122%) at the points an editor would cut: sentence starts and the jump cuts left by pause removal, where a punch-in also hides the jump. There's a change at most every 3 s and at least every 6 s, always centred on the speaker's face. Turn it off with `--no-zoom`.
- **SFX (off by default):** add `--sfx` to put a whoosh on every punch-in and an impact hit at the start, using your files in `sfx\whoosh` and `sfx\impact`. `--sfx-volume 60` makes them quieter.
- Zooming enlarges the picture, so it's softer from a 1080p source. `--max-height 2160` downloads 4K when it's available, for sharper punch-ins.

### How reframing works
- **track** (chosen automatically when faces are visible): follows the speaker. When several people fit in the 9:16 frame, it frames the group. It stays still while someone talks and only moves when they move, and it jumps instantly on camera cuts instead of sliding across them.
- **fit** (chosen automatically when there are no faces, e.g. gameplay, screen recordings or b-roll, or when the source is already vertical): the full frame sits centred over a blurred copy of itself.
- In a two-camera podcast, each camera angle gets tracked on its own. A wide shot of two people sitting far apart follows the most prominent face. It doesn't yet detect who is speaking; see "Ideas for later".

## YouTube upload setup (one time, about 10 minutes)

1. Go to console.cloud.google.com, create a project, and enable **YouTube Data API v3**.
2. Open **OAuth consent screen**: choose External, fill in the app name and your email, and add your own Google account under **Test users**.
3. Open **Credentials** → Create credentials → **OAuth client ID** → Application type **Desktop app**. Download the JSON, rename it to `client_secret.json`, and put it next to `clipper.py`.
4. Upload a clip:
   ```
   python upload.py "work\...\clips\01-title.mp4"
   ```
   The first time, a browser window opens so you can sign in to your channel. You can also upload everything after rendering with `python clipper.py LINK --upload`.

**Known limits:**
- Google keeps uploads from unaudited personal API projects **private**. Review each one in YouTube Studio and switch it to Public there. That works out as a built-in final check.
- While the consent screen is in "Testing" mode, sign-ins expire after about a week. If an upload complains about the token, delete `token.json` and sign in again.

## Instagram auto-posting

With `INSTAGRAM_AUTOPOST=true` in `.env`, every clip is posted to Instagram as a Reel right after rendering, with the title, hook and hashtags as the caption. Clips already posted are remembered (`clips\instagram_posted.json`) and never posted twice. The launcher asks before each run whether to post and how many minutes to leave between posts (Enter = 60). From PowerShell, use `--no-instagram` to skip posting and `--gap 60` to space posts out; keep the window open while it waits. If the window closes early, run the same link again and it posts only the clips that are left. To post a single clip by hand: `python upload.py "path\to\clip.mp4" --instagram`.

**One-time setup:**
1. Instagram must be a Professional account (Creator or Business) linked to a Facebook Page.
2. Create an app at developers.facebook.com (type Business), and copy its **App ID** and **App Secret** (App settings, then Basic).
3. In the **Graph API Explorer**, select your app and add these permissions: `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement`, `business_management`. Then click **Generate Access Token**, allow your Page and Instagram account, and copy the token.
4. Put the three values in `.env` as `META_APP_ID`, `META_APP_SECRET` and `META_USER_TOKEN`.

On the first post the tool swaps the token for a Page token that doesn't expire and saves it in `instagram.json`. If you ever change Pages or accounts, delete `instagram.json` and paste a fresh token.

## Ideas for later
- Active-speaker detection (lip movement) for two-person wide shots
- Hook text overlay in the first 2 seconds
- Instagram Reels upload (needs a Business/Creator account and a Meta app)
- A small desktop UI to nudge clip start and end points before rendering
