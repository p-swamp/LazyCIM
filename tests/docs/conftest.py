"""Fixtures for the tier that executes the documentation's examples.

The corpora are shared with the integration tier rather than downloaded again,
so a CI run fetches them once.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

#: Point lazycim.demo at the same cache the integration tier uses. Set before
#: any test imports the module, and only when the developer has not chosen
#: their own location.
os.environ.setdefault("LAZYCIM_DATA_DIR", str(ROOT / "tests" / "data"))


@pytest.fixture(scope="session")
def warm_demo_corpus():
    """Parse the real demo models once for the whole tier.

    Every page that calls ``load_nordic44()`` or ``load_microgrid()`` then pays
    only for a graph copy rather than a fresh parse of the corpus.
    """
    from lazycim.demo import CorpusUnavailable, microgrid_graph, nordic44_graph

    try:
        nordic44_graph()
        microgrid_graph()
    except CorpusUnavailable as error:
        return error
    return None
