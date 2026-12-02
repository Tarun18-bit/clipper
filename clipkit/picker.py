"""Stage 3: ask an AI model (Claude or Gemini) to find the moments worth clipping."""
import json
import os
import re
import time
from pathlib import Path

SYSTEM = """You are a top short-form video editor who finds the moments in long videos \
that perform as YouTube Shorts, Instagram Reels and TikToks.

A great clip:
- HOOKS in its first 1-3 seconds: a bold claim, a question, a surprising line, tension, \
or the start of a story. Never start on filler ("so", "yeah", "anyway") or mid-thought.
- STANDS ALONE: a viewer with zero context understands it.
- PAYS OFF: ends on the punchline, the answer, the reveal or a strong line. Never cut \
before the payoff and never trail into the next topic.
- Has energy: emotion, humour, controversy, a useful insight, a relatable moment, \
a quotable line.

Score honestly (0-100). Mediocre moments should get low scores, not be padded up. \
Clips must not overlap. Use the timestamps exactly as they appear in the transcript \
(start of the first line, end of the last line you include)."""

MOODS = ["motivational", "emotional", "upbeat", "lofi", "phonk", "suspense", "funny", "tech", "epic"]

TOOL = {
    "name": "submit_clips",
    "description": "Submit the chosen clips.",
    "input_schema": {
        "type": "object",
        "properties": {
            "clips": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "start": {"type": "number", "description": "seconds"},
                        "end": {"type": "number", "description": "seconds"},
                        "title": {"type": "string",
                                  "description": "Scroll-stopping Shorts title, under 70 characters, "
                                                 "in the video's language (Hinglish in Latin script "
                                                 "for Hindi/Hinglish videos)."},
                        "hook": {"type": "string", "description": "The opening line that hooks viewers."},
                        "score": {"type": "integer", "minimum": 0, "maximum": 100},
                        "reason": {"type": "string", "description": "One sentence: why this will perform."},
                        "mood": {"type": "string", "enum": MOODS,
                                 "description": "Background music that suits this clip: motivational "
                                                "(advice, success), emotional (personal story, loss), upbeat "
                                                "(light, happy), lofi (calm explaining), phonk (gym, sports, "
                                                "hype, cars), suspense (mystery, shocking fact), funny, tech "
                                                "(AI, startups, business), epic (big claim, history-making moment)."},
                        "hashtags": {"type": "array", "items": {"type": "string"},
                                     "description": "4-6 relevant hashtags for Reels/Shorts, e.g. #startup"},
                    },
                    "required": ["start", "end", "title", "hook", "score", "reason", "mood"],
                },
            }
        },
        "required": ["clips"],
    },
}

CHUNK_SECONDS = 3 * 60 * 60  # only videos over 3 hours are split into windows


def _fmt(t: float) -> str:
    return f"{int(t // 60):02d}:{t % 60:05.2f}"


def _transcript_text(segments, t0, t1) -> str:
    lines = []
    for s in segments:
        if s["end"] < t0 or s["start"] > t1:
            continue
        lines.append(f"[{s['start']:.2f}-{s['end']:.2f}] {s['text']}")
    return "\n".join(lines)


def _prompt(title, text, n, min_s, max_s):
    return (f"Video title: {title}\n\n"
            f"Find the {n} best clips, each {min_s}-{max_s} seconds long. "
            f"Timestamps are in seconds.\n\nTRANSCRIPT:\n{text}")


class ClaudeBackend:
    default_model = "claude-sonnet-5-5"

    def __init__(self, model):
        import anthropic
        self.client = anthropic.Anthropic()
        self.model = model or self.default_model

    def ask(self, prompt):
        msg = self.client.messages.create(
            model=self.model,
            max_tokens=4096,
            system=SYSTEM,
            tools=[TOOL],
            tool_choice={"type": "tool", "name": "submit_clips"},
            messages=[{"role": "user", "content": prompt}],
        )
        for block in msg.content:
            if block.type == "tool_use":
                return block.input.get("clips", [])
        return []


MODEL_CACHE = Path(__file__).resolve().parent.parent / ".gemini_model"


def _reason(msg: str) -> str:
    m = re.search(r"'message': '([^']{0,140})", msg)
    return (m.group(1) if m else msg[:140]).strip()


def _retry_delay(msg: str, default: int) -> int:
    m = re.search(r"retryDelay'?:\s*'?(\d+)", msg)
    return min(60, max(5, int(m.group(1)) + 2)) if m else default


class GeminiBackend:
    """Google's Gemini API. Its free tier is enough here: one request per video
    (a few for very long ones)."""
    FALLBACK_MODELS = ["gemini-2.5-flash", "gemini-flash-latest", "gemini-2.0-flash"]
    SKIP_WORDS = ("lite", "image", "tts", "live", "audio", "embedding", "native",
                  "computer", "robotics", "thinking", "8b", "exp")

    def __init__(self, model):
        from google import genai
        key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
        if not key:
            raise SystemExit("GEMINI_API_KEY is missing from your .env file.")
        self.client = genai.Client(api_key=key)
        # Model names change often, so unless one was set explicitly, ask Google
        # which Flash models this key can use and try the newest first.
        self.candidates = [model] if model else self._discover()
        if not model and MODEL_CACHE.exists():  # the model that worked last time goes first
            cached = MODEL_CACHE.read_text().strip()
            if cached:
                self.candidates = [cached] + [c for c in self.candidates if c != cached]
        self.model = self.candidates[0]

    def _discover(self):
        found = []
        try:
            for m in self.client.models.list():
                name = (m.name or "").split("/")[-1]
                actions = m.supported_actions or []
                if actions and "generateContent" not in actions:
                    continue
                if "flash" in name and not any(w in name for w in self.SKIP_WORDS):
                    found.append(name)
        except Exception as e:
            print(f"  could not list Gemini models ({str(e)[:120]}); using defaults")

        def rank(n):
            v = re.search(r"gemini-(\d+(?:\.\d+)?)", n)
            stable = "preview" not in n
            return (stable, float(v.group(1)) if v else 0.0, "latest" not in n, -len(n))

        found = sorted(set(found), key=rank, reverse=True)
        return found + [m for m in self.FALLBACK_MODELS if m not in found]

    def ask(self, prompt):
        from google.genai import types
        schema = TOOL["input_schema"]
        base = dict(system_instruction=SYSTEM + "\n\nReply with JSON only, matching this schema:\n"
                    + json.dumps(schema), response_mime_type="application/json",
                    temperature=0.4, max_output_tokens=8192)
        try:  # strict mode: Gemini must return JSON that fits the schema
            cfg = types.GenerateContentConfig(**base, response_json_schema=schema)
        except Exception:
            cfg = types.GenerateContentConfig(**base)
        last = None
        dead = set()  # models this key can't use at all
        for rnd in range(3):  # "high demand" spikes pass, so go round the list a few times
            if rnd:
                print(f"  all models busy right now, waiting 60s before round {rnd + 1} of 3")
                time.sleep(60)
            for model in [c for c in self.candidates if c not in dead]:
                self.model = model
                print(f"  trying {model}")
                for attempt in range(2):
                    try:
                        resp = self.client.models.generate_content(model=model, contents=prompt, config=cfg)
                        try:
                            clips = _parse_clips(resp.text)
                        except ValueError as bad:  # a garbled answer: ask again, then try another model
                            last = bad
                            print(f"    {model} sent a garbled answer, " +
                                  ("asking again" if attempt == 0 else "trying the next model"))
                            continue
                        if not clips:
                            last = RuntimeError("empty answer")
                            print(f"    {model} returned no clips, " +
                                  ("asking again" if attempt == 0 else "trying the next model"))
                            continue
                        # remember the one that works: first in line now and on future runs
                        self.candidates = [model] + [c for c in self.candidates if c != model]
                        try:
                            MODEL_CACHE.write_text(model)
                        except OSError:
                            pass
                        return clips
                    except Exception as e:
                        last, msg = e, str(e)
                        why = _reason(msg)
                        hard = ("404" in msg or "NOT_FOUND" in msg or "limit: 0" in msg
                                or "PerDay" in msg or "per day" in msg.lower())
                        if hard:
                            print(f"    not available on your key ({why[:80]})")
                            dead.add(model)
                            break
                        if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                            if attempt == 0:  # per-minute limit: one wait, then next model
                                wait = _retry_delay(msg, 20)
                                print(f"    rate limited, waiting {wait}s")
                                time.sleep(wait)
                                continue
                            print("    still rate limited, trying the next model")
                            break
                        if any(c in msg for c in ("500", "503", "UNAVAILABLE", "overloaded",
                                                  "INTERNAL", "high demand")):
                            if attempt == 0:
                                print("    busy (high demand), retrying in 10s")
                                time.sleep(10)
                                continue
                            print("    still busy, trying the next model")
                            break
                        raise
            if len(dead) == len(self.candidates):
                break
        raise RuntimeError(f"No Gemini model worked for this key. Last error: {last}")


def _parse_clips(text: str) -> list[dict]:
    text = (text or "").strip()
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
    if start < 0:
        return []
    body = text[start:text.rfind("}" if text[start] == "{" else "]") + 1]
    try:
        data = json.loads(body)
    except ValueError:
        # common slip: hashtags written as #word instead of "#word"
        data = json.loads(re.sub(r'(?<=[\[,])(\s*)(#[\w-]+)(?=\s*[,\]])', r'\1"\2"', body))
    clips = data.get("clips", []) if isinstance(data, dict) else data
    if not isinstance(clips, list):
        raise ValueError("clips is not a list")
    keys = ("start", "end", "title", "hook", "score", "reason", "mood", "hashtags")
    out = []
    for c in clips:
        if isinstance(c, dict) and all(k in c for k in ("start", "end")):
            c = {k: c.get(k, "") for k in keys}
            try:
                c["start"], c["end"] = float(c["start"]), float(c["end"])
                c["score"] = int(float(c["score"] or 0))
            except (TypeError, ValueError):
                continue  # skip one malformed clip instead of failing the whole answer
            if isinstance(c["hashtags"], str):
                c["hashtags"] = c["hashtags"].split()
            out.append(c)
    return out


def _backend(provider, model):
    provider = (provider or os.getenv("CLIPPER_LLM", "")).strip().lower()
    if not provider:  # use whichever real key is in .env, Claude first
        claude_key = os.getenv("ANTHROPIC_API_KEY", "")
        gemini_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
        has_claude = claude_key.startswith("sk-ant-") and len(claude_key) > 30
        provider = "claude" if has_claude or len(gemini_key) < 20 else "gemini"
    model = model or os.getenv("CLIPPER_MODEL") or None
    return GeminiBackend(model) if provider == "gemini" else ClaudeBackend(model)


def _all_words(segments):
    return [w for s in segments for w in s.get("words", [])]


def snap(clip, words, min_s, max_s, pad_in=0.08, pad_out=0.25):
    """Move clip edges onto real word boundaries so nothing starts or ends mid-word."""
    inside = [w for w in words if w["start"] >= clip["start"] - 0.3 and w["end"] <= clip["end"] + 0.6]
    if not inside:
        return None
    start = inside[0]["start"]
    # if too long, finish on the last word that still fits
    fits = [w for w in inside if w["end"] - start <= max_s]
    end = (fits or inside)[-1]["end"]
    if end - start < min_s * 0.7:
        return None
    clip = dict(clip)
    clip["start"] = max(0.0, round(start - pad_in, 3))
    clip["end"] = round(end + pad_out, 3)
    return clip


def _overlap(a, b):
    inter = max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))
    return inter / min(a["end"] - a["start"], b["end"] - b["start"])


def pick(transcript: dict, title: str, workdir: Path, n: int = 8,
         min_s: int = 20, max_s: int = 60, model: str | None = None,
         provider: str | None = None) -> list[dict]:
    cache = workdir / "clips.json"
    if cache.exists():
        print("  using cached clip picks (delete clips.json to re-pick)")
        return json.loads(cache.read_text(encoding="utf-8"))

    llm = _backend(provider, model)
    segs = transcript["segments"]
    if not segs:
        raise RuntimeError("No speech found in this video.")
    duration = segs[-1]["end"]

    raw = []
    t0 = 0.0
    windows = max(1, int(duration // CHUNK_SECONDS) + 1)
    per_window = max(3, -(-n * 2 // windows))  # over-ask, keep the best later
    while t0 < duration:
        t1 = min(duration, t0 + CHUNK_SECONDS)
        print(f"  asking {llm.model} for clips in {_fmt(t0)}-{_fmt(t1)}")
        raw += llm.ask(_prompt(title, _transcript_text(segs, t0, t1),
                               per_window if windows > 1 else n, min_s, max_s))
        t0 = t1 - 120 if t1 < duration else duration  # 2-minute overlap between windows

    words = _all_words(segs)
    chosen = []
    for c in sorted(raw, key=lambda c: -c.get("score", 0)):
        c = snap(c, words, min_s, max_s)
        if c and all(_overlap(c, o) < 0.3 for o in chosen):
            chosen.append(c)
        if len(chosen) >= n:
            break
    chosen.sort(key=lambda c: -c["score"])
    cache.write_text(json.dumps(chosen, ensure_ascii=False, indent=2), encoding="utf-8")
    return chosen
