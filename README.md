# Clipper

Turns a long video (YouTube URL or local file) into ranked vertical 9:16 clips with animated captions.

- **Local, free:** download (`yt-dlp`), transcription with word timings (Whisper large-v3-turbo on the Mac GPU via MLX), face-tracking crop (OpenCV), and rendering (ffmpeg + libass).
- **Gemini, once per video:** the timestamped transcript goes to Gemini. Gemini picks the best self-contained moments and scores each one 0-100 on hook, retention, payoff, shareability and standalone clarity. The answer is cached, so re-renders never call the API again.
- **Output:** one folder per video, named after the YouTube title or file name, holding `01_score87_<title>.mp4`, … sorted best-first, plus `ranking.md` with the score breakdown and why each clip works. It goes in `./clips` unless you pick another folder.

Each clip gets:
- Karaoke captions: big outlined words in chunks of 1-3; the spoken word turns gold and pops, and each chunk slides up and fades in.
- A hook headline card at the bottom, just under the captions, fully visible on the first frame (platforms use that frame as the cover), fading out after about 3.5 s. Text never goes at the top of the frame, where it would cover faces.
- A post kit, saved as `01_score87_<title>.txt` next to the video and shown with Copy buttons in the app: a post title, a caption ending in a question or call to action, 5 hashtags, and 5-8 search keywords. It comes from the same single Gemini request. The hashtags reflect what Gemini knows is popular, not a live trend lookup: Google Search grounding isn't available on free keys.
- A virtual camera that follows one person's face. It reframes instantly only on the video's own camera cuts, where the jump is hidden. Inside a shot it holds still, and if the speaker walks it pans gently, at a capped speed. Videos with no faces (screen recordings, gameplay) get the whole frame laid over a blurred copy of itself instead.

## Setup (once)

```bash
brew install ffmpeg-full yt-dlp uv   # ffmpeg-full has libass; Homebrew's plain ffmpeg can't burn subtitles
```

Get a free Gemini key at <https://aistudio.google.com/apikey> and put it in `.env` next to `clipper.py`:

```
GEMINI_API_KEY=your-key-here
```

Python dependencies install themselves on the first `uv run` (declared at the top of `clipper.py`). The first run also downloads the Whisper model (~1.6 GB).

## Use: the app

```bash
uv run app.py
```

This opens `http://127.0.0.1:7860` in your browser. Paste a YouTube link (or use **Browse files** for a local video), pick where to save (**Choose folder** has a New Folder button, or type any path and it's created), choose how many clips and the max length, then press **Make clips**. You can watch the steps progress, play the ranked clips right on the page, and open them in Finder.

## Use: command line

```bash
uv run clipper.py "https://www.youtube.com/watch?v=VIDEO_ID"
uv run clipper.py ~/Movies/podcast.mp4
uv run clipper.py "https://youtu.be/VIDEO_ID" --clips 1 --max-seconds 45 -o ~/Movies/Shorts
```

- `--clips N`: the most clips to ask for (default 3). Gemini may return fewer if the video doesn't have N strong moments.
- `--max-seconds S`: the longest a clip can be (default 60; the shortest is 15).
- `-o DIR`: the folder to save in, created if missing (default `./clips`).
- Env overrides: `GEMINI_MODEL` (default `gemini-3.8-flash`), `WHISPER_MODEL`.

Re-running the same source with the same flags reuses the download, transcript and Gemini picks, and only re-renders. Delete `work/<id>/gemini_*.json` to ask Gemini again.

## Staying on the free Gemini tier

- **One request per video**, about 10k tokens for a 30-minute video. Only the transcript text is sent, not the video.
- Answers are cached per video and flag combination.
- A per-minute rate limit (429) waits 60 s and retries at most twice. A used-up daily quota stops with a message; it resets at midnight Pacific time.
- **Keep billing off** on the Google Cloud project that owns the key. A free-tier key on a project without billing can't be charged; it just gets rate-limited. Current limits per model: <https://aistudio.google.com/rate-limit>.

## Troubleshooting

- **YouTube 403 or "sign in to confirm"**: update yt-dlp (`brew upgrade yt-dlp`), or download the video yourself and pass the file path.
- **Gemini "not available on your free tier"**: set `GEMINI_MODEL` to another flash model listed in AI Studio, e.g. `GEMINI_MODEL=gemini-3.5-flash-lite` (older 2.x models are closed to new keys).
- **Plain `ffmpeg` fails with "Library not loaded: libx265…"** after installing ffmpeg-full: run `brew upgrade ffmpeg`.
- **Crop follows the wrong person**: each shot starts on the biggest face and stays with that person; it doesn't detect who is talking.

## Tests

```bash
python3 test_clipper.py
```
