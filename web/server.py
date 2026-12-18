"""Markgo web API: clean one PDF, preview it and download the result.

Run locally (from the project root):

    uvicorn web.server:app --reload --port 8000

The API is stateless apart from short-lived job folders in the temp directory:
each upload is cleaned in memory-of-disk, served back once and deleted after
30 minutes. Nothing is kept.
"""
from __future__ import annotations

import asyncio
import base64
import io
import shutil
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from pdfcleaner.core.analysis import analyze_pdf
from pdfcleaner.core.engine import clean_pdf
from pdfcleaner.core.models import CleanOptions
from pdfcleaner.core.preview import page_count, render_page

MAX_BYTES = 30 * 1024 * 1024
PREVIEW_PAGES = 5
PREVIEW_WIDTH = 800
SYNC_PAGES = 3          # fewer pages for the one-request endpoint
SYNC_WIDTH = 700
JOB_TTL = 30 * 60

ROOT = Path(tempfile.gettempdir()) / "markgo-web"
JOBS: dict[str, dict] = {}
LOCK = threading.Lock()
EXECUTOR = ThreadPoolExecutor(max_workers=2)

app = FastAPI(title="Markgo Web API", version="0.03")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _png_b64(image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


def _cleanup() -> None:
    now = time.time()
    with LOCK:
        stale = [jid for jid, job in JOBS.items()
                 if now - job["created"] > JOB_TTL]
        for jid in stale:
            job = JOBS.pop(jid)
            shutil.rmtree(job["dir"], ignore_errors=True)


def _public(job: dict) -> dict:
    return {key: job.get(key) for key in
            ("status", "page", "total", "error", "pages", "removed", "name")}


def _run(job_id: str, src: Path) -> None:
    job = JOBS[job_id]
    options = job.get("options") or CleanOptions()
    try:
        job["status"] = "analysing"
        analysis = analyze_pdf(src)
        if analysis.encrypted:
            job.update(status="error",
                       error="Password-protected PDFs are not supported here.")
            return
        if not analysis.ok:
            job.update(status="error",
                       error=analysis.error or "This PDF could not be read.")
            return

        out = src.parent / "cleaned.pdf"

        def progress(page: int, total: int) -> None:
            job["status"] = "cleaning"
            job["page"], job["total"] = page, total

        result = clean_pdf(src, out, options, progress=progress)
        if not result.ok:
            job.update(status="error", error=result.error or "Cleaning failed.")
            return

        job["status"] = "rendering"
        total = min(page_count(src), PREVIEW_PAGES)
        before = [_png_b64(render_page(src, i, max_width=800))
                  for i in range(total)]
        after = [_png_b64(render_page(out, i, max_width=800))
                 for i in range(total)]
        job.update(status="done", output=out, before=before, after=after,
                   pages=result.pages, removed=result.removed_summary())
    except Exception as exc:  # keep the API alive whatever happens
        job.update(status="error", error=str(exc))


async def _read_upload(file: UploadFile) -> tuple[bytes, str]:
    name = (file.filename or "document.pdf").strip()
    if not name.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are supported.")
    data = await file.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "The PDF is too large (30 MB limit).")
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, "That file is not a PDF.")
    return data, Path(name).stem


def _process(src: Path) -> dict:
    """Clean one file and render a small preview (blocking)."""
    analysis = analyze_pdf(src)
    if analysis.encrypted:
        raise ValueError("Password-protected PDFs are not supported here.")
    if not analysis.ok:
        raise ValueError(analysis.error or "This PDF could not be read.")
    out = src.parent / "cleaned.pdf"
    result = clean_pdf(src, out, CleanOptions())
    if not result.ok:
        raise ValueError(result.error or "Cleaning failed.")
    total = min(page_count(src), SYNC_PAGES)
    before = [_png_b64(render_page(src, i, max_width=SYNC_WIDTH))
              for i in range(total)]
    after = [_png_b64(render_page(out, i, max_width=SYNC_WIDTH))
             for i in range(total)]
    return {"output": out, "before": before, "after": after,
            "pages": result.pages, "removed": result.removed_summary()}


@app.post("/api/clean")
async def clean_in_one_request(file: UploadFile = File(...)) -> dict:
    """Stateless variant for serverless hosts: upload in, result out.

    Returns the preview images and the cleaned PDF (base64) in one response,
    so no job state has to survive between requests.
    """
    data, stem = await _read_upload(file)
    job_dir = ROOT / uuid.uuid4().hex
    job_dir.mkdir(parents=True, exist_ok=True)
    src = job_dir / "input.pdf"
    src.write_bytes(data)
    loop = asyncio.get_running_loop()
    try:
        payload = await loop.run_in_executor(EXECUTOR, _process, src)
        output = payload.pop("output")
        payload["pdf"] = base64.b64encode(output.read_bytes()).decode()
        payload["filename"] = f"{stem} Markgo.pdf"
        return payload
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)


@app.post("/api/jobs")
async def create_job(file: UploadFile = File(...)) -> dict:
    _cleanup()
    data, stem = await _read_upload(file)
    job_id = uuid.uuid4().hex
    job_dir = ROOT / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    src = job_dir / "input.pdf"
    src.write_bytes(data)
    with LOCK:
        JOBS[job_id] = {"created": time.time(), "dir": job_dir,
                        "status": "uploaded", "page": 0, "total": 0,
                        "name": stem, "src": src, "options": None}
    return {"id": job_id}


@app.post("/api/jobs/{job_id}/start")
def start_job(job_id: str, payload: dict | None = None) -> dict:
    """Apply the removal options and start cleaning an uploaded job."""
    job = JOBS.get(job_id)
    if job is None:
        raise HTTPException(404, "Unknown or expired job.")
    if job["status"] != "uploaded":
        raise HTTPException(409, "This job was already started.")
    options = CleanOptions()
    for key, value in (payload or {}).items():
        if key in CleanOptions.__dataclass_fields__ and isinstance(value, bool):
            setattr(options, key, value)
    job["options"] = options
    job["status"] = "queued"
    threading.Thread(target=_run, args=(job_id, job["src"]), daemon=True).start()
    return {"id": job_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    _cleanup()
    job = JOBS.get(job_id)
    if job is None:
        raise HTTPException(404, "Unknown or expired job.")
    return _public(job)


@app.get("/api/jobs/{job_id}/preview")
def job_preview(job_id: str) -> dict:
    job = JOBS.get(job_id)
    if job is None:
        raise HTTPException(404, "Unknown or expired job.")
    if job.get("status") != "done":
        raise HTTPException(409, "The job is not finished yet.")
    return {"before": job.get("before", []), "after": job.get("after", [])}


@app.get("/api/jobs/{job_id}/download")
def job_download(job_id: str) -> FileResponse:
    job = JOBS.get(job_id)
    if job is None or job.get("status") != "done":
        raise HTTPException(404, "The cleaned file is not ready.")
    output: Path = job["output"]
    if not output.exists():
        raise HTTPException(410, "The cleaned file has expired.")
    return FileResponse(output, media_type="application/pdf",
                        filename=f"{job.get('name', 'document')} Markgo.pdf")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "version": app.version}
