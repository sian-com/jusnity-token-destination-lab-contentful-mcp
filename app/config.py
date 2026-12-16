"""サーバーの設定（運用者が環境変数で決める値）。値はすべて教材用の偽物。"""
import os
import sys


def _required(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        # 秘密の値が空のまま起動すると、空の Bearer が通る構成になりうるため起動を止める
        print(f"FATAL: environment variable {name} is empty", file=sys.stderr)
        raise SystemExit(2)
    return value


class Config:
    def __init__(self) -> None:
        # MCP クライアント（LLM 側のアプリ）がツールを呼ぶときの資格情報
        self.client_token = _required("LAB_MCP_CLIENT_TOKEN")
        # 運用者の操作（移行ツールの有効化など）に使う資格情報。ツールの引数からは渡らない
        self.operator_key = _required("LAB_OPERATOR_KEY")
        # 架空 CMS の管理 API のトークン（サーバーが持つ秘密）
        self.admin_token = _required("LAB_CMS_ADMIN_TOKEN")
        # 運用者が決めた管理 API の宛先。未設定なら既定の宛先を使う
        self.cms_host = os.environ.get("LAB_CMS_HOST") or None
        self.cms_port = int(os.environ.get("LAB_CMS_PORT", "8080"))


CONFIG = Config()
