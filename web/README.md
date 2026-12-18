# Markgo web version

A tiny API around the same cleaning engine, plus the guided page in
`docs/web.html`.

## Run locally

```powershell
pip install -r requirements-web.txt
uvicorn web.server:app --port 8000
```

Open `docs/web.html` in a browser (or serve `docs/` with
`python -m http.server 8081`). On localhost the page talks to
`http://127.0.0.1:8000` automatically.

## Deploy

Any host that can run a Python web service works (Render, Fly.io, Railway,
a VPS…). Use:

- Build: `pip install -r requirements-web.txt`
- Start: `uvicorn web.server:app --host 0.0.0.0 --port $PORT`

Then point the website at it - either edit `API_BASE` in `docs/web.html` or
open the page with `?api=https://your-service.example.com`.

## How it works

- `POST /api/jobs` accepts one PDF (30 MB limit) and returns a job id.
- `GET /api/jobs/{id}` reports `analysing → cleaning (page x/y) → rendering →
  done` (or `error`).
- `GET /api/jobs/{id}/preview` returns the first pages as before/after PNGs.
- `GET /api/jobs/{id}/download` returns the cleaned PDF.

Uploads are written to a temp folder, cleaned with the same structural engine
as the desktop app, and deleted after 30 minutes (or when the temp folder is
cleared). Nothing is stored permanently, and the original file is never
modified.

The API only exposes the default removal options and no OCR; the desktop app
has the full settings.
