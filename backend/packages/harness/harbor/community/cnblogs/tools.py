"""Harbor tool wrapper for the cnblogs-publish skill.

LocalSandboxProvider intentionally does not expose host bash. This tool lets an
agent invoke the packaged CNBlogs publishing script through Harbor's own host
process without granting general shell access.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Literal

from langchain.tools import tool
from langgraph.config import get_config

from harbor.config.paths import get_paths
from harbor.runtime.user_context import resolve_runtime_user_id
from harbor.tools.types import Runtime


def _find_script() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "skills" / "public" / "cnblogs-publish" / "scripts" / "generate.py"
        if candidate.exists():
            return candidate
    raise RuntimeError("cnblogs-publish/generate.py not found under project root")


def _thread_id(runtime: Runtime) -> str | None:
    if runtime.context:
        value = runtime.context.get("thread_id")
        if value:
            return str(value)
    runtime_config = getattr(runtime, "config", None) or {}
    value = runtime_config.get("configurable", {}).get("thread_id")
    if value:
        return str(value)
    try:
        value = get_config().get("configurable", {}).get("thread_id")
        if value:
            return str(value)
    except RuntimeError:
        pass
    return None


def _resolve_article_file(runtime: Runtime, article_file: str) -> Path:
    raw = (article_file or "").strip()
    if not raw:
        raise ValueError("article_file is required for publish")
    if raw.startswith("/mnt/user-data/"):
        thread_id = _thread_id(runtime)
        if not thread_id:
            raise ValueError("thread_id is unavailable while resolving the virtual article path")
        return get_paths().resolve_virtual_path(thread_id, raw, user_id=resolve_runtime_user_id(runtime))
    candidate = Path(raw).expanduser()
    if candidate.is_absolute() and candidate.exists():
        return candidate
    thread_id = _thread_id(runtime)
    if thread_id:
        workspace = get_paths().sandbox_user_data_dir(thread_id, user_id=resolve_runtime_user_id(runtime)) / "workspace"
        candidate = workspace / raw
    return candidate


def _run_script(args: list[str], *, timeout: int = 180) -> str:
    script = _find_script()
    cwd = script.parent.parent
    try:
        proc = subprocess.run(
            [sys.executable, str(script), *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return json.dumps({"ok": False, "error": f"cnblogs command timed out after {timeout}s"}, ensure_ascii=False)
    stdout = proc.stdout.strip()
    stderr = proc.stderr.strip()
    if proc.returncode == 0:
        return stdout or json.dumps({"ok": True}, ensure_ascii=False)
    detail = stderr or stdout or f"exit code {proc.returncode}"
    return json.dumps({"ok": False, "returncode": proc.returncode, "error": detail[-4000:]}, ensure_ascii=False)


@tool("cnblogs_publish", parse_docstring=True)
def cnblogs_publish_tool(
    runtime: Runtime,
    command: Literal["publish", "verify", "check", "options", "list", "audit"] = "publish",
    article_file: str = "",
    post_id: str = "",
    post_type: Literal["article", "post"] = "article",
    strict: bool = True,
    limit: int = 10,
    fix: bool = False,
) -> str:
    """Publish, verify or audit content on CNBlogs using the bundled cnblogs-publish skill.

    Args:
        command: Action to run. Use publish to publish an article; verify to recheck an existing post; check to validate the saved login session; options to list collections/categories; list to list recent items; audit to scan recent items for missing SOP fields.
        article_file: Article JSON path for publish. Accepts a virtual path such as /mnt/user-data/workspace/article.json or a filename relative to the thread workspace.
        post_id: Post ID for verify.
        post_type: article (default, blog article) or post (essay/随笔).
        strict: Apply full SOP checks and post-publish verification (default true).
        limit: Number of recent items for list/audit.
        fix: For audit, safely switch on missing RSS/homepage/comment toggles only.
    """
    cmd = command
    args: list[str] = [cmd]
    if cmd == "publish":
        path = _resolve_article_file(runtime, article_file)
        args += ["--file", str(path)]
        if post_type != "article":
            args += ["--type", post_type]
        if strict:
            args.append("--strict")
    elif cmd == "verify":
        if not str(post_id).strip():
            return json.dumps({"ok": False, "error": "post_id is required for verify"}, ensure_ascii=False)
        args += ["--post-id", str(post_id).strip()]
        if strict:
            args.append("--strict")
    elif cmd == "list":
        args += ["--type", post_type, "--limit", str(max(1, min(int(limit), 50)))]
    elif cmd == "audit":
        args += ["--type", post_type, "--limit", str(max(1, min(int(limit), 50)))]
        if fix:
            args.append("--fix")
    elif cmd == "check":
        pass
    elif cmd == "options":
        pass
    return _run_script(args)
