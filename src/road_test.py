"""Mark road tests within the continuous, crash-safe logger CSV."""

from datetime import datetime
from pathlib import Path
from threading import Lock
import time


class RoadTest:
    def __init__(self, reader, config):
        self.reader = reader
        self.config = config
        self.lock = Lock()
        self.source = None
        self.start = None
        self.offset = 0
        self.saved = {}

    def status(self):
        with self.lock:
            return {"active": self.start is not None, "started": self.start,
                    "files": [p.name for p in self.saved.values()]}

    def begin(self):
        with self.lock, self.reader.lock:
            if self.start is not None:
                raise ValueError("Un essai est déjà en cours.")
            self.reader.refresh()
            status = self.reader.state_file() or {}
            if (status.get("state") != "logging" or not self.reader.times
                    or time.time() - self.reader.times[-1] > 10):
                raise ValueError("En attente de mesures récentes.")
            self.source = self.reader.path
            self.offset = self.reader.offset - len(self.reader.partial)
            self.start = time.time()

    def finish(self):
        with self.lock:
            if self.start is None:
                raise ValueError("Aucun essai en cours.")
            # Capture the boundary first. The logger can keep appending while
            # the offline report is built, even if the browser is closed.
            with self.source.open("rb") as stream:
                header = stream.readline()
                stream.seek(self.offset)
                rows = stream.read()
            rows = rows[:rows.rfind(b"\n") + 1]
            if not rows:
                raise ValueError("Attendez la première mesure de l’essai.")
            folder = self.source.parent / "road-tests"
            folder.mkdir(exist_ok=True)
            stem = datetime.fromtimestamp(self.start).strftime("essai_%Y%m%d_%H%M%S_%f")
            path = folder / (stem + ".csv")
            with path.open("xb") as out:
                out.write(header)
                out.write(rows)
            self.start = None
            self.saved = {"csv": path}
            from analyze import build_report
            from report import build_html
            summary = folder / (stem + "_summary.md")
            summary.write_text(build_report(path, self.config), encoding="utf-8")
            report = folder / (stem + "_report.html")
            report.write_text(build_html(path, self.config, source_note="Road test · live OBD data"), encoding="utf-8")
            self.saved.update(summary=summary, report=report)

    def download(self, key: str) -> Path | None:
        with self.lock:
            return self.saved.get(key)
