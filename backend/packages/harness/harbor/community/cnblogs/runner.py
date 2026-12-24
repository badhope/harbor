"""Run the bundled CNBlogs publishing script without exposing host shell access."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any


def find_script() -> Path:
    """Return the packaged cnblogs-publish script path."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "skills" / "public" / "cnblogs-publish" / "scripts" / "generate.py"
        if candidate.exists():
            return candidate
    raise RuntimeError("cnblogs-publish/generate.py not found under project root")


def run_cnblogs_command(
    args: list[str],
    *,
    timeout: int = 180,
) -> tuple[bool, dict[str, Any] | None, str]:
    """Run one script command and return ``(ok, payload, error)``.

    The script prints one JSON object on success (including publish results
    whose post-publish verification failed), and ``error: ...`` on stderr when
    it cannot complete. Callers must project safe fields before exposing a
    payload to clients: check output includes the host session path.
    """
    script = find_script()
    try:
        proc = subprocess.run(
            [sys.executable, str(script), *args],
            cwd=str(script.parent.parent),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, None, f"cnblogs command timed out after {timeout}s"

    stdout = proc.stdout.strip()
    stderr = proc.stderr.strip()
    payload: dict[str, Any] | None = None
    if stdout:
        try:
            parsed = json.loads(stdout)
            if isinstance(parsed, dict):
                payload = parsed
        except ValueError:
            payload = None

    if payload is not None:
        ok = proc.returncode == 0 and payload.get("ok", True) is not False
        error = ""
        if not ok:
            if isinstance(payload.get("error"), str):
                error = payload["error"]
            elif isinstance(payload.get("warnings"), list) and payload["warnings"]:
                error = "; ".join(str(item) for item in payload["warnings"])
            else:
                error = stderr or f"cnblogs command exited with code {proc.returncode}"
        return ok, payload, error

    if proc.returncode == 0:
        return True, None, ""
    detail = stderr or stdout or f"cnblogs command exited with code {proc.returncode}"
    return False, None, detail[-4000:]
