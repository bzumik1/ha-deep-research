"""A research with its state and result."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
import secrets
from typing import Any, Self

from homeassistant.util import dt as dt_util
from homeassistant.util.ulid import ulid_now

from .const import Depth
from .evidence import STEM_LENGTH, plain_words
from .report import Report


class Status(StrEnum):
    """The state of a research."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


ACTIVE = (Status.QUEUED, Status.RUNNING)


@dataclass(slots=True)
class Record:
    """A research with its state and result."""

    id: str
    token: str
    question: str
    depth: Depth
    created: datetime
    status: Status = Status.QUEUED
    satellite: str | None = None
    finished: datetime | None = None
    error: str | None = None
    report: Report | None = None

    @classmethod
    def create(cls, question: str, depth: Depth, satellite: str | None) -> Self:
        """Create a new research."""
        return cls(
            id=ulid_now(),
            token=secrets.token_urlsafe(32),
            question=question,
            depth=depth,
            created=dt_util.utcnow(),
            satellite=satellite,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Create a research from stored data."""
        finished = data["finished"]
        report = data["report"]
        return cls(
            id=data["id"],
            token=data["token"],
            question=data["question"],
            depth=Depth(data["depth"]),
            created=datetime.fromisoformat(data["created"]),
            status=Status(data["status"]),
            satellite=data["satellite"],
            finished=datetime.fromisoformat(finished) if finished else None,
            error=data["error"],
            report=Report.from_dict(report) if report else None,
        )

    def as_dict(self) -> dict[str, Any]:
        """Return the data to store."""
        return {
            "id": self.id,
            "token": self.token,
            "question": self.question,
            "depth": self.depth.value,
            "created": self.created.isoformat(),
            "status": self.status.value,
            "satellite": self.satellite,
            "finished": self.finished.isoformat() if self.finished else None,
            "error": self.error,
            "report": self.report.as_dict() if self.report else None,
        }

    @property
    def title(self) -> str:
        """Return the title of the report or the question."""
        return self.report.title if self.report else self.question

    @property
    def path(self) -> str:
        """Return the address of the report without the host."""
        return f"/api/deep_research/report/{self.id}?token={self.token}"

    def finish(self, status: Status, error: str | None = None) -> None:
        """Finish the research."""
        self.status = status
        self.error = error
        self.finished = dt_util.utcnow()

    def summary(self) -> dict[str, Any]:
        """Return the state without the whole report."""
        summary: dict[str, Any] = {
            "id": self.id,
            "title": self.title,
            "question": self.question,
            "status": self.status.value,
            "depth": self.depth.value,
            "created": dt_util.as_local(self.created).isoformat(timespec="minutes"),
        }
        if self.report:
            summary["answer"] = self.report.spoken
            summary["confidence"] = self.report.confidence
        if self.error:
            summary["error"] = self.error
        return summary

    def match(self, query: str) -> int:
        """Return how many words of a query the research is about."""
        words = {
            word[:STEM_LENGTH] for word in plain_words(f"{self.title} {self.question}")
        }
        return len(
            words & {word[:STEM_LENGTH] for word in plain_words(query) if len(word) > 2}
        )
