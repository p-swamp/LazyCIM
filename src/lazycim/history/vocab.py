"""The ``lzh:`` vocabulary the history store writes in its meta graph."""

from __future__ import annotations

from typing import Final

#: The namespace of the history vocabulary.
LZH: Final = "urn:lazycim:history:vocab#"

REVISION: Final = LZH + "Revision"
HEAD: Final = LZH + "head"
GENESIS: Final = LZH + "genesis"
LAST_EXPORT: Final = LZH + "lastExport"
SEQ: Final = LZH + "seq"
PREVIOUS: Final = LZH + "previous"
VALID_TIME: Final = LZH + "validTime"
COMMITTED_AT: Final = LZH + "committedAt"
SOURCE: Final = LZH + "source"
PUBLISHED: Final = LZH + "published"
COMPACTED: Final = LZH + "compacted"
PAYLOAD: Final = LZH + "payload"
DELTA: Final = LZH + "delta"
PROFILE: Final = LZH + "profile"
POLICY: Final = LZH + "policy"
ADDED: Final = LZH + "added"
REMOVED: Final = LZH + "removed"
SNAPSHOT: Final = LZH + "snapshot"
CHECKPOINT: Final = LZH + "checkpoint"

__all__ = [
    "ADDED",
    "CHECKPOINT",
    "COMMITTED_AT",
    "COMPACTED",
    "DELTA",
    "GENESIS",
    "HEAD",
    "LAST_EXPORT",
    "LZH",
    "PAYLOAD",
    "POLICY",
    "PREVIOUS",
    "PROFILE",
    "PUBLISHED",
    "REMOVED",
    "REVISION",
    "SEQ",
    "SNAPSHOT",
    "SOURCE",
    "VALID_TIME",
]
