import base64
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from flask import Flask, Response, jsonify, request, send_file, send_from_directory

app = Flask(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
JOBS_DIR = os.path.join(BASE_DIR, "jobs")
os.makedirs(JOBS_DIR, exist_ok=True)


def clean_id(val, default=""):
    s = re.sub(r"[^a-zA-Z0-9_-]", "", str(val or ""))
    return s[:64] if s else default


def clean_target(val):
    return re.sub(r"[^a-zA-Z0-9_.-]", "", str(val or ""))


def get_job_dir(sid):
    d = os.path.join(JOBS_DIR, clean_id(sid, "default"))
    os.makedirs(d, exist_ok=True)
    return d


def write_task_state(work_dir, task_id, data):
    p = os.path.join(work_dir, f"task_{task_id}.json")
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, p)


TASK_QUEUE = queue.Queue()
QUEUE_LOCK = threading.Lock()
QUEUE_ORDER = []
CURRENT_TASK_ID = None


def _ffmpeg_worker():
    global CURRENT_TASK_ID
    while True:
        task_id, work_dir, fn = TASK_QUEUE.get()
        with QUEUE_LOCK:
            if task_id in QUEUE_ORDER:
                QUEUE_ORDER.remove(task_id)
            CURRENT_TASK_ID = task_id
        try:
            write_task_state(work_dir, task_id, {"ok": True, "status": "running"})
            result = fn()
            write_task_state(work_dir, task_id, {"ok": True, "status": "done", **(result or {})})
        except Exception as e:
            write_task_state(work_dir, task_id, {"ok": False, "status": "error", "error": str(e)[:300]})
        finally:
            with QUEUE_LOCK:
                if CURRENT_TASK_ID == task_id:
                    CURRENT_TASK_ID = None
            TASK_QUEUE.task_done()


_worker_thread = threading.Thread(target=_ffmpeg_worker, daemon=True)
_worker_thread.start()


def start_bg_task(work_dir, fn):
    task_id = uuid.uuid4().hex[:12]
    with QUEUE_LOCK:
        QUEUE_ORDER.append(task_id)
        ahead = (1 if CURRENT_TASK_ID else 0) + len(QUEUE_ORDER) - 1
    write_task_state(work_dir, task_id, {"ok": True, "status": "queued", "ahead": ahead})
    TASK_QUEUE.put((task_id, work_dir, fn))
    return task_id


@app.get("/api/task/<sid>/<task_id>")
def get_task(sid, task_id):
    sid = clean_id(sid)
    tid = clean_id(task_id)
    if not sid or not tid:
        return jsonify(ok=False, status="error", error="invalid_params"), 400
    p = os.path.join(get_job_dir(sid), f"task_{tid}.json")
    if not os.path.exists(p):
        return jsonify(ok=False, status="error", error="task_not_found"), 404
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)
    if data.get("status") == "queued":
        with QUEUE_LOCK:
            idx = QUEUE_ORDER.index(tid) if tid in QUEUE_ORDER else 0
            ahead = (1 if CURRENT_TASK_ID and CURRENT_TASK_ID != tid else 0) + idx
        data["ahead"] = ahead
    return jsonify(data)


def cleanup_old_jobs(max_age_sec=7200):
    now = time.time()
    try:
        for name in os.listdir(JOBS_DIR):
            p = os.path.join(JOBS_DIR, name)
            if os.path.isdir(p) and (now - os.path.getmtime(p)) > max_age_sec:
                shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass


ABACUS_NS = "pipi-fofb-jini"


def hit_counter(key):
    def _run():
        try:
            url = f"https://abacus.jasoncameron.dev/hit/{ABACUS_NS}/{key}"
            req = urllib.request.Request(url, headers={"User-Agent": "pipi-ultrasound/1.0"})
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                resp.read()
        except Exception:
            pass
    threading.Thread(target=_run, daemon=True).start()


def get_counter(key):
    try:
        url = f"https://abacus.jasoncameron.dev/get/{ABACUS_NS}/{key}"
        req = urllib.request.Request(url, headers={"User-Agent": "pipi-ultrasound/1.0"})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return int(data.get("value", 0))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return 0
        return None
    except Exception:
        return None


@app.get("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.post("/api/visit")
def track_visit():
    hit_counter("visits")
    print("[STATS] visit", flush=True)
    return jsonify(ok=True)


@app.post("/api/photo_save")
def track_photo_save():
    hit_counter("photos")
    print("[STATS] photo_save", flush=True)
    return jsonify(ok=True)


@app.get("/api/stats")
def api_stats():
    return jsonify(
        ok=True,
        visits=get_counter("visits"),
        photos=get_counter("photos"),
        videos=get_counter("videos"),
        downloads=get_counter("downloads"),
    )


@app.get("/stats")
def stats_page():
    v = get_counter("visits")
    p = get_counter("photos")
    vid = get_counter("videos")
    dl = get_counter("downloads")
    fmt = lambda x: f"{x:,}" if isinstance(x, int) else "-"
    html = f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>초음파 레이아웃 이용 통계</title>
<style>
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo",sans-serif; background:#111; color:#fff; display:flex; min-height:100vh; align-items:center; justify-content:center; padding:20px; box-sizing:border-box; }}
  .card {{ width:100%; max-width:380px; background:#1c1c1e; border-radius:20px; padding:24px; box-shadow:0 12px 32px rgba(0,0,0,.4); }}
  h1 {{ margin:0 0 6px; font-size:20px; }}
  .sub {{ margin:0 0 20px; font-size:13px; color:#9a9aa0; }}
  .grid {{ display:grid; grid-template-columns:1fr 1fr; gap:12px; }}
  .box {{ background:#2c2c2e; border-radius:14px; padding:14px; }}
  .label {{ font-size:12px; color:#a1a1a6; margin-bottom:6px; }}
  .num {{ font-size:26px; font-weight:700; }}
  .btn {{ margin-top:18px; width:100%; border:0; border-radius:12px; padding:12px; font-size:15px; font-weight:600; background:#fff; color:#111; cursor:pointer; }}
</style>
</head>
<body>
  <div class="card">
    <h1>📊 이용 통계</h1>
    <p class="sub">초음파 레이아웃 (pipi-fofb.onrender.com)</p>
    <div class="grid">
      <div class="box"><div class="label">방문 횟수</div><div class="num">{fmt(v)}</div></div>
      <div class="box"><div class="label">영상 완성</div><div class="num">{fmt(vid)}</div></div>
      <div class="box"><div class="label">영상 다운로드</div><div class="num">{fmt(dl)}</div></div>
      <div class="box"><div class="label">사진 저장</div><div class="num">{fmt(p)}</div></div>
    </div>
    <button class="btn" onclick="location.reload()">새로고침</button>
  </div>
</body>
</html>"""
    return Response(html, mimetype="text/html")


@app.get("/api/load")
def load():
    return jsonify(ok=True)


@app.get("/api/has_media")
def has_media():
    sid = clean_id(request.args.get("sid"))
    target = clean_target(request.args.get("target"))
    if not sid or not target:
        return jsonify(exists=False)
    p = os.path.join(get_job_dir(sid), target)
    return jsonify(exists=os.path.exists(p) and os.path.getsize(p) > 1000)


@app.get("/api/slot_thumb")
def slot_thumb():
    sid = clean_id(request.args.get("sid"))
    target = clean_target(request.args.get("target"))
    if not sid or not target:
        return ("", 404)
    p = os.path.join(get_job_dir(sid), target)
    if not os.path.exists(p) or os.path.getsize(p) <= 1000:
        return ("", 404)
    cmd = ["ffmpeg", "-y", "-ss", "0.1", "-i", p, "-vframes", "1", "-f", "image2pipe", "-vcodec", "png", "-"]
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode != 0 or not res.stdout:
        cmd2 = ["ffmpeg", "-y", "-i", p, "-vframes", "1", "-f", "image2pipe", "-vcodec", "png", "-"]
        res = subprocess.run(cmd2, capture_output=True)
    if res.returncode != 0 or not res.stdout:
        return ("", 404)
    return Response(res.stdout, mimetype="image/png")


@app.post("/api/chunk")
def upload_chunk():
    sid = clean_id(request.args.get("sid"))
    uid = clean_id(request.args.get("upload_id"))
    idx_arg = request.args.get("index", None)
    if sid and uid and idx_arg is not None:
        idx = int(idx_arg)
        raw = request.get_data()
    else:
        body = request.get_json(silent=True) or {}
        sid = clean_id(body.get("sid"))
        uid = clean_id(body.get("upload_id"))
        idx = int(body.get("index", -1))
        b64 = str(body.get("data", ""))
        raw = base64.b64decode(b64) if b64 else b""
    if not sid or not uid or idx < 0 or not raw:
        return jsonify(ok=False, error="invalid_params"), 400

    chunk_dir = os.path.join(get_job_dir(sid), "chunks", uid)
    os.makedirs(chunk_dir, exist_ok=True)
    with open(os.path.join(chunk_dir, f"{idx:05d}.bin"), "wb") as f:
        f.write(raw)
    return jsonify(ok=True, index=idx, bytes=len(raw))


@app.post("/api/finish_file")
def finish_file():
    body = request.get_json(silent=True) or {}
    sid = clean_id(body.get("sid"))
    uid = clean_id(body.get("upload_id"))
    total = int(body.get("total", 0))
    target = clean_target(body.get("target"))
    is_video = bool(body.get("is_video", False))
    box_w = int(body.get("box_w", 288))
    box_h = int(body.get("box_h", 216))
    fit = "contain" if body.get("fit") == "contain" else "cover"

    if not sid or not uid or total <= 0 or not target:
        return jsonify(ok=False, error="invalid_params"), 400

    work_dir = get_job_dir(sid)
    chunk_dir = os.path.join(work_dir, "chunks", uid)
    raw_path = os.path.join(work_dir, f"raw_{target}")
    final_path = os.path.join(work_dir, target)

    with open(raw_path, "wb") as out:
        for i in range(total):
            p = os.path.join(chunk_dir, f"{i:05d}.bin")
            if not os.path.exists(p):
                return jsonify(ok=False, error=f"missing_chunk_{i}"), 400
            with open(p, "rb") as cf:
                out.write(cf.read())
    shutil.rmtree(chunk_dir, ignore_errors=True)

    if is_video:
        if fit == "contain":
            vf = (
                f"scale={box_w}:{box_h}:force_original_aspect_ratio=decrease,"
                f"pad={box_w}:{box_h}:(ow-iw)/2:(oh-ih)/2:color=0x0a0a0a,setsar=1"
            )
        else:
            vf = (
                f"scale={box_w}:{box_h}:force_original_aspect_ratio=increase,"
                f"crop={box_w}:{box_h},setsar=1"
            )
        cmd = [
            "ffmpeg", "-y", "-threads", "1", "-stream_loop", "-1", "-i", raw_path,
            "-t", "10", "-r", "24", "-vf", vf,
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
            "-pix_fmt", "yuv420p", "-an", final_path
        ]

        def prep_job():
            res = subprocess.run(cmd, capture_output=True, text=True)
            try:
                os.remove(raw_path)
            except OSError:
                pass
            if res.returncode != 0:
                raise RuntimeError("ffmpeg_prep_failed: " + res.stderr[-250:])
            return {"target": target}

        task_id = start_bg_task(work_dir, prep_job)
        return jsonify(ok=True, pending=True, task_id=task_id)
    else:
        os.replace(raw_path, final_path)

    return jsonify(ok=True, target=target)


@app.post("/api/render_video")
def render_video():
    cleanup_old_jobs()
    body = request.get_json(silent=True) or {}
    sid = clean_id(body.get("sid"))
    slots = body.get("slots", [])
    W = int(body.get("width", 1080))
    H = int(body.get("height", 1350))
    box_w = int(body.get("box_w", 0))
    box_h = int(body.get("box_h", 0))

    if not sid:
        return jsonify(ok=False, error="missing_sid"), 400

    work_dir = get_job_dir(sid)
    cover_path = os.path.join(work_dir, "cover.png")
    out_path = os.path.join(work_dir, "export.mp4")

    if not os.path.exists(cover_path):
        return jsonify(ok=False, error="missing_cover"), 400

    valid_slots = []
    for s in slots:
        target = clean_target(s.get("target"))
        vpath = os.path.join(work_dir, target)
        if not target or not os.path.exists(vpath):
            continue
        valid_slots.append({
            "vpath": vpath,
            "x": int(s.get("x", 0)),
            "y": int(s.get("y", 0)),
        })

    def run_pass(base_is_image, base_path, batch, pass_out, is_final):
        if base_is_image:
            inputs = ["-loop", "1", "-t", "10", "-i", base_path]
            filter_parts = ["[0:v]fps=24,format=yuv420p[base0]"]
        else:
            inputs = ["-i", base_path]
            filter_parts = ["[0:v]setpts=PTS-STARTPTS[base0]"]

        last_label = "base0"
        in_idx = 1
        for item in batch:
            inputs.extend(["-stream_loop", "-1", "-i", item["vpath"]])
            out_label = f"base{in_idx}"
            scale_f = f"scale={box_w}:{box_h}:flags=lanczos," if (box_w > 0 and box_h > 0) else ""
            filter_parts.append(
                f"[{in_idx}:v]{scale_f}setpts=PTS-STARTPTS+0.08/TB[v{in_idx}];"
                f"[{last_label}][v{in_idx}]overlay=x={item['x']}:y={item['y']}:enable='gte(t,0.08)':shortest=1[{out_label}]"
            )
            last_label = out_label
            in_idx += 1

        preset = "veryfast" if is_final else "ultrafast"
        crf = "19" if is_final else "15"
        extra = ["-movflags", "+faststart"] if is_final else []
        cmd = [
            "ffmpeg", "-y", "-threads", "1", *inputs,
            "-filter_complex", ";".join(filter_parts),
            "-map", f"[{last_label}]",
            "-t", "10", "-r", "24",
            "-c:v", "libx264", "-preset", preset, "-crf", crf,
            "-pix_fmt", "yuv420p", *extra,
            "-an", pass_out
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not os.path.exists(pass_out):
            raise RuntimeError("ffmpeg_render_failed: " + res.stderr[-250:])

    def render_job():
        if not valid_slots:
            run_pass(True, cover_path, [], out_path, True)
            hit_counter("videos")
            print("[STATS] video_rendered", flush=True)
            return {"size": os.path.getsize(out_path)}

        batch_size = 3
        batches = [valid_slots[i:i + batch_size] for i in range(0, len(valid_slots), batch_size)]
        prev_path = cover_path
        temp_files = []
        try:
            for bi, batch in enumerate(batches):
                is_first = (bi == 0)
                is_final = (bi == len(batches) - 1)
                pass_out = out_path if is_final else os.path.join(work_dir, f"tmp_pass_{bi}.mp4")
                if not is_final:
                    temp_files.append(pass_out)
                run_pass(is_first, prev_path, batch, pass_out, is_final)
                if not is_first and os.path.exists(prev_path):
                    try:
                        os.remove(prev_path)
                    except OSError:
                        pass
                prev_path = pass_out
        finally:
            for tf in temp_files:
                if os.path.exists(tf):
                    try:
                        os.remove(tf)
                    except OSError:
                        pass

        hit_counter("videos")
        print("[STATS] video_rendered", flush=True)
        return {"size": os.path.getsize(out_path)}

    task_id = start_bg_task(work_dir, render_job)
    return jsonify(ok=True, pending=True, task_id=task_id)


@app.get("/api/video/<sid>")
def serve_video(sid):
    p = os.path.join(get_job_dir(sid), "export.mp4")
    if not os.path.exists(p):
        return ("Not found", 404)
    return send_file(p, mimetype="video/mp4")


@app.get("/api/download/<sid>")
def download_video(sid):
    p = os.path.join(get_job_dir(sid), "export.mp4")
    if not os.path.exists(p):
        return ("Not found", 404)
    hit_counter("downloads")
    print("[STATS] video_download", flush=True)
    return send_file(p, mimetype="video/mp4", as_attachment=True, download_name="ultrasound-layout.mp4")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
