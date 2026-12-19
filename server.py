#!/usr/bin/env python3
"""LAN Drop: realtime LAN clipboard & file broadcast server (zero dependencies)."""

from __future__ import annotations

import json
import mimetypes
import os
import queue
import re
import secrets
import sys
import threading
import time
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("LAN_DROP_DATA_DIR", str(BASE_DIR / "data"))).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
MSG_FILE = DATA_DIR / "messages.json"
STATIC_DIR = BASE_DIR / "static"

HOST = os.environ.get("LAN_DROP_HOST", "0.0.0.0")
PORT = int(os.environ.get("LAN_DROP_PORT", "8283"))
MAX_UPLOAD_BYTES = int(os.environ.get("LAN_DROP_MAX_UPLOAD_BYTES", str(500 * 1024 * 1024)))
MAX_MESSAGES = 300

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".ico", ".heic"}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".avi"}

_lock = threading.RLock()
_messages: list[dict] = []
_subscribers: list[queue.Queue] = []


def sanitize_filename(raw: str) -> str:
    name = (raw or "file").replace("\\", "/").split("/")[-1].strip()
    name = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]+', "_", name).strip(". ")
    if not name:
        name = "file"
    if len(name) > 160:
        stem, ext = os.path.splitext(name)
        name = stem[:140] + ext[:20]
    return name


def load_messages() -> None:
    global _messages
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    if not MSG_FILE.exists():
        _messages = []
        return
    try:
        data = json.loads(MSG_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            _messages = data[-MAX_MESSAGES:]
    except Exception:
        _messages = []


def save_messages() -> None:
    tmp = DATA_DIR / f".messages.{secrets.token_hex(4)}.tmp"
    tmp.write_text(json.dumps(_messages, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, MSG_FILE)


def broadcast(event: str, payload: dict) -> None:
    msg = f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
    with _lock:
        dead = []
        for q in _subscribers:
            try:
                q.put_nowait(msg)
            except queue.Full:
                dead.append(q)
        for q in dead:
            if q in _subscribers:
                _subscribers.remove(q)


def detect_kind(filename: str, content_type: str = "") -> str:
    ext = Path(filename).suffix.lower()
    if ext in IMAGE_EXTS or content_type.startswith("image/"):
        return "image"
    if ext in VIDEO_EXTS or content_type.startswith("video/"):
        return "video"
    return "file"


def now_record_time() -> tuple[float, str]:
    ts = time.time()
    return ts, datetime.fromtimestamp(ts).strftime("%m-%d %H:%M:%S")


def safe_upload_path(stored_name: str) -> Path:
    if not stored_name or "/" in stored_name or "\\" in stored_name or ".." in stored_name:
        raise ValueError("Invalid file key")
    target = (UPLOAD_DIR / stored_name).resolve()
    target.relative_to(UPLOAD_DIR.resolve())
    return target


def add_message(entry: dict) -> dict:
    with _lock:
        _messages.append(entry)
        removed = []
        while len(_messages) > MAX_MESSAGES:
            # Prefer evicting oldest unpinned message
            idx = next((i for i, m in enumerate(_messages) if not m.get("pinned")), 0)
            removed.append(_messages.pop(idx))
        for old in removed:
            sname = old.get("stored_name")
            if sname:
                try:
                    safe_upload_path(sname).unlink(missing_ok=True)
                except Exception:
                    pass
        save_messages()
    broadcast("new", entry)
    return entry


def parse_sender_header(raw: str) -> str:
    if not raw:
        return "未知设备"
    try:
        decoded = urllib.parse.unquote(raw).strip()
    except Exception:
        decoded = raw.strip()
    return decoded[:40] or "未知设备"


def guess_device_name(ua: str) -> str:
    ua_l = (ua or "").lower()
    if "iphone" in ua_l:
        return "iPhone"
    if "ipad" in ua_l:
        return "iPad"
    if "android" in ua_l:
        return "Android"
    if "macintosh" in ua_l or "mac os x" in ua_l:
        return "Mac"
    if "windows" in ua_l:
        return "Windows 电脑"
    if "linux" in ua_l:
        return "Linux 设备"
    return "局域网设备"


class LanDropHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SillreLanDrop/1.0"

    def log_message(self, format: str, *args) -> None:
        if "/api/events" in (args[0] if args else ""):
            return
        sys.stderr.write(f"[{datetime.now().strftime('%H:%M:%S')}] {self.address_string()} - {format % args}\n")

    def _sec_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")

    def _cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Sender, X-Filename")

    def _send_json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._sec_headers()
        self._cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(
        self,
        code: int,
        data: bytes,
        content_type: str,
        filename: Optional[str] = None,
        inline: bool = False,
        cache_control: str = "no-store",
    ) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache_control)
        self._sec_headers()
        self._cors_headers()
        if filename is not None:
            disp = "inline" if inline else "attachment"
            quoted = urllib.parse.quote(filename)
            fallback = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in filename)
            self.send_header("Content-Disposition", f"{disp}; filename=\"{fallback}\"; filename*=UTF-8''{quoted}")
        self.end_headers()
        self.wfile.write(data)

    def _send_file_stream(
        self,
        path: Path,
        content_type: str,
        filename: str,
        inline: bool = False,
    ) -> None:
        size = path.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "private, max-age=3600")
        self._sec_headers()
        self._cors_headers()
        disp = "inline" if inline else "attachment"
        quoted = urllib.parse.quote(filename)
        fallback = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in filename)
        self.send_header("Content-Disposition", f"{disp}; filename=\"{fallback}\"; filename*=UTF-8''{quoted}")
        self.end_headers()
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    break

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length > 10 * 1024 * 1024:
            raise ValueError("内容过大")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def _parse(self) -> tuple[str, dict[str, list[str]]]:
        parsed = urllib.parse.urlparse(self.path)
        return parsed.path, urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

    def _find_msg(self, msg_id: str) -> Optional[dict]:
        with _lock:
            for m in _messages:
                if m.get("id") == msg_id:
                    return m
        return None

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        path, qs = self._parse()

        if path in ("/", "/index.html"):
            index_file = STATIC_DIR / "index.html"
            self._send_bytes(200, index_file.read_bytes(), "text/html; charset=utf-8")
            return

        if path == "/api/health":
            with _lock:
                cnt = len(_messages)
                online = len(_subscribers)
            self._send_json(200, {"ok": True, "messages": cnt, "online": online})
            return

        if path == "/api/messages":
            with _lock:
                snapshot = list(_messages)
                online = len(_subscribers)
            self._send_json(200, {
                "messages": snapshot,
                "online": online,
                "max_upload_bytes": MAX_UPLOAD_BYTES,
                "default_sender": guess_device_name(self.headers.get("User-Agent", "")),
            })
            return

        if path == "/api/events":
            q: queue.Queue = queue.Queue(maxsize=128)
            with _lock:
                _subscribers.append(q)
                online = len(_subscribers)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self._sec_headers()
            self.end_headers()
            try:
                hello = f"event: online\ndata: {json.dumps({'online': online})}\n\n".encode("utf-8")
                self.wfile.write(hello)
                self.wfile.flush()
                broadcast("online", {"online": online})
                while True:
                    try:
                        chunk = q.get(timeout=15)
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                with _lock:
                    if q in _subscribers:
                        _subscribers.remove(q)
                    rem = len(_subscribers)
                broadcast("online", {"online": rem})
            return

        if path.startswith("/api/file/"):
            parts = path.strip("/").split("/")
            # /api/file/<id> or /api/file/<id>/preview
            if len(parts) < 3:
                self._send_json(400, {"error": "无效请求"})
                return
            msg_id = parts[2]
            inline = (len(parts) >= 4 and parts[3] == "preview") or (qs.get("inline", ["0"])[0] == "1")
            msg = self._find_msg(msg_id)
            if not msg or not msg.get("stored_name"):
                self._send_json(404, {"error": "文件不存在或已删除"})
                return
            try:
                fp = safe_upload_path(msg["stored_name"])
            except ValueError:
                self._send_json(400, {"error": "非法文件名"})
                return
            if not fp.is_file():
                self._send_json(404, {"error": "文件已不存在"})
                return
            fname = msg.get("filename") or fp.name
            ext = Path(fname).suffix.lower()
            # Never render SVG/HTML inline on same origin to prevent XSS
            if inline and ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".mp4", ".webm", ".mov"):
                ctype = msg.get("mime") or mimetypes.guess_type(fname)[0] or "application/octet-stream"
                self._send_file_stream(fp, ctype, fname, inline=True)
            else:
                self._send_file_stream(fp, "application/octet-stream", fname, inline=False)
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        path, qs = self._parse()

        if path == "/api/text":
            try:
                body = self._read_json()
                text = str(body.get("text", ""))
                if not text.strip():
                    self._send_json(400, {"error": "文本不能为空"})
                    return
                if len(text) > 500_000:
                    self._send_json(413, {"error": "文本过长，请改用文件上传"})
                    return
                sender = str(body.get("sender", "")).strip()[:40] or guess_device_name(self.headers.get("User-Agent", ""))
                ts, ts_str = now_record_time()
                entry = {
                    "id": f"{int(ts * 1000)}_{secrets.token_hex(4)}",
                    "kind": "text",
                    "text": text,
                    "sender": sender,
                    "ip": self.address_string(),
                    "ts": ts,
                    "ts_str": ts_str,
                    "pinned": False,
                }
                add_message(entry)
                self._send_json(200, {"ok": True, "entry": entry})
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})
            return

        if path == "/api/upload":
            try:
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length <= 0:
                    self._send_json(400, {"error": "上传内容为空"})
                    return
                if length > MAX_UPLOAD_BYTES:
                    self._send_json(413, {"error": f"文件超过 {MAX_UPLOAD_BYTES // (1024 * 1024)} MB 上限"})
                    return
                raw_name = qs.get("name", [""])[0] or self.headers.get("X-Filename", "")
                filename = sanitize_filename(urllib.parse.unquote(raw_name))
                sender = parse_sender_header(self.headers.get("X-Sender", "") or qs.get("sender", [""])[0])
                if sender == "未知设备":
                    sender = guess_device_name(self.headers.get("User-Agent", ""))
                ctype = self.headers.get("Content-Type", "") or (mimetypes.guess_type(filename)[0] or "application/octet-stream")
                if ctype == "application/octet-stream":
                    guessed = mimetypes.guess_type(filename)[0]
                    if guessed:
                        ctype = guessed

                ts, ts_str = now_record_time()
                msg_id = f"{int(ts * 1000)}_{secrets.token_hex(4)}"
                ext = Path(filename).suffix.lower()
                if not re.match(r"^\.[a-z0-9]{1,12}$", ext):
                    ext = ".bin"
                stored_name = f"{msg_id}{ext}"
                target = safe_upload_path(stored_name)
                tmp = UPLOAD_DIR / f".{stored_name}.tmp"

                remaining = length
                with tmp.open("wb") as fh:
                    while remaining > 0:
                        chunk = self.rfile.read(min(131072, remaining))
                        if not chunk:
                            break
                        fh.write(chunk)
                        remaining -= len(chunk)
                if remaining != 0:
                    tmp.unlink(missing_ok=True)
                    self._send_json(400, {"error": "上传中断"})
                    return
                os.replace(tmp, target)

                kind = detect_kind(filename, ctype)
                entry = {
                    "id": msg_id,
                    "kind": kind,
                    "filename": filename,
                    "stored_name": stored_name,
                    "size": length,
                    "mime": ctype,
                    "sender": sender,
                    "ip": self.address_string(),
                    "ts": ts,
                    "ts_str": ts_str,
                    "pinned": False,
                }
                add_message(entry)
                self._send_json(200, {"ok": True, "entry": entry})
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})
            return

        if path == "/api/pin":
            try:
                body = self._read_json()
                msg_id = str(body.get("id", ""))
                with _lock:
                    target = next((m for m in _messages if m.get("id") == msg_id), None)
                    if not target:
                        self._send_json(404, {"error": "条目不存在"})
                        return
                    target["pinned"] = not bool(target.get("pinned"))
                    updated = dict(target)
                    save_messages()
                broadcast("update", updated)
                self._send_json(200, {"ok": True, "entry": updated})
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})
            return

        if path == "/api/delete":
            try:
                body = self._read_json()
                msg_id = str(body.get("id", ""))
                removed = None
                with _lock:
                    for i, m in enumerate(_messages):
                        if m.get("id") == msg_id:
                            removed = _messages.pop(i)
                            break
                    if not removed:
                        self._send_json(404, {"error": "条目不存在"})
                        return
                    save_messages()
                sname = removed.get("stored_name")
                if sname:
                    try:
                        safe_upload_path(sname).unlink(missing_ok=True)
                    except Exception:
                        pass
                broadcast("delete", {"id": msg_id})
                self._send_json(200, {"ok": True, "id": msg_id})
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})
            return

        if path == "/api/clear":
            try:
                body = self._read_json()
                keep_pinned = bool(body.get("keep_pinned", True))
                with _lock:
                    kept = []
                    for m in _messages:
                        if keep_pinned and m.get("pinned"):
                            kept.append(m)
                        else:
                            sname = m.get("stored_name")
                            if sname:
                                try:
                                    safe_upload_path(sname).unlink(missing_ok=True)
                                except Exception:
                                    pass
                    _messages[:] = kept
                    save_messages()
                broadcast("reload", {"reason": "clear"})
                self._send_json(200, {"ok": True, "remaining": len(kept)})
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})
            return

        self._send_json(404, {"error": "Not found"})


def main() -> None:
    load_messages()
    server = ThreadingHTTPServer((HOST, PORT), LanDropHandler)
    print(f"LAN Drop listening on http://{HOST}:{PORT}", flush=True)
    print(f"Data directory: {DATA_DIR}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
