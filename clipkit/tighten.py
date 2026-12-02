"""Remove dead air (thinking pauses, long silences) inside a clip, like jump cuts.

Speech is found with the Silero voice detector that ships with faster-whisper,
which ignores background music and room noise far better than a volume gate.
"""
import subprocess
from pathlib import Path

SR = 16000


def _clip_audio(source: Path, start: float, end: float):
    import numpy as np
    r = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-ss", f"{start:.3f}",
                        "-i", str(source), "-t", f"{end - start:.3f}", "-vn",
                        "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"], capture_output=True)
    return np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768.0


def keep_segments(source: Path, start: float, end: float, words=None,
                  min_pause: float = 0.45, pad: float = 0.12):
    """Return [(a, b), ...] in seconds relative to the clip start, covering only
    speech. Pauses shorter than min_pause stay, so the rhythm still feels natural.
    A gap is only cut when BOTH the voice detector and the transcript agree that
    nobody is talking, so a softly spoken word is never cut out.
    Returns None when there's nothing worth cutting."""
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
    except ImportError:
        return None
    audio = _clip_audio(source, start, end)
    dur = len(audio) / SR
    if dur < 1:
        return None
    opts = VadOptions(threshold=0.5, min_speech_duration_ms=120,
                      min_silence_duration_ms=int(min_pause * 1000),
                      speech_pad_ms=int(pad * 1000))
    speech = [(s["start"] / SR, s["end"] / SR) for s in get_speech_timestamps(audio, opts)]
    # words (relative to clip start) count as speech too
    speech += [(max(0.0, w["start"] - 0.08), min(dur, w["end"] + 0.08)) for w in (words or [])]
    if not speech:
        return None
    speech.sort()
    min_gap = max(0.2, min_pause - 2 * pad)  # padding already eats into each pause
    merged = [list(speech[0])]
    for a, b in speech[1:]:
        if a - merged[-1][1] < min_gap:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    segs = [(round(a, 3), round(min(b, dur), 3)) for a, b in merged if b - a > 0.05]
    removed = dur - sum(b - a for a, b in segs)
    if removed < 0.3:
        return None
    return segs


def remap(t: float, segs) -> float:
    """Where time t (original clip timeline) lands after the pauses are cut."""
    if not segs:
        return t
    out = 0.0
    for a, b in segs:
        if t < a:  # t was inside a removed pause: snap to the next kept bit
            return out
        if t <= b:
            return out + (t - a)
        out += b - a
    return out


def remap_words(words, segs):
    if not segs:
        return words
    moved = []
    for w in words:
        s, e = remap(w["start"], segs), remap(w["end"], segs)
        if e - s > 0.02:
            moved.append({**w, "start": s, "end": e})
    return moved
