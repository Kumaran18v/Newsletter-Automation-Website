"""
NewsletterAutomation — Flask Middleware
Bridges the website UI with UiPath Studio automation running locally.

Install:
    pip install flask flask-cors openpyxl

Run:
    python app.py
    → http://localhost:5000
"""

import os
import json
import csv
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, request, send_file, send_from_directory
from flask_cors import CORS
import openpyxl
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# ─────────────────────────────────────────────
# CONFIG  ← edit these in .env file
# ─────────────────────────────────────────────
BASE_DIR = Path(__file__).parent.resolve()

UIPATH_EXE   = os.environ.get("UIPATH_EXE", r"C:\Users\Kumaran\AppData\Local\Programs\UiPath\Studio\UiRobot.exe")
PROJECT_PATH = os.environ.get("PROJECT_PATH", "NewsletterAutomation.1.0.3.nupkg")
SUBSCRIBERS  = os.environ.get("SUBSCRIBERS_PATH", "data/Subscribers.xlsx")
NEWSLETTER   = os.environ.get("NEWSLETTER_PATH", "output/Newsletter.html")

# Ensure paths are absolute by resolving them against BASE_DIR
if not Path(PROJECT_PATH).is_absolute():
    PROJECT_PATH = str(BASE_DIR / PROJECT_PATH)
if not Path(SUBSCRIBERS).is_absolute():
    SUBSCRIBERS = str(BASE_DIR / SUBSCRIBERS)
if not Path(NEWSLETTER).is_absolute():
    NEWSLETTER = str(BASE_DIR / NEWSLETTER)

SITE_DIR = str(BASE_DIR)
# ─────────────────────────────────────────────

app = Flask(__name__)
CORS(app)   # allow the website (any origin) to call this server

# ── in-memory job state ──────────────────────
job = {
    "status": "idle",       # idle | running | success | failed
    "started_at": None,
    "finished_at": None,
    "logs": [],
    "pid": None,
}
job_lock = threading.Lock()


def _log(msg: str):
    """Append a timestamped line to the in-memory log."""
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line)
    with job_lock:
        job["logs"].append(line)


def _list_conflicting_uipath_processes():
    """Return active UiPath foreground processes that block a new job."""
    try:
        result = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        )
    except Exception:
        return []

    watched = {
        "UiPath.Executor.exe",
        "UiPath.Studio.exe",
        "UiPath.Studio.Project.exe",
    }
    conflicts = []

    for raw_line in result.stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        try:
            row = next(csv.reader([line]))
        except Exception:
            continue

        if len(row) < 2 or row[0] not in watched:
            continue

        conflicts.append(
            {
                "name": row[0],
                "pid": row[1],
                "title": row[-1] if row else "",
            }
        )

    return conflicts


def _run_uipath():
    """Run Main.xaml in a background thread and update job state."""
    with job_lock:
        job["status"]     = "running"
        job["started_at"] = datetime.now().isoformat()
        job["logs"]       = []
        job["pid"]        = None

    _log("▶  Starting NewsletterAutomation …")
    _log("   Stage 1/4 — Data Collection")

    conflicts = _list_conflicting_uipath_processes()
    if conflicts:
        _log("❌  UiPath already has a foreground process running.")
        for proc in conflicts:
            details = f"{proc['name']} (PID {proc['pid']})"
            if proc["title"] and proc["title"] != "N/A":
                details += f" — {proc['title']}"
            _log(f"   Active: {details}")
        _log("   Close UiPath Studio or wait for the current job to finish, then try again.")
        with job_lock:
            job["status"] = "failed"
            job["finished_at"] = datetime.now().isoformat()
        return

    cmd = [UIPATH_EXE, "execute", "--file", PROJECT_PATH]

    _log(f"   Executing: {' '.join(cmd)}")
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        with job_lock:
            job["pid"] = proc.pid

        _log(f"   UiPath PID: {proc.pid}")

        # Stream stdout lines into the log
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                _log(f"   {line}")

        proc.wait()

        if proc.returncode == 0:
            _log("✅  Automation completed successfully.")
            with job_lock:
                job["status"] = "success"
        else:
            if proc.returncode == 1:
                _log("   UiPath reported a startup failure. If Studio is open, close it before rerunning.")
            _log(f"❌  UiPath exited with code {proc.returncode}")
            with job_lock:
                job["status"] = "failed"

    except FileNotFoundError:
        _log(f"❌  UiPath.exe not found at: {UIPATH_EXE}")
        _log("   → Check UIPATH_EXE path in app.py")
        with job_lock:
            job["status"] = "failed"

    except Exception as exc:
        _log(f"❌  Unexpected error: {exc}")
        with job_lock:
            job["status"] = "failed"

    finally:
        with job_lock:
            job["finished_at"] = datetime.now().isoformat()


# ══════════════════════════════════════════════
# ROUTES
# ══════════════════════════════════════════════

@app.route("/")
def index():
    """Serve the main website."""
    return send_from_directory(SITE_DIR, "index.html")


# ── 1. Trigger the automation ────────────────
@app.route("/run", methods=["POST"])
def run_automation():
    with job_lock:
        if job["status"] == "running":
            return jsonify({"error": "Automation already running"}), 409

    thread = threading.Thread(target=_run_uipath, daemon=True)
    thread.start()
    return jsonify({"message": "Automation started", "status": "running"}), 202


# ── 2. Poll job status + logs ────────────────
@app.route("/status")
def get_status():
    with job_lock:
        return jsonify({
            "status":      job["status"],
            "started_at":  job["started_at"],
            "finished_at": job["finished_at"],
            "logs":        list(job["logs"]),
        })


# ── 3. Stream logs (SSE) ─────────────────────
@app.route("/logs/stream")
def stream_logs():
    """
    Server-Sent Events endpoint.
    The website can do:
        const es = new EventSource("http://localhost:5000/logs/stream")
        es.onmessage = e => console.log(e.data)
    """
    def generate():
        sent = 0
        while True:
            with job_lock:
                current_logs = list(job["logs"])
                current_status = job["status"]

            while sent < len(current_logs):
                yield f"data: {current_logs[sent]}\n\n"
                sent += 1

            if current_status in ("success", "failed") and sent >= len(current_logs):
                yield f"data: [DONE] status={current_status}\n\n"
                break

            time.sleep(0.3)

    return app.response_class(
        generate(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# ── 4. Serve Newsletter.html preview ─────────
@app.route("/preview")
def preview():
    path = Path(NEWSLETTER)
    if not path.exists():
        return jsonify({"error": "Newsletter.html not found. Run the automation first."}), 404
    return send_file(str(path), mimetype="text/html")


# ── 5. Get newsletter HTML as JSON string ─────
@app.route("/preview/raw")
def preview_raw():
    path = Path(NEWSLETTER)
    if not path.exists():
        return jsonify({"html": None, "error": "Not generated yet"}), 404
    return jsonify({"html": path.read_text(encoding="utf-8")})


# ── 6. Read subscribers from xlsx ────────────
@app.route("/subscribers")
def get_subscribers():
    path = Path(SUBSCRIBERS)
    if not path.exists():
        return jsonify({"error": f"Subscribers.xlsx not found at {SUBSCRIBERS}"}), 404

    wb = openpyxl.load_workbook(str(path), read_only=True)

    if "Subscribers" not in wb.sheetnames:
        return jsonify({"error": 'Sheet named "Subscribers" not found in xlsx'}), 400

    ws = wb["Subscribers"]
    rows = list(ws.iter_rows(min_row=2, values_only=True))   # skip header row
    subscribers = [
        {"name": r[0], "email": r[1]}
        for r in rows
        if r[0] or r[1]
    ]
    return jsonify({
        "count": len(subscribers),
        "subscribers": subscribers,
    })


# ── 7. Add a subscriber ───────────────────────
@app.route("/subscribers", methods=["POST"])
def add_subscriber():
    data = request.get_json(silent=True) or {}
    name  = (data.get("name")  or "").strip()
    email = (data.get("email") or "").strip()

    if not name or not email:
        return jsonify({"error": "name and email are required"}), 400

    path = Path(SUBSCRIBERS)
    if not path.exists():
        return jsonify({"error": "Subscribers.xlsx not found"}), 404

    wb = openpyxl.load_workbook(str(path))
    if "Subscribers" not in wb.sheetnames:
        return jsonify({"error": 'Sheet "Subscribers" not found'}), 400

    ws = wb["Subscribers"]
    ws.append([name, email])
    wb.save(str(path))

    return jsonify({"message": f"Added {name} <{email}>", "success": True}), 201


# ── 8. Dashboard metrics ──────────────────────
@app.route("/metrics")
def metrics():
    # Subscriber count
    sub_count = 0
    sub_path = Path(SUBSCRIBERS)
    if sub_path.exists():
        try:
            wb = openpyxl.load_workbook(str(sub_path), read_only=True)
            if "Subscribers" in wb.sheetnames:
                ws = wb["Subscribers"]
                sub_count = sum(1 for r in ws.iter_rows(min_row=2, values_only=True) if r[0])
        except Exception:
            pass

    # Newsletter exists?
    newsletter_exists = Path(NEWSLETTER).exists()
    newsletter_date   = None
    if newsletter_exists:
        mtime = Path(NEWSLETTER).stat().st_mtime
        newsletter_date = datetime.fromtimestamp(mtime).strftime("%B %d, %Y")

    return jsonify({
        "articles_fetched":   9,
        "subscribers":        sub_count,
        "emails_sent":        sub_count if job["status"] == "success" else 0,
        "failed":             0,
        "newsletter_ready":   newsletter_exists,
        "newsletter_date":    newsletter_date,
        "last_run_status":    job["status"],
        "last_run_started":   job["started_at"],
        "last_run_finished":  job["finished_at"],
    })


# ─────────────────────────────────────────────
if __name__ == "__main__":
    host = os.environ.get("FLASK_HOST", "0.0.0.0")
    port = int(os.environ.get("FLASK_PORT", 5000))
    
    print("=" * 50)
    print(" NewsletterAutomation Flask Bridge")
    print(f" http://localhost:{port}")
    print("=" * 50)
    print(f" UiPath exe  : {UIPATH_EXE}")
    print(f" Project     : {PROJECT_PATH}")
    print(f" Subscribers : {SUBSCRIBERS}")
    print(f" Newsletter  : {NEWSLETTER}")
    print(f" Website     : {SITE_DIR}")
    print("=" * 50)
    app.run(host=host, port=port, debug=False, threaded=True)
