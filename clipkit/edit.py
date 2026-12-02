"""Editor-style pacing: punch-in zooms on natural cut points, plus sound effects.

Zoom changes land where an editor would cut: the start of a sentence, or a jump
cut left by pause removal (a punch-in there also hides the jump). Framing
alternates wide / punched / wide / tighter, at most every 3 s and at least every
6 s. Each punch-in gets a whoosh; the clip opens on a soft impact hit.

Sounds come from the sfx folder: sfx/whoosh (played on punch-ins), sfx/impact
(start of the clip) and sfx/pop. Use real sound effects from your own library;
an empty folder simply means no sound of that kind. Each sound is lined up
automatically: a whoosh peaks exactly on the cut, a hit starts exactly on time.
"""
import random
import subprocess
import wave
from pathlib import Path

import numpy as np

SR = 48000
LEVELS = [1.0, 1.15, 1.0, 1.22]  # wide, punch, wide, tighter punch
AUDIO = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac"}


# ---------------------------------------------------------------- zoom plan

def _sentence_starts(words):
    out = []
    for prev, w in zip(words, words[1:]):
        if prev["word"].rstrip()[-1:] in ".?!" or w["start"] - prev["end"] > 0.35:
            out.append(w["start"])
    return out


def _jump_times(segs):
    t, out = 0.0, []
    for a, b in (segs or [])[:-1]:
        t += b - a
        out.append(t)
    return out


def plan_zooms(words, segs, duration, min_gap=3.0, max_gap=6.0):
    """Return [(time, scale), ...] starting with (0, 1.0); times on the final timeline."""
    jumps = _jump_times(segs)
    # a sentence starting right at a jump cut snaps onto the cut, so the punch-in hides it
    sents = [t for t in _sentence_starts(words) if all(abs(t - j) > 0.4 for j in jumps)]
    cands = sorted({round(t, 3) for t in sents + jumps if 1.0 < t < duration - 1.0})
    starts = [w["start"] for w in words if 1.0 < w["start"] < duration - 1.0]
    changes, last = [], 0.0
    while True:
        natural = [c for c in cands if min_gap <= c - last <= max_gap]
        if natural:
            t = natural[0]
        else:  # nothing natural in the window: cut on the next word
            later = [s for s in starts if s - last >= max_gap * 0.8]
            if not later:
                break
            t = later[0]
        changes.append(t)
        last = t
    return [(0.0, 1.0)] + [(t, LEVELS[(k + 1) % len(LEVELS)]) for k, t in enumerate(changes)]


def zoom_at(zooms, t):
    z = 1.0
    for zt, scale in zooms or []:
        if zt <= t:
            z = scale
        else:
            break
    return z


def sfx_events(zooms, volume=1.0):
    """(time, kind, gain) for each sound: impact at the start, whoosh on punch-ins."""
    ev = [(0.0, "impact", 0.40 * volume)]
    for (_, a), (t, b) in zip(zooms, zooms[1:]):
        if b > a:  # punching in
            ev.append((t, "whoosh", 0.30 * volume))  # lined up so its peak lands on the cut
    return ev


# ------------------------------------------------------------- sound library

def _write_wav(path: Path, stereo: np.ndarray):
    pcm = (np.clip(stereo, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def _decode(path: Path):
    r = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(path),
                        "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"], capture_output=True)
    a = np.frombuffer(r.stdout, np.float32)
    return a.reshape(-1, 2) if a.size >= 2 else None


class SfxLibrary:
    def __init__(self, folder: Path):
        self.sounds = {}
        for kind in ("whoosh", "impact", "pop"):
            d = folder / kind
            d.mkdir(parents=True, exist_ok=True)
            self.sounds[kind] = [p for p in sorted(d.glob("*")) if p.suffix.lower() in AUDIO
                                 and not p.name.startswith("default_")]  # old generated ones: ignored
        self._cache = {}

    def __bool__(self):
        return any(self.sounds.values())

    def get(self, kind):
        files = self.sounds.get(kind) or []
        if not files:
            return None
        p = random.choice(files)
        if p not in self._cache:
            self._cache[p] = _decode(p)
        return self._cache[p]

    def build_track(self, duration: float, events, out_wav: Path):
        """Mix all sound effects into one stereo WAV the length of the clip."""
        n = int(duration * SR) + 1
        mix = np.zeros((n, 2), np.float32)
        placed = 0
        for t, kind, gain in events:
            s = self.get(kind)
            if s is None or not len(s):
                continue
            s = s / (np.abs(s).max() + 1e-9) * gain
            env = np.convolve(np.abs(s).max(1), np.ones(480) / 480, "same")  # 10 ms loudness
            if kind == "whoosh":  # line up the loudest moment with the cut
                lead = int(np.argmax(env))
            else:  # hits and pops: line up the attack, skipping any silence at the start
                lead = int(np.argmax(env > env.max() * 0.1))
            s = s[max(0, lead - int(t * SR)):] if t * SR < lead else s  # can't start before 0
            i = max(0, int(t * SR) - lead)
            j = min(n, i + len(s))
            if i < n:
                mix[i:j] += s[:j - i]
                placed += 1
        if not placed:
            return None
        _write_wav(out_wav, mix)
        return out_wav
