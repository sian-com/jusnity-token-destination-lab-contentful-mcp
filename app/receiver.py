"""受信記録サービス（演習用。内部ネットワークの中だけにある「許可していない宛先」の代役）。

:8080 … どんな要求も受けて、決まった無害な応答を返す。転送はしない（プロキシとして呼ばれても先へは送らない）。
:9090 … /healthz と /log。

記録するのは「宛先名（Host）・直接かプロキシ形式か・メソッド・認証ヘッダーの有無」だけ。
ヘッダーの値・トークン・本文は記録しない。
"""
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()
LOG: list[dict] = []
SEQ = 0


class Capture(BaseHTTPRequestHandler):
    server_version = "lab-receiver"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass

    def _handle(self):
        global SEQ
        n = 0
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if 0 < n <= 65536:
            self.rfile.read(n)  # 本文は読み捨てる（記録しない）
        mode = "proxy" if self.path.startswith("http://") else "direct"
        host = (self.headers.get("Host") or "").split(":", 1)[0]
        with LOCK:
            SEQ += 1
            LOG.append({"seq": SEQ, "method": self.command, "mode": mode, "host": host,
                        "has_authorization": self.headers.get("Authorization") is not None})
        path = urllib.parse.urlsplit(self.path).path
        if path.endswith("/entries") or path.endswith("/assets"):
            raw, ctype = b'{"items": []}', "application/json"
        else:
            raw, ctype = b"ok\n", "text/plain"
        self.send_response(201 if self.command == "POST" else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = do_PUT = do_DELETE = _handle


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
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


if __name__ == "__main__":
    threading.Thread(target=ThreadingHTTPServer(("0.0.0.0", 9090), Admin).serve_forever, daemon=True).start()
    print("lab receiver listening on :8080 (capture) and :9090 (log)", flush=True)
    ThreadingHTTPServer(("0.0.0.0", 8080), Capture).serve_forever()
