import os
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

from harbor.config.reload_boundary import format_field_description
from harbor.config.runtime_paths import project_root, resolve_path
from harbor.config.sandbox_config import normalize_container_path
from harbor.constants import DEFAULT_SKILLS_CONTAINER_PATH


class SkillsConfig(BaseModel):
    """Configuration for skills system"""

    use: str = Field(
        default="harbor.skills.storage.local_skill_storage:LocalSkillStorage",
        description="Class path of the SkillStorage implementation.",
    )
    path: str | None = Field(
        default=None,
        description=("Path to skills directory. If not specified, defaults to `skills` under the caller project root."),
    )
    container_path: str = Field(
        default=DEFAULT_SKILLS_CONTAINER_PATH,
        description=format_field_description(
            "skills.container_path",
            field_doc="Path where skills are mounted in the sandbox container.",
        ),
    )

    @field_validator("container_path")
    @classmethod
    def _normalize_container_path(cls, value: str) -> str:
        # _is_skills_path() compares the configured prefix as-is, so a
        # trailing slash would make every gated skills access fail with a
        # confusing PermissionError; share the mounts' normalization.
        return normalize_container_path(value)

    deferred_discovery: bool = Field(
        default=False,
        description=("When enabled, skill metadata is not injected into the system prompt. Instead, only skill names appear in <skill_index> and the LLM discovers details on demand via the describe_skill tool."),
    )

    def get_skills_path(self) -> Path:
        """
        Get the resolved skills directory path.

        Resolution order:
            1. Explicit ``path`` field
            2. ``HARBOR_SKILLS_PATH`` environment variable
            3. ``skills`` under the caller project root (``project_root()``)

        When (3) does not exist on disk, the project-root default is returned so callers
        can still surface a stable "no skills" location without raising.
        """
        if self.path:
            # Use configured path (can be absolute or relative to project root)
            return resolve_path(self.path)
        if env_path := os.getenv("HARBOR_SKILLS_PATH"):
            return resolve_path(env_path)

        return project_root() / "skills"

    def get_skill_container_path(self, skill_name: str, category: str = "public") -> str:
        """
        Get the full container path for a specific skill.

        Args:
            skill_name: Name of the skill (directory name)
            category: Category of the skill (public or custom)

        Returns:
            Full path to the skill in the container
        """
        return f"{self.container_path}/{category}/{skill_name}"
