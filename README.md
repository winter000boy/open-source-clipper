# Open Source Clipper

**Free AI video clipper: turn long YouTube videos, podcasts and talks into ranked vertical shorts for YouTube Shorts, TikTok and Instagram Reels, with animated karaoke captions, a face-tracking crop and a ready-to-post title, caption, hashtags and keywords.**

It runs locally on your Mac. The only outside service is the **free Gemini API**, called once per video. It's a free, self-hosted alternative to paid clipping tools like Opus Clip.

[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](LICENSE)
![Python 3.11–3.13](https://img.shields.io/badge/python-3.11%E2%80%933.13-blue.svg)
![macOS Apple Silicon](https://img.shields.io/badge/macOS-Apple%20Silicon-black.svg)
![Gemini free tier](https://img.shields.io/badge/Gemini-free%20tier-4285F4.svg)

![The Clipper app: paste a YouTube link or pick a video, choose a folder, clip count and length, then Make clips](docs/screenshot.png)

## Features

- **Finds the best moments for you.** Gemini reads the timestamped transcript and picks self-contained moments. It scores each one 0–100 on hook (35%), retention, payoff, shareability and standalone clarity. Clips are saved best-first, so even one great clip from a 30-minute video is easy to find.
- **Animated captions.** Big outlined words appear in chunks of 1–3. The spoken word turns gold and pops, and each chunk slides up and fades in. Text always sits in the lower part of the frame, never on faces.
- **Hook headline** under the captions, visible on the first frame so it works as the cover.
- **Smart 9:16 crop.** A virtual camera follows one person's face. It reframes only on the video's own camera cuts, holds still inside a shot, and pans gently if the speaker walks. Videos with no faces (screen recordings, gameplay) get the whole frame over a blurred copy instead.
- **Post kit for every clip:** a title, a caption ending in a question or call to action, 5 hashtags and 5–8 search keywords. Each has a Copy button in the app and is also saved as a `.txt` next to the video.
- **Web app or command line.** It accepts a YouTube URL or a local video file, and you choose the output folder.
- **Free to run.** Download, transcription (Whisper large-v3-turbo on the Mac GPU), face tracking and rendering are all local. Only the transcript text goes to Gemini, never the video. Each video costs one Gemini request, and the answer is cached.

## How it works

```mermaid
flowchart LR
    A[YouTube URL<br/>or local file] -->|yt-dlp| B[Video]
    B -->|MLX Whisper, local| C[Transcript with<br/>word timings]
    C -->|1 Gemini request, cached| D[Ranked moments<br/>+ post kits]
    B -->|OpenCV, local| E[Face track +<br/>camera cuts]
    D --> F[ffmpeg + libass render]
    E --> F
    F --> G[9:16 MP4s, best first<br/>+ ranking.md + .txt kits]
```

## Requirements

- A Mac with Apple Silicon (M1 or newer). Transcription uses [MLX](https://github.com/ml-explore/mlx), which only runs there.
- [Homebrew](https://brew.sh)
- A free Gemini API key from <https://aistudio.google.com/apikey>
- About 3 GB of free disk space. The Whisper model alone is ~1.6 GB and downloads on the first run.

## Quick start

```bash
brew install ffmpeg-full yt-dlp uv
git clone https://github.com/winter000boy/open-source-clipper.git
cd open-source-clipper
cp .env.example .env    # then paste your Gemini key into .env
uv run app.py
```

You need `ffmpeg-full` because Homebrew's plain `ffmpeg` has no libass, so it can't burn in subtitles. You don't need to `pip install` anything: `uv run` installs the Python dependencies declared at the top of each script.

## Use: the app

```bash
uv run app.py
```

This opens `http://127.0.0.1:7860` in your browser.

1. Paste a YouTube link, or click **Browse files** to pick a local video.
2. Choose where to save. **Choose folder** has a New Folder button, or you can type any path and it's created for you.
3. Pick how many clips you want and the maximum length.
4. Press **Make clips**.

You'll see each step's progress. When it's done, you can play the ranked clips on the page, copy each post kit, and open the files in Finder.

## Use: command line

```bash
uv run clipper.py "https://www.youtube.com/watch?v=VIDEO_ID"
uv run clipper.py ~/Movies/podcast.mp4
uv run clipper.py "https://youtu.be/VIDEO_ID" --clips 1 --max-seconds 45 -o ~/Movies/Shorts
```

| Flag | Default | Meaning |
|---|---|---|
| `-n`, `--clips N` | 3 | The most clips to ask for. Gemini may return fewer if the video doesn't have N strong moments. |
| `--max-seconds S` | 60 | The longest a clip can be. The shortest is 15. |
| `-o`, `--out DIR` | `./clips` | Where to save. Created if missing. |

Re-running the same source with the same flags reuses the download, transcript and Gemini picks, and only re-renders. To ask Gemini again, delete `work/<id>/gemini_*.json`.

## Output

One folder per video, named after the YouTube title or the file name:

```
clips/Inside the mind of a master procrastinator/
├── 01_score97_<title>.mp4    # best clip first
├── 01_score97_<title>.txt    # its post kit: title, caption, hashtags, keywords
├── 02_score92_<title>.mp4
├── 02_score92_<title>.txt
└── ranking.md                # score breakdown and why each clip works
```

## Configuration

Settings go in `.env` (see [`.env.example`](.env.example)) or in your shell environment:

| Variable | Default | What it does |
|---|---|---|
| `GEMINI_API_KEY` | (required) | Your free key from AI Studio. `GOOGLE_API_KEY` also works. |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Which Gemini model picks the clips. |
| `WHISPER_MODEL` | `mlx-community/whisper-large-v3-turbo` | Any MLX Whisper model on Hugging Face. |

## Staying on the free Gemini tier

- **One request per video.** A 30-minute video uses about 10k tokens. Only the transcript text is sent.
- Answers are cached per video and per flag combination.
- If you hit the per-minute rate limit (429), it waits 60 s and retries, at most twice. If the daily quota is used up, it stops with a message. The quota resets at midnight Pacific time.
- **Keep billing off** on the Google Cloud project that owns your key. A free-tier key on a project without billing can't be charged; it just gets rate-limited. See the current limits per model at <https://aistudio.google.com/rate-limit>.
- The hashtags reflect what Gemini knows is popular. They aren't a live trend lookup, because Google Search grounding isn't available on free keys.

## Troubleshooting

- **YouTube 403 or "sign in to confirm".** Update yt-dlp (`brew upgrade yt-dlp`), or download the video yourself and pass the file path.
- **Gemini says the model is "not available on your free tier".** Set another flash model listed in AI Studio, e.g. `GEMINI_MODEL=gemini-3.5-flash-lite` in `.env`. Older 2.x models are closed to new keys.
- **Plain `ffmpeg` fails with "Library not loaded: libx265…" after installing ffmpeg-full.** Run `brew upgrade ffmpeg`.
- **The crop follows the wrong person.** Each shot starts on the biggest face and stays with that person; the tool doesn't detect who is talking.

## Known limitations

These are good places to contribute:

- **macOS on Apple Silicon only.** The macOS-specific parts are MLX Whisper, the native file pickers (AppleScript) and the Arial Black font path. A Linux or Windows port would mostly mean swapping in [faster-whisper](https://github.com/SYSTRAN/faster-whisper).
- The crop follows faces, not the active speaker.
- Long words are shrunk to fit by character count, not by measured width.
- Burned-in text is English-first. Other scripts depend on the fonts available.

## Contributing

Pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, tests and the project's rules. To run the self-checks:

```bash
python3 test_clipper.py
```

## Responsible use

Only clip videos you own or have permission to reuse, and follow YouTube's Terms of Service and the creator's license. This tool doesn't grant you any rights to someone else's content.

## Acknowledgements

Built on [yt-dlp](https://github.com/yt-dlp/yt-dlp), [MLX Whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper), [OpenCV](https://opencv.org), [FFmpeg](https://ffmpeg.org) with [libass](https://github.com/libass/libass), [FastAPI](https://fastapi.tiangolo.com), and [Google Gemini](https://ai.google.dev).

## License

[MIT](LICENSE)
