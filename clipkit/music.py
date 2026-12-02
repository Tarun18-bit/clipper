"""Background music: tracks live in the music folder, optionally sorted into
mood subfolders (music/phonk, music/emotional, ...). Each clip gets a track from
the folder matching the mood the AI tagged it with, rotating so clips don't repeat."""
import random
from pathlib import Path

AUDIO = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}


class Playlist:
    def __init__(self, folder: Path):
        self.by_mood: dict[str, list[Path]] = {}
        if folder.is_dir():
            for p in sorted(folder.rglob("*")):
                if p.suffix.lower() in AUDIO:
                    mood = p.parent.name.lower() if p.parent != folder else ""
                    self.by_mood.setdefault(mood, []).append(p)
        self.tracks = [t for ts in self.by_mood.values() for t in ts]
        self._queues: dict[str, list[Path]] = {}

    def __bool__(self):
        return bool(self.tracks)

    def next(self, mood: str | None = None) -> Path | None:
        if not self.tracks:
            return None
        key = (mood or "").lower()
        pool = self.by_mood.get(key) or self.tracks  # no folder for this mood: use anything
        key = key if key in self.by_mood else "*"
        q = self._queues.get(key)
        if not q:  # shuffle, use each once, then reshuffle
            q = pool[:]
            random.shuffle(q)
            self._queues[key] = q
        return q.pop()
