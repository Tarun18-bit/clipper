"""Stage 6: cut, reframe to 1080x1920, burn captions, encode."""
import subprocess
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

OUT_W, OUT_H = 1080, 1920


def _ff(args, **kw):
    return subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], **kw)


@lru_cache(maxsize=1)
def video_encoder() -> list[str]:
    """Use the NVIDIA hardware encoder when it actually works, else x264."""
    test = _ff(["-f", "lavfi", "-i", "color=s=256x256:d=0.2", "-c:v", "h264_nvenc",
                "-f", "null", "-"], capture_output=True)
    if test.returncode == 0:
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19",
                "-b:v", "0", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p"]


def duration(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def cut(source: Path, start: float, end: float, out: Path, segments=None):
    """Frame-accurate horizontal cut (also handy to drop straight into Premiere).
    With segments, only those parts are kept and joined (pauses removed)."""
    args = ["-ss", f"{start:.3f}", "-i", str(source), "-t", f"{end - start:.3f}"]
    if segments:
        parts, labels = [], []
        for i, (a, b) in enumerate(segments):
            fade = min(0.012, (b - a) / 4)  # tiny fades stop clicks at each jump cut
            parts.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[v{i}]")
            parts.append(f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,"
                         f"afade=t=in:d={fade:.3f},afade=t=out:st={b - a - fade:.3f}:d={fade:.3f}[a{i}]")
            labels.append(f"[v{i}][a{i}]")
        parts.append(f"{''.join(labels)}concat=n={len(segments)}:v=1:a=1[v][a]")
        args += ["-filter_complex", ";".join(parts), "-map", "[v]", "-map", "[a]"]
    r = _ff([*args, *video_encoder(), "-c:a", "aac", "-b:a", "192k",
             "-movflags", "+faststart", str(out)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg cut failed: {r.stderr[-800:]}")


def _fit_frame(frame):
    """Whole frame centred over a blurred, zoomed copy of itself."""
    h, w = frame.shape[:2]
    cover = max(OUT_W / w, OUT_H / h)
    bg = cv2.resize(frame, (int(w * cover / 4) + 1, int(h * cover / 4) + 1))
    bg = cv2.GaussianBlur(bg, (0, 0), 12)
    bg = cv2.resize(bg, (int(w * cover) + 1, int(h * cover) + 1))
    y0, x0 = (bg.shape[0] - OUT_H) // 2, (bg.shape[1] - OUT_W) // 2
    canvas = (bg[y0:y0 + OUT_H, x0:x0 + OUT_W] * 0.55).astype(np.uint8)
    fit = min(OUT_W / w, OUT_H / h)
    fw, fh = int(w * fit) // 2 * 2, int(h * fit) // 2 * 2
    fg = cv2.resize(frame, (fw, fh), interpolation=cv2.INTER_AREA if fit < 1 else cv2.INTER_LANCZOS4)
    oy, ox = (OUT_H - fh) // 2, (OUT_W - fw) // 2
    canvas[oy:oy + fh, ox:ox + fw] = fg
    return canvas


def vertical(cut_path: Path, plan: dict, out: Path, ass_name: str | None,
             music: Path | None = None, music_volume: float = 0.15,
             zooms=None, sfx: Path | None = None):
    """Render the 9:16 version. Runs ffmpeg inside the output folder so the
    captions path needs no escaping (Windows drive letters break the ass filter).
    zooms: [(time, scale)] punch-ins, framed on the speaker's face.
    music: looped/trimmed to fit, faded in and out, ducked under the voice.
    sfx: a WAV of sound effects laid over everything."""
    from fractions import Fraction
    from clipkit.edit import zoom_at

    cap = cv2.VideoCapture(str(cut_path))
    fps = plan["fps"]
    crop_w, W, H, left = plan["crop_w"], plan["W"], plan["H"], plan["left"]
    cy = plan.get("cy")

    rate = Fraction(fps).limit_denominator(1001)  # 23.976 -> 24000/1001, not an odd fraction
    inputs = ["-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{OUT_W}x{OUT_H}", "-r", str(rate),
              "-i", "-", "-i", str(cut_path.resolve())]
    graph = [f"[0:v]ass={ass_name}[vout]" if ass_name else "[0:v]null[vout]"]
    if music or sfx:
        # Level the voice (and music) to a standard loudness first, so the balance
        # is the same whatever track or sound effects are used.
        norm = "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000"
        voice = f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,{norm}"
        mix = ["[voice]"]
        n_in = 2
        if music:
            d = duration(cut_path)
            inputs += ["-stream_loop", "-1", "-i", str(Path(music).resolve())]
            graph += [
                voice + ",asplit=2[voice][key]",
                f"[{n_in}:a]aformat=sample_rates=48000:channel_layouts=stereo,{norm},atrim=duration={d:.3f},"
                f"volume={music_volume:.3f},afade=t=in:d=0.8,"
                f"afade=t=out:st={max(0.0, d - 1.5):.3f}:d=1.5[bed]",
                "[bed][key]sidechaincompress=threshold=0.05:ratio=3:attack=30:release=600[duck]",
            ]
            mix.append("[duck]")
            n_in += 1
        else:
            graph.append(voice + "[voice]")
        if sfx:
            inputs += ["-i", str(Path(sfx).resolve())]
            graph.append(f"[{n_in}:a]aformat=sample_rates=48000:channel_layouts=stereo[fx]")
            mix.append("[fx]")
        graph.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0,"
                     "alimiter=limit=0.95[aout]")
        amap = ["-map", "[aout]"]
    else:
        amap = ["-map", "1:a?"]
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs,
           "-filter_complex", ";".join(graph), "-map", "[vout]", *amap, *video_encoder(),
           "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", out.name]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, cwd=out.parent)

    i = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            z = zoom_at(zooms, i / fps) if zooms else 1.0
            if plan["mode"] == "fit":
                img = _fit_frame(frame)
                if z > 1.001:  # punch into the middle of the layout
                    w, h = int(OUT_W / z) // 2 * 2, int(OUT_H / z) // 2 * 2
                    x0, y0 = (OUT_W - w) // 2, (OUT_H - h) // 2
                    img = cv2.resize(img[y0:y0 + h, x0:x0 + w], (OUT_W, OUT_H),
                                     interpolation=cv2.INTER_LANCZOS4)
            else:
                k = min(i, len(left) - 1)
                if z > 1.001:  # punch in, keeping the face in the upper part of the frame
                    w, h = int(crop_w / z), int(H / z)
                    cx = left[k] + crop_w / 2
                    fy = cy[min(i, len(cy) - 1)] if cy is not None else H * 0.42
                    x0 = int(min(max(cx - w / 2, 0), W - w))
                    y0 = int(min(max(fy - h * 0.40, 0), H - h))
                    img = cv2.resize(frame[y0:y0 + h, x0:x0 + w], (OUT_W, OUT_H),
                                     interpolation=cv2.INTER_LANCZOS4)
                else:
                    x = int(round(left[k]))
                    img = cv2.resize(frame[0:H, x:x + crop_w], (OUT_W, OUT_H),
                                     interpolation=cv2.INTER_LANCZOS4)
            proc.stdin.write(img.tobytes())
            i += 1
        proc.stdin.close()
    except BrokenPipeError:
        pass
    err = proc.stderr.read().decode(errors="ignore")
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg render failed: {err[-800:]}")
    cap.release()
