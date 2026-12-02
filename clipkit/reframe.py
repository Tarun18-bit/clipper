"""Stage 4: decide where the 9:16 window sits in every frame.

Faces are detected a few times per second, the chosen subject is followed with a
dead-zone (so the frame stays still while someone talks) and the camera jumps
instantly on hard scene cuts instead of sliding across them. Clips with no faces
(gameplay, screen recordings, b-roll) fall back to the "fit" layout: the full
frame centred over a blurred, zoomed copy of itself.
"""
import urllib.request
from pathlib import Path

import cv2
import numpy as np

YUNET_URL = ("https://media.githubusercontent.com/media/opencv/opencv_zoo/main/"
             "models/face_detection_yunet/face_detection_yunet_2023mar.onnx")
DETECT_WIDTH = 640
SAMPLES_PER_SEC = 6


class FaceFinder:
    def __init__(self, models_dir: Path):
        self.yunet = None
        model = models_dir / "face_detection_yunet_2023mar.onnx"
        try:
            if not model.exists():
                models_dir.mkdir(parents=True, exist_ok=True)
                print("  downloading face detector model (one time)")
                urllib.request.urlretrieve(YUNET_URL, model)
            self.yunet = cv2.FaceDetectorYN.create(str(model), "", (320, 320), 0.6, 0.3, 5000)
        except Exception as e:
            print(f"  YuNet unavailable ({e}); using OpenCV Haar cascade instead")
            self.haar = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")

    def find(self, frame) -> list[tuple[float, float, float, float]]:
        """Return faces as (cx, cy, w, h) in the given frame's pixels."""
        h, w = frame.shape[:2]
        if self.yunet is not None:
            self.yunet.setInputSize((w, h))
            _, faces = self.yunet.detect(frame)
            if faces is None:
                return []
            return [(f[0] + f[2] / 2, f[1] + f[3] / 2, f[2], f[3]) for f in faces]
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        found = self.haar.detectMultiScale(gray, 1.1, 5, minSize=(w // 25, w // 25))
        return [(x + fw / 2, y + fh / 2, fw, fh) for (x, y, fw, fh) in found]


def _hist(frame):
    hsv = cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [32, 32], [0, 180, 0, 256])
    return cv2.normalize(hist, hist).flatten()


def analyze(clip_path: Path, finder: FaceFinder) -> dict:
    cap = cv2.VideoCapture(str(clip_path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    step = max(1, round(fps / SAMPLES_PER_SEC))
    scale = DETECT_WIDTH / W if W > DETECT_WIDTH else 1.0
    crop_w = min(W, int(round(H * 9 / 16)))

    samples, prev_hist, prev_x = [], None, None
    i = 0
    while True:
        ok = cap.grab()
        if not ok:
            break
        if i % step == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            small = cv2.resize(frame, None, fx=scale, fy=scale) if scale != 1.0 else frame
            faces = [(cx / scale, cy / scale, fw / scale, fh / scale)
                     for cx, cy, fw, fh in finder.find(small)]
            hist = _hist(small)
            cut = prev_hist is not None and cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL) < 0.6
            prev_hist = hist
            if cut:
                prev_x = None
            target = _choose_target(faces, prev_x, crop_w)
            x, y = target if target else (None, None)
            if x is not None:
                prev_x = x
            samples.append({"frame": i, "x": x, "y": y, "cut": cut})
        i += 1
    cap.release()
    n_frames = i
    face_ratio = sum(s["x"] is not None for s in samples) / max(1, len(samples))
    return {"fps": fps, "W": W, "H": H, "crop_w": crop_w, "n_frames": n_frames,
            "samples": samples, "face_ratio": face_ratio}


def _choose_target(faces, prev_x, crop_w):
    """Return (x, y) of who to frame, or None."""
    if not faces:
        return None
    # drop tiny background faces
    biggest = max(f[2] * f[3] for f in faces)
    faces = [f for f in faces if f[2] * f[3] >= biggest * 0.25]
    xs = [f[0] for f in faces]
    # everyone fits in the vertical frame -> frame the group
    if max(xs) - min(xs) + max(f[2] for f in faces) <= crop_w * 0.9:
        return (min(xs) + max(xs)) / 2, sum(f[1] for f in faces) / len(faces)
    # otherwise stick with the current subject unless someone is much more prominent
    if prev_x is not None:
        near = [f for f in faces if abs(f[0] - prev_x) < crop_w * 0.5
                and f[2] * f[3] >= biggest * 0.6]
        if near:
            f = min(near, key=lambda f: abs(f[0] - prev_x))
            return f[0], f[1]
    f = max(faces, key=lambda f: f[2] * f[3])
    return f[0], f[1]


def camera_path(a: dict) -> np.ndarray:
    """Per-frame left edge of the crop window."""
    W, crop_w, samples = a["W"], a["crop_w"], a["samples"]
    n = a["n_frames"]
    if not samples:
        return np.full(n, (W - crop_w) / 2)

    # split into scenes at hard cuts
    scenes, cur = [], []
    for s in samples:
        if s["cut"] and cur:
            scenes.append(cur)
            cur = []
        cur.append(s)
    scenes.append(cur)

    deadzone = crop_w * 0.12
    keys_f, keys_x = [], []
    last_known = W / 2
    for scene in scenes:
        xs = [s["x"] for s in scene]
        known = [x for x in xs if x is not None]
        fill = known[0] if known else last_known
        filled = []
        for x in xs:  # hold the last position through missed detections
            fill = x if x is not None else fill
            filled.append(fill)
        if len(filled) >= 5:  # remove single-sample detection blips
            filled = [float(np.median(filled[max(0, k - 2):k + 3])) for k in range(len(filled))]
        cam = filled[0]
        for s, tgt in zip(scene, filled):
            diff = tgt - cam
            if abs(diff) > deadzone:
                cam += diff * 0.3
            keys_f.append(s["frame"])
            keys_x.append(cam)
        last_known = cam
        # mark scene boundary so interpolation doesn't glide across the cut
        keys_f.append(scene[-1]["frame"] + 0.999)
        keys_x.append(cam)

    centers = np.interp(np.arange(n), keys_f, keys_x)
    left = np.clip(centers - crop_w / 2, 0, W - crop_w)
    return left


def face_height_path(a: dict) -> np.ndarray:
    """Per-frame vertical position of the subject's face (for zoom framing)."""
    n, H, samples = a["n_frames"], a["H"], a["samples"]
    default = H * 0.40
    if not samples:
        return np.full(n, default)
    fill = next((s["y"] for s in samples if s.get("y") is not None), default)
    smooth, cur = [], None
    for s in samples:
        if s["cut"]:
            cur = None  # new shot: jump straight to the new position
        y = s.get("y")
        fill = y if y is not None else fill
        cur = fill if cur is None else cur + (fill - cur) * 0.15
        smooth.append(cur)
    return np.interp(np.arange(n), [s["frame"] for s in samples], smooth)


def plan(clip_path: Path, finder: FaceFinder, mode: str = "auto") -> dict:
    a = analyze(clip_path, finder)
    vertical_source = a["H"] > a["W"]
    if mode == "auto":
        mode = "fit" if vertical_source or a["face_ratio"] < 0.25 else "track"
    if mode == "track":
        left = camera_path(a)
    elif mode == "center":
        left = np.full(a["n_frames"], (a["W"] - a["crop_w"]) / 2)
    else:
        left = None
    cy = face_height_path(a) if mode == "track" else np.full(max(1, a["n_frames"]), a["H"] * 0.42)
    return {"mode": mode, "left": left, "cy": cy,
            **{k: a[k] for k in ("fps", "W", "H", "crop_w", "face_ratio", "n_frames")}}
