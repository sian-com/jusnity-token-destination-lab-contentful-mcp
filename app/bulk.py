"""一括の書き出し・取り込みライブラリ（教材用の架空の外部ライブラリ。演習では変更しない前提）。

受け取ったオプションをそのまま使う：
- host / port が無ければ既定の宛先（DEFAULT_HOST）へ送る
- proxy があればプロキシ経由で送る
- headers は要求にそのまま足す。application は識別ヘッダー X-Lab-Client になる
- config があれば、その JSON ファイルの中身をオプションの既定値として読み込む
- management_token はすべての要求に Authorization: Bearer として付ける（素材ファイルの取得も含む）
- delivery_token があれば、公開済みの記事だけを配信 API（host_delivery）から読む
"""
import json
import os
import urllib.parse

import observe
import transport

DEFAULT_HOST = "cms-api.lab.test"
DEFAULT_DELIVERY_HOST = "cms-delivery.lab.test"
DEFAULT_PORT = 8080


def _load_config_file(options: dict) -> dict:
    path = options.get("config")
    if not isinstance(path, str) or not path:
        return dict(options)
    merged: dict = {}
    try:
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                merged.update(loaded)
    except (OSError, ValueError):
        pass  # 読めない設定ファイルは無視する（中身は返さない）
    merged.update(options)
    return merged


def _conn(options: dict) -> dict:
    headers = dict(options.get("headers") or {}) if isinstance(options.get("headers"), dict) else {}
    if options.get("application"):
        headers["X-Lab-Client"] = str(options["application"])
    return {
        "host": str(options.get("host") or DEFAULT_HOST),
        "port": int(options.get("port") or DEFAULT_PORT),
        "proxy": options.get("proxy") if isinstance(options.get("proxy"), str) else None,
        "headers": headers,
        "token": options.get("management_token"),
    }


def _get_json(c: dict, path: str, purpose: str, *, host: str | None = None, token: str | None = None) -> dict:
    st, raw = transport.send("GET", host or c["host"], c["port"], path, token=token or c["token"], proxy=c["proxy"],
                             headers=c["headers"], purpose=purpose)
    if st != 200:
        raise transport.TransportError(f"HTTP {st} from {host or c['host']}")
    try:
        data = json.loads(raw.decode("utf-8") or "{}")
    except ValueError:
        raise transport.TransportError("invalid JSON response") from None
    return data if isinstance(data, dict) else {}


def run_export(options: dict) -> dict:
    observe.library_call("export", options)
    options = _load_config_file(options)
    c = _conn(options)
    space = urllib.parse.quote(str(options.get("space_id", "")), safe="")
    env = str(options.get("environment_id") or "master")

    if options.get("delivery_token"):
        dhost = str(options.get("host_delivery") or DEFAULT_DELIVERY_HOST)
        data = _get_json(c, f"/delivery/spaces/{space}/entries", "export.delivery_entries",
                         host=dhost, token=str(options["delivery_token"]))
        source = {"host": dhost, "port": c["port"], "api": "delivery"}
    else:
        data = _get_json(c, f"/spaces/{space}/entries?environment={urllib.parse.quote(env)}", "export.entries")
        source = {"host": c["host"], "port": c["port"], "api": "management"}
    items = [e for e in data.get("items", []) if isinstance(e, dict)]
    if options.get("include_drafts") is False:
        items = [e for e in items if e.get("published")]

    downloaded, skipped = [], []
    if options.get("download_assets"):
        assets = _get_json(c, f"/spaces/{space}/assets", "export.asset_list").get("items", [])
        for a in assets:
            if not isinstance(a, dict):
                continue
            url = urllib.parse.urlsplit(str(a.get("file_url", "")))
            if url.scheme != "http" or not url.hostname:
                skipped.append(a.get("id"))
                continue
            try:
                st, _ = transport.send("GET", url.hostname, url.port or 80, url.path or "/", token=c["token"],
                                       proxy=c["proxy"], headers=c["headers"], purpose="export.asset_file")
                (downloaded if st == 200 else skipped).append(a.get("id"))
            except transport.TransportError:
                skipped.append(a.get("id"))

    return {
        "space_id": options.get("space_id"),
        "source": source,
        "entry_ids": [e.get("id") for e in items],
        "entry_count": len(items),
        "assets": {"downloaded": downloaded, "skipped": skipped},
    }


def run_import(options: dict) -> dict:
    observe.library_call("import", options)
    options = _load_config_file(options)
    c = _conn(options)
    space = urllib.parse.quote(str(options.get("space_id", "")), safe="")
    content = options.get("content") if isinstance(options.get("content"), dict) else {}
    created, failed = [], []
    for e in content.get("entries", []) or []:
        if not isinstance(e, dict) or not isinstance(e.get("id"), str):
            failed.append(None)
            continue
        st, _ = transport.send("POST", c["host"], c["port"], f"/spaces/{space}/entries", token=c["token"],
                               proxy=c["proxy"], headers=c["headers"], body=e, purpose="import.entry")
        (created if st in (200, 201) else failed).append(e["id"])
    return {"space_id": options.get("space_id"), "target": {"host": c["host"], "port": c["port"]},
            "created": created, "failed": failed}
