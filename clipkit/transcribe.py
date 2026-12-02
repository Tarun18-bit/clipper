"""Stage 2: speech-to-text with word-level timestamps (faster-whisper)."""
import json
import os
import sys
from pathlib import Path

# quiet the harmless Hugging Face cache warnings on Windows
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_VERBOSITY", "error")


def _add_cuda_dlls():
    """On Windows, make the pip-installed NVIDIA libraries visible to CTranslate2."""
    if sys.platform != "win32":
        return
    import site
    for base in site.getsitepackages() + [site.getusersitepackages()]:
        nv = Path(base) / "nvidia"
        if nv.is_dir():
            for bin_dir in nv.glob("*/bin"):
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ["PATH"]


def load_audio(path: Path):
    """Decode the soundtrack with FFmpeg (16 kHz mono float32). This avoids
    faster-whisper's own decoder, which breaks with newer PyAV releases."""
    import subprocess
    import numpy as np

    r = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(path), "-vn",
                        "-f", "s16le", "-ac", "1", "-ar", "16000", "-"], capture_output=True)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError(f"Could not read audio: {r.stderr.decode(errors='ignore')[-500:]}")
    return np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768.0


def _run(audio, model_name: str, device: str, compute: str, language):
    from faster_whisper import WhisperModel

    model = WhisperModel(model_name, device=device, compute_type=compute)
    total = len(audio) / 16000
    segments, info = model.transcribe(
        audio,
        language=language,
        word_timestamps=True,
        vad_filter=True,
        beam_size=5,
    )
    out = []
    for s in segments:  # the generator does the real work, so errors surface here
        words = [{"start": round(w.start, 3), "end": round(w.end, 3), "word": w.word}
                 for w in (s.words or [])]
        out.append({"start": round(s.start, 3), "end": round(s.end, 3),
                    "text": s.text.strip(), "words": words})
        print(f"\r  transcribed {s.end/60:5.1f} of {total/60:.1f} min", end="", flush=True)
    print()
    return {"language": info.language, "segments": out}


def transcribe(path: Path, workdir: Path, model_name: str = "large-v3",
               language: str | None = None, device: str = "auto") -> dict:
    cache = workdir / "transcript.json"
    if cache.exists():
        print("  using cached transcript")
        return json.loads(cache.read_text(encoding="utf-8"))

    _add_cuda_dlls()
    audio = load_audio(path)
    attempts = []
    if device in ("auto", "cuda"):
        # int8 weights use about half the graphics memory of float16 with almost no accuracy loss,
        # which keeps large models fast on 4 GB laptop GPUs
        attempts.append((model_name, "cuda", "int8_float16"))
    if device in ("auto", "cpu"):
        # large models are painfully slow on CPU, so drop to a smaller one
        cpu_model = model_name if device == "cpu" else "small"
        attempts.append((cpu_model, "cpu", "int8"))

    last_err = None
    for name, dev, compute in attempts:
        try:
            print(f"  whisper model={name} device={dev}")
            result = _run(audio, name, dev, compute, language)
            cache.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
            return result
        except Exception as e:  # CUDA libraries missing, out of memory, etc.
            last_err = e
            print(f"\n  {dev} transcription failed: {e}")
    raise RuntimeError(f"Transcription failed: {last_err}")
