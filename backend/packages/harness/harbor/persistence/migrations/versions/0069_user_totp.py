"""Store encrypted TOTP secrets and enabled state on users."""

import sqlalchemy as sa

from harbor.persistence.migrations._helpers import safe_add_column, safe_drop_column

revision = "0069_user_totp"
down_revision = "0068_coordination_parent_thread"
branch_labels = None
depends_on = None

_TABLE = "users"


def upgrade() -> None:
    safe_add_column(_TABLE, sa.Column("totp_secret", sa.String(512), nullable=True))
    safe_add_column(_TABLE, sa.Column("totp_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    for name in ("totp_enabled", "totp_secret"):
        safe_drop_column(_TABLE, name)
