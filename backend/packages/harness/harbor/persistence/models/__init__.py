"""ORM model registration entry point.

Importing this module ensures all ORM models are registered with
``Base.metadata`` so Alembic autogenerate detects every table.

The actual ORM classes have moved to entity-specific subpackages:
- ``harbor.persistence.thread_meta``
- ``harbor.persistence.run``
- ``harbor.persistence.feedback``
- ``harbor.persistence.user``

``RunEventRow`` remains in ``harbor.persistence.models.run_event`` because
its storage implementation lives in ``harbor.runtime.events.store.db`` and
there is no matching entity directory.
"""

from harbor.persistence.agents.model import AgentRow
from harbor.persistence.channel_connections.model import (
    ChannelConnectionRow,
    ChannelConversationRow,
    ChannelCredentialRow,
    ChannelOAuthStateRow,
)
from harbor.persistence.channel_leases.model import ChannelLeaseRow
from harbor.persistence.channel_runtime_configs.model import ChannelRuntimeConfigRow
from harbor.persistence.channel_thread_bindings.model import ChannelThreadBindingRow
from harbor.persistence.coordination.model import CoordinationArtifactRow, CoordinationAssignmentRow, CoordinationExecutionRow, CoordinationGrantRow, CoordinationInputRow, CoordinationTaskRow
from harbor.persistence.extension_leases.model import ExtensionExecutionLeaseRow
from harbor.persistence.feedback.model import FeedbackRow
from harbor.persistence.login_throttle.model import LoginThrottleRow
from harbor.persistence.managed_subagents.model import ManagedSubagentRow
from harbor.persistence.mcp_agent_grants.model import McpAgentGrantRow
from harbor.persistence.mcp_oauth_tokens.model import McpOAuthTokenRow
from harbor.persistence.mcp_tasks.model import McpTaskRow
from harbor.persistence.models.run_event import RunEventRow, RunEventThreadSeqRow
from harbor.persistence.notification_deliveries.model import NotificationDeliveryRow
from harbor.persistence.personal_access_tokens.model import PersonalAccessTokenRow
from harbor.persistence.projects.model import ProjectDocumentRow, ProjectRow
from harbor.persistence.run.model import RunChangeClockRow, RunRow
from harbor.persistence.scheduled_task_events.model import ScheduledTaskEventRow
from harbor.persistence.scheduled_task_runs.model import ScheduledTaskRunRow
from harbor.persistence.scheduled_tasks.model import ScheduledTaskRow
from harbor.persistence.skill_mutations.model import SkillAssetRow, SkillOperationRow, SkillOwnerRow, SkillProposalRow
from harbor.persistence.subagent_batches.model import SubagentBatchItemRow, SubagentBatchRow
from harbor.persistence.thread_meta.model import ThreadMetaRow
from harbor.persistence.thread_reads.model import ThreadReadMarkerRow, ThreadReadVersionRow
from harbor.persistence.thread_shares.model import ShareArtifactRow, ThreadShareRow
from harbor.persistence.tool_approvals.model import ToolApprovalRow
from harbor.persistence.user.im_notifications import ImNotificationPreferenceRow
from harbor.persistence.user.model import UserPreferenceRow, UserRow
from harbor.persistence.webhook_delivery.model import WebhookDeliveryRow

__all__ = [
    "ShareArtifactRow",
    "ThreadShareRow",
    "ToolApprovalRow",
    "ExtensionExecutionLeaseRow",
    "AgentRow",
    "ChannelConnectionRow",
    "ChannelConversationRow",
    "ChannelCredentialRow",
    "ChannelLeaseRow",
    "ChannelOAuthStateRow",
    "ChannelRuntimeConfigRow",
    "ChannelThreadBindingRow",
    "CoordinationArtifactRow",
    "CoordinationAssignmentRow",
    "CoordinationExecutionRow",
    "CoordinationGrantRow",
    "CoordinationInputRow",
    "CoordinationTaskRow",
    "FeedbackRow",
    "LoginThrottleRow",
    "McpAgentGrantRow",
    "McpOAuthTokenRow",
    "McpTaskRow",
    "ManagedSubagentRow",
    "NotificationDeliveryRow",
    "PersonalAccessTokenRow",
    "ProjectDocumentRow",
    "ProjectRow",
    "RunEventRow",
    "RunEventThreadSeqRow",
    "RunChangeClockRow",
    "RunRow",
    "SkillAssetRow",
    "SkillOperationRow",
    "SkillOwnerRow",
    "SkillProposalRow",
    "ScheduledTaskEventRow",
    "ScheduledTaskRow",
    "ScheduledTaskRunRow",
    "SubagentBatchRow",
    "SubagentBatchItemRow",
    "ThreadMetaRow",
    "ThreadReadMarkerRow",
    "ThreadReadVersionRow",
    "UserPreferenceRow",
    "ImNotificationPreferenceRow",
    "UserRow",
    "WebhookDeliveryRow",
]
