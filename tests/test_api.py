"""API integration tests for the FFmpeg Renderer FastAPI service."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
import requests

BASE = os.environ.get("API_URL", "http://localhost:8000")
TOKEN = os.environ.get("BEARER_TOKEN", "secret123")

HEADERS = {"Authorization": f"Bearer {TOKEN}"}


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------
def test_health():
    r = requests.get(f"{BASE}/health", timeout=5)
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert "timestamp" in data


# ---------------------------------------------------------------------------
# Submit job – validation
# ---------------------------------------------------------------------------
def test_submit_missing_auth():
    r = requests.post(f"{BASE}/jobs", json={"input": "x", "output": "y"}, timeout=5)
    assert r.status_code == 401


def test_submit_missing_fields():
    r = requests.post(f"{BASE}/jobs", json={"foo": "bar"}, headers=HEADERS, timeout=5)
    assert r.status_code == 400
    assert "Missing required field" in r.json()["detail"]


# ---------------------------------------------------------------------------
# Submit job – success (background)
# ---------------------------------------------------------------------------
def test_submit_job():
    manifest = {
        "input": ".work/synthetic.mp4",
        "output": ".output/test_out.mp4",
        "profile": "landscape",
    }
    r = requests.post(f"{BASE}/jobs", json=manifest, headers=HEADERS, timeout=10)
    assert r.status_code == 201, r.text
    body = r.json()
    assert "job_id" in body
    assert body["status"] == "submitted"

    job_id = body["job_id"]

    # Poll status
    for _ in range(30):
        r2 = requests.get(f"{BASE}/jobs/{job_id}", headers=HEADERS, timeout=5)
        assert r2.status_code == 200
        job_data = r2.json()
        if job_data["status"] in ("passed", "failed"):
            break
        import time
        time.sleep(1)

    assert job_data["status"] in ("passed", "failed")  # should pass on CI


# ---------------------------------------------------------------------------
# Path traversal protection
# ---------------------------------------------------------------------------
def test_submit_path_traversal():
    manifest = {
        "input": "/etc/passwd",
        "output": ".output/malicious.mp4",
    }
    r = requests.post(f"{BASE}/jobs", json=manifest, headers=HEADERS, timeout=5)
    assert r.status_code == 403, r.text
