# Contributing

Thanks for helping. Bug reports, fixes and ports are all welcome.

## Setup

```bash
brew install ffmpeg-full yt-dlp uv
git clone https://github.com/winter000boy/open-source-clipper.git
cd open-source-clipper
cp .env.example .env    # add your free Gemini key
uv run app.py           # or: uv run clipper.py <url-or-file>
```

## Before you open a pull request

1. Run the self-checks. They must print `all checks passed`:
   ```bash
   python3 test_clipper.py
   ```
2. If you changed how clips look (captions, crop, layout), render one real clip and attach a screenshot to the PR.
3. If you changed flags, environment variables or anything users see, update `README.md`.
4. Keep the PR focused on one change.

## Project rules

These keep the tool free and the clips watchable. PRs that break them won't be merged:

- **The free Gemini key is the only outside service.** No paid APIs, extra API keys or cloud uploads. Keep it at one cached Gemini request per video, with transcript text only.
- **Burned-in text goes at the bottom only.** Captions and titles never go at the top of the frame, where they cover faces. The tests check this.
- **No jittery camera.** Reframe only on the source video's own cuts; inside a shot, hold still or pan slowly.
- **Keep it small.** The code is two scripts (`clipper.py`, `app.py`) and one HTML file. Use the standard library or an existing dependency before adding a new one. If you do add one, put it in the `# /// script` header of both scripts.

## Good first contributions

- A Linux or Windows port, e.g. [faster-whisper](https://github.com/SYSTRAN/faster-whisper) in place of MLX Whisper, and a cross-platform file picker.
- Active-speaker detection, so the crop follows whoever is talking.
- Fitting long caption words by measured text width instead of character count.

## Reporting bugs

Open an issue with the command you ran, the terminal output (remove your API key if it appears), your Mac model and your macOS version.
