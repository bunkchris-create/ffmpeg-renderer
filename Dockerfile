FROM python:3.11-slim

# Install system dependencies (ffmpeg, ffprobe)
RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy requirements first for layer caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Expose API port
EXPOSE 8000

# Default command: run the FastAPI service
CMD ["uvicorn", "src.api:app", "--host", "0.0.0.0", "--port", "8000"]
