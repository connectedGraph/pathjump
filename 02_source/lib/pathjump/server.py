#!/usr/bin/env python3
"""pathjump：按路径最后一段（basename）搜索家目录，并在文件管理器或终端中打开。

约束：
  * 只匹配条目名，不读文件内容；
  * 扫描深度由请求给出，默认 3，范围 1-8；
  * 只监听回环地址，只允许打开家目录内已存在的路径。
"""

from __future__ import annotations

from collections import deque
import json
import os
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HOME = os.path.realpath(os.path.expanduser("~"))
BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
WEB = os.path.join(BASE, "web")

HOST = os.environ.get("PATHJUMP_HOST", "127.0.0.1")
PORT = int(os.environ.get("PATHJUMP_PORT", "9097"))

DEFAULT_DEPTH = 3
MIN_DEPTH, MAX_DEPTH = 1, 8
LIMIT = 400
SCAN_CAP = 4000

# 隐藏目录已整体跳过；这里只列非隐藏的高噪声目录，避免大深度时遍历代价失控。
SKIP_DIRS = {
    "node_modules", "__pycache__", "venv", ".venv", "site-packages",
    "target", "build", "dist-newstyle", ".git",
}

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


def load_assets() -> dict[str, bytes]:
    """把 web 资源读进内存；standalone 打包时这个常量会被替换为内嵌字面量。"""
    assets: dict[str, bytes] = {}
    for name in ("index.html", "style.css", "app.js"):
        try:
            with open(os.path.join(WEB, name), "rb") as fh:
                assets["/" + name] = fh.read()
        except OSError:
            continue
    return assets


ASSETS = load_assets()


def read_asset(rel: str) -> bytes | None:
    """源码模式每次读盘（改前端刷新即生效），内嵌模式从 ASSETS 取。"""
    if WEB:
        target = os.path.realpath(os.path.join(WEB, rel.lstrip("/")))
        if target.startswith(WEB + os.sep) and os.path.isfile(target):
            try:
                with open(target, "rb") as fh:
                    return fh.read()
            except OSError:
                return None
    return ASSETS.get(rel)


def scan(q: str, mode: str, depth: int) -> dict:
    ql = q.strip().lower()
    want_dirs = mode != "files"
    hits: list[dict] = []
    total_dirs = total_files = 0
    truncated = False
    queue: deque[tuple[str, int]] = deque([(HOME, 0)])
    started = time.perf_counter()

    while queue and not truncated:
        cur, level = queue.popleft()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    name = entry.name
                    if name.startswith("."):
                        continue
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        continue
                    if is_dir:
                        total_dirs += 1
                        if name in SKIP_DIRS:
                            continue
                        if level + 1 < depth:
                            queue.append((entry.path, level + 1))
                    else:
                        total_files += 1
                    if is_dir != want_dirs:
                        continue
                    if ql and ql not in name.lower():
                        continue
                    if len(hits) >= SCAN_CAP:
                        truncated = True
                        break
                    try:
                        mtime = entry.stat(follow_symlinks=False).st_mtime
                    except OSError:
                        mtime = 0.0
                    hits.append({
                        "name": name,
                        "path": entry.path,
                        "rel": os.path.relpath(entry.path, HOME),
                        "dir": is_dir,
                        "mtime": round(mtime, 3),
                    })
        except OSError:
            continue

    if ql:
        def rank(h: dict) -> tuple:
            low = h["name"].lower()
            weight = 0 if low == ql else 1 if low.startswith(ql) else 2
            depth_rank = h["rel"].count(os.sep)
            return (depth_rank, weight, -h["mtime"], len(h["rel"]))

        hits.sort(key=rank)
    else:
        hits.clear()

    elapsed = round((time.perf_counter() - started) * 1000)

    return {
        "q": q,
        "mode": "files" if mode == "files" else "dirs",
        "depth": depth,
        "limit": LIMIT,
        "hits": min(len(hits), LIMIT),
        "truncated": truncated or len(hits) > LIMIT,
        "total": {"dirs": total_dirs, "files": total_files},
        "scannedMs": elapsed,
        "results": hits[:LIMIT],
    }


def graphical_env() -> dict:
    """补齐从 systemd user 服务派生的图形会话变量。"""
    env = os.environ.copy()
    runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    env["XDG_RUNTIME_DIR"] = runtime
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime}/bus")
    if not env.get("WAYLAND_DISPLAY"):
        try:
            for name in sorted(os.listdir(runtime)):
                if name.startswith("wayland-") and not name.endswith(".lock"):
                    env["WAYLAND_DISPLAY"] = name
                    break
        except OSError:
            pass
    env.setdefault("DISPLAY", ":0")
    return env


def launch(argv: list[str]) -> None:
    subprocess.Popen(
        argv,
        env=graphical_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        cwd=HOME,
    )


def open_target(path: str, target: str) -> tuple[int, dict]:
    real = os.path.realpath(path)
    if real != HOME and not real.startswith(HOME + os.sep):
        return 400, {"ok": False, "error": "outside home"}
    if not os.path.exists(real):
        return 404, {"ok": False, "error": "not found"}
    try:
        if target == "term":
            workdir = real if os.path.isdir(real) else os.path.dirname(real)
            launch(["cosmic-term", "-w", workdir])
        else:
            launch(["cosmic-files", real])
    except OSError as exc:
        return 500, {"ok": False, "error": f"launch failed: {exc.strerror or exc}"}
    return 200, {"ok": True}


class Handler(BaseHTTPRequestHandler):
    server_version = "pathjump"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    def send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", MIME[".json"])
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_asset(self, rel: str) -> None:
        body = read_asset(rel)
        if body is None:
            self.send_json(404, {"ok": False, "error": "not found"})
            return
        ext = os.path.splitext(rel)[1].lower()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path == "/api/health":
            self.send_json(200, {"ok": True, "home": HOME, "port": PORT})
            return
        if url.path == "/api/search":
            params = parse_qs(url.query)
            q = params.get("q", [""])[0]
            mode = params.get("mode", ["dirs"])[0]
            try:
                depth = int(params.get("depth", [str(DEFAULT_DEPTH)])[0])
            except ValueError:
                depth = DEFAULT_DEPTH
            depth = max(MIN_DEPTH, min(MAX_DEPTH, depth))
            self.send_json(200, scan(q, mode, depth))
            return
        self.send_asset("/index.html" if url.path in ("/", "/index.html") else url.path)

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/open":
            self.send_json(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > 65536:
            self.send_json(400, {"ok": False, "error": "bad body"})
            return
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self.send_json(400, {"ok": False, "error": "bad json"})
            return
        path = str(data.get("path") or "")
        target = "term" if data.get("target") == "term" else "files"
        if not path:
            self.send_json(400, {"ok": False, "error": "missing path"})
            return
        status, payload = open_target(path, target)
        self.send_json(status, payload)


def main() -> int:
    if not ASSETS and not (WEB and os.path.isdir(WEB)):
        print("missing web assets", file=sys.stderr)
        return 1
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"pathjump on http://{HOST}:{PORT}/  home={HOME}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
