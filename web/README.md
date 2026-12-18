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

To start the API and a free Cloudflare quick tunnel together:

```powershell
.\start-web.ps1
```

It prints the public URL; open
`web.html?api=https://that-url` once and the page remembers it.

## Deploy

Any host that can run a Python web service works (Render, Fly.io, Railway,
a VPS…). Use:

- Build: `pip install -r requirements-web.txt`
- Start: `uvicorn web.server:app --host 0.0.0.0 --port $PORT`

Then point the website at it - either edit `API_BASE` in `docs/web.html` or
open the page with `?api=https://your-service.example.com`.

## How it works

Two API flavours, both backed by the same engine:

- `POST /api/clean` - **one request, no state**: uploads a PDF and returns the
  preview images plus the cleaned PDF (base64) in the JSON response. This is
  the one the web page uses, and the only one that can run on serverless hosts
  (Vercel, Cloudflare-style runtimes) because nothing has to survive between
  requests. Keep the input small there: serverless response limits are around
  4.5 MB.
- `POST /api/jobs` - the job API: returns a job id, then
  `GET /api/jobs/{id}` reports `analysing → cleaning (page x/y) → rendering →
  done` (or `error`), `GET /api/jobs/{id}/preview` returns the first pages as
  before/after PNGs and `GET /api/jobs/{id}/download` returns the cleaned PDF.
  Better for a normal container host (Render, Fly.io, Railway, VPS) with big
  files.

Uploads are written to a temp folder, cleaned with the same structural engine
as the desktop app, and deleted after 30 minutes (or immediately for
`/api/clean`). Nothing is stored permanently, and the original file is never
modified.

The API only exposes the default removal options and no OCR; the desktop app
has the full settings.
