# ffmpeg-renderer

Portable FFmpeg episode renderer for Bunk Entertainment.

## Overview

This repository wraps a portable `ffmpeg` CLI renderer worker in a safe, minimal deployable **FastAPI** service. It supports background job submission, status polling, and safe output retrieval — all with bearer-token authentication and path-traversal protection.

## Architecture

```
┌──────────────┐     ┌──────────────────┐     ┌─────────────┐
│  HTTP Client │────▶│  FastAPI Service  │────▶│  CLI Worker  │
│  (submit /    │     │  (src/api.py)     │     │  (src/worker │
│   query /     │     │                   │     │  .py)        │
│   retrieve)   │     │                   │     │             │
└──────────────┘     └──────────────────┘     └─────────────┘
                            │                        │
                     ┌──────▼──────┐         ┌──────▼──────┐
                     │  In-memory  │         │  ffmpeg /    │
                     │  Job Store  │         │  ffprobe     │
                     └─────────────┘         └─────────────┘
```

### Key Design Decisions

| Aspect | Choice | Rationale |
|---|---|---|
| **Job execution** | Background thread (daemon) | Simple, no external dependency; swap for Celery / Redis queue in production |
| **Job persistence** | In-memory `Dict` | OK for single-instance; use SQLite / Redis if horizontal scaling needed |
| **Path safety** | Prefix validation under `.work` / `.output` | Prevents path traversal to arbitrary filesystem locations |
| **Auth** | Bearer token via `Authorization` header | Minimal auth; no session / cookie complexity |
| **Docker** | `python:3.11-slim` + `ffmpeg` | Small image, system ffmpeg installed via apt |

## Directory Structure

```
.
├── .github/workflows/ci.yml   # CI: lint, tests, Docker build, API tests
├── Dockerfile                  # Container image (Python 3.11 + ffmpeg)
├── requirements.txt            # Python dependencies
├── src/
│   ├── api.py                  # FastAPI service with auth + job endpoints
│   └── worker.py               # Existing CLI render worker (preserved)
├── tests/
│   └── test_api.py             # API integration tests
├── .gitignore
└── README.md
```

## Quick Start — Local Development

```bash
# 1. Install system dependencies (ffmpeg / ffprobe)
#    macOS:  brew install ffmpeg
#    Ubuntu: sudo apt-get install ffmpeg
#    Docker: skip — see below

# 2. Install Python dependencies
pip install -r requirements.txt

# 3. (Optional) Set up the synthetic render test
#    See tests/test_render.py for the synthetic media pipeline.

# 4. Start the API service
FFMMRENDERER_BEARER_TOKEN=secret123 python -m src.api
# → http://localhost:8000/docs  (Swagger UI)
```

### Testing locally

```bash
# Unit + render tests
pytest -v

# API tests (against a running service)
API_URL=http://localhost:8000 BEARER_TOKEN=secret123 pytest tests/test_api.py -v
```

## Deployment with Docker

### Build

```bash
docker build -t ffmpeg-renderer:latest .
```

### Run

```bash
docker run -d \
  --name renderer \
  -p 8000:8000 \
  -e FFMMRENDERER_BEARER_TOKEN=secret123 \
  -e FFMMRENDERER_WORK_DIR=/app/.work \
  -e FFMMRENDERER_OUTPUT_DIR=/app/.output \
  ffmpeg-renderer:latest
```

### Health check

```bash
curl http://localhost:8000/health
# {"status": "ok", "timestamp": "2026-11-28T..."}
```

### Submit a render job

```bash
curl -X POST http://localhost:8000/jobs \
  -H "Authorization: Bearer secret123" \
  -H "Content-Type: application/json" \
  -d '{
    "input": ".work/input.mp4",
    "output": ".output/output.mp4",
    "profile": "landscape",
    "audio": ".work/audio.mp3",
    "title": "Episode 1"
  }'
# → {"job_id": "a1b2c3d4e5f6", "status": "submitted"}
```

### Query job status

```bash
curl http://localhost:8000/jobs/a1b2c3d4e5f6 \
  -H "Authorization: Bearer secret123"
# {"status": "running", ...}  or  {"status": "passed", "report": {...}}
```

### Retrieve output

```bash
curl http://localhost:8000/output/a1b2c3d4e5f6/output.mp4 \
  -H "Authorization: Bearer secret123" \
  -o rendered_output.mp4
```

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `FFMMRENDERER_BEARER_TOKEN` | *(empty — no auth)* | Bearer token for authenticated endpoints |
| `PORT` | `8000` | HTTP listen port |
| `FFMMRENDERER_WORK_DIR` | `.work` | Directory where render inputs are resolved against |
| `FFMMRENDERER_OUTPUT_DIR` | `.output` | Directory where rendered outputs are written to |

> **Production note:** Always set `FFMMRENDERER_BEARER_TOKEN` to a strong random value. When set, all mutating endpoints (`/jobs`, `/jobs/{id}`, `/output/{id}/{file}`) require a valid `Authorization: Bearer &lt;token&gt;` header. The `/health` endpoint remains public.

## CI / GitHub Actions

This repository uses GitHub Actions with three jobs:

1. **lint-test** — flake8 linting + pytest (unit + synthetic CLI render)
2. **docker-build** — builds and optionally pushes to GHCR
3. **api-tests** — spins up the API container and runs `tests/test_api.py`

Run the workflow by pushing to `main` or opening a PR.

## Configuration

| Config | Description |
|---|---|
| `WORK_DIR` / `OUTPUT_DIR` | Configurable via env vars or by editing `src/api.py` constants |
| `BEARER_TOKEN` | Set via `FFMMRENDERER_BEARER_TOKEN` env var |
| `PORT` | Set via `PORT` env var (default 8000) |

## Security & Architectural Limitations

| Item | Details |
|---|---|
| **Path traversal** | Prevented via prefix validation under `.work` / `.output`. However, relative paths are resolved at request time — an absolute path like `/etc/passwd` is rejected because it does not resolve under the safe directories. |
| **Authentication** | Bearer-token only (no TLS termination here). Always deploy behind a reverse proxy (nginx, Cloudflare, etc.) with HTTPS. |
| **Job persistence** | In-memory only. If the process restarts, all pending/completed jobs are lost. For production, swap to SQLite or Redis-backed storage. |
| **Concurrency** | Uses daemon threads. For heavy concurrent workloads, use a proper task queue (Celery + Redis, RQ, etc.). |
| **Resource limits** | No CPU / memory capping of ffmpeg processes. In a production Docker environment, use `--cpus` and `--memory` flags. |
| **ffmpeg availability** | Docker image includes ffmpeg. For local development, install via your package manager. |
| **Input validation** | Basic field validation (`input` and `output` required). Does not validate file contents or MIME types. Consider adding content-type checks for production. |
| **No file upload** | This API does **not** accept file uploads. Input files must already exist in the work directory. |
| **No file download** | Output files are served via `FileResponse` with path-prefix validation. No directory listing is exposed. |

## License

MIT
