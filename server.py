"""
NAS Panel — Backend (server.py)
Roda direto no Windows com Python, ou via Docker.

Configuração via variáveis de ambiente (ou edite os defaults abaixo):
  NAS_PASSWORD  — senha do painel       (default: admin)
  NAS_NAME      — nome exibido no topo  (default: hostname)
  ALLOWED_PATHS — drives liberados para o file manager, separados por vírgula
                  (default: vazio = todos os discos detectados automaticamente)
"""

import os, sys, time, json, socket, platform, threading, shutil, queue
from datetime import datetime, timedelta
from pathlib import Path
from functools import wraps

# ── Deps ──────────────────────────────────────────────────────────────────────
try:
    from flask import Flask, jsonify, request, send_file, abort, Response, stream_with_context
    from flask_cors import CORS
except ImportError:
    sys.exit("[ERRO] Execute: pip install flask flask-cors")

try:
    import psutil
except ImportError:
    sys.exit("[ERRO] Execute: pip install psutil")

IS_WINDOWS = platform.system() == "Windows"

def get_cpu_model():
    """Get exact CPU model name (e.g., 'Intel Core i7-8700') instead of family."""
    if IS_WINDOWS:
        try:
            import subprocess
            result = subprocess.run(
                ["wmic", "cpu", "get", "name"],
                capture_output=True, text=True, timeout=5
            )
            lines = result.stdout.strip().split("\n")
            for line in lines:
                line = line.strip()
                if line and line.lower() != "name":
                    return line.strip()
        except Exception:
            pass
    return platform.processor() or "Unknown"

# ── Config ────────────────────────────────────────────────────────────────────
USERNAME  = os.environ.get("NAS_USER", "dell")
PASSWORD  = os.environ.get("NAS_PASSWORD", "poqw")
NAS_NAME  = os.environ.get("NAS_NAME", socket.gethostname())

_raw      = os.environ.get("ALLOWED_PATHS", "")
ALLOWED_PATHS = [p.strip() for p in _raw.split(",") if p.strip()]

# ── Flask ─────────────────────────────────────────────────────────────────────
app = Flask(__name__, static_folder="frontend", static_url_path="")
CORS(app, resources={r"/api/*": {"origins": "*"}})

# ── SSE hotplug bus ───────────────────────────────────────────────────────────
# Each connected browser gets its own queue; we push events from the watcher.
_sse_clients: list[queue.Queue] = []
_sse_lock = threading.Lock()

def sse_broadcast(event: str, data: dict):
    msg = f"event: {event}\ndata: {json.dumps(data)}\n\n"
    with _sse_lock:
        dead = []
        for q in _sse_clients:
            try:
                q.put_nowait(msg)
            except queue.Full:
                dead.append(q)
        for q in dead:
            _sse_clients.remove(q)

# ── Hotplug watcher (background thread) ───────────────────────────────────────
def _snapshot():
    """Return a dict of mountpoint → disk_usage for all current partitions."""
    snap = {}
    for p in psutil.disk_partitions(all=False):
        if not p.fstype:
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
            snap[p.mountpoint] = {
                "path":    p.mountpoint,
                "fstype":  p.fstype,
                "device":  p.device,
                "total":   u.total,
                "used":    u.used,
                "free":    u.free,
                "percent": round(u.percent, 1),
                "status":  "critical" if u.percent >= 90 else "warning" if u.percent >= 75 else "ok",
                "total_h": human(u.total),
                "used_h":  human(u.used),
                "free_h":  human(u.free),
            }
        except (PermissionError, FileNotFoundError):
            pass
    return snap

def _hotplug_watcher():
    prev = _snapshot()
    while True:
        time.sleep(2)
        try:
            curr = _snapshot()
            added   = {k: v for k, v in curr.items() if k not in prev}
            removed = {k: v for k, v in prev.items() if k not in curr}

            for path, info in added.items():
                print(f"[hotplug] + connected: {path}")
                sse_broadcast("drive_connected", {"drive": info})

            for path, info in removed.items():
                print(f"[hotplug] - removed:   {path}")
                sse_broadcast("drive_removed", {"path": path, "label": path})

            prev = curr
        except Exception as e:
            print(f"[hotplug] watcher error: {e}")

# ── Helpers ───────────────────────────────────────────────────────────────────
def human(n):
    for u in ("B","KB","MB","GB","TB","PB"):
        if n < 1024: return f"{n:.1f}{u}"
        n /= 1024
    return f"{n:.1f}PB"

def uptime_str():
    d = timedelta(seconds=time.time() - psutil.boot_time())
    days, rem = d.days, d.seconds
    h, rem = divmod(rem, 3600)
    m = rem // 60
    parts = []
    if days: parts.append(f"{days}d")
    if h:    parts.append(f"{h}h")
    parts.append(f"{m}m")
    return " ".join(parts)

def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80)); ip = s.getsockname()[0]; s.close()
        return ip
    except Exception:
        return "127.0.0.1"

def allowed_roots():
    if ALLOWED_PATHS:
        return ALLOWED_PATHS
    # Always live — reads current partitions at call time
    return [p.mountpoint for p in psutil.disk_partitions(all=False) if p.fstype]

def path_allowed(path):
    real = os.path.realpath(path)
    return any(real.startswith(os.path.realpath(r)) for r in allowed_roots())

def safe_scan(path):
    entries = []
    try:
        with os.scandir(path) as it:
            for e in it:
                try:
                    st = e.stat()
                    entries.append({
                        "name":     e.name,
                        "path":     e.path,
                        "is_dir":   e.is_dir(follow_symlinks=False),
                        "size":     0 if e.is_dir() else st.st_size,
                        "size_h":   "—" if e.is_dir() else human(st.st_size),
                        "modified": datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y %H:%M"),
                        "ext":      Path(e.name).suffix.lower().lstrip(".") if not e.is_dir() else "",
                    })
                except (PermissionError, OSError):
                    pass
    except PermissionError:
        pass
    dirs  = sorted([x for x in entries if     x["is_dir"]], key=lambda x: x["name"].lower())
    files = sorted([x for x in entries if not x["is_dir"]], key=lambda x: x["name"].lower())
    return dirs + files

# ── Auth ──────────────────────────────────────────────────────────────────────
def require_auth(f):
    @wraps(f)
    def decorated(*a, **kw):
        # Accept token via header OR query string (EventSource can't set headers)
        token = request.headers.get("X-NAS-Token") or request.args.get("token", "")
        if token != PASSWORD:
            return jsonify({"error": "Unauthorized"}), 401
        return f(*a, **kw)
    return decorated

# ── Routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return app.send_static_file("index.html")

@app.route("/health")
def health():
    return jsonify({"ok": True})

@app.route("/api/login", methods=["POST"])
def login():
    body = request.get_json(force=True) or {}
    user = body.get("username", "")
    pw   = body.get("password", "")
    if user == USERNAME and pw == PASSWORD:
        return jsonify({"ok": True, "token": PASSWORD, "name": NAS_NAME})
    return jsonify({"ok": False, "error": "Usuário ou senha incorretos"}), 401

@app.route("/api/status")
@require_auth
def api_status():
    return jsonify({
        "hostname": NAS_NAME,
        "ip":       local_ip(),
        "os":       f"{platform.system()} {platform.release()}",
        "uptime":   uptime_str(),
        "time":     datetime.now().strftime("%H:%M"),
    })

@app.route("/api/system")
@require_auth
def api_system():
    cpu   = psutil.cpu_percent(interval=0.3)
    freq  = psutil.cpu_freq()
    vm    = psutil.virtual_memory()
    sw    = psutil.swap_memory()

    procs = []
    for p in psutil.process_iter(["pid","name","cpu_percent","memory_percent","status"]):
        try:
            procs.append({
                "pid":  p.info["pid"],
                "name": p.info["name"],
                "cpu":  round(p.info["cpu_percent"] or 0, 1),
                "mem":  round(p.info["memory_percent"] or 0, 1),
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    procs.sort(key=lambda x: x["cpu"], reverse=True)

    temps = []
    try:
        raw = psutil.sensors_temperatures()
        for chip, entries in raw.items():
            for e in entries:
                temps.append({"name": f"{chip} {e.label or 'Core'}", "value": round(e.current, 1)})
    except Exception:
        pass

    return jsonify({
        "cpu": {
            "percent":  round(cpu, 1),
            "cores":    psutil.cpu_count(logical=False),
            "threads":  psutil.cpu_count(logical=True),
            "per_core": psutil.cpu_percent(percpu=True, interval=None),
            "freq_mhz": round(freq.current) if freq else 0,
            "model":    get_cpu_model(),
        },
        "ram": {
            "percent":   vm.percent,
            "total":     human(vm.total),
            "used":      human(vm.used),
            "available": human(vm.available),
        },
        "swap": {
            "percent": sw.percent,
            "total":   human(sw.total),
            "used":    human(sw.used),
        },
        "temperatures": temps,
        "processes":    procs[:10],
    })

@app.route("/api/drives")
@require_auth
def api_drives():
    """Always live — calls psutil.disk_partitions() fresh every request."""
    snap = _snapshot()
    roots = allowed_roots()
    drives = [v for k, v in snap.items() if k in roots] if ALLOWED_PATHS else list(snap.values())
    return jsonify({"drives": drives})

@app.route("/api/network")
@require_auth
def api_network():
    n1 = psutil.net_io_counters()
    time.sleep(0.5)
    n2 = psutil.net_io_counters()
    rx = (n2.bytes_recv - n1.bytes_recv) * 2
    tx = (n2.bytes_sent - n1.bytes_sent) * 2
    return jsonify({
        "download_bps": rx,
        "upload_bps":   tx,
        "download_h":   human(rx) + "/s",
        "upload_h":     human(tx) + "/s",
        "total_recv":   human(n2.bytes_recv),
        "total_sent":   human(n2.bytes_sent),
    })

# ── SSE endpoint ──────────────────────────────────────────────────────────────
@app.route("/api/events")
@require_auth
def api_events():
    """
    Server-Sent Events stream — browser connects once, receives push
    notifications for drive_connected and drive_removed without polling.
    """
    q = queue.Queue(maxsize=32)
    with _sse_lock:
        _sse_clients.append(q)

    def stream():
        # Send initial heartbeat so browser knows connection is alive
        yield "event: connected\ndata: {}\n\n"
        try:
            while True:
                try:
                    msg = q.get(timeout=20)
                    yield msg
                except queue.Empty:
                    yield ": heartbeat\n\n"   # keep-alive comment
        except GeneratorExit:
            pass
        finally:
            with _sse_lock:
                if q in _sse_clients:
                    _sse_clients.remove(q)

    return Response(
        stream_with_context(stream()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control":    "no-cache",
            "X-Accel-Buffering":"no",
            "Connection":       "keep-alive",
        }
    )

# ── File Manager ──────────────────────────────────────────────────────────────
@app.route("/api/files")
@require_auth
def api_files():
    path = request.args.get("path", "").strip()
    if not path:
        roots = allowed_roots()
        snap  = _snapshot()
        entries = []
        for r in roots:
            info = snap.get(r, {})
            entries.append({
                "name":     r,
                "path":     r,
                "is_dir":   True,
                "size":     0,
                "size_h":   info.get("total_h", "—"),
                "modified": "—",
                "ext":      "",
            })
        return jsonify({"path": "", "parent": None, "entries": entries})

    path = os.path.normpath(path)
    if not path_allowed(path):
        return jsonify({"error": "Acesso negado"}), 403
    if not os.path.isdir(path):
        return jsonify({"error": "Caminho inválido"}), 404

    parent = str(Path(path).parent)
    if parent == path:
        parent = ""

    return jsonify({"path": path, "parent": parent, "entries": safe_scan(path)})

@app.route("/api/download")
@require_auth
def api_download():
    path = request.args.get("path", "")
    if not path or not path_allowed(path) or not os.path.isfile(path):
        abort(404)
    return send_file(path, as_attachment=True)

@app.route("/api/upload", methods=["POST"])
@require_auth
def api_upload():
    dest  = request.form.get("path", "")
    if not dest or not path_allowed(dest):
        return jsonify({"error": "Acesso negado"}), 403
    files = request.files.getlist("file")
    saved, errors = [], []
    for f in files:
        fname = f.filename.replace("/","_").replace("\\","_")
        try:
            f.save(os.path.join(dest, fname))
            saved.append(fname)
        except Exception as e:
            errors.append({"file": fname, "error": str(e)})
    return jsonify({"ok": not errors, "saved": saved, "errors": errors})

@app.route("/api/delete", methods=["POST"])
@require_auth
def api_delete():
    path = (request.get_json(force=True) or {}).get("path", "")
    if not path or not path_allowed(path):
        return jsonify({"error": "Acesso negado"}), 403
    try:
        if os.path.isfile(path):   os.remove(path)
        elif os.path.isdir(path):  shutil.rmtree(path)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/rename", methods=["POST"])
@require_auth
def api_rename():
    data = request.get_json(force=True) or {}
    src, name = data.get("path",""), data.get("new_name","").strip()
    if not src or not name or not path_allowed(src):
        return jsonify({"error": "Inválido"}), 400
    dst = os.path.join(os.path.dirname(src), name)
    try:
        os.rename(src, dst)
        return jsonify({"ok": True, "new_path": dst})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/mkdir", methods=["POST"])
@require_auth
def api_mkdir():
    data   = request.get_json(force=True) or {}
    parent = data.get("path","")
    name   = data.get("name","").strip()
    if not parent or not name or not path_allowed(parent):
        return jsonify({"error": "Inválido"}), 400
    new_dir = os.path.join(parent, name)
    try:
        os.makedirs(new_dir, exist_ok=False)
        return jsonify({"ok": True, "path": new_dir})
    except FileExistsError:
        return jsonify({"error": "Já existe"}), 409
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/action", methods=["POST"])
@require_auth
def api_action():
    action = (request.get_json(force=True) or {}).get("action","")
    if action == "shutdown":
        threading.Timer(2, lambda: os.system("shutdown /s /t 5 2>nul || shutdown -h now")).start()
        return jsonify({"ok": True, "msg": "Desligando em 5 segundos…"})
    if action == "restart":
        threading.Timer(2, lambda: os.system("shutdown /r /t 5 2>nul || reboot")).start()
        return jsonify({"ok": True, "msg": "Reiniciando em 5 segundos…"})
    return jsonify({"error": "Ação desconhecida"}), 400

# ── Boot ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    psutil.cpu_percent(interval=None)   # seed first sample

    # Start hotplug watcher
    t = threading.Thread(target=_hotplug_watcher, daemon=True)
    t.start()

    ip = local_ip()
    print()
    print("╔══════════════════════════════════════════╗")
    print(f"║  NAS Panel                               ║")
    print(f"║  Local:     http://localhost:5000        ║")
    print(f"║  Rede:      http://{ip:<20} ║")
    print(f"║  Senha:     {PASSWORD:<29} ║")
    print(f"║  Nome:      {NAS_NAME:<29} ║")
    print("╚══════════════════════════════════════════╝")
    print()

    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
