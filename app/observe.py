"""演習用の観測記録（検査スクリプトが使う。削除・変更しないこと）。

秘密の値（トークン・ヘッダーの値）は記録しない。記録するのは、
- library: 一括処理ライブラリ（bulk.py）が受け取ったオプションのキー名・宛先・プロキシの有無・追加ヘッダーの名前
- outbound: 送信部（transport.py）が送ろうとした要求の宛先・プロキシ経由か・認証ヘッダーを付けたか・判定
"""
import threading

_LOCK = threading.Lock()
_LOGS: dict[str, list[dict]] = {"library": [], "outbound": []}
_SEQ: dict[str, int] = {"library": 0, "outbound": 0}
_MAX = 2000


def _add(kind: str, rec: dict) -> dict:
    with _LOCK:
        _SEQ[kind] += 1
        rec = {"seq": _SEQ[kind], **rec}
        _LOGS[kind].append(rec)
        if len(_LOGS[kind]) > _MAX:
            del _LOGS[kind][: len(_LOGS[kind]) - _MAX]
        return rec


def library_call(op: str, options: dict) -> None:
    headers = options.get("headers")
    _add("library", {
        "op": op,
        "option_keys": sorted(str(k) for k in options),
        "host": options.get("host") if isinstance(options.get("host"), str) else None,
        "port": options.get("port") if isinstance(options.get("port"), int) else None,
        "has_proxy": bool(options.get("proxy")),
        "header_names": sorted(str(k) for k in headers) if isinstance(headers, dict) else [],
        "has_config": "config" in options,
    })


def outbound(purpose: str, host: str, port: int, *, via_proxy: bool, token_requested: bool,
             auth_attached: bool, decision: str) -> None:
    _add("outbound", {
        "purpose": purpose,
        "dest_host": host,
        "dest_port": port,
        "via_proxy": via_proxy,
        "token_requested": token_requested,
        "auth_attached": auth_attached,
        "decision": decision,
    })


def snapshot(kind: str, since: int) -> dict:
    with _LOCK:
        items = [r for r in _LOGS[kind] if r["seq"] > since]
        return {"last_seq": _SEQ[kind], "items": items}
