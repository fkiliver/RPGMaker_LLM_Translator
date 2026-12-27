"""Small immutable data contracts shared by the analysis skills."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Line:
    id: int
    source: str
    target: str = ""
    speaker: str = ""
    scene: int = 0
    checked: bool = False
    issues: tuple[str, ...] = ()


@dataclass(frozen=True)
class Verdict:
    status: str
    target: str
    reason: str
    evidence: tuple[int, ...]
    scanned: int


@dataclass(frozen=True)
class Proposal:
    kind: str
    source: str
    target: str
    reason: str
    evidence: tuple[int, ...]
    category: str = ""
    confidence: float = 0.0
    lock: bool = False
    audit: Verdict | None = None
