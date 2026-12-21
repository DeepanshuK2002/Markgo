"""Batch processing: run the engine over a queue of files and build a report."""
from __future__ import annotations

import csv
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .analysis import analyze_pdf
from .engine import EncryptedPDFError, clean_pdf
from .models import CleanOptions, CleanResult, DocumentAnalysis
from .ocr import OcrUnavailable, add_ocr_layer, ocr_available


@dataclass
class Job:
    src: Path
    status: str = "Queued"
    message: str = ""
    analysis: Optional[DocumentAnalysis] = None
    result: Optional[CleanResult] = None
    output: Optional[Path] = None


@dataclass
class BatchReport:
    out_dir: Path
    jobs: list[Job] = field(default_factory=list)
    seconds: float = 0.0

    @property
    def succeeded(self) -> list[Job]:
        return [j for j in self.jobs if j.status == "Done"]

    @property
    def failed(self) -> list[Job]:
        return [j for j in self.jobs if j.status in ("Failed", "Skipped")]

    def to_markdown(self) -> str:
        lines = [
            "# PDF cleaning report",
            "",
            f"- Output folder: `{self.out_dir}`",
            f"- Files: {len(self.jobs)} ({len(self.succeeded)} cleaned, {len(self.failed)} skipped/failed)",
            f"- Time: {self.seconds:.1f} s",
            "",
            "| File | Pages | Status | Removed | Output |",
            "| --- | --- | --- | --- | --- |",
        ]
        for job in self.jobs:
            removed = job.result.removed_summary() if job.result and job.result.ok else job.message
            out = f"`{job.output.name}`" if job.output else "-"
            pages = job.analysis.pages if job.analysis else (job.result.pages if job.result else "-")
            lines.append(f"| {job.src.name} | {pages} | {job.status} | {removed} | {out} |")
        return "\n".join(lines) + "\n"

    def write(self, name: str = "processing_report") -> tuple[Path, Path]:
        md = self.out_dir / f"{name}.md"
        md.write_text(self.to_markdown(), encoding="utf-8")
        csv_path = self.out_dir / f"{name}.csv"
        with csv_path.open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.writer(fh)
            writer.writerow(["file", "pages", "status", "removed", "output", "message"])
            for job in self.jobs:
                removed = job.result.removed_summary() if job.result and job.result.ok else ""
                pages = job.analysis.pages if job.analysis else (job.result.pages if job.result else "")
                writer.writerow([job.src.name, pages, job.status, removed,
                                 str(job.output or ""), job.message])
        return md, csv_path


def output_path_for(src: Path, out_dir: Path, stamp: str = "") -> Path:
    """Name the output ``<name> Markgo[ <stamp>].pdf``, never the input."""
    suffix = f" {stamp}" if stamp else ""
    target = out_dir / f"{src.stem} Markgo{suffix}{src.suffix}"
    if target.resolve() == src.resolve():
        target = out_dir / f"{src.stem} Markgo{suffix}_cleaned{src.suffix}"
    return target


class BatchProcessor:
    """Processes jobs one at a time and reports progress through callbacks."""

    def __init__(self, out_dir: Path, options: Optional[CleanOptions] = None,
                 add_ocr: bool = False, verify: bool = True):
        self.out_dir = Path(out_dir)
        self.options = options or CleanOptions()
        self.add_ocr = add_ocr
        self.verify = verify

    def run(
        self,
        jobs: list[Job],
        on_job: Optional[Callable[[Job], None]] = None,
        on_progress: Optional[Callable[[Job, int, int], None]] = None,
    ) -> BatchReport:
        started = time.time()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        bulk = len(jobs) > 1
        stamp = time.strftime("%Y-%m-%d %H-%M-%S")
        target_dir = self.out_dir / stamp if bulk else self.out_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        report = BatchReport(out_dir=target_dir)

        for job in jobs:
            def notify() -> None:
                if on_job:
                    on_job(job)

            try:
                job.status = "Analysing"
                notify()
                job.analysis = analyze_pdf(job.src)
                if job.analysis.encrypted:
                    job.status, job.message = "Skipped", "Password protected"
                    job.result = CleanResult(source=job.src, output=None, error="Password protected")
                    notify()
                    continue
                if not job.analysis.ok:
                    job.status, job.message = "Skipped", job.analysis.error or "Unreadable PDF"
                    notify()
                    continue

                job.output = output_path_for(
                    job.src, target_dir,
                    "" if bulk else time.strftime("%Y-%m-%d %H-%M"))
                job.status = "Processing"
                notify()

                def progress(page: int, total: int, _job=job) -> None:
                    _job.message = f"page {page}/{total}"
                    if on_progress:
                        on_progress(_job, page, total)

                result = clean_pdf(job.src, job.output, self.options, progress=progress,
                                   verify=self.verify)
                job.result = result
                if not result.ok:
                    job.status, job.message = "Failed", result.error or "Unknown error"
                    job.output = None
                else:
                    if self.add_ocr and ocr_available():
                        job.message = "running OCR"
                        notify()
                        try:
                            add_ocr_layer(job.output)
                        except (OcrUnavailable, RuntimeError) as exc:
                            job.message = f"OCR skipped: {exc}"
                    job.status = "Done"
                    job.message = job.message if "OCR" in job.message else result.removed_summary()
            except EncryptedPDFError:
                job.status, job.message = "Skipped", "Password protected"
            except Exception as exc:  # keep the batch going
                job.status, job.message = "Failed", str(exc)
            notify()

        report.jobs = jobs
        report.seconds = time.time() - started
        return report
