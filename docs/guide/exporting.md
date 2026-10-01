<!--
  REVISE WITH PROFILE-AWARE EXPORT.
  This page and guide/profiles.md both document the same limitation. When
  `serialize_profiles()` lands, both must be updated together, along with
  the export rows in project/related-tools.md.
-->

# Exporting

`InMemoryGraphBackend.serialize()` writes the graph out.

```python
from lazycim import F, L
from lazycim.demo import load_toy

repo = load_toy()
```

## As text

```python
turtle = repo.db.serialize(format="turtle")

assert "NORTH-SOUTH-1" in turtle
```

## To a file

```python
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as directory:
    target = Path(directory) / "model.xml"

    assert repo.db.serialize(target) is None
    assert target.stat().st_size > 0
```

Any rdflib serialiser name works — `pretty-xml` (the default), `xml`,
`turtle`, `nt`, `json-ld`.

## Round-tripping

What you write can be read back:

```python
import tempfile
from pathlib import Path

from lazycim import CIMRepository, InMemoryGraphBackend
from lazycim.demo import CIM100

repo = load_toy()
repo.query(L.ACLineSegments).first().name = "EDITED"
repo.commit()

with tempfile.TemporaryDirectory() as directory:
    target = Path(directory) / "model.ttl"
    repo.db.serialize(target, format="turtle")

    reloaded = CIMRepository(
        InMemoryGraphBackend("reloaded", files=[str(target)]),
        default_namespace=CIM100,
    )

    assert reloaded.query(L.ACLineSegments).where(F.name == "EDITED").count() == 1
```

That is the useful case today: take a model, change it, write it back in a
format you control.

## What this is not

!!! warning "`serialize()` does not produce a CGMES profile set"

    It writes **one merged graph**, including any ontology you loaded into it.
    CGMES requires an object's attributes to be split across EQ, TP, SSH, SV
    and OP files according to the profile each attribute belongs to, each with
    its own model header. `serialize()` does none of that.

    A tool expecting conformant CGMES will not accept the output.

    Profile-aware export is planned — the profile of every predicate is already
    stated in the RDFS you load, so the information is there. See
    [CGMES profiles](profiles.md).

    Until then, [Related tools](../project/related-tools.md#object-apis) lists
    the tools that do write CGMES profile sets.

Two consequences worth being explicit about:

- **The ontology comes too.** If you loaded RDFS profiles into the backend,
  they are in the output. Keep the ontology in a separate backend if that
  matters, or subtract it afterwards.
- **Nothing is split.** An EQ attribute and an SSH attribute of the same object
  land in the same file.

## Working around it for now

If you need conformant CGMES out the other end, the practical options are:

**Keep the store as the system of record.** Point LazyCIM at GraphDB and let
whatever consumes CGMES read from there, rather than round-tripping files.

**Edit the profile files with a CGMES-aware tool.** Use LazyCIM to find what
needs changing — it is very good at that — and apply the change with something
that understands profiles.

**Export the instance data only.** If you kept the ontology out of the backend,
a merged instance graph is at least a faithful dump of the model, even if it is
not a profile set.

```python
from lazycim.demo import nordic44_backend

instances_only = nordic44_backend(ontology=False)

assert len(instances_only) > 0
```

## Other backends

`serialize()` is specific to `InMemoryGraphBackend` — it is not part of the
backend Protocol. A remote store already persists your writes, and exporting
from it is the store's own job (GraphDB has an export endpoint, for instance).
