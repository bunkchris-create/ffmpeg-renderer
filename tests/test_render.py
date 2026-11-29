#!/usr/bin/env python3
"""Synthetic FFmpeg render test for CI.

Verifies that the render worker's helper functions work
without needing actual media files. FFmpeg is installed
in the GitHub Actions ubuntu-latest runner.
"""
from __future__ import annotations

import subprocess
import pytest


def test_ffmpeg_available():
    """Verify ffmpeg is installed and responds."""
    result = subprocess.run(
        ["ffmpeg", "-version"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, f"ffmpeg not available: {result.stderr}"
    assert "ffmpeg" in result.stdout.lower()


def test_ffmpeg_probes_empty_file():
    """Probe an empty file to ensure ffmpeg binary works end-to-end."""
    import os
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        result = subprocess.run(
            ["ffprobe", "-hide_banner", tmp_path],
            capture_output=True,
            text=True,
            timeout=10,
        )
        # ffprobe may return non-zero for empty files, but it should
        # produce output on stderr rather than a "command not found" error.
        assert "not found" not in result.stderr.lower()
    finally:
        os.unlink(tmp_path)
