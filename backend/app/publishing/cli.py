"""Command-line interface for Harbor publishing platform operations.

Mirrors social-auto-upload's per-platform CLI layout (ideas only): one
subcommand group per platform with real account/options/preflight/publish/
verify/remote-draft operations backed by the same adapter registry as the
HTTP API.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import profile as publishing_profile
from . import registry
from .adapters.base import PlatformError

_MUTATING = {"publish", "remote-update", "remote-delete"}


def _read_json(path: str) -> dict[str, Any]:
    data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit("JSON 文件必须是对象")
    return data


def _emit(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))



def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harbor-publish", description="Harbor publishing platform CLI")
    sub = parser.add_subparsers(dest="scope", required=True)
    sub.add_parser("platforms", help="列出所有平台与能力")

    platform_parser = sub.add_parser("platform", help="按平台执行账号/发布/远端草稿操作")
    platform_parser.add_argument("platform", choices=registry.platform_ids())
    platform_parser.add_argument("command", choices=[
        "account", "options", "preflight", "publish", "verify",
        "remote-list", "remote-update", "remote-delete",
    ])
    platform_parser.add_argument("--user", required=True, help="Harbor 用户 ID")
    platform_parser.add_argument("--draft-file", help="本地稿件 JSON 文件")
    platform_parser.add_argument("--publication-file", help="发布记录 JSON 文件")
    platform_parser.add_argument("--post-id", help="远端文章/草稿 ID")
    platform_parser.add_argument("--strict", action="store_true")
    platform_parser.add_argument("--confirm", action="store_true", help="确认执行发布或删除等变更操作")

    args = parser.parse_args(argv)
    if args.scope == "platforms":
        _emit(registry.platform_catalog())
        return 0

    adapter = registry.get_adapter(args.platform)
    command = args.command
    if command in _MUTATING and not args.confirm:
        raise SystemExit(f"{command} 需要显式 --confirm 才会执行")

    try:
        if command == "account":
            result = adapter.check_account(args.user)
        elif command == "options":
            result = adapter.get_options(args.user)
        elif command == "remote-list":
            result = adapter.get_drafts(args.user)
        elif command == "preflight":
            draft = _read_json(args.draft_file or "")
            result = adapter.preflight(draft, args.user, strict=args.strict)
            profile = publishing_profile.get_profile(args.user)
            errors, warnings = publishing_profile.check_content_against_profile(draft, profile)
            result = {
                **result,
                "errors": [*result.get("errors", []), *[item for item in errors if item not in result.get("errors", [])]],
                "warnings": [*result.get("warnings", []), *[item for item in warnings if item not in result.get("warnings", [])]],
                "ok": bool(result.get("ok")) and not errors,
            }
        elif command == "publish":
            draft = _read_json(args.draft_file or "")
            result = adapter.publish(draft, args.user, strict=args.strict)
        elif command == "verify":
            publication = _read_json(args.publication_file or "")
            result = adapter.verify(publication, args.user)
        elif command == "remote-update":
            post_id = str(args.post_id or "").strip()
            if not post_id:
                raise SystemExit("remote-update 需要 --post-id")
            draft = _read_json(args.draft_file or "")
            result = adapter.update_post(args.user, {"post_id": post_id}, draft)
        elif command == "remote-delete":
            post_id = str(args.post_id or "").strip()
            if not post_id:
                raise SystemExit("remote-delete 需要 --post-id")
            result = adapter.delete_post(args.user, {"post_id": post_id})
        else:  # pragma: no cover - argparse guards this
            raise SystemExit(f"unknown command: {command}")
    except PlatformError as exc:
        _emit({"ok": False, "platform": adapter.id, "command": command, "error": str(exc)})
        return 1
    _emit(result)
    return 0


def main() -> None:
    try:
        raise SystemExit(run(sys.argv[1:]))
    except KeyboardInterrupt:  # pragma: no cover
        raise SystemExit(130)


if __name__ == "__main__":  # pragma: no cover
    main()
