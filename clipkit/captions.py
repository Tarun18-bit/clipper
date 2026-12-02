"""Stage 5: word-by-word highlighted captions (ASS for burn-in, SRT for Premiere)."""
from pathlib import Path

COLORS = {  # ASS colours are &HBBGGRR&
    "yellow": "&H00FFFF&", "green": "&H00FF66&", "cyan": "&HFFFF00&",
    "pink": "&HB469FF&", "orange": "&H0099FF&", "white": "&HFFFFFF&",
}

ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,7,3,2,70,70,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def clip_words(transcript: dict, start: float, end: float) -> list[dict]:
    out = []
    for s in transcript["segments"]:
        for w in s.get("words", []):
            if w["start"] >= start - 0.05 and w["end"] <= end + 0.05:
                text = w["word"].strip()
                if text:
                    out.append({"start": max(0.0, w["start"] - start),
                                "end": max(0.0, w["end"] - start), "word": text})
    return out


def chunk(words, max_words=3, max_chars=16, max_gap=0.6):
    chunks, cur = [], []
    for w in words:
        if cur:
            joined = " ".join(x["word"] for x in cur + [w])
            if (len(cur) >= max_words or len(joined) > max_chars
                    or w["start"] - cur[-1]["end"] > max_gap
                    or cur[-1]["word"][-1] in ".?!,"):
                chunks.append(cur)
                cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


def _ts(t: float, sep=".") -> str:
    h, rem = divmod(max(t, 0), 3600)
    m, s = divmod(rem, 60)
    if sep == ".":  # ASS: h:mm:ss.cc
        return f"{int(h)}:{int(m):02d}:{s:05.2f}"
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int(round((s % 1) * 1000)):03d}"


def _clean(text: str, upper: bool) -> str:
    text = text.replace("{", "(").replace("}", ")").replace("\\", "/")
    return text.upper() if upper else text


def write(words, ass_path: Path, srt_path: Path, color="yellow", font="Arial Black",
          size=84, margin_v=480, upper=True):
    hl = COLORS.get(color, color)
    chunks = chunk(words)
    lines = [ASS_HEADER.format(font=font, size=size, margin_v=margin_v)]
    srt = []
    for ci, ch in enumerate(chunks):
        nxt = chunks[ci + 1][0]["start"] if ci + 1 < len(chunks) else None
        chunk_end = ch[-1]["end"]
        if nxt is not None and nxt - chunk_end < 0.35:  # no flicker between chunks
            chunk_end = nxt
        for wi, w in enumerate(ch):
            t0 = w["start"] if wi else ch[0]["start"]
            t1 = ch[wi + 1]["start"] if wi + 1 < len(ch) else chunk_end
            if t1 <= t0:
                continue
            parts = []
            for k, x in enumerate(ch):
                word = _clean(x["word"], upper)
                if k == wi:
                    parts.append(r"{\c" + hl + r"\fscx108\fscy108}" + word + r"{\r}")
                else:
                    parts.append(word)
            lines.append(f"Dialogue: 0,{_ts(t0)},{_ts(t1)},Cap,,0,0,0,,{' '.join(parts)}")
        srt.append(f"{ci + 1}\n{_ts(ch[0]['start'], ',')} --> {_ts(chunk_end, ',')}\n"
                   f"{' '.join(x['word'] for x in ch)}\n")
    ass_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    srt_path.write_text("\n".join(srt), encoding="utf-8")
