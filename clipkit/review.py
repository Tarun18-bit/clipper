"""Writes clips/index.html: a page to watch every clip and copy its upload command."""
import html
import json
from pathlib import Path


def write(clips_dir: Path, title: str, clips: list[dict]):
    cards = []
    for c in clips:
        name = c["file"]
        cmd = f'python upload.py "{(clips_dir / name).resolve()}"'
        extra = ""
        if c.get("removed"):
            extra += f" · {c['removed']:.1f}s of pauses cut"
        if c.get("music"):
            mood = f"{c['mood']}: " if c.get("mood") else ""
            extra += f" · ♪ {html.escape(mood + c['music'])}"
        cards.append(f"""
<div class="card">
  <video src="{html.escape(name)}" controls preload="metadata"></video>
  <div class="meta">
    <div class="score">{c['score']}</div>
    <h3>{html.escape(c['title'])}</h3>
    <p class="hook">“{html.escape(c['hook'])}”</p>
    <p>{html.escape(c['reason'])}</p>
    <p class="small">{c['start']:.1f}s → {c['end']:.1f}s · {c['end'] - c['start'] - c.get('removed', 0):.0f}s · {c['mode']}{extra}</p>
    <code onclick="navigator.clipboard.writeText(this.innerText)" title="click to copy">{html.escape(cmd)}</code>
  </div>
</div>""")
    page = f"""<!doctype html><html><head><meta charset="utf-8">
<title>Clips: {html.escape(title)}</title>
<style>
body{{background:#0d0d0f;color:#eee;font:15px/1.45 system-ui,sans-serif;margin:0;padding:32px}}
h1{{font-size:20px;font-weight:600;margin:0 0 24px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:24px}}
.card{{background:#18181c;border-radius:14px;overflow:hidden}}
video{{width:100%;aspect-ratio:9/16;background:#000;display:block}}
.meta{{padding:14px 16px 18px;position:relative}}
.score{{position:absolute;right:14px;top:14px;background:#ffd400;color:#000;font-weight:700;border-radius:8px;padding:2px 8px}}
h3{{margin:0 48px 6px 0;font-size:16px}}
.hook{{color:#ffd400;margin:0 0 8px}} p{{margin:0 0 8px}} .small{{color:#888;font-size:13px}}
code{{display:block;background:#000;padding:8px;border-radius:6px;font-size:11px;cursor:pointer;word-break:break-all;color:#9cf}}
</style></head><body>
<h1>{html.escape(title)} · {len(clips)} clips</h1>
<div class="grid">{''.join(cards)}</div></body></html>"""
    (clips_dir / "index.html").write_text(page, encoding="utf-8")
    (clips_dir / "clips.json").write_text(json.dumps(clips, ensure_ascii=False, indent=2), encoding="utf-8")
