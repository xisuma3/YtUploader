# yt_auto_post

Watches a local `uploads/` folder and uploads any new video file to your YouTube
channel via the YouTube Data API v3. Uploads are **unlisted** by default; on
success the source file (and its sidecar JSON, if any) is moved to
`uploads/uploaded/`.

## One-time setup

1. In [Google Cloud Console](https://console.cloud.google.com/), create a
   project and enable **YouTube Data API v3**.
2. Configure the **OAuth consent screen** (External). Add your Google account as
   a Test User.
3. Create an **OAuth client ID** of type **Desktop app**, download the JSON, and
   save it next to the script as `client_secrets.json`.
4. Install dependencies:
   ```powershell
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

## Run

```powershell
python upload_watcher.py
```

The first run opens a browser for OAuth consent and writes `token.json`. After
that, drop video files into `uploads/` and they'll upload automatically.

## Per-video metadata (optional)

For `clip.mp4`, place a sidecar `clip.json` next to it:

```json
{
  "title": "My Awesome Clip",
  "description": "Recorded today.\nMore at example.com",
  "tags": ["gaming", "highlights"],
  "categoryId": "20"
}
```

Missing keys fall back to defaults (`title` = filename stem, empty description /
tags, `categoryId` = `22` "People & Blogs").

Supported extensions: `.mp4`, `.mov`, `.mkv`, `.avi`, `.webm`, `.m4v`.

## Caveats

- **API quota**: default is 10,000 units/day; one upload costs ~1,600 units →
  roughly **6 uploads/day**. Request a quota increase if you need more.
- **OAuth Testing mode**: while the consent screen is unpublished, refresh
  tokens expire after 7 days. Publish the app or expect to re-auth weekly.
- **Multiple channels**: pick the right channel during the OAuth consent flow
  on first run — that's where uploads will go.
- **Failures**: if an upload fails, the file is left in `uploads/` and skipped
  for the rest of the session. Restart the watcher to retry.
