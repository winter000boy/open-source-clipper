# /// script
# requires-python = ">=3.11,<3.14"
# dependencies = [
#   "google-genai>=1.0",
#   "mlx-whisper>=0.4",
#   "opencv-python-headless>=4.9,<5",  # 5.x dropped CascadeClassifier (Haar face detector)
# ]
# ///
"""Long video (YouTube URL or local file) -> ranked vertical clips with animated subtitles.

Transcription, face tracking and rendering run locally. Gemini is called once per
video (on the transcript text only) and the answer is cached, so re-runs are free.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            k, sep, v = line.partition("=")
            if sep and not k.strip().startswith("#"):
                os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


load_env()  # before the constants below, so GEMINI_MODEL / WHISPER_MODEL in .env take effect
# Homebrew's plain ffmpeg has no libass (needed to burn subtitles); ffmpeg-full does.
# Put it first on PATH so yt-dlp, mlx-whisper and rendering all use the same build.
if Path("/opt/homebrew/opt/ffmpeg-full/bin").exists():
    os.environ["PATH"] = "/opt/homebrew/opt/ffmpeg-full/bin" + os.pathsep + os.environ["PATH"]
FONTS_DIR = "/System/Library/Fonts/Supplemental"  # Arial Black lives here on macOS
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "mlx-community/whisper-large-v3-turbo")
DEFAULT_OUT = ROOT / "clips"
OUT_W, OUT_H = 1080, 1920
# Rule: burned-in text (captions, hook title) only ever sits low in the frame, never at the top, where it covers faces.
SUB_Y = 1360  # bottom edge of the caption block
TITLE_Y = 1590  # bottom edge of the hook title, just under the captions
WEIGHTS = {"hook": 0.35, "retention": 0.2, "payoff": 0.2, "shareability": 0.15, "standalone": 0.1}
HIGHLIGHT = "&H0000D7FF&"  # gold; ASS colours are &HBBGGRR

PROMPT = """You are a top short-form video editor (TikTok / Reels / Shorts).
From the timestamped transcript below, pick up to {n} of the best self-contained moments to post as vertical clips.

Rules:
- Each clip is {min_s}-{max_s} seconds long and must make sense with zero context.
- The first sentence must hook instantly: a bold claim, surprising fact, question, conflict or emotional line.
  Start right at the hook, never on filler ("so", "um", "yeah") and never mid-sentence.
- End on a payoff: punchline, answer, insight or strong closing line. Never cut mid-sentence.
- Quality over quantity: return fewer than {n} if the video doesn't have them, but always at least 1.
- Clips must not overlap. start/end are seconds taken from the transcript timestamps.
- title: on-screen hook headline shown in the first seconds, max 7 words, no emojis or hashtags,
  in the same language as the transcript.
- Score each 0-100: hook (do the first 3 seconds stop the scroll), retention (holds attention to the end),
  payoff (satisfying ending), shareability (people would send it or comment), standalone (clear without context).
- reason: one sentence on why it works.
- Post kit for each clip, in the transcript's language:
  - post_title: the title to post it under on YouTube Shorts / TikTok / Reels, max 70 characters,
    curiosity-driven, containing the main search keyword.
  - caption: the post description, 1-3 short sentences: a hook line, one line of context, and a question
    or call to action that invites comments. No hashtags in it.
  - hashtags: exactly 5 for this clip's topic that are trending on Shorts / TikTok / Reels right now
    (today is {today}), as far as you know; mix 2 broad and 3 niche tags.
  - keywords: 5-8 search keywords or short phrases people would type to find this clip.

TRANSCRIPT:
"""


class ClipError(Exception):
    """A problem the user can fix (missing key, quota, no speech...)."""


def run(cmd, **kw):
    subprocess.run(cmd, check=True, **kw)


def fetch(src, work, log=print):
    if Path(src).exists():
        return Path(src).resolve()
    out = work / "source.mp4"
    if not out.exists():
        log("Downloading the video with yt-dlp...")
        run(["yt-dlp", "-f", "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080]+ba/b",
             "--merge-output-format", "mp4", "--remux-video", "mp4", "-o", str(work / "source.%(ext)s"),
             "--print-to-file", "after_move:%(title)s", str(work / "title.txt"), src])
    return out


def video_name(src, work, key):
    """Folder name for the clips: the file name or YouTube title, made safe for the filesystem."""
    title = work / "title.txt"
    name = Path(src).stem if Path(src).exists() else (title.read_text().strip().splitlines()[-1] if title.exists() else key)
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "", name).strip(" .")[:80] or key


def transcribe(video, work, log=print):
    cache = work / "words.json"
    if cache.exists():
        return json.loads(cache.read_text())
    log(f"Transcribing locally with {WHISPER_MODEL} (the first run downloads the model)...")
    import mlx_whisper
    res = mlx_whisper.transcribe(str(video), path_or_hf_repo=WHISPER_MODEL, word_timestamps=True)
    words = [{"w": w["word"].strip(), "s": round(w["start"], 2), "e": round(w["end"], 2)}
             for seg in res["segments"] for w in seg.get("words", []) if w["word"].strip()]
    cache.write_text(json.dumps(words))
    return words


def join_hyphens(words):
    """Whisper splits "long-term" into "long" + "-term"; glue them back so captions don't show "LONG -TERM"."""
    out = []
    for w in words:
        if out and re.match(r"-\w", w["w"]) and w["s"] - out[-1]["e"] < 0.05:
            out[-1] = {**out[-1], "w": out[-1]["w"] + w["w"], "e": w["e"]}
        else:
            out.append(w)
    return out


def transcript_lines(words, max_words=14):
    lines, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        if len(cur) >= max_words or re.search(r"[.!?]$", w["w"]) or i == len(words) - 1:
            lines.append(f"[{cur[0]['s']:.1f}-{cur[-1]['e']:.1f}] " + " ".join(x["w"] for x in cur))
            cur = []
    return "\n".join(lines)


def picks_cache(work, n, max_s):
    return work / f"gemini_v2_{n}_{max_s}.json"  # v2 = picks + post kit; older caches lack the kit


def clean_tags(tags):
    """Model output -> real one-word hashtags ("#Self Improvement" -> "#SelfImprovement"), at most 5."""
    # keep letters, combining marks (Hindi vowel signs etc.) and digits; drop spaces, '#', punctuation
    tags = ("#" + "".join(ch for ch in h if unicodedata.category(ch)[0] in "LMN" or ch == "_") for h in tags)
    return [t for t in tags if len(t) > 1][:5]


def post_text(c):
    """Ready-to-paste post copy for one clip."""
    return (f"TITLE\n{c['post_title']}\n\nCAPTION\n{c['caption']}\n\n{' '.join(c['hashtags'])}\n\n"
            f"KEYWORDS\n{', '.join(c['keywords'])}\n")


def pick_clips(words, n, max_s, work, log=print):
    cache = picks_cache(work, n, max_s)
    if cache.exists():
        log(f"Using cached Gemini picks ({cache.name}); no API call.")
        return json.loads(cache.read_text())
    from google import genai
    from google.genai import errors, types
    from pydantic import BaseModel

    class Clip(BaseModel):
        start: float
        end: float
        title: str
        hook: int
        retention: int
        payoff: int
        shareability: int
        standalone: int
        reason: str
        post_title: str
        caption: str
        hashtags: list[str]
        keywords: list[str]

    prompt = PROMPT.format(n=n, min_s=min(15, max_s), max_s=max_s, today=time.strftime("%Y-%m-%d")) + transcript_lines(words)
    # shortcut: hashtags come from Gemini's own knowledge; live trends need Google Search grounding, which free
    # keys get 429 for (tested 2026-12-12). If billing is ever enabled, add tools=[types.Tool(google_search=...)].
    config = types.GenerateContentConfig(response_mime_type="application/json", response_schema=list[Clip], temperature=0.4)
    client = genai.Client()  # reads GEMINI_API_KEY / GOOGLE_API_KEY
    log(f"Asking {GEMINI_MODEL} for the best moments and post kits (1 request)...")
    resp = None
    for attempt in range(3):
        try:
            resp = client.models.generate_content(model=GEMINI_MODEL, contents=prompt, config=config)
            break
        except errors.APIError as e:
            if e.code == 404 or "limit: 0" in str(e):
                raise ClipError(f"{GEMINI_MODEL} is not available on your free tier. Pick another flash model, "
                                "e.g. GEMINI_MODEL=gemini-3.5-flash-lite (list: https://aistudio.google.com/rate-limit).")
            if "PerDay" in str(e):
                raise ClipError("Gemini free-tier daily quota used up; it resets at midnight Pacific time. Re-run then.")
            if e.code not in (429, 500, 503) or attempt == 2:
                raise
            log(f"Gemini busy/rate-limited ({e.code}); waiting 60s before retry {attempt + 1}/2...")
            time.sleep(60)
    if resp is None:
        raise ClipError("Gemini didn't answer after 3 tries. Try again in a few minutes.")
    clips = [c.model_dump() for c in resp.parsed] if resp.parsed else json.loads(resp.text)
    for c in clips:
        c["hashtags"] = clean_tags(c["hashtags"])
    cache.write_text(json.dumps(clips, indent=2, ensure_ascii=False))
    return clips


def score(c):
    return round(sum(c[k] * w for k, w in WEIGHTS.items()))


def snap(words, start, end):
    """Snap Gemini's rough times to real word boundaries: (clip_start, clip_end, words relative to clip)."""
    inside = [w for w in words if w["s"] >= start - 0.3 and w["e"] <= end + 0.3]
    if not inside:
        return None
    cs, ce = max(0.0, inside[0]["s"] - 0.1), inside[-1]["e"] + 0.25
    return cs, ce, [{"w": w["w"], "s": w["s"] - cs, "e": w["e"] - cs} for w in inside]


def track(video, start, end, step=0.25, cut_diff=12):
    """Face centres (0-1, biggest first) about every `step` s as [(t, [x, ...])], and the source's own camera cuts."""
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(str(video))
    src_w, src_h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    every = max(1, round(fps * step))
    front = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    profile = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")
    scale = min(1.0, 1280 / src_w)  # small faces in wide shots vanish if we shrink further
    samples, cuts, prev = [], [], None
    cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
    for i in range(int((end - start) * fps)):
        ok, frame = cap.read()
        if not ok:
            break
        tiny = cv2.cvtColor(cv2.resize(frame, (64, 36), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.int16)
        if prev is not None and np.abs(tiny - prev).mean() > cut_diff:  # motion stays under ~5, hard cuts are 15+
            cuts.append((i - 0.5) / fps)  # half a frame early so the switch lands exactly on the cut frame
        prev = tiny
        if i % every:
            continue
        gray = cv2.cvtColor(cv2.resize(frame, None, fx=scale, fy=scale), cv2.COLOR_BGR2GRAY)
        gw = gray.shape[1]
        faces = [(x, fw) for x, _, fw, _ in front.detectMultiScale(gray, 1.1, 5, minSize=(30, 30))]
        if not faces:  # head turned: try left profile, then right profile on the mirrored frame
            faces = [(x, fw) for x, _, fw, _ in profile.detectMultiScale(gray, 1.1, 5, minSize=(30, 30))]
            faces += [(gw - x - fw, fw) for x, _, fw, _ in profile.detectMultiScale(cv2.flip(gray, 1), 1.1, 5, minSize=(30, 30))]
        samples.append((i / fps, [(x + fw / 2) / gw for x, fw in sorted(faces, key=lambda f: -f[1])]))
    cap.release()
    return samples, cuts, src_w, src_h


def camera_path(samples, cuts, src_w, crop_w, hold=0.5):
    """Virtual camera for the crop's left edge as pieces [(t0, t1, x0, x1)], linear inside each.

    It reframes only on the source's own cuts, where the jump is hidden. Inside a shot it stays on one
    person and holds still while their face moves less than `hold` x crop width; beyond that it pans
    like an operator, only when the face nears the frame edge, with eased moves. None = mostly no faces.
    """
    if not samples or sum(bool(f) for _, f in samples) < 0.3 * len(samples):
        return None

    def left(x):
        return min(max(round(x * src_w - crop_w / 2), 0), src_w - crop_w)

    pieces, bounds = [], [0.0, *cuts, float("inf")]
    for a, b in zip(bounds, bounds[1:]):
        shot = [(t, f) for t, f in samples if a <= t < b]
        if not shot:  # flash shorter than one sample: the previous framing carries on
            continue
        xs, prev = [], None
        for _, faces in shot:  # follow one person: biggest face first, then whoever is nearest
            if faces:
                prev = faces[0] if prev is None else min(faces, key=lambda f: abs(f - prev))
            xs.append(prev)
        first = next((x for x in xs if x is not None), 0.5)  # faceless shot (slides, b-roll): centre
        xs = [first if x is None else x for x in xs]
        ordered = sorted(xs)
        lo, hi = ordered[int(0.1 * (len(xs) - 1))], ordered[int(0.9 * (len(xs) - 1))]
        if (hi - lo) * src_w <= hold * crop_w:
            p = left((lo + hi) / 2)
            pieces.append((a, b, p, p))
            continue
        cam, dead, path = xs[0], hold / 2 * crop_w / src_w, []
        top_speed = 0.6 * crop_w / src_w * (shot[1][0] - shot[0][0] if len(shot) > 1 else 0.25)  # 0.6 crop widths/s
        for x in xs:  # camera only moves once the face leaves the dead zone around it, and never whips
            target = min(max(cam, x - dead), x + dead)
            cam += min(max(target - cam, -top_speed), top_speed)
            path.append(cam)
        # ease the moves (1.75 s moving average), keyframes every 4 samples (~1 s), straight lines between
        smooth = [sum(path[max(0, i - 3):i + 4]) / len(path[max(0, i - 3):i + 4]) for i in range(len(path))]
        keys = sorted({*range(0, len(xs), 4), len(xs) - 1})
        pts = [(a if i == 0 else shot[i][0], left(smooth[i])) for i in keys]
        pieces += [(t0, t1, x0, x1) for (t0, x0), (t1, x1) in zip(pts, pts[1:])]
        pieces.append((pts[-1][0], b, pts[-1][1], pts[-1][1]))
    return pieces


def path_expr(pieces):
    """ffmpeg expression for the crop x: a balanced if-tree over piece start times (few comparisons per frame)."""
    if len(pieces) == 1:
        t0, t1, x0, x1 = pieces[0]
        return str(x0) if x0 == x1 else f"{x0}+({x1 - x0})*(t-{t0:.3f})/{t1 - t0:.3f}"
    mid = len(pieces) // 2
    return f"if(lt(t,{pieces[mid][0]:.3f}),{path_expr(pieces[:mid])},{path_expr(pieces[mid:])})"


def ass_time(t):
    cs = int(round(max(t, 0) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def clean(text):
    return re.sub(r"[.,;:]+$", "", text).replace("\\", "").replace("{", "(").replace("}", ")").upper()


def chunks(words, max_words=3, max_chars=14, gap=0.6):
    out, cur = [], []
    for w in words:
        if cur and (len(cur) == max_words or w["s"] - cur[-1]["e"] > gap
                    or len(" ".join(x["w"] for x in cur + [w])) > max_chars):
            out.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.!?,]$", w["w"]):
            out.append(cur)
            cur = []
    return out + [cur] if cur else out


def build_ass(words, title, duration):
    lines = [f"""[Script Info]
ScriptType: v4.00+
PlayResX: {OUT_W}
PlayResY: {OUT_H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,Arial Black,100,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,8,4,2,60,60,{OUT_H - SUB_Y},1
Style: Title,Arial Black,64,&H00111111,&H00111111,&H00FFFFFF,&H00000000,0,0,0,0,100,100,0,0,3,20,0,2,110,110,{OUT_H - TITLE_Y},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"""]
    if title:  # hook headline: fully visible on frame 0 (platforms use it as the cover), small pop, fades out ~3.5s
        lines.append(f"Dialogue: 1,{ass_time(0)},{ass_time(min(3.5, duration))},Title,,0,0,0,,"
                     f"{{\\fad(0,300)\\fscx90\\fscy90\\t(0,160,\\fscx100\\fscy100)}}{clean(title)}")
    for ch in chunks(words):
        # a single long word can't wrap, so shrink chunks over ~15 chars (~55px/char at size 100) to stay on screen
        fit = min(100, round(100 * 15 / len(" ".join(clean(x["w"]) for x in ch))))
        pop = round(fit * 1.12)
        for i, w in enumerate(ch):
            end = ch[i + 1]["s"] if i + 1 < len(ch) else ch[-1]["e"]
            # chunk slides up + fades in on its first word; the spoken word turns gold and pops
            intro = f"{{\\move({OUT_W // 2},{SUB_Y + 24},{OUT_W // 2},{SUB_Y},0,110)\\fad(80,0)}}" if i == 0 else ""
            text = " ".join(
                f"{{\\c{HIGHLIGHT}\\fscx{fit}\\fscy{fit}\\t(0,90,\\fscx{pop}\\fscy{pop})}}{clean(x['w'])}{{\\c&HFFFFFF&\\fscx{fit}\\fscy{fit}}}"
                if j == i else clean(x["w"]) for j, x in enumerate(ch))
            lines.append(f"Dialogue: 0,{ass_time(w['s'])},{ass_time(end)},Sub,,0,0,0,,{intro}{{\\fscx{fit}\\fscy{fit}}}{text}")
    return "\n".join(lines) + "\n"


def render(video, out, cs, ce, ass_file):
    samples, cuts, src_w, src_h = track(video, cs, ce)
    crop_w = src_h * 9 // 16 // 2 * 2
    path = camera_path(samples, cuts, src_w, crop_w) if crop_w < src_w else None
    subs = f"subtitles={ass_file.name}:fontsdir={FONTS_DIR}"
    if path:  # virtual camera following the face
        vf = f"crop={crop_w}:{src_h}:x='{path_expr(path)}':y=0,scale={OUT_W}:{OUT_H}:flags=lanczos,{subs}"
    else:  # no faces (screen recording, gameplay...): whole frame over a blurred copy of itself
        vf = (f"split[a][b];[a]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,crop={OUT_W}:{OUT_H},boxblur=25:2[bg];"
              f"[b]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,{subs}")
    run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{cs:.2f}", "-t", f"{ce - cs:.2f}", "-i", str(video), "-vf", vf,
         "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)], cwd=ass_file.parent)
    return "face-crop" if path else "blur-fit"


def make_clips(source, n=3, max_s=60, out_root=DEFAULT_OUT, log=print):
    """Whole pipeline. Returns (folder the clips were saved in, [clip dicts, best first])."""
    src_id = str(Path(source).resolve()) if Path(source).exists() else source
    key = hashlib.sha1(src_id.encode()).hexdigest()[:10]
    work = ROOT / "work" / key
    work.mkdir(parents=True, exist_ok=True)
    if not picks_cache(work, n, max_s).exists() and not (
            os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
        raise ClipError("Set GEMINI_API_KEY (free key: https://aistudio.google.com/apikey) in your shell or in a .env file next to clipper.py")

    video = fetch(source, work, log)
    words = join_hyphens(transcribe(video, work, log))
    if not words:
        raise ClipError("No speech found in the video.")
    picks = sorted(pick_clips(words, n, max_s, work, log), key=score, reverse=True)
    out_dir = Path(out_root).expanduser() / video_name(source, work, key)
    out_dir.mkdir(parents=True, exist_ok=True)

    clips = []
    for c in picks:
        snapped = snap(words, c["start"], c["end"])
        if not snapped or snapped[1] - snapped[0] < 3:
            log(f"Skipping clip with bad times {c['start']}-{c['end']}")
            continue
        cs, ce, clip_words = snapped
        rank = len(clips) + 1
        slug = re.sub(r"[^a-z0-9]+", "-", c["title"].lower()).strip("-")[:40] or "clip"
        out = out_dir / f"{rank:02d}_score{score(c)}_{slug}.mp4"
        ass_file = work / f"clip{rank:02d}.ass"
        ass_file.write_text(build_ass(clip_words, c["title"], ce - cs), encoding="utf-8")
        log(f"Rendering clip {rank} of {len(picks)} [{cs:.1f}-{ce:.1f}s] score {score(c)}: {c['title']}")
        layout = render(video, out, cs, ce, ass_file)
        out.with_suffix(".txt").write_text(post_text(c), encoding="utf-8")
        clips.append({**c, "rank": rank, "score": score(c), "start": cs, "end": ce, "layout": layout, "file": out})

    (out_dir / "ranking.md").write_text(
        f"# Clips for {source}\n\nScore = " + " + ".join(f"{w:g}x{k}" for k, w in WEIGHTS.items()) +
        "\n\n| # | Score | Hook | Retention | Payoff | Share | Standalone | Time | Layout | Title | Why | File |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|\n" +
        "\n".join(f"| {c['rank']} | **{c['score']}** | {c['hook']} | {c['retention']} | {c['payoff']} | {c['shareability']} | "
                  f"{c['standalone']} | {c['start']:.0f}-{c['end']:.0f}s | {c['layout']} | {c['title']} | {c['reason']} | "
                  f"{c['file'].name} |" for c in clips) + "\n")
    return out_dir, clips


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", help="YouTube URL or path to a local video")
    ap.add_argument("-n", "--clips", type=int, default=3, help="max clips to make (default 3)")
    ap.add_argument("--max-seconds", type=int, default=60, help="max clip length (default 60)")
    ap.add_argument("-o", "--out", default=str(DEFAULT_OUT), help="folder to save clips in, created if missing (default ./clips)")
    a = ap.parse_args()
    try:
        out_dir, clips = make_clips(a.source, a.clips, a.max_seconds, a.out)
    except ClipError as e:
        sys.exit(str(e))
    print(f"\nDone: {len(clips)} clip(s) in {out_dir}\nRanking: {out_dir / 'ranking.md'}")


if __name__ == "__main__":
    main()
