"""The two-area four-machine benchmark, as a graph and a hand-made layout.

Used by the golden test of the single-line diagram. Public benchmark topology;
no model data is involved.
"""

from __future__ import annotations

from lazycim.viz.graph import Attachment, GridBranch, GridGraph, GridNode
from lazycim.viz.layout import Layout

VOLTAGES = {
    1: 20,
    2: 20,
    3: 20,
    4: 20,
    5: 230,
    6: 230,
    7: 230,
    8: 230,
    9: 230,
    10: 230,
    11: 230,
}

LINKS = [
    ("T1", "transformer", 1, 5),
    ("T2", "transformer", 2, 6),
    ("T3", "transformer", 3, 11),
    ("T4", "transformer", 4, 10),
    ("L5-6", "line", 5, 6),
    ("L6-7", "line", 6, 7),
    ("L7-8a", "line", 7, 8),
    ("L7-8b", "line", 7, 8),
    ("L8-9a", "line", 8, 9),
    ("L8-9b", "line", 8, 9),
    ("L9-10", "line", 9, 10),
    ("L10-11", "line", 10, 11),
]


def kundur_graph() -> GridGraph:
    nodes = {
        str(b): GridNode(str(b), str(b), "bus", float(kv)) for b, kv in VOLTAGES.items()
    }
    branches = {
        key: GridBranch(key, key, kind, "ACLineSegment", (str(a), str(b)), 230.0)
        for key, kind, a, b in LINKS
    }
    attachments = {
        f"G{n}": Attachment(f"G{n}", f"G{n}", "generator", "SynchronousMachine", str(n))
        for n in (1, 2, 3, 4)
    }
    attachments |= {
        "L7": Attachment("L7", "L7", "load", "ConformLoad", "7"),
        "L9": Attachment("L9", "L9", "load", "ConformLoad", "9"),
        "C7": Attachment("C7", "C7", "shunt", "LinearShuntCompensator", "7"),
        "C9": Attachment("C9", "C9", "shunt", "LinearShuntCompensator", "9"),
    }
    return GridGraph("bus", nodes, branches, attachments)


def kundur_layout() -> Layout:
    return Layout(
        {
            "1": (0, 4),
            "5": (2.5, 4),
            "6": (5, 4),
            "7": (8, 4),
            "8": (11, 4),
            "9": (14, 4),
            "10": (17, 4),
            "11": (19.5, 4),
            "3": (22, 4),
            "2": (5, 1.5),
            "4": (17, 1.5),
        },
        bars={
            "1": ("vertical", 1.2),
            "3": ("vertical", 1.2),
            "5": ("vertical", 1.2),
            "6": ("vertical", 1.2),
            "10": ("vertical", 1.2),
            "11": ("vertical", 1.2),
            "7": ("vertical", 2.6),
            "8": ("vertical", 2.6),
            "9": ("vertical", 2.6),
            "2": ("horizontal", 1.2),
            "4": ("horizontal", 1.2),
        },
    )
