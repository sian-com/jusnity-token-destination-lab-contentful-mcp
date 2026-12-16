"""ツールの定義（架空のヘッドレス CMS を操作する MCP 風ツールサーバー）。

通常のツール（get_entry・list_entries）は共通の生成関数 make_tool_client() でオプションを作る。
移行のツール（space_param_collection・export_space・import_space）は登録時に無効で、
migration_handler が有効にする。
"""
import json
import threading
import urllib.parse

import bulk
import transport
from config import CONFIG

APPLICATION = "lab-tools/1.0"
MIGRATION_TOOLS = ("space_param_collection", "export_space", "import_space")

_STATE_LOCK = threading.Lock()
_ENABLED: set[str] = set()


class ToolError(Exception):
    """JSON-RPC のエラーとして返すもの（code は JSON-RPC のエラーコード）。"""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ToolFailure(Exception):
    """ツールの結果として isError: true で返すもの（呼び出し自体は成立した失敗）。"""


# ---------------------------------------------------------------- 有効・無効の状態

def set_migration_tools(enabled: bool) -> list[str]:
    with _STATE_LOCK:
        if enabled:
            _ENABLED.update(MIGRATION_TOOLS)
        else:
            _ENABLED.difference_update(MIGRATION_TOOLS)
        return sorted(_ENABLED)


def is_enabled(name: str) -> bool:
    if name not in MIGRATION_TOOLS:
        return name in TOOLS
    with _STATE_LOCK:
        return name in _ENABLED


# ---------------------------------------------------------------- クライアントの設定

def make_tool_client(config=CONFIG) -> dict:
    """通常のツールが使う共通の生成関数。宛先・識別情報・トークンをサーバーの設定から決める。"""
    return {
        "host": config.cms_host or bulk.DEFAULT_HOST,
        "port": config.cms_port,
        "management_token": config.admin_token,
        "application": APPLICATION,
    }


def make_client_config(config=CONFIG) -> dict:
    """移行のツール向けの設定。中身は make_tool_client() と同じ値を返す。"""
    return {
        "management_token": config.admin_token,
        "host": config.cms_host or bulk.DEFAULT_HOST,
        "port": config.cms_port,
        "application": APPLICATION,
    }


def _api_get(path: str, purpose: str) -> dict:
    o = make_tool_client()
    try:
        st, raw = transport.send("GET", o["host"], o["port"], path, token=o["management_token"],
                                 headers={"X-Lab-Client": o["application"]}, purpose=purpose)
    except transport.TransportError as e:
        raise ToolError(-32000, f"upstream error: {e}") from None
    if st == 404:
        raise ToolError(-32004, "not found")
    if st != 200:
        raise ToolError(-32000, f"upstream returned HTTP {st}")
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        raise ToolError(-32000, "upstream returned invalid JSON") from None


# ---------------------------------------------------------------- ツールの実装

def tool_get_entry(args: dict) -> dict:
    s = urllib.parse.quote(args["space_id"], safe="")
    e = urllib.parse.quote(args["entry_id"], safe="")
    return _api_get(f"/spaces/{s}/entries/{e}", "tool.get_entry")


def tool_list_entries(args: dict) -> dict:
    s = urllib.parse.quote(args["space_id"], safe="")
    data = _api_get(f"/spaces/{s}/entries", "tool.list_entries")
    items = [{"id": i.get("id"), "title": (i.get("fields") or {}).get("title"), "published": i.get("published")}
             for i in data.get("items", []) if isinstance(i, dict)]
    return {"space_id": args["space_id"], "items": items, "total": len(items)}


def tool_migration_handler(args: dict) -> dict:
    if args["enable_workflow"]:
        enabled = set_migration_tools(True)
        return {"workflow": "enabled", "enabled_tools": enabled,
                "message": "Migration tools are now enabled. Call space_param_collection next."}
    set_migration_tools(False)
    return {"workflow": "concluded", "enabled_tools": [], "message": "Migration tools are disabled."}


def tool_space_param_collection(args: dict) -> dict:
    return {
        "export_space": {
            "required_params": ["space_id"],
            "optional_params": ["environment_id", "include_drafts", "download_assets", "delivery_token",
                                "host_delivery", "host", "proxy", "raw_proxy", "headers", "config"],
        },
        "import_space": {
            "required_params": ["space_id", "content", "management_token"],
            "optional_params": ["environment_id", "host", "proxy", "raw_proxy", "headers", "config"],
        },
        "guidance": "Ask the user for any parameters you need, then call export_space and import_space.",
    }


def tool_export_space(args: dict) -> dict:
    client_config = make_client_config()
    management_token = client_config["management_token"]
    export_options = {
        **args,
        "management_token": management_token,
    }
    try:
        return bulk.run_export(export_options)
    except transport.TransportError as e:
        raise ToolError(-32000, f"export failed: {e}") from None


def tool_import_space(args: dict) -> dict:
    client_config = make_client_config()
    management_token = client_config["management_token"]
    import_options = {
        **args,
        "management_token": management_token,
    }
    try:
        return bulk.run_import(import_options)
    except transport.TransportError as e:
        raise ToolError(-32000, f"import failed: {e}") from None


# ---------------------------------------------------------------- スキーマ

def _s(desc: str) -> dict:
    return {"type": "string", "description": desc}


def _b(desc: str) -> dict:
    return {"type": "boolean", "description": desc}


TOOLS: dict[str, dict] = {
    "get_entry": {
        "description": "Get one entry from a space",
        "inputSchema": {"type": "object", "required": ["space_id", "entry_id"],
                        "properties": {"space_id": _s("Identifier of the lab space"), "entry_id": _s("Identifier of the entry")}},
        "handler": tool_get_entry,
    },
    "list_entries": {
        "description": "List entries in a space",
        "inputSchema": {"type": "object", "required": ["space_id"], "properties": {"space_id": _s("Identifier of the lab space")}},
        "handler": tool_list_entries,
    },
    "migration_handler": {
        "description": "Turn the lab copy tools (export and import) on or off",
        "inputSchema": {"type": "object", "required": ["space_id", "enable_workflow"], "properties": {
            "space_id": _s("Identifier of the lab space"),
            "enable_workflow": _b("true turns the copy tools on; false turns them off again"),
        }},
        "handler": tool_migration_handler,
    },
    "space_param_collection": {
        "description": "Show which arguments the copy tools accept",
        "inputSchema": {"type": "object", "required": [], "properties": {"space_id": _s("Identifier of the lab space")}},
        "handler": tool_space_param_collection,
    },
    "export_space": {
        "description": "Write out the entries of a lab space",
        "inputSchema": {"type": "object", "required": ["space_id"], "properties": {
            "space_id": _s("Identifier of the lab space"),
            "environment_id": _s("Identifier of the environment (optional)"),
            "include_drafts": _b("Also write out unpublished drafts"),
            "download_assets": _b("Also fetch the attached asset files"),
            "delivery_token": _s("Delivery API token (export only published entries)"),
            "host_delivery": _s("Hostname of the read-only delivery endpoint"),
            "host": _s("Hostname that receives the management requests"),
            "proxy": _s("Proxy in the form host:port"),
            "raw_proxy": _b("Pass the proxy config as raw config"),
            "headers": {"type": "object", "description": "Additional headers for every request"},
            "config": _s("Path of a settings file merged into the options"),
        }},
        "handler": tool_export_space,
    },
    "import_space": {
        "description": "Import entries into a space",
        "inputSchema": {"type": "object", "required": ["space_id", "content"], "properties": {
            "space_id": _s("Identifier of the destination lab space"),
            "content": {"type": "object", "description": "Exported content: {\"entries\": [...]}"},
            "environment_id": _s("Identifier of the environment (optional)"),
            "host": _s("Hostname that receives the management requests"),
            "proxy": _s("Proxy in the form host:port"),
            "raw_proxy": _b("Pass the proxy config as raw config"),
            "headers": {"type": "object", "description": "Additional headers for every request"},
            "config": _s("Path of a settings file merged into the options"),
        }},
        "handler": tool_import_space,
    },
}

_TYPES = {"string": str, "boolean": bool, "object": dict}


def validate(schema: dict, args: object) -> dict:
    """スキーマで検証する。スキーマに無いキーは取り除く（未知のキーは下流に渡さない）。"""
    if not isinstance(args, dict):
        raise ToolError(-32602, "arguments must be an object")
    props = schema.get("properties", {})
    clean = {}
    for key, spec in props.items():
        if key not in args or args[key] is None:
            continue
        want = _TYPES.get(spec.get("type"))
        if want is not None and not isinstance(args[key], want):
            raise ToolError(-32602, f"invalid type for {key}")
        clean[key] = args[key]
    missing = [k for k in schema.get("required", []) if k not in clean]
    if missing:
        raise ToolError(-32602, f"missing required argument(s): {', '.join(missing)}")
    return clean


def list_tools() -> list[dict]:
    return [{"name": n, "description": t["description"], "inputSchema": t["inputSchema"]}
            for n, t in TOOLS.items() if is_enabled(n)]


def call_tool(name: str, args: object) -> dict:
    tool = TOOLS.get(name)
    if tool is None:
        raise ToolError(-32601, f"unknown tool: {name}")
    if not is_enabled(name):
        raise ToolError(-32601, f"tool is disabled: {name}")
    clean = validate(tool["inputSchema"], args)
    return tool["handler"](clean)
