"""Snapshot of pending repository changes (created/modified/deleted)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from p_swamp.cim.models import DynamicCIMObject


@dataclass
class ChangeStatus:
    """Read-only snapshot of a repository's pending created/modified/deleted objects."""

    created: list[DynamicCIMObject] = field(default_factory=list)
    modified: dict[str, dict[str, tuple[Any, Any]]] = field(default_factory=dict)
    deleted: list[DynamicCIMObject] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        """Return True if there is at least one pending created, modified, or deleted object."""
        return bool(self.created or self.modified or self.deleted)

    def __repr__(self) -> str:
        lines: list[str] = [f"Created [{len(self.created)}]:"]
        lines.extend(f"  + {obj!r}" for obj in self.created)
        lines.append("")
        lines.append(f"Modified [{len(self.modified)}]:")
        for uri, changed_fields in self.modified.items():
            lines.append(f"  ~ {uri}")
            lines.extend(
                f"      {name}: {old!r} -> {new!r}"
                for name, (old, new) in changed_fields.items()
            )
        lines.append("")
        lines.append(f"Deleted [{len(self.deleted)}]:")
        lines.extend(f"  - {obj!r}" for obj in self.deleted)
        return "\n".join(lines)

    __str__ = __repr__
