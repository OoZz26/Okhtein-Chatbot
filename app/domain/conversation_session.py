"""A conversation session: one visit of a customer. It ends after a fixed time with no message at all."""

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class ConversationSession:
    id: str
    chat_id: str
    started_at: datetime
    last_message_at: datetime
    message_count: int = 0

    @property
    def is_new(self) -> bool:
        """Nothing has been said in it yet: the first turn of a visit (drives the welcome back)."""
        return self.message_count == 0

    def has_expired(self, now: datetime, idle_limit: timedelta) -> bool:
        """The ONLY session boundary: no message from anyone for longer than `idle_limit`."""
        return now - self.last_message_at > idle_limit
