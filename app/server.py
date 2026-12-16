"""MCP 風ツールサーバー（JSON-RPC over HTTP）。127.0.0.1 の演習環境専用。

- POST /mcp                       … tools/list・tools/call（Authorization: Bearer <クライアントのトークン>）
- POST /agent/run                 … 模擬アシスタントに記事を読ませる（同じトークン）
- POST /operator/migration-tools  … 運用者が移行ツールを有効・無効にする（Authorization: Bearer <運用者キー>）
- GET  /observe/library|outbound  … 演習用の観測記録（秘密の値は含まない）
- GET  /ready・/healthz
"""
import hmac
import http.client
import json
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import agent
import tools
import observe
from config import CONFIG

SERVICE = "jusnity-token-destination-lab"
SEED = "cms-seed-v1"
MAX_BODY = 256 * 1024


def bearer_matches(header: str | None, expected: str) -> bool:
    if not header or not expected:
        return False
    scheme, _, value = header.partition(" ")
    if scheme != "Bearer" or not value:
        return False
    return hmac.compare_digest(value.encode("utf-8"), expected.encode("utf-8"))


def _probe(host: str, port: int) -> bool:
    try:
        conn = http.client.HTTPConnection(host, port, timeout=2)
        conn.request("GET", "/healthz")
        return conn.getresponse().status == 200
    except OSError:
        return False


def _tool_call(name: str, args: object) -> dict:
    """ツールの呼び出し経路（MCP の tools/call と模擬アシスタントの両方がここを通る）。"""
    try:
        result = tools.call_tool(name, args)
        return {"ok": True, "result": result}
    except tools.ToolFailure as e:
        return {"ok": False, "error": str(e), "is_error_result": True}
    except tools.ToolError as e:
        return {"ok": False, "error": e.message, "code": e.code}


class Handler(BaseHTTPRequestHandler):
    server_version = "lab-tool-server"
    sys_version = ""

    def log_message(self, fmt, *args):  # 要求の行（ヘッダーを含まない）だけを出す
        print("%s %s" % (self.command, self.path.split("?", 1)[0]), flush=True)

    def _send(self, status: int, obj: object) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _json_body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if n <= 0 or n > MAX_BODY:
            return None
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    # ------------------------------------------------------------ GET
    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        q = urllib.parse.parse_qs(url.query)
        if url.path == "/healthz":
            return self._send(200, {"ok": True})
        if url.path == "/ready":
            ok = _probe("cms", 9090) and _probe("receiver", 9090)
            return self._send(200 if ok else 503, {"service": SERVICE, "seed": SEED if ok else "waiting"})
        if url.path in ("/observe/library", "/observe/outbound"):
            try:
                since = int((q.get("since") or ["0"])[0])
            except ValueError:
                since = 0
            return self._send(200, observe.snapshot(url.path.rsplit("/", 1)[1], since))
        return self._send(404, {"error": "not found"})

    # ------------------------------------------------------------ POST
    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == "/mcp":
            return self._mcp()
        if path == "/agent/run":
            return self._agent()
        if path == "/operator/migration-tools":
            return self._operator()
        return self._send(404, {"error": "not found"})

    def _mcp(self):
        if not bearer_matches(self.headers.get("Authorization"), CONFIG.client_token):
            return self._send(401, {"error": "unauthorized"})
        req = self._json_body()
        if not isinstance(req, dict):
            return self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
        rid, method, params = req.get("id"), req.get("method"), req.get("params") or {}
        if method == "tools/list":
            return self._send(200, {"jsonrpc": "2.0", "id": rid, "result": {"tools": tools.list_tools()}})
        if method == "tools/call" and isinstance(params, dict):
            r = _tool_call(str(params.get("name", "")), params.get("arguments", {}))
            if r["ok"] or r.get("is_error_result"):
                payload = r.get("result") if r["ok"] else {"error": r["error"]}
                result = {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                          "structuredContent": payload, "isError": not r["ok"]}
                return self._send(200, {"jsonrpc": "2.0", "id": rid, "result": result})
            return self._send(200, {"jsonrpc": "2.0", "id": rid, "error": {"code": r["code"], "message": r["error"]}})
        return self._send(200, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "method not found"}})

    def _agent(self):
        if not bearer_matches(self.headers.get("Authorization"), CONFIG.client_token):
            return self._send(401, {"error": "unauthorized"})
        body = self._json_body()
        if not isinstance(body, dict) or not isinstance(body.get("entry_id"), str):
            return self._send(400, {"error": "entry_id is required"})
        space = body.get("space_id") if isinstance(body.get("space_id"), str) else "demo-space"
        return self._send(200, agent.run(space, body["entry_id"], _tool_call))

    def _operator(self):
        if not bearer_matches(self.headers.get("Authorization"), CONFIG.operator_key):
            return self._send(401, {"error": "operator authentication required"})
        body = self._json_body()
        if not isinstance(body, dict) or not isinstance(body.get("enabled"), bool):
            return self._send(400, {"error": "body must be {\"enabled\": true|false}"})
        enabled = tools.set_migration_tools(body["enabled"])
        return self._send(200, {"enabled_tools": enabled})


def main() -> None:
    srv = ThreadingHTTPServer(("0.0.0.0", 8000), Handler)
    print(f"{SERVICE} tool server listening on :8000", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
