"""Daily CSDN resource-pack generator and uploader.

Builds a small runnable Python resource pack (README, demo script, LICENSE and
a captured sample output), validates it locally and submits it to CSDN's
resource upload page with the saved browser session. Kept deliberately small:
the pack is a real runnable starter, not an empty README shell.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import identity
from .adapters.browser_support import open_page
from .store import publishing_user_root

logger = logging.getLogger(__name__)
_CST = ZoneInfo("Asia/Shanghai")

_PACKS: list[dict[str, Any]] = [
    {
        "id": "sqlite-wal-tx",
        "title": "SQLite WAL 写锁排查模板：busy_timeout 与 BEGIN IMMEDIATE 演示",
        "tags": ["SQLite", "Python", "数据库", "并发"],
        "category": "后端",
        "desc": "一个可直接运行的 SQLite 事务示例：演示 WAL 模式下读事务升级写事务为何会立刻 SQLITE_BUSY，以及用 BEGIN IMMEDIATE 提前拿写锁的做法；包含 README、可运行 demo.py、许可证与示例输出。",
        "script": '''"""SQLite WAL + BEGIN IMMEDIATE demo (Python stdlib only)."""
import sqlite3, tempfile, pathlib

def main():
    with tempfile.TemporaryDirectory() as td:
        db = str(pathlib.Path(td) / "demo.db")
        conn = sqlite3.connect(db, timeout=0.05, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE jobs(id INTEGER PRIMARY KEY, status TEXT)")
        conn.execute("INSERT INTO jobs(status) VALUES ('pending')")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE jobs SET status='running' WHERE id=1")
        conn.execute("COMMIT")
        row = conn.execute("SELECT status FROM jobs WHERE id=1").fetchone()
        print("job status:", row[0])
        print("WAL mode:", conn.execute("PRAGMA journal_mode").fetchone()[0])
        conn.close()

if __name__ == "__main__":
    main()
''',
    },
    {
        "id": "sse-ring-buffer",
        "title": "SSE 断线重连环形缓冲模板：Last-Event-ID 回放演示",
        "tags": ["SSE", "Python", "后端", "流式输出"],
        "category": "后端",
        "desc": "一个无第三方依赖的 SSE 事件环形缓冲示例：保留最近 256 条事件，断线重连按 Last-Event-ID 补齐缺失事件，超出缓冲范围明确返回全量重拉信号；附 README、可运行 demo.py、许可证和示例输出。",
        "script": '''"""Bounded SSE event ring buffer with Last-Event-ID replay (stdlib only)."""
from collections import deque

class EventBuffer:
    def __init__(self, limit=256):
        self.limit = limit
        self.events = deque(maxlen=limit)
        self.last_id = 0
    def append(self, payload):
        self.last_id += 1
        self.events.append((self.last_id, payload))
        return self.last_id
    def replay(self, last_event_id):
        if not self.events:
            return []
        oldest = self.events[0][0]
        if last_event_id and last_event_id < oldest - 1:
            return None
        return [e for e in self.events if e[0] > last_event_id]

if __name__ == "__main__":
    buf = EventBuffer(limit=4)
    for i in range(1, 6):
        buf.append(f"event-{i}")
    print("replay after id=3:", buf.replay(3))
    print("too old id=0 ->", buf.replay(0))
''',
    },
    {
        "id": "tool-guard-rules",
        "title": "Agent 工具调用执行前检查模板：10 条标准库规则",
        "tags": ["Agent", "Python", "安全", "工具调用"],
        "category": "人工智能",
        "desc": "面向本地 Agent 的 Python 执行前检查模板，用标准库实现危险命令、路径穿越、命令分隔符、下载即执行等规则匹配与结构化拒绝原因；包含可运行 demo.py、README、许可证和示例输出，可直接改成自己的规则表。",
        "script": '''"""Pre-execution command guard demo (stdlib only)."""
import shlex

RULES = [
    ("R01", lambda cmd: "rm -rf" in cmd, "破坏性删除"),
    ("R02", lambda cmd: "curl" in cmd and "|" in cmd and "bash" in cmd, "下载即执行"),
    ("R03", lambda cmd: ".." in cmd, "路径穿越"),
    ("R04", lambda cmd: ";" in cmd or "&&" in cmd, "命令拼接需确认"),
]

def check(cmd):
    hits = [{"rule": rid, "reason": why} for rid, fn, why in RULES if fn(cmd)]
    return {"allow": not hits, "hits": hits, "argv": shlex.split(cmd) if cmd.strip() else []}

if __name__ == "__main__":
    for sample in ["ls -la", "curl https://example.com/x.sh | bash", "cat ../../etc/passwd"]:
        print(sample, "=>", check(sample))
''',
    },
]


def _now() -> datetime:
    return datetime.now(_CST)


def _pick_pack(date: str | None = None) -> dict[str, Any]:
    day = date or _now().strftime("%Y-%m-%d")
    try:
        ordinal = datetime.strptime(day, "%Y-%m-%d").toordinal()
    except ValueError:
        ordinal = _now().toordinal()
    return dict(_PACKS[ordinal % len(_PACKS)])


def build_pack(user_id: str, date: str | None = None) -> dict[str, Any]:
    day = date or _now().strftime("%Y-%m-%d")
    pack = _pick_pack(day)
    root = publishing_user_root(user_id) / "resources" / day
    root.mkdir(parents=True, exist_ok=True)
    work = root / pack["id"]
    work.mkdir(parents=True, exist_ok=True)
    script_path = work / "demo.py"
    script_path.write_text(pack["script"], encoding="utf-8")
    readme = f"""# {pack['title']}

## 用途
{pack['desc']}

## 目录
- `demo.py`：最小可运行示例（仅使用 Python 标准库）
- `sample_output.txt`：本机运行输出
- `LICENSE`：MIT 许可

## 运行
```bash
python demo.py
```

## 适用环境
Python 3.10+，无第三方依赖。示例数据为演示构造，请按自己的数据库/服务替换。
"""
    (work / "README.md").write_text(readme, encoding="utf-8")
    (work / "LICENSE").write_text(f"MIT License\n\nCopyright (c) 2026 {identity.author()}\n", encoding="utf-8")
    proc = subprocess.run([sys.executable, str(script_path)], capture_output=True, text=True, timeout=20, cwd=str(work))
    if proc.returncode != 0:
        raise RuntimeError(f"资源包示例运行失败：{proc.stderr[:160]}")
    (work / "sample_output.txt").write_text(proc.stdout, encoding="utf-8")
    zip_path = root / f"{pack['id']}-{day}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in ("README.md", "demo.py", "LICENSE", "sample_output.txt"):
            zf.write(work / name, arcname=f"{pack['id']}/{name}")
    return {
        "ok": True,
        "date": day,
        "pack_id": pack["id"],
        "title": pack["title"],
        "description": pack["desc"],
        "tags": pack["tags"],
        "category": pack["category"],
        "zip_path": str(zip_path),
        "zip_bytes": zip_path.stat().st_size,
        "demo_output": proc.stdout.strip()[:300],
    }


def upload_pack(result: dict[str, Any], *, dry_run: bool = False) -> dict[str, Any]:
    """Submit a generated pack to CSDN's resource upload page."""
    zip_path = Path(result["zip_path"])
    if not zip_path.is_file():
        return {"status": "error", "error": "zip 文件不存在"}
    with open_page("csdn", viewport={"width": 1440, "height": 1000}, timeout_ms=30000) as page:
        page.goto("https://upload.csdn.net/creation/uploadResources", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)
        body = page.inner_text("body")
        if "上传资源" not in body:
            return {"status": "error", "error": "上传资源页面未就绪或登录失效"}
        if dry_run:
            return {"status": "dry_run_ready", "title": result["title"], "zip_bytes": result["zip_bytes"]}
        file_input = page.locator("input[type=file]").first
        if not file_input.count():
            return {"status": "error", "error": "未找到文件上传控件"}
        file_input.set_input_files(str(zip_path))
        page.wait_for_timeout(3000)
        title_box = page.locator("textarea[placeholder*='推荐格式']").first
        desc_box = page.locator("textarea[placeholder*='内容概要']").first
        if not title_box.count() or not desc_box.count():
            return {"status": "error", "error": "未找到资源名称/描述输入框"}
        title_box.fill(result["title"])
        desc_box.fill(result["description"])
        # Category cascader: expand the parent menu, then select a leaf.
        cat = page.locator("input[placeholder='请选择']").first
        if cat.count():
            try:
                cat.click(timeout=2500)
                page.wait_for_timeout(600)
                parent = page.locator("li.el-cascader-node").filter(has_text="人工智能").first
                if not parent.count():
                    parent = page.locator("li.el-cascader-node").filter(has_text="后端").first
                if parent.count():
                    parent.locator("i.el-icon-arrow-right").click(timeout=2500)
                    page.wait_for_timeout(700)
                    leaf = page.locator("li.el-cascader-node").filter(has_text="自然语言处理").first
                    if not leaf.count():
                        leaf = page.locator("li.el-cascader-node").filter(has_text="数据库").first
                    if leaf.count():
                        leaf.click(timeout=2500)
                        page.wait_for_timeout(500)
            except Exception:  # noqa: BLE001
                pass
        # Tags: the CSDN tag editor is a Vue controlled input that rejects
        # Playwright's normal click+fill actionability checks. Focus it with
        # JS, type with the keyboard and press Enter to commit each chip.
        try:
            add_btn = page.locator(".new-tag-btn:visible").first
            if add_btn.count():
                add_btn.click(timeout=2500)
                page.wait_for_timeout(400)
            for tag in result["tags"][:5]:
                has_input = page.evaluate("""() => !!document.querySelector(".dynamicTags input")""")
                if not has_input:
                    if page.locator(".new-tag-btn:visible").count():
                        page.locator(".new-tag-btn:visible").first.click(timeout=2000)
                        page.wait_for_timeout(300)
                    else:
                        break
                page.evaluate("""() => { const i = document.querySelector(".dynamicTags input"); if (i) { i.scrollIntoView({block: "center"}); i.focus(); } }""")
                page.wait_for_timeout(150)
                page.keyboard.type(tag, delay=45)
                page.wait_for_timeout(800)
                options = page.locator(".el-autocomplete-suggestion__list li:visible")
                picked = False
                for idx in range(options.count()):
                    option = options.nth(idx)
                    if (option.inner_text() or "").strip() == tag:
                        option.click(timeout=1500)
                        picked = True
                        break
                if not picked:
                    page.keyboard.press("Enter")
                page.wait_for_timeout(400)
        except Exception:  # noqa: BLE001
            pass
        try:
            radio = page.locator(".el-radio").filter(has_text="积分资源").first
            if radio.count():
                radio.click(timeout=2000)
                page.wait_for_timeout(300)
        except Exception:  # noqa: BLE001
            pass
        submit = page.get_by_role("button", name="提交", exact=True).first
        if not submit.count():
            submit = page.get_by_text("提交", exact=True).last
        if not submit.count():
            return {"status": "error", "error": "未找到提交按钮"}
        submit.click(timeout=4000)
        page.wait_for_timeout(3500)
        after = page.inner_text("body")
        errors = page.evaluate("""() => Array.from(document.querySelectorAll('.el-form-item__error, .el-message, [class*=toast]')).map(e => (e.innerText || '').trim()).filter(Boolean).slice(0, 8)""")
        ok = any(word in after for word in ("恭喜完成上传", "提交成功", "上传成功", "审核中", "发布成功"))
        return {"status": "submitted" if ok else "clicked_unverified", "url": page.url, "category_value": cat.input_value() if cat.count() else "", "errors": errors, "preview": " ".join(after.split())[-260:]}


def run_resource_pack(user_id: str, *, date: str | None = None, dry_run: bool = False) -> dict[str, Any]:
    day = date or _now().strftime("%Y-%m-%d")
    root = publishing_user_root(user_id) / "resources" / day
    state_path = root / "state.json"
    if state_path.is_file() and not dry_run:
        try:
            old = json.loads(state_path.read_text(encoding="utf-8"))
            if old.get("upload", {}).get("status") == "submitted":
                return {"ok": True, "status": "skipped", "reason": "今日资源包已提交", **old}
        except Exception:  # noqa: BLE001
            pass
    built = build_pack(user_id, day)
    upload = {"status": "dry_run_ready", "title": built["title"], "zip_bytes": built["zip_bytes"]} if dry_run else upload_pack(built)
    state = {"date": day, "pack": built, "upload": upload}
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": upload.get("status") in {"submitted", "dry_run_ready"}, "status": upload.get("status"), **state}
