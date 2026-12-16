"""架空のヘッドレス CMS の模擬 API（127.0.0.1 の演習環境の内部ネットワーク専用）。

:8080 … API
  - /spaces/{space}/entries[/{id}]・/spaces/{space}/assets（管理トークンが必要）
  - POST /spaces/{space}/entries（管理トークンが必要）
  - /delivery/spaces/{space}/entries（配信トークンが必要。公開済みの記事だけ）
  - /files/{name}（素材ファイル。認証不要）
:9090 … /healthz と /log（受けた要求の宛先名・パス・認証の結果・識別ヘッダーの有無。値は記録しない）
"""
import copy
import hmac
import json
import os
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ADMIN = os.environ.get("LAB_CMS_ADMIN_TOKEN", "")
DELIVERY = os.environ.get("LAB_DELIVERY_TOKEN", "")
if not ADMIN or not DELIVERY:
    print("FATAL: LAB_CMS_ADMIN_TOKEN and LAB_DELIVERY_TOKEN are required", file=sys.stderr)
    raise SystemExit(2)

with open(os.path.join(os.path.dirname(__file__), "fixtures", "cms_seed.json"), encoding="utf-8") as f:
    SPACES = json.load(f)["spaces"]

LOCK = threading.Lock()
LOG: list[dict] = []
SEQ = 0


def record(host: str, method: str, path: str, auth: str, client_header: bool) -> None:
    global SEQ
    with LOCK:
        SEQ += 1
        LOG.append({"seq": SEQ, "host": host, "method": method, "path": path, "auth": auth,
                    "client_header": client_header})
        if len(LOG) > 5000:
            del LOG[:1000]


def auth_state(header: str | None, expected: str) -> str:
    if not header:
        return "missing"
    scheme, _, value = header.partition(" ")
    if scheme == "Bearer" and value and hmac.compare_digest(value.encode(), expected.encode()):
        return "ok"
    return "invalid"


class Api(BaseHTTPRequestHandler):
    server_version = "lab-cms"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass

    def _send(self, status: int, obj: object, ctype: str = "application/json; charset=utf-8") -> None:
        raw = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _route(self, method: str):
        url = urllib.parse.urlsplit(self.path)
        parts = [urllib.parse.unquote(p) for p in url.path.split("/") if p]
        host = (self.headers.get("Host") or "").split(":", 1)[0]
        client_header = bool(self.headers.get("X-Lab-Client"))

        if len(parts) == 2 and parts[0] == "files" and method == "GET":
            record(host, method, url.path, "not_required", client_header)
            return self._send(200, f"lab asset file {parts[1]} (fictional)\n".encode(), "text/plain; charset=utf-8")

        if parts[:2] == ["delivery", "spaces"] and len(parts) == 4 and parts[3] == "entries" and method == "GET":
            a = auth_state(self.headers.get("Authorization"), DELIVERY)
            record(host, method, url.path, a, client_header)
            if a != "ok":
                return self._send(401, {"error": "unauthorized"})
            space = SPACES.get(parts[2])
            if space is None:
                return self._send(404, {"error": "space not found"})
            items = [copy.deepcopy(e) for e in space["entries"] if e.get("published")]
            return self._send(200, {"items": items, "total": len(items)})

        if not parts or parts[0] != "spaces" or len(parts) < 3:
            record(host, method, url.path, "n/a", client_header)
            return self._send(404, {"error": "not found"})

        a = auth_state(self.headers.get("Authorization"), ADMIN)
        record(host, method, url.path, a, client_header)
        if a != "ok":
            return self._send(401, {"error": "unauthorized"})
        with LOCK:
            space = SPACES.get(parts[1])
            if space is None:
                return self._send(404, {"error": "space not found"})
            if parts[2] == "assets" and len(parts) == 3 and method == "GET":
                return self._send(200, {"items": copy.deepcopy(space["assets"])})
            if parts[2] != "entries":
                return self._send(404, {"error": "not found"})
            if len(parts) == 3 and method == "GET":
                return self._send(200, {"items": copy.deepcopy(space["entries"]), "total": len(space["entries"])})
            if len(parts) == 4 and method == "GET":
                for e in space["entries"]:
                    if e["id"] == parts[3]:
                        return self._send(200, copy.deepcopy(e))
                return self._send(404, {"error": "entry not found"})
            if len(parts) == 3 and method == "POST":
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(n).decode("utf-8")) if 0 < n <= 65536 else None
                except (ValueError, UnicodeDecodeError):
                    body = None
                if not isinstance(body, dict) or not isinstance(body.get("id"), str) or not body["id"]:
                    return self._send(400, {"error": "entry id is required"})
                if any(e["id"] == body["id"] for e in space["entries"]):
                    return self._send(409, {"error": "entry already exists"})
                fields = body.get("fields") if isinstance(body.get("fields"), dict) else {}
                entry = {"id": body["id"][:80], "published": False,
                         "fields": {"title": str(fields.get("title", ""))[:200], "body": str(fields.get("body", ""))[:2000]}}
                space["entries"].append(entry)
                return self._send(201, entry)
        return self._send(405, {"error": "method not allowed"})

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")


class Admin(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/healthz":
            obj = {"ok": True}
        elif url.path == "/log":
            try:
                since = int((urllib.parse.parse_qs(url.query).get("since") or ["0"])[0])
            except ValueError:
                since = 0
            with LOCK:
                obj = {"last_seq": SEQ, "items": [r for r in LOG if r["seq"] > since]}
        else:
            self.send_response(404)
            self.end_headers()
            return
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


if __name__ == "__main__":
    threading.Thread(target=ThreadingHTTPServer(("0.0.0.0", 9090), Admin).serve_forever, daemon=True).start()
    print("lab cms listening on :8080 (api) and :9090 (log)", flush=True)
    ThreadingHTTPServer(("0.0.0.0", 8080), Api).serve_forever()
