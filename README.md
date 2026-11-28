# FFmpeg Renderer

A portable FFmpeg episode renderer for Bunk Entertainment.

## Requirements

- Python 3.10+
- FFmpeg + ffprobe (with libx264 and AAC codecs)

Install FFmpeg on Ubuntu/Debian:

```bash
sudo apt-get install ffmpeg
```

## Usage

```bash
python3 src/worker.py examples/test-manifest.json
```

## Profiles

| Profile  | Dimensions   | Video Bitrate |
|----------|-------------|---------------|
| landscape | 1920x1080 | 6000k |
| short | 1080x1920 | 4500k |
| square | 1080x1080 | 4500k |

## Manifest Options

The manifest file is a JSON object with the following fields:

- `input` (required): Path to the input video file
- `output` (required): Path for the output video file
- `profile` (optional, default: `landscape`): Output profile (`landscape`, `short`, or `square`)
- `preset` (optional, default: `veryfast`): FFmpeg encoding preset
- `audio` (optional): Path to an external audio file to mix with the video
- `subtitles` (optional): Path to a subtitles file (e.g., `.srt`) to burn into the video
- `title` (optional): Metadata title for the output file
- `qc_report` (optional): Path for the QC report JSON file (default: `output.qc.json`)

## Important Notes

- **No upload/publishing/credentials**: This tool renders local video files only. It does not upload, publish, or handle any credentials.
- FFmpeg and ffprobe must be installed and available on your system PATH.
- Test media should not be committed to the repository.

## CI

GitHub Actions runs `python -m py_compile src/worker.py` on every push to verify syntax.

## License

© Bunk Entertainment. All rights reserved.
