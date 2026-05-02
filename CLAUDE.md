# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

`yt_auto_post` — watches `uploads/` and auto-uploads new video files to YouTube
(unlisted, via YouTube Data API v3). Successful uploads are moved to
`uploads/uploaded/`.

## Commands

```powershell
# setup
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# run (long-running watcher; Ctrl+C to stop)
python upload_watcher.py
```

There is no test suite. Manual verification involves dropping files into
`uploads/` and confirming they appear on the channel + move to
`uploads/uploaded/`.

## Architecture

Two modules:

- **`youtube_uploader.py`** — pure API layer.
  - `get_authenticated_service()` runs the OAuth installed-app flow (scope:
    `youtube.upload`), caches `token.json`, returns a discovery `Resource`.
  - `load_metadata(video_path)` reads optional sidecar `<stem>.json`
    (`title`/`description`/`tags`/`categoryId`), falling back to filename stem +
    defaults. Bad JSON is logged and ignored — never fatal.
  - `upload_video(youtube, path, metadata)` performs a resumable chunked upload
    (`MediaFileUpload(..., resumable=True)`) and retries 429/5xx with
    exponential backoff up to `MAX_RETRIES`. Returns the new video ID.

- **`upload_watcher.py`** — orchestration.
  - `main()` authenticates, sweeps any pre-existing files in `uploads/` (so
    files dropped while the script was off still get uploaded on next start),
    starts a single uploader thread + a `watchdog.Observer` (non-recursive on
    `uploads/`).
  - `VideoEventHandler` filters `on_created` / `on_moved` events to direct
    children of `WATCH_DIR` whose extension is in `VIDEO_EXTS`, then enqueues
    them.
  - `worker()` consumes the queue serially. Critical: it calls
    `wait_for_stable()` first — polls `stat().st_size` until unchanged for
    `STABILITY_SECONDS` AND the file is openable. This is why the watcher
    doesn't race with in-progress copies / renders, especially on Windows where
    a writer can hold an exclusive handle.
  - On unrecoverable error the file is **left in place** (not moved) so it can
    retry on next restart, but its resolved path is added to
    `failed_this_session` so re-trigger events from watchdog don't hot-loop.

### Key design constraints

- **Single uploader thread** — YouTube's default daily quota (~10k units;
  ~1,600/upload → ~6/day) makes parallelism pointless and serializing avoids
  thread-safety questions about the `googleapiclient` `Resource`.
- **Move, don't delete** — successful uploads move both the video and its
  sidecar to `uploads/uploaded/` (collision suffix: `_<videoId>`). The sweep on
  startup relies on this: anything still in `uploads/` is considered pending.
- **Secrets stay local** — `.gitignore` excludes `client_secrets.json`,
  `token.json`, and the entire `uploads/` tree. Don't commit them.

## Things to know when editing

- Privacy default is `"unlisted"` (`PRIVACY_STATUS` in `youtube_uploader.py`).
  Changing it to `"public"` removes the safety buffer the user explicitly chose.
- `STABILITY_SECONDS` (default 5) is the main knob for tuning the
  copy-in-progress race. Don't drop it below ~2 without testing on Windows.
- The OAuth scope is upload-only (`youtube.upload`). Listing/editing existing
  videos requires `youtube.force-ssl` — re-auth would be needed.
