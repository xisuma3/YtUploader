"""Watch the uploads/ folder and upload new video files to YouTube."""

from __future__ import annotations

import logging
import queue
import shutil
import threading
import time
from pathlib import Path

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from youtube_uploader import get_authenticated_service, load_metadata, upload_video

WATCH_DIR = Path("uploads")
UPLOADED_DIR = WATCH_DIR / "uploaded"
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
STABILITY_SECONDS = 5
STABILITY_TIMEOUT_SECONDS = 30 * 60

log = logging.getLogger(__name__)


def is_watched_video(path: Path) -> bool:
    return (
        path.suffix.lower() in VIDEO_EXTS
        and path.is_file()
        and path.parent.resolve() == WATCH_DIR.resolve()
    )


def wait_for_stable(path: Path) -> bool:
    """Block until the file's size stops changing and it can be opened for read.

    Returns False if the file disappears or never settles within the timeout.
    """
    last_size = -1
    stable_for = 0
    waited = 0
    while waited < STABILITY_TIMEOUT_SECONDS:
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            log.warning("File disappeared while waiting for stability: %s", path)
            return False
        if size == last_size and size > 0:
            stable_for += 1
            if stable_for >= STABILITY_SECONDS:
                try:
                    with path.open("rb"):
                        return True
                except OSError as exc:
                    # Another process still has an exclusive handle (common on Windows
                    # while a renderer / copy is finishing). Reset and keep polling.
                    log.debug("File %s not yet readable (%s); waiting more.", path, exc)
                    stable_for = 0
        else:
            stable_for = 0
            last_size = size
        time.sleep(1)
        waited += 1
    log.warning("Gave up waiting for %s to stabilize after %ds", path, STABILITY_TIMEOUT_SECONDS)
    return False


def move_to_uploaded(video_path: Path, video_id: str) -> None:
    UPLOADED_DIR.mkdir(parents=True, exist_ok=True)

    def _dest(src: Path) -> Path:
        candidate = UPLOADED_DIR / src.name
        if candidate.exists():
            candidate = UPLOADED_DIR / f"{src.stem}_{video_id}{src.suffix}"
        return candidate

    shutil.move(str(video_path), str(_dest(video_path)))
    sidecar = video_path.with_suffix(".json")
    if sidecar.exists():
        shutil.move(str(sidecar), str(_dest(sidecar)))


class VideoEventHandler(FileSystemEventHandler):
    def __init__(self, work_queue: "queue.Queue[Path]") -> None:
        self.work_queue = work_queue

    def _enqueue(self, raw_path: str) -> None:
        path = Path(raw_path)
        if is_watched_video(path):
            log.info("Detected new video: %s", path.name)
            self.work_queue.put(path)

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._enqueue(event.src_path)

    def on_moved(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._enqueue(event.dest_path)


def worker(work_queue: "queue.Queue[Path]", youtube, stop_event: threading.Event) -> None:
    failed_this_session: set[Path] = set()
    while not stop_event.is_set():
        try:
            video_path = work_queue.get(timeout=1)
        except queue.Empty:
            continue
        try:
            if video_path.resolve() in failed_this_session:
                log.debug("Skipping previously-failed file %s", video_path)
                continue
            if not video_path.exists():
                continue
            if not wait_for_stable(video_path):
                continue
            metadata = load_metadata(video_path)
            video_id = upload_video(youtube, video_path, metadata)
            move_to_uploaded(video_path, video_id)
        except Exception:
            log.exception("Failed to upload %s; leaving file in place.", video_path)
            failed_this_session.add(video_path.resolve())
        finally:
            work_queue.task_done()


def sweep_existing(work_queue: "queue.Queue[Path]") -> None:
    for entry in WATCH_DIR.iterdir():
        if entry.is_file() and entry.suffix.lower() in VIDEO_EXTS:
            log.info("Found existing video on startup: %s", entry.name)
            work_queue.put(entry)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler("upload_watcher.log", encoding="utf-8"),
        ],
    )

    WATCH_DIR.mkdir(parents=True, exist_ok=True)
    UPLOADED_DIR.mkdir(parents=True, exist_ok=True)

    log.info("Authenticating with YouTube...")
    youtube = get_authenticated_service()

    work_queue: "queue.Queue[Path]" = queue.Queue()
    stop_event = threading.Event()

    sweep_existing(work_queue)

    worker_thread = threading.Thread(
        target=worker,
        args=(work_queue, youtube, stop_event),
        name="uploader",
        daemon=True,
    )
    worker_thread.start()

    handler = VideoEventHandler(work_queue)
    observer = Observer()
    observer.schedule(handler, str(WATCH_DIR), recursive=False)
    observer.start()

    log.info("Watching %s (drop video files here). Ctrl+C to stop.", WATCH_DIR.resolve())
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        log.info("Shutdown requested; finishing in-flight upload before exit.")
    finally:
        observer.stop()
        observer.join()
        stop_event.set()
        worker_thread.join(timeout=60)
        log.info("Goodbye.")


if __name__ == "__main__":
    main()
