#!/usr/bin/env python3
"""Safe, minimal deployable FastAPI service around the existing CLI worker."""
from __future__ import annotations
import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional
import uvicorn
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import FileResponse
from src.worker import render  # type: ignore[import-not-found]

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# (1) Load the bearer token from environment at module startup; fail closed if missing.
BEARER_TOKEN: str = os.environ.get("FFMMRENDERER_BEARER_TOKEN", "").strip()
if not BEARER_TOKEN:
    raise RuntimeError("FFMMRENDERER_BEARER_TOKEN environment variable is required but not set")

WORK_DIR: Path = Path(__file__).resolve().parent.parent / ".work"
OUTPUT_DIR: Path = Path(__file__).resolve().parent.parent / ".output"
WORK_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------
app = FastAPI(
    title="FFmpeg Renderer API",
    version="0.1.0",
    description="Safe render-job service wrapping the CLI worker",
)
jobs: Dict[str, Dict[str, Any]] = {}  # in-memory job store

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _require_auth(authorization: Optional[str] = Header(None)):
    """Return an HTTPException (401) if bearer token is missing / wrong."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing or malformed Authorization header")
    if authorization[7:].strip() != BEARER_TOKEN:
        raise HTTPException(401, "Invalid bearer token")


def _safe_path(user_path: str, allowed_bases: list[Path]) -> Path:
    """Resolve and validate a user-supplied path is under an allowed directory."""
    resolved = Path(user_path).expanduser().resolve()
    for base in allowed_bases:
        try:
            resolved.relative_to(base)
        except ValueError:
            continue
        else:
            return resolved
    raise ValueError(f"Path {user_path} escapes work/output directory")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@app.get("/health")
def health():
    """Public health / readiness check."""
    return {"status": "ok", "timestamp": datetime.utcnow().isoformat()}


@app.post("/jobs")
def submit_job(
    manifest: Dict[str, Any],
    authorization: Optional[str] = Header(None),
):
    """Submit a render job (background execution)."""
    _require_auth(authorization)

    # Validate required fields
    for field in ("input", "output"):
        if field not in manifest:
            raise HTTPException(400, f"Missing required field: {field}")

    # Sanitise paths – reject anything outside safe directories
    allowed = [WORK_DIR, OUTPUT_DIR]
    try:
        manifest["input"] = str(_safe_path(manifest["input"], allowed))
        manifest["output"] = str(_safe_path(manifest["output"], allowed))
    except ValueError as exc:
        raise HTTPException(403, str(exc))

    if manifest.get("audio"):
        try:
            manifest["audio"] = str(_safe_path(manifest["audio"], allowed))
        except ValueError as exc:
            raise HTTPException(403, str(exc))

    if manifest.get("subtitles"):
        try:
            manifest["subtitles"] = str(_safe_path(manifest["subtitles"], allowed))
        except ValueError as exc:
            raise HTTPException(403, str(exc))

    job_id = uuid.uuid4().hex[:12]
    jobs[job_id] = {
        "status": "submitted",
        "manifest": manifest,
        "created_at": datetime.utcnow().isoformat(),
    }

    # --- Background render (simple thread for demo; swap for Celery/Redis in prod) ---
    import threading

    def _run():
        jobs[job_id]["status"] = "running"
        try:
            report = render(manifest)
            jobs[job_id]["status"] = "passed"
            jobs[job_id]["report"] = report
        except Exception as exc:
            jobs[job_id]["status"] = "failed"
            jobs[job_id]["error"] = str(exc)

    threading.Thread(target=_run, daemon=True).start()
    return {"job_id": job_id, "status": "submitted"}


@app.get("/jobs/{job_id}")
def get_job(job_id: str, authorization: Optional[str] = Header(None)):
    """Query job status."""
    _require_auth(authorization)
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return {k: v for k, v in job.items() if k != "manifest"}  # keep it light


@app.get("/output/{job_id}/{filename}")
def get_output(
    job_id: str,
    filename: str,
    authorization: Optional[str] = Header(None),
):
    """Retrieve rendered output file safely."""
    _require_auth(authorization)
    job = jobs.get(job_id)
    if not job or job["status"] != "passed":
        raise HTTPException(400, "Job not completed successfully")
    output_file = (OUTPUT_DIR / filename).resolve()
    try:
        output_file.relative_to(OUTPUT_DIR)
    except ValueError:
        raise HTTPException(403, "Access denied")
    if not output_file.exists():
        raise HTTPException(404, "Output file not found")
    return FileResponse(output_file)


# ---------------------------------------------------------------------------
# CLI entry-point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
