"""Runtime path policy tests for standalone harness usage."""

from pathlib import Path

import pytest
import yaml

from harbor.config import extensions_config as extensions_config_module
from harbor.config.app_config import AppConfig
from harbor.config.extensions_config import ExtensionsConfig
from harbor.config.paths import Paths
from harbor.config.runtime_paths import project_root
from harbor.config.skills_config import SkillsConfig
from harbor.skills.storage import get_or_new_skill_storage


def _clear_path_env(monkeypatch):
    for name in (
        "HARBOR_CONFIG_PATH",
        "HARBOR_EXTENSIONS_CONFIG_PATH",
        "HARBOR_HOME",
        "HARBOR_PROJECT_ROOT",
        "HARBOR_SKILLS_PATH",
    ):
        monkeypatch.delenv(name, raising=False)


def test_default_runtime_paths_resolve_from_current_project(tmp_path: Path, monkeypatch):
    _clear_path_env(monkeypatch)
    monkeypatch.chdir(tmp_path)

    (tmp_path / "config.yaml").write_text(
        yaml.safe_dump({"sandbox": {"use": "harbor.sandbox.local:LocalSandboxProvider"}}),
        encoding="utf-8",
    )
    (tmp_path / "extensions_config.json").write_text('{"mcpServers": {}, "skills": {}}', encoding="utf-8")
    (tmp_path / "skills").mkdir()

    assert AppConfig.resolve_config_path() == tmp_path / "config.yaml"
    assert ExtensionsConfig.resolve_config_path() == tmp_path / "extensions_config.json"
    assert Paths().base_dir == tmp_path / ".harbor"
    assert SkillsConfig().get_skills_path() == tmp_path / "skills"
    assert get_or_new_skill_storage(skills_path=SkillsConfig().get_skills_path()).get_skills_root_path() == tmp_path / "skills"


def test_harbor_project_root_overrides_current_directory(tmp_path: Path, monkeypatch):
    _clear_path_env(monkeypatch)
    project_root = tmp_path / "project"
    other_cwd = tmp_path / "other"
    project_root.mkdir()
    other_cwd.mkdir()
    monkeypatch.chdir(other_cwd)
    monkeypatch.setenv("HARBOR_PROJECT_ROOT", str(project_root))

    (project_root / "config.yaml").write_text(
        yaml.safe_dump({"sandbox": {"use": "harbor.sandbox.local:LocalSandboxProvider"}}),
        encoding="utf-8",
    )
    (project_root / "extensions_config.json").write_text('{"mcpServers": {}, "skills": {}}', encoding="utf-8")

    assert AppConfig.resolve_config_path() == project_root / "config.yaml"
    assert ExtensionsConfig.resolve_config_path() == project_root / "extensions_config.json"
    assert Paths().base_dir == project_root / ".harbor"
    assert SkillsConfig(path="custom-skills").get_skills_path() == project_root / "custom-skills"


def test_harbor_skills_path_overrides_project_default(tmp_path: Path, monkeypatch):
    _clear_path_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HARBOR_SKILLS_PATH", "team-skills")

    assert SkillsConfig().get_skills_path() == tmp_path / "team-skills"
    assert get_or_new_skill_storage(skills_path=SkillsConfig().get_skills_path()).get_skills_root_path() == tmp_path / "team-skills"


def test_harbor_project_root_must_exist(tmp_path: Path, monkeypatch):
    _clear_path_env(monkeypatch)
    missing_root = tmp_path / "missing"
    monkeypatch.setenv("HARBOR_PROJECT_ROOT", str(missing_root))

    with pytest.raises(ValueError, match="does not exist"):
        project_root()


def test_harbor_project_root_must_be_directory(tmp_path: Path, monkeypatch):
    _clear_path_env(monkeypatch)
    project_root_file = tmp_path / "project-root"
    project_root_file.write_text("", encoding="utf-8")
    monkeypatch.setenv("HARBOR_PROJECT_ROOT", str(project_root_file))

    with pytest.raises(ValueError, match="not a directory"):
        project_root()


def test_skills_config_returns_project_default_when_nothing_exists(tmp_path: Path, monkeypatch):
    _clear_path_env(monkeypatch)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)

    assert SkillsConfig().get_skills_path() == cwd / "skills"


def test_extensions_config_default_path_is_the_first_search_location(tmp_path: Path, monkeypatch):
    """A writer that finds no extensions config must create it where the
    search looks first, so the next resolution reads the file it wrote."""
    _clear_path_env(monkeypatch)
    project = tmp_path / "project"
    project.mkdir()
    cwd = tmp_path / "runtime" / "backend"
    cwd.mkdir(parents=True)
    monkeypatch.setenv("HARBOR_PROJECT_ROOT", str(project))
    monkeypatch.chdir(cwd)

    fake_paths_module_file = tmp_path / "fake-backend-empty" / "packages" / "harness" / "harbor" / "config" / "extensions_config.py"
    fake_paths_module_file.parent.mkdir(parents=True)
    fake_paths_module_file.write_text("", encoding="utf-8")
    monkeypatch.setattr(extensions_config_module, "__file__", str(fake_paths_module_file))

    assert ExtensionsConfig.resolve_config_path() is None
    created = ExtensionsConfig.default_config_path()
    assert created == project / "extensions_config.json"

    created.write_text('{"mcpServers": {}, "skills": {}}', encoding="utf-8")
    assert ExtensionsConfig.resolve_config_path() == created


def test_extensions_config_explicit_path_missing_file_raises(tmp_path: Path, monkeypatch):
    """An explicit ``config_path`` argument pointing at a file that does not
    exist (e.g. it existed earlier and was deleted) must raise
    ``FileNotFoundError`` identifying the explicit `config_path` argument as
    the culprit, not silently degrade to ``None``.

    An explicit ``config_path`` is an operator assertion that one specific
    file must be used (PR #4275 review, fancyboi999 [P1]): a bad path, typo,
    or deleted file must surface as a loud, actionable error instead of
    silently constructing an empty extensions config (no MCP servers, no
    skills). Only the fallback *search* mode (no explicit argument, no env
    var) treats "nothing found" as the legitimate optional-extensions case
    and returns ``None`` — see
    ``test_extensions_config_falls_back_to_legacy_when_project_root_lacks_file``
    and ``test_extensions_config_search_finds_nothing_returns_none`` below.
    """
    _clear_path_env(monkeypatch)
    missing = tmp_path / "extensions_config.json"
    # Never created (equivalent to "existed, then got deleted" from the
    # resolver's point of view -- it only sees that the path doesn't exist).

    with pytest.raises(FileNotFoundError, match="config_path"):
        ExtensionsConfig.resolve_config_path(config_path=str(missing))


def test_extensions_config_env_var_missing_file_raises(tmp_path: Path, monkeypatch):
    """``HARBOR_EXTENSIONS_CONFIG_PATH`` pointing at a file that has since
    been deleted must raise ``FileNotFoundError`` identifying the environment
    variable as the culprit, not silently return ``None``.

    This is the exact resolution mode Docker dev/prod uses (see
    backend/AGENTS.md: "Docker development ... points `HARBOR_CONFIG_PATH`
    / `HARBOR_EXTENSIONS_CONFIG_PATH`" at the mounted config directory), so
    a bad mount or deleted file at this explicit, operator-configured path is
    a real misconfiguration that must surface loudly (PR #4275 review,
    fancyboi999 [P1]) instead of silently starting with every MCP server and
    skill absent.

    ``harbor.mcp.cache._resolve_config_path`` calls
    ``ExtensionsConfig.resolve_config_path()`` with no args and therefore
    hits this exact branch whenever the env var is set; that module has its
    own narrower catch around this specific exception so the MCP tools-cache
    staleness check does not crash on every request once the file goes
    missing after a successful init — see
    ``test_config_deleted_after_init_via_real_env_resolution_does_not_raise``
    in ``test_mcp_cache.py`` for that regression.
    """
    _clear_path_env(monkeypatch)
    cfg = tmp_path / "extensions_config.json"
    cfg.write_text('{"mcpServers": {}, "skills": {}}', encoding="utf-8")
    monkeypatch.setenv("HARBOR_EXTENSIONS_CONFIG_PATH", str(cfg))

    assert ExtensionsConfig.resolve_config_path() == cfg  # sanity: resolves while present

    cfg.unlink()

    with pytest.raises(FileNotFoundError, match="HARBOR_EXTENSIONS_CONFIG_PATH"):
        ExtensionsConfig.resolve_config_path()


def test_extensions_config_search_finds_nothing_returns_none(tmp_path: Path, monkeypatch):
    """The fallback *search* mode (no explicit ``config_path``, no
    ``HARBOR_EXTENSIONS_CONFIG_PATH``) must still return ``None`` — not
    raise — when the project root has no extensions config file.

    This is the one resolution mode where "not found" is the expected,
    non-error case (extensions are entirely optional throughout the
    application), so it must keep its pre-existing ``None`` contract even
    though the explicit `config_path`/`HARBOR_EXTENSIONS_CONFIG_PATH`
    branches now raise ``FileNotFoundError`` for the analogous "missing file"
    condition (see ``test_extensions_config_explicit_path_missing_file_raises``
    and ``test_extensions_config_env_var_missing_file_raises`` above).
    Regression guard for the original #4124 fix:
    ``harbor.mcp.cache._is_cache_stale`` depends on this fallback ``None``
    to treat "never configured" as "not stale".
    """
    _clear_path_env(monkeypatch)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)

    assert ExtensionsConfig.resolve_config_path() is None
