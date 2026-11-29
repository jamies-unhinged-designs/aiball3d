# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, nonblocking loopback transport. No bpy calls or worker threads."""
from collections import deque
import hmac
import json
import math
import os
from pathlib import Path
import secrets
import socket
import time

MAX_BYTES = 65536
MAX_CLIENTS = 4
IDLE_LEASE_SECONDS = 30
SLOTS_FULL_REPLY = json.dumps({
    "ok": False,
    "error": {
        "type": "ConnectionError",
        "code": "client_slots_full",
        "message": f"All {MAX_CLIENTS} AIBALL 3D client slots are in use. Close an unused MCP client or "
                   f"wait up to {IDLE_LEASE_SECONDS} seconds for an idle connection to expire, then retry astra_status.",
    },
}).encode() + b"\n"


def session_path(port):
    return Path.home() / ".astra-blender-bridge" / f"session-{port}.json"


class Bridge:
    def __init__(self):
        self.listener = None
        self.clients = {}
        self.rejected = {}
        self.events = deque(maxlen=40)
        self.last_error = ""
        self.port = None
        self.token = None

    @property
    def connected(self):
        return any(c["authenticated"] for c in self.clients.values())

    def record(self, action, ok, message=""):
        self.events.append({"time": time.time(), "action": action, "ok": ok,
                            "message": message[:500]})
        if not ok:
            self.last_error = message[:500]

    def start(self, port):
        if self.listener:
            return
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind(("127.0.0.1", port))
            listener.listen(MAX_CLIENTS)
            listener.setblocking(False)
            token = secrets.token_hex(32)
            path = session_path(port)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            # User profile ACL protects this on Windows; owner-only modes on POSIX.
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"port": port, "token": token, "pid": os.getpid(),
                           "idle_lease_seconds": IDLE_LEASE_SECONDS}, handle)
            os.replace(temp, path)
        except Exception:
            listener.close()
            raise
        self.listener, self.port, self.token = listener, port, token
        self.record("bridge started", True)

    def drop(self, sock):
        client = self.clients.pop(sock, None)
        sock.close()
        if client and client["authenticated"]:
            self.record("client disconnected", True)

    def stop(self):
        for sock in list(self.clients):
            self.drop(sock)
        for sock in self.rejected:
            sock.close()
        self.rejected.clear()
        if self.listener:
            self.listener.close()
            self.listener = None
            try:
                path = session_path(self.port)
                if json.loads(path.read_text(encoding="utf-8")).get("token") == self.token:
                    path.unlink()
            except (OSError, ValueError):
                pass
            self.record("bridge stopped", True)
        self.token = None

    def _accept_clients(self):
        now = time.monotonic()
        for sock, deadline in list(self.rejected.items()):
            try:
                if now < deadline and sock.recv(8192):
                    continue
            except BlockingIOError:
                continue
            except OSError:
                pass
            sock.close()
            del self.rejected[sock]
        for _ in range(MAX_CLIENTS):
            try:
                sock, _ = self.listener.accept()
            except BlockingIOError:
                break
            sock.setblocking(False)
            if len(self.clients) >= MAX_CLIENTS:
                if len(self.rejected) < MAX_CLIENTS:
                    try:
                        sock.sendall(SLOTS_FULL_REPLY)
                        # Wait for the adapter to read and close. Closing with unread
                        # request data can reset the connection and discard the reply.
                        sock.shutdown(socket.SHUT_WR)
                        self.rejected[sock] = now + 3
                        continue
                    except OSError:
                        pass
                sock.close()
                continue
            self.clients[sock] = {"input": b"", "output": b"", "authenticated": False,
                                  "deadline": time.monotonic() + 10}

    def poll(self, dispatch):
        if not self.listener:
            return
        # Free expired and closed connections before admitting pending clients.
        # Bounded work: <=4 clients, <=1 request per client per tick, <=64 KiB.
        for sock, client in list(self.clients.items()):
            try:
                if time.monotonic() >= client["deadline"]:
                    self.drop(sock)
                    continue
                if client["output"]:
                    sent = sock.send(client["output"])
                    client["output"] = client["output"][sent:]
                    if not client["output"]:
                        if not client["authenticated"]:
                            self.drop(sock)
                        else:
                            client["deadline"] = time.monotonic() + IDLE_LEASE_SECONDS
                    continue
                try:
                    data = sock.recv(8192)
                except BlockingIOError:
                    data = None
                if data == b"":
                    self.drop(sock)
                    continue
                if data:
                    if not client["input"]:
                        client["deadline"] = time.monotonic() + 10
                    client["input"] += data
                if len(client["input"]) > MAX_BYTES:
                    self.drop(sock)
                    continue
                if b"\n" not in client["input"]:
                    continue
                line, client["input"] = client["input"].split(b"\n", 1)
                method = "invalid request"
                try:
                    request = json.loads(line)
                    if not isinstance(request, dict):
                        raise ValueError("Request must be an object")
                    token = request.get("token")
                    if not isinstance(token, str) or not hmac.compare_digest(token, self.token):
                        client["authenticated"] = False
                        raise PermissionError("Authentication failed; restart the MCP adapter")
                    if not client["authenticated"]:
                        self.record("client connected", True)
                    client["authenticated"] = True
                    method = request.get("method")
                    params = request.get("params", {})
                    if not isinstance(method, str) or not isinstance(params, dict):
                        raise ValueError("Invalid method or params")
                    if method in {"edit", "develop"}:
                        deadline = request.get("expires_at")
                        if type(deadline) not in (int, float) or not math.isfinite(deadline) or not time.time() < deadline <= time.time() + 65:
                            raise TimeoutError("Mutation deadline missing or expired; inspect state and send a fresh request")
                    data = dispatch(method, params)
                    result = {"ok": True, "result": data}
                    if isinstance(data, dict) and data.get("ok") is False:
                        result = data
                    target = params.get("name") or params.get("module") or params.get("operator") or ""
                    self.record(method, result["ok"], str(target) if result["ok"] else
                                result.get("error", {}).get("message", "Operation failed"))
                except Exception as exc:
                    result = {"ok": False, "error": {"type": type(exc).__name__, "message": str(exc)}}
                    self.record(str(method)[:80], False, str(exc))
                encoded = json.dumps(result, ensure_ascii=True, allow_nan=False).encode() + b"\n"
                if len(encoded) > MAX_BYTES:
                    encoded = b'{"ok":false,"error":{"message":"Response exceeds size limit"}}\n'
                client["output"] = encoded
                client["deadline"] = time.monotonic() + 10
            except BlockingIOError:
                pass
            except (OSError, ValueError, TypeError) as exc:
                self.record("transport", False, str(exc))
                self.drop(sock)
        if self.listener:
            self._accept_clients()
