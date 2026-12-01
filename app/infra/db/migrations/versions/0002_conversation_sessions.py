"""Conversation sessions: one row per visit, linked from messages, handoffs and follow-ups.

Backfill: a chat's existing messages are split into sessions wherever more than 24 hours passed between two
messages (the same rule the app uses). The last session of a chat stays open if it is less than 24 hours old.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LINKED_TABLES = ("messages", "handoffs", "follow_ups")

_GROUP_MESSAGES = """
CREATE TEMP TABLE _message_groups ON COMMIT DROP AS
SELECT id, chat_id, created_at,
       SUM(CASE WHEN previous_at IS NULL OR created_at - previous_at > INTERVAL '24 hours'
                THEN 1 ELSE 0 END)
           OVER (PARTITION BY chat_id ORDER BY created_at, id) AS grp
FROM (
    SELECT id, chat_id, created_at,
           LAG(created_at) OVER (PARTITION BY chat_id ORDER BY created_at, id) AS previous_at
    FROM messages
) AS ordered
"""

_NAME_GROUPS = """
CREATE TEMP TABLE _session_groups ON COMMIT DROP AS
SELECT gen_random_uuid() AS session_id, chat_id, grp,
       MIN(created_at) AS started_at, MAX(created_at) AS last_message_at, COUNT(*) AS message_count
FROM _message_groups
GROUP BY chat_id, grp
"""

_INSERT_SESSIONS = """
INSERT INTO conversation_sessions (id, chat_id, started_at, last_message_at, ended_at, message_count)
SELECT session_id, chat_id, started_at, last_message_at,
       CASE WHEN last_message_at < now() - INTERVAL '24 hours' THEN last_message_at END,
       message_count
FROM _session_groups
"""

_LINK_MESSAGES = """
UPDATE messages AS m SET session_id = s.session_id
FROM _message_groups AS g JOIN _session_groups AS s ON s.chat_id = g.chat_id AND s.grp = g.grp
WHERE m.id = g.id
"""

# Handoffs and follow-ups belong to the latest session that had started by the time they were created.
_LINK_BY_TIME = """
UPDATE {table} AS t SET session_id = (
    SELECT s.id FROM conversation_sessions AS s
    WHERE s.chat_id = t.chat_id AND s.started_at <= t.created_at
    ORDER BY s.started_at DESC LIMIT 1
)
"""


def upgrade() -> None:
    op.create_table(
        "conversation_sessions",
        sa.Column("id", UUID(as_uuid=False), primary_key=True),
        sa.Column("chat_id", sa.String(64), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("message_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("state", JSONB, nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("summarized_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ux_conversation_sessions_open",
        "conversation_sessions",
        ["chat_id"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.create_index(
        "ix_conversation_sessions_chat_id_started_at", "conversation_sessions", ["chat_id", "started_at"]
    )
    for table in _LINKED_TABLES:
        op.add_column(
            table,
            sa.Column(
                "session_id",
                UUID(as_uuid=False),
                sa.ForeignKey("conversation_sessions.id"),
                nullable=True,
            ),
        )
    op.create_index("ix_messages_session_id_id", "messages", ["session_id", "id"])

    for statement in (_GROUP_MESSAGES, _NAME_GROUPS, _INSERT_SESSIONS, _LINK_MESSAGES):
        op.execute(statement)
    for table in ("handoffs", "follow_ups"):
        op.execute(_LINK_BY_TIME.format(table=table))


def downgrade() -> None:
    op.drop_index("ix_messages_session_id_id", table_name="messages")
    for table in _LINKED_TABLES:
        op.drop_column(table, "session_id")
    op.drop_table("conversation_sessions")
