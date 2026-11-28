#!/usr/bin/env python3

"""Secure, minimal deployable FastAPI service around the existing CLI worker."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import uvicorn
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import FileResponse

from src.worker import render  # type: ignore[import-not-found]

# ---------------------------------------------------------------------------
# Configuration – fail closed if FFMPEG_RENDERER_BEARER_TOKEN is not set
# ---------------------------------------------------------------------------

_BEARER_TOKEN: str = os.environ.get("FFMPEG_RENDERER_BEARER_TOKEN", "")
if not _BEARER_TOKEN:
    raise RuntimeError(
        "FFMPEG_RENDERER_BEARER_TOKEN environment variable must be set at startup."
    )

WORK_DIR: Path = Path(os.environ.get("FFMPEG_RENDERER_WORK_DIR", ".work"))
OUTPUT_DIR: Path = Path(os.environ.get("FFMPEG_RENDERER_OUTPUT_DIR", ".output"))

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

_RENDER_TIMEOUT: int = int(os.environ.get("RENDER_TIMEOUT", "3600"))  # default 1 hour

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_VALID_KEYS: set = {"input", "audio", "subtitles", "output"}

def _require_auth(authorization: Optional[str] = Header(None)):
    """Return an HTTPException (401) if bearer token is missing or wrong."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing or malformed Authorization header")
    if authorization[7:].strip() != _BEARER_TOKEN:
        raise HTTPException(401, "Invalid bearer token")


def _resolve_under(base: Path, user_path: str) -> Path:
    """Resolve user path strictly under base directory."""
    resolved = Path(user_path).expanduser().resolve()
    try:
        resolved.relative_to(base)
    except ValueError:
        raise ValueError(f"Path {user_path} escapes directory {base}")
    if not resolved.exists():
        raise FileNotFoundError(f"File not found: {resolved}")
    return resolved


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/health")
def health():
    """Public health check – verify ffmpeg and ffprobe are available."""
    for binary in ("ffmpeg", "ffprobe"):
        if shutil.which(binary) is None:
            return {"status": "unhealthy", "timestamp": datetime.now(timezone.utc).isoformat()}
    return {"status": "ok", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.post("/jobs", status_code=202)
def submit_job(
    manifest: Dict[str, Any],
    authorization: Optional[str] = Header(None),
):
    """Submit a render job (asynchronous execution)."""
    _require_auth(authorization)

    # Reject unknown keys
    unknown_keys = set(manifest.keys()) - _VALID_KEYS
    if unknown_keys:
        raise HTTPException(400, f"Unknown manifest keys: {', '.join(sorted(unknown_keys))}")

    # Validate required keys
    for field in ("input", "output"):
        if field not in manifest:
            raise HTTPException(400, f"Missing required field: {field}")

    # Validate and resolve input/audio/subtitles under WORK_DIR
    safe_manifest: Dict[str, Any] = {}
    for key in ("input", "audio", "subtitles"):
        if key in manifest:
            try:
                safe_manifest[key] = str(_resolve_under(WORK_DIR, manifest[key]))
            except (ValueError, FileNotFoundError) as exc:
                raise HTTPException(403, str(exc))

    # Validate output under OUTPUT_DIR
    try:
        safe_manifest["output"] = str(_resolve_under(OUTPUT_DIR, manifest["output"]))
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(403, str(exc))

    # Reject empty string values
    for key, value in safe_manifest.items():
        if isinstance(value, str) and not value.strip():
            raise HTTPException(400, f"Empty value for field: {key}")

    job_id = uuid.uuid4().hex[:12]
    jobs[job_id] = {
        "status": "accepted",
        "manifest": safe_manifest,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "output_path": safe_manifest["output"],
    }

    def _run():
        jobs[job_id]["status"] = "processing"
        try:
 inputs = [{"path": safe_manifest["input"]}]
            if safe_manifest.get("audio"):
 inputs.append({"path": safe_manifest["audio"]})
 outputs = [{"path": safe_manifest["output"]}]
 metadata: Dict[str, Any] = {}
            if safe_manifest.get("subtitles"):
 metadata["subtitles"] = safe_manifest["subtitles"]
 status, stdout, stderr = render(inputs, outputs, metadata)
 jobs[job_id]["status"] = status.value if hasattr(status, "value") else str(status)
        except Exception as exc:
 jobs[job_id]["status"] = "failed"
 jobs[job_id]["error"] = str(exc)

 threading.Thread(target=_run, daemon=True).start()

    return {"job_id": job_id, "status": "accepted", "created_at": jobs[job_id]["created_at"]}


@app.get("/jobs/{job_id}")
def get_job(job_id: str, authorization: Optional[str] = Header(None)):
    """Query job status."""
    _require_auth(authorization)
 job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return {
        "job_id": job_id,
        "status": job["status"],
        "created_at": job["created_at"],
        "output_path": job.get("output_path"),
    }


@app.get("/output/{job_id}")
def get_output(job_id: str, authorization: Optional[str] = Header(None)):
    """Serve the exact output file for the completed job."""
    _require_auth(authorization)
 job = jobs.get(job_id)
    if not job or job["status"] != "success":
        raise HTTPException(400, "Job not completed successfully")
 output_file = Path(job["output_path"])
    try:
 output_file.relative_to(OUTPUT_DIR)
    except ValueError:
        raise HTTPException(403, "Access denied")
    if not output_file.exists():
        raise HTTPException(404, "Output file not found")
    return FileResponse(output_file)


if __name__ == "__main__":
 uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
