import uuid
from dataclasses import dataclass, field


@dataclass
class Proposal:
    post_id: uuid.UUID
    item: str
    quantity: int
    rationale: str
    assumptions: list[str] = field(default_factory=list)
