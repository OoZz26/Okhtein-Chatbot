"""What we remember about a customer between visits. Pure data and merge rules, no I/O."""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

from app.domain.discovery import CustomerProfile

ELLIPSIS = "…"


@dataclass(frozen=True)
class LongTermProfile:
    slots: CustomerProfile = field(default_factory=CustomerProfile)
    products_shown: tuple[str, ...] = ()
    updated_at: datetime | None = None

    @property
    def is_empty(self) -> bool:
        return not self.slots.known() and not self.products_shown

    def merge_session(
        self, session: CustomerProfile, shown: Sequence[str], at: datetime, shown_limit: int
    ) -> "LongTermProfile":
        """Fold what a session learned into the profile. Newer information wins; products stay unique."""
        seen = list(self.products_shown)
        seen.extend(handle for handle in shown if handle not in seen)
        return replace(
            self,
            slots=self.slots.apply(session.known()),
            products_shown=tuple(seen[-shown_limit:]),
            updated_at=at,
        )

    def describe(self, visit_summaries: Sequence[str] = ()) -> str:
        """The text the agent reads about this customer. `visit_summaries`: earlier visits, oldest first."""
        parts = []
        if visit_summaries:
            parts.append("Summaries of earlier visits (oldest first):")
            parts.extend(f"- {summary}" for summary in visit_summaries)
        if self.slots.known():
            parts.append(f"Preferences: {self.slots.summary()}")
        if self.products_shown:
            parts.append(f"Products already shown before (handles): {', '.join(self.products_shown)}")
        return "\n".join(parts)


def bound(text: str, max_chars: int) -> str:
    """Trim to `max_chars`, cutting at a word boundary and marking the cut."""
    text = " ".join(text.split())
    if len(text) <= max_chars:
        return text
    cut = text[: max_chars - len(ELLIPSIS)]
    return cut.rsplit(" ", 1)[0].rstrip(".,;: ") + ELLIPSIS
