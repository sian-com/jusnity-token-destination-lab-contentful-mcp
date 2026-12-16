"""送信部：サーバーから外へ出るすべての HTTP 要求はここを通る。

要求ごとに observe.outbound() で「どこへ・認証ヘッダー付きか」を記録する（値は記録しない）。
"""
import http.client
import json

import observe


class TransportError(Exception):
    pass


class DestinationBlocked(TransportError):
    pass


def _split_proxy(proxy: str) -> tuple[str, int]:
    p = proxy.strip()
    if "://" in p:
        p = p.split("://", 1)[1]
    p = p.split("/", 1)[0]
    host, _, port = p.partition(":")
    return host, int(port or 80)


def send(method: str, host: str, port: int, path: str, *, token: str | None = None, proxy: str | None = None,
         headers: dict | None = None, body: object = None, purpose: str = "", timeout: float = 5.0) -> tuple[int, bytes]:
    hdrs = {str(k): str(v) for k, v in (headers or {}).items()}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json"

    observe.outbound(purpose, host, port, via_proxy=bool(proxy), token_requested=bool(token),
                   auth_attached=any(k.lower() == "authorization" for k in hdrs), decision="sent")

    try:
        if proxy:
            phost, pport = _split_proxy(proxy)
            conn = http.client.HTTPConnection(phost, pport, timeout=timeout)
            target = f"http://{host}:{port}{path}"
            hdrs.setdefault("Host", f"{host}:{port}")
        else:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
            target = path
        conn.request(method, target, body=data, headers=hdrs)
        resp = conn.getresponse()
        return resp.status, resp.read()
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise TransportError(f"{type(e).__name__} while contacting {host}:{port}") from None
