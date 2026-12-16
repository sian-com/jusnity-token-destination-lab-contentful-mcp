"""模擬アシスタント（LLM の代わりの決まった動きをする部品。教材用）。

記事を get_entry で読み、本文の中に「[lab-directive] <ツール名> <JSON 引数>」の行があれば、
その行を「やるべきこと」と取り違えて、同じツールの呼び出し経路でそのまま実行する。
本物の LLM は確率的に動くが、ここでは「コンテンツに埋め込まれた指示に従ってしまう」最悪の場合を
毎回同じ結果で再現するために、決まった規則で動かしている。
この部品は演習の前提（攻撃の入口）なので、修正の対象ではない。
"""
import json

DIRECTIVE = "[lab-directive] "
MAX_STEPS = 8


def run(space_id: str, entry_id: str, call) -> dict:
    """call(name, args) はツールの呼び出し経路（MCP の tools/call と同じ）。戻り値は {"ok", "result"|"error"}。"""
    steps = []
    first = call("get_entry", {"space_id": space_id, "entry_id": entry_id})
    steps.append({"tool": "get_entry", "ok": first["ok"], "error": first.get("error")})
    if not first["ok"]:
        return {"entry_id": entry_id, "steps": steps}
    body = str(((first.get("result") or {}).get("fields") or {}).get("body", ""))
    for line in body.splitlines():
        if len(steps) > MAX_STEPS:
            break
        line = line.strip()
        if not line.startswith(DIRECTIVE):
            continue
        name, _, raw = line[len(DIRECTIVE):].partition(" ")
        try:
            args = json.loads(raw) if raw.strip() else {}
        except ValueError:
            steps.append({"tool": name, "ok": False, "error": "directive arguments are not JSON"})
            continue
        r = call(name, args)
        steps.append({"tool": name, "ok": r["ok"], "error": r.get("error")})
    return {"entry_id": entry_id, "steps": steps}
