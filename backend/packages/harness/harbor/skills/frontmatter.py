"""Shared SKILL.md frontmatter parsing helpers.

The runtime parser, install-time validator, and review core all use this module
as the schema source for Harbor SKILL.md metadata.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.constructor import DuplicateKeyError
from ruamel.yaml.error import YAMLError as RuamelYAMLError

ALLOWED_FRONTMATTER_PROPERTIES = {
    "name",
    "description",
    "license",
    "allowed-tools",
    "argument-hint",
    "required-secrets",
    "secrets-autonomous",
    "metadata",
    "compatibility",
    "version",
    "author",
}

# `\ufeff` is the UTF-8 byte-order mark that Windows Notepad and PowerShell's
# `Set-Content -Encoding UTF8` prepend to a saved file. It is consumed by the match, so
# neither the front matter nor the body carries it downstream.
# Delimiter whitespace must stay on its own line; do not consume body
# indentation or accept a closing line that merely starts with three hyphens.
_FRONTMATTER_RE = re.compile(r"^\ufeff?---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", re.DOTALL)
_DUPLICATE_KEY_RE = re.compile(r'found duplicate (?:merge )?key "([^"]+)"')


def _reject_recursive_aliases(root: Any) -> None:
    """Reject cyclic YAML anchors/merge references before construction.

    ruamel's safe constructor silently drops a self-referential merge instead
    of reporting it; Harbor requires the invalid document to be rejected.
    """
    active: set[int] = set()
    done: set[int] = set()
    stack: list[tuple[Any, bool]] = [(root, False)]
    while stack:
        node, leaving = stack.pop()
        node_id = id(node)
        if leaving:
            active.discard(node_id)
            done.add(node_id)
            continue
        if node_id in active:
            raise ValueError("found recursive merge reference")
        if node_id in done:
            continue
        active.add(node_id)
        stack.append((node, True))
        values = getattr(node, "value", None)
        if not isinstance(values, list):
            continue
        for item in reversed(values):
            if isinstance(item, tuple):
                for child in reversed(item):
                    stack.append((child, False))
            else:
                stack.append((item, False))


def load_skill_frontmatter(frontmatter_text: str) -> Any:
    """Load SKILL.md YAML with deterministic duplicate-key rejection."""
    yaml = YAML(typ="safe", pure=True)
    yaml.allow_duplicate_keys = False
    _reject_recursive_aliases(yaml.compose(frontmatter_text))
    try:
        return yaml.load(frontmatter_text)
    except DuplicateKeyError as exc:
        match = _DUPLICATE_KEY_RE.search(str(exc))
        key = match.group(1) if match else "?"
        raise ValueError(f"found duplicate key '{key}'") from exc


@dataclass(frozen=True)
class SkillMarkdownParts:
    """Parsed pieces of a SKILL.md document."""

    metadata: dict[str, Any]
    frontmatter_text: str
    body: str


def split_skill_markdown(content: str) -> tuple[SkillMarkdownParts | None, str | None]:
    """Split a SKILL.md document into frontmatter and body.

    Returns ``(parts, None)`` on success and ``(None, message)`` on failure. The
    message intentionally avoids host paths so callers can reuse it in
    deterministic review output.
    """
    match = _FRONTMATTER_RE.match(content)
    if not match:
        return None, "No YAML frontmatter found"

    frontmatter_text = match.group(1)
    try:
        metadata = load_skill_frontmatter(frontmatter_text)
    except (RuamelYAMLError, ValueError) as exc:
        return None, f"Invalid YAML in frontmatter: {exc}"

    if not isinstance(metadata, dict):
        return None, "Frontmatter must be a YAML dictionary"

    # YAML permits non-string keys, but downstream validation expects field
    # names to be strings.
    metadata = {str(key): value for key, value in metadata.items()}

    return (
        SkillMarkdownParts(
            metadata=metadata,
            frontmatter_text=frontmatter_text,
            body=content[match.end() :],
        ),
        None,
    )
