# CLAUDE.md

Guidance for AI coding assistants (Claude Code, Cursor, …) working in this repo.

## What this is

A local tool that turns a long video (YouTube URL or local file) into ranked 9:16 clips with animated captions and a post kit (title, caption, hashtags, keywords). macOS on Apple Silicon only.

## Files

- `clipper.py` holds the whole pipeline and the CLI, as one script with PEP 723 inline dependencies. The pipeline runs in this order:
  1. `fetch` downloads with yt-dlp.
  2. `transcribe` runs MLX Whisper and caches `words.json`.
  3. `pick_clips` makes one Gemini call and caches `gemini_v2_{n}_{max_s}.json`.
  4. `track` and `camera_path` build the face-following crop.
  5. `build_ass` writes the captions.
  6. `render` runs ffmpeg.
  7. `make_clips` ties it together and writes the `.mp4` files, the `.txt` post kits and `ranking.md`.
- `app.py` is the FastAPI server for the web UI (127.0.0.1:7860). It runs one job at a time, and the UI polls `/api/status`.
- `ui.html` is the whole front end (vanilla HTML, CSS and JS, with no build step).
- `test_clipper.py` holds stdlib-only self-checks for the pure functions.
- `work/<sha1-of-source>/` holds the cache (download, transcript, Gemini answer). Output goes to `clips/` by default. Both are gitignored.

## Commands

```bash
uv run app.py                                   # web UI
uv run clipper.py <url-or-file> [-n 3] [--max-seconds 60] [-o DIR]
python3 test_clipper.py                         # self-checks; must print "all checks passed"
```

There's no pip or venv. `uv run` reads the dependencies from the `# /// script` header. If you add a dependency, add it to **both** headers (`clipper.py` and `app.py`).

## Hard rules

1. **The free Gemini key is the only outside service.** Don't add paid APIs, other keyed services or cloud uploads. Keep it at **one Gemini request per video**, and cache the answer so re-renders cost nothing. Send transcript text only, never video or audio. If you change the Gemini prompt or schema, bump the cache file name (`gemini_v2_…` → `gemini_v3_…`).
2. **Burned-in text goes at the bottom only.** Captions and the hook title must never sit at the top of the frame, because they cover faces. Every ASS style uses alignment 2 (bottom center). `SUB_Y` and `TITLE_Y` stay in the lower part of the frame, with the title under the captions. `test_clipper.py` enforces this. Don't weaken that test.
3. **The camera must not jitter.** Hard reframes happen only on detected source cuts. Inside a shot the crop holds still, or pans under the speed cap. Don't swap in per-frame face centering.
4. **The UI's look is deliberate:** a dark theme with a pink → orange → gold gradient. Match `ui.html`'s existing style. Don't add a stock component framework.

## Gotchas

- Pin OpenCV to `opencv-python-headless<5`. Version 5.x removed `CascadeClassifier`, the Haar face detector.
- Homebrew's plain `ffmpeg` has no libass. The script puts `/opt/homebrew/opt/ffmpeg-full/bin` first on PATH.
- Gemini model names change. `gemini-flash-latest` and 2.x models return 404 for new free keys. Google Search grounding returns 429 on free keys, so don't add the search tool.
- `load_env()` runs at import, before the model constants, so `.env` overrides of `GEMINI_MODEL` and `WHISPER_MODEL` take effect.
- Whisper splits hyphenated words ("LONG", "-TERM"). `join_hyphens` merges them back.
- The `POST` endpoints in `app.py` accept JSON only. That's what keeps other sites from calling them (the CORS preflight blocks it), so don't change them to accept form posts.

## Before you finish a change

- Run `python3 test_clipper.py`.
- If the change touches rendering or the camera, render one real clip and look at it.
- Update `README.md` if you changed flags, environment variables or behavior a user would notice.
