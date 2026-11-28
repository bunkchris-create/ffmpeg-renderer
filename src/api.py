#!/usr/bin/env python3
"""Secure, minimal deployable FastAPI service around the existing CLI worker."""

from __future__ import annotations

import os
import shutil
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

_WORK_DIR = Path(os.environ.get("FFMPEG_RENDERER_WORK_DIR", ".work")).resolve()
_OUTPUT_DIR = Path(os.environ.get("FFMPEG_RENDERER_OUTPUT_DIR", ".output")).resolve()

_WORK_DIR.mkdir(parents=True, exist_ok=True)
_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

app = FastAPI(title="FFmpeg Renderer API")

_JOBS: Dict[str, Dict[str, Any]] = {}

_ALLOWED_KEYS = {
    "input", "output", "audio", "subtitles", "profile",
    "preset", "title", "qc_report",
}

_VALID_PROFILES = {"landscape", "short", "square"}


def _authenticate(authorization: Optional[str]) -> None:
    if not authorization or authorization != f"Bearer {_BEARER_TOKEN}":
        raise HTTPException(status_code=401, detail="Invalid or missing authorization token.")


def _validate_manifest(raw: Dict[str, Any]) -> Dict[str, str]:
    """Return a safe manifest dict or raise HTTPException."""
    # Reject unknown keys
    unknown = set(raw.keys()) - _ALLOWED_KEYS
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown manifest keys: {unknown}")

    # 'input' and 'output' are required
    for key in ("input", "output"):
        val = raw.get(key)
        if not isinstance(val, str) or not val:
            raise HTTPException(status_code=400, detail=f"'{key}' must be a non-empty string")

    # Optional path fields – must be non-empty strings if provided
    for path_key in ("audio", "subtitles", "qc_report"):
        val = raw.get(path_key)
        if val is not None:
            if not isinstance(val, str) or not val:
                raise HTTPException(status_code=400, detail=f"'{path_key}' must be a non-empty string")

    # 'profile' validation
    profile = raw.get("profile", "landscape")
    if not isinstance(profile, str) or profile not in _VALID_PROFILES:
        raise HTTPException(status_code=400, detail=f"'profile' must be one of: {', '.join(sorted(_VALID_PROFILES))}")

    # 'preset' must be a string if provided
    preset = raw.get("preset")
    if preset is not None and not isinstance(preset, str):
        raise HTTPException(status_code=400, detail="'preset' must be a string")

    # 'title' must be a string if provided
    title = raw.get("title")
    if title is not None and not isinstance(title, str):
        raise HTTPException(status_code=400, detail="'title' must be a string")

    # Resolve and verify input/audio/subtitles exist under WORK_DIR
    input_path = (_WORK_DIR / raw["input"]).resolve()
    if not input_path.is_file():
        raise HTTPException(status_code=400, detail=f"Input file not found: {input_path}")

    for opt_path_key in ("audio", "subtitles"):
        val = raw.get(opt_path_key)
        if val:
            p = (_WORK_DIR / val).resolve()
            if not p.is_file():
                raise HTTPException(status_code=400, detail=f"File not found: {p}")

    # Output must resolve under OUTPUT_DIR
    out_path = (_OUTPUT_DIR / raw["output"]).resolve()
    if not str(out_path).startswith(str(_OUTPUT_DIR)):
        raise HTTPException(status_code=400, detail="Resolved output path is outside OUTPUT_DIR")

    # qc_report must resolve under OUTPUT_DIR if provided
    qc_path: Optional[Path] = None
    qc_raw = raw.get("qc_report", str(out_path) + ".qc.json")
    qc_resolved = (_OUTPUT_DIR / qc_raw).resolve()
    if not str(qc_resolved).startswith(str(_OUTPUT_DIR)):
        raise HTTPException(status_code=400, detail="Resolved qc_report path is outside OUTPUT_DIR")
    qc_path = qc_resolved

    # Build safe manifest with resolved absolute paths
    safe: Dict[str, Any] = {
        "input": str(input_path),
        "output": str(out_path),
        "profile": profile,
    }
    if raw.get("audio"):
        safe["audio"] = str((_WORK_DIR / raw["audio"]).resolve())
    if raw.get("subtitles"):
        safe["subtitles"] = str((_WORK_DIR / raw["subtitles"]).resolve())
    if raw.get("preset"):
        safe["preset"] = raw["preset"]
    if raw.get("title"):
        safe["title"] = raw["title"]
    if qc_path is not None:
        safe["qc_report"] = str(qc_path)

    return safe


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.post("/jobs")
async def create_job(
    manifest: Dict[str, Any],
    authorization: Optional[str] = Header(None),
):
    _authenticate(authorization)
    safe = _validate_manifest(manifest)
    job_id = str(uuid.uuid4())
    job_record: Dict[str, Any] = {
        "id": job_id,
        "status": "pending",
        "manifest": safe,
        "report": None,
        "error": None,
        "submitted_at": datetime.now(timezone.utc).isoformat(),
    }
    _JOBS[job_id] = job_record

    def _run():
        try:
            report = render(safe)
            job_record["status"] = "success"
            job_record["report"] = report
        except Exception as exc:
            job_record["status"] = "failed"
            job_record["error"] = str(exc)

    t = threading.Thread(target=_run, daemon=True)
    t.start()

    return {"job_id": job_id, "status": "queued"}, 202


@app.get("/jobs/{job_id}")
async def get_job(
    job_id: str,
    authorization: Optional[str] = Header(None),
):
    _authenticate(authorization)
 job = _JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    # Return status/report/error without leaking manifest
    return {
        "id": job["id"],
        "status": job["status"],
        "report": job.get("report"),
        "error": job.get("error"),
        "submitted_at": job["submitted_at"],
    }


@app.get("/output/{job_id}")
async def get_output(
    job_id: str,
 authorization: Optional[str] = Header(None),
):
    _authenticate(authorization)
 job = _JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job["status"] != "success":
        raise HTTPException(status_code=400, detail="Job has not succeeded yet")

 output_path = Path(job["manifest"]["output"])
    # Verify the file still resides under OUTPUT_DIR
 resolved = output_path.resolve()
    if not str(resolved).startswith(str(_OUTPUT_DIR)):
        raise HTTPException(status_code=400, detail="Output path is outside OUTPUT_DIR")
    if not resolved.is_file():
        raise HTTPException(status_code=404, detail="Output file not found")

    return FileResponse(path=str(resolved))


@app.get("/health")
async def health_check(authorization: Optional[str] = Header(None)):
    _authenticate(authorization)
 ffmpeg_ok = shutil.which("ffmpeg") is not None
 ffprobe_ok = shutil.which("ffprobe") is not None
    if not (ffmpeg_ok and ffprobe_ok):
        raise HTTPException(status_code=503, detail="ffmpeg or ffprobe not available")
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Known limitation: worker subprocess currently has no timeout.
# ---------------------------------------------------------------------------


if __name__ == "__main__":
 uvicorn.run(app, host="0.0.0.0", port=8000)
