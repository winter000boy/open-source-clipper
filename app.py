# /// script
# requires-python = ">=3.11,<3.14"
# dependencies = [
#   "google-genai>=1.0",
#   "mlx-whisper>=0.4",
#   "opencv-python-headless>=4.9,<5",
#   "fastapi>=0.115",
#   "uvicorn>=0.30",
# ]
# ///
"""Local web UI for clipper.py. Run: uv run app.py (opens http://127.0.0.1:7860)."""
import subprocess
import threading
import webbrowser
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

import clipper

app = FastAPI()
STAGES = ("download", "transcrib", "gemini", "rendering")  # log keywords -> progress steps 1-4
CHOOSE = {
    "file": 'POSIX path of (choose file with prompt "Choose a video" of type {"public.movie"})',
    "folder": 'POSIX path of (choose folder with prompt "Save clips in (use New Folder to make one)")',
}
job = {"running": False, "logs": [], "stage": 0, "error": None, "clips": [], "out_dir": None}
lock = threading.Lock()


class Run(BaseModel):
    source: str
    clips: int = 3
    max_seconds: int = 60
    out: str = ""


class Choose(BaseModel):
    kind: str


class Reveal(BaseModel):
    rank: int | None = None


def log(msg):
    print(msg)
    job["logs"].append(msg)
    job["stage"] = max([job["stage"]] + [i + 1 for i, k in enumerate(STAGES) if k in msg.lower()])


def work(r):
    try:
        out_dir, clips = clipper.make_clips(r.source.strip(), r.clips, r.max_seconds, r.out.strip() or clipper.DEFAULT_OUT, log=log)
        job.update(out_dir=out_dir, clips=clips)
    except Exception as e:  # local app: show the real reason (quota, bad link, no speech...)
        job["error"] = str(e) or type(e).__name__
    finally:
        job["running"] = False


@app.get("/")
def index():
    return FileResponse(clipper.ROOT / "ui.html")


@app.get("/api/defaults")
def defaults():
    return {"out": str(clipper.DEFAULT_OUT)}


@app.post("/api/run")  # JSON-only POSTs: a random website can't trigger them (CORS preflight)
def run(r: Run):
    if not r.source.strip():
        raise HTTPException(400, "Paste a YouTube link or choose a video file first.")
    with lock:
        if job["running"]:
            raise HTTPException(409, "Already making clips. Wait for it to finish.")
        job.update(running=True, logs=[], stage=0, error=None, clips=[], out_dir=None)
    threading.Thread(target=work, args=(r,), daemon=True).start()
    return {"ok": True}


@app.get("/api/status")
def status():
    keys = ("rank", "score", "title", "reason", "hook", "retention", "payoff", "shareability", "standalone", "layout",
            "post_title", "caption", "hashtags", "keywords")
    return {
        "running": job["running"], "stage": job["stage"], "error": job["error"],
        "log": job["logs"][-1] if job["logs"] else "",
        "out_dir": str(job["out_dir"]).replace(str(Path.home()), "~", 1) if job["out_dir"] else None,
        "clips": [{k: c[k] for k in keys} | {"length": round(c["end"] - c["start"]), "post": clipper.post_text(c)}
                  for c in job["clips"]],
    }


@app.get("/clip/{rank}")  # serves only clips this app just made, never arbitrary paths
def clip(rank: int):
    for c in job["clips"]:
        if c["rank"] == rank:
            return FileResponse(c["file"], media_type="video/mp4")
    raise HTTPException(404)


@app.post("/api/choose")
def choose(c: Choose):
    """Native macOS picker; works because the server runs on this Mac."""
    r = subprocess.run(["osascript", "-e", "tell me to activate", "-e", CHOOSE[c.kind]], capture_output=True, text=True)
    return {"path": r.stdout.strip() or None}  # None = cancelled


@app.post("/api/reveal")
def reveal(r: Reveal):
    target = next((c["file"] for c in job["clips"] if c["rank"] == r.rank), None)
    if target:
        subprocess.run(["open", "-R", str(target)])  # Finder with the clip selected
    elif job["out_dir"]:
        subprocess.run(["open", str(job["out_dir"])])
    return {"ok": True}


if __name__ == "__main__":
    threading.Timer(1.0, webbrowser.open, ["http://127.0.0.1:7860"]).start()
    uvicorn.run(app, host="127.0.0.1", port=7860, log_level="warning")
