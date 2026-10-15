# Quickstart

This page goes from nothing to a filtered query, a walk across the network and
a DataFrame. It takes a few minutes and needs no CIM files of your own.

## 1. A model to work with

`lazycim.demo` carries four ready-made models. Start with the toy one — it is
built in memory, so there is nothing to download:

```python
from lazycim import F, L
from lazycim.demo import load_toy

repo = load_toy()

assert repo.query(L.ACLineSegments).count() == 3
```

A `CIMRepository` is the object you work through. It holds the connection, the
discovered schema, the identity map and any pending changes.

## 2. Query a class

`L` names CIM classes. You never import them — `L.ACLineSegments` is resolved
against whatever ontology your model carries, and the plural is accepted:

```python
lines = repo.query(L.ACLineSegments).all()

assert len(lines) == 3
assert type(lines[0]).__name__ == "ACLineSegment"
```

Those classes are generated at runtime from the ontology in the graph, so their
fields are the fields your profile actually declares:

```python
line = repo.query(L.ACLineSegments).first()

assert line.name == "NORTH-SOUTH-1"
assert line.length == 120.0
assert line.mRID == "LINE-1"
```

## 3. Filter

`F` builds filters, and they compile to SPARQL rather than running in Python:

```python
northern = repo.query(L.ACLineSegments).where(F.name.contains("NORTH")).all()

assert len(northern) == 2
```

Filters combine with `&`, `|` and `~`:

```python
picked = (
    repo.query(L.ACLineSegments)
    .where(F.name.contains("NORTH") & (F.length > 100))
    .all()
)

assert [line.name for line in picked] == ["NORTH-SOUTH-1"]
```

!!! tip "Use `&` and `|`, not `and` and `or`"

    Python cannot overload `and`/`or`, so LazyCIM raises rather than silently
    collapsing your filter to a single term. Mind the brackets: `&` binds
    tighter than `>`, so comparisons need parentheses.

## 4. Walk the network

Relationships are ordinary attributes. Nothing is fetched until you touch it:

```python
line = repo.query(L.ACLineSegments).where(F.name == "NORTH-SOUTH-1").first()

assert len(line.Terminals) == 2

for terminal in line.Terminals:
    print(terminal.sequenceNumber, terminal.ConnectivityNode.name)

assert line.Terminals[0].ConnectivityNode.name == "Node 1"
```

`len()` on a collection costs no query at all — the identifiers arrived with
the parent. See [Lazy navigation](../guide/navigation.md) for what that means.

## 5. Project to pandas

```python
frame = repo.query(L.ACLineSegments).to_dataframe(
    name=F.name,
    length=F.length,
    node=F.Terminals[0].ConnectivityNode.name,
)

assert list(frame.columns) == ["name", "length", "node"]
assert len(frame) == 3
assert frame["length"].sum() == 258.75
```

## 6. Change something

Edits are tracked and applied together:

```python
line = repo.query(L.ACLineSegments).where(F.name == "SOUTH-TIE-LINE").first()
line.name = "SOUTH-TIE-LINE (refurbished)"

assert repo.status().has_changes

repo.commit()

assert repo.query(L.ACLineSegments).where(F.name.contains("refurbished")).count() == 1
```

`rollback()` discards pending changes instead. See
[Transactions](../guide/transactions.md).

## 7. Move to the real model

Everything above works unchanged on the Nordic44 grid model, which is
downloaded the first time you ask for it:

```python
from lazycim.demo import load_nordic44

grid = load_nordic44()

assert grid.query(L.ACLineSegments).count() == 68
assert grid.query(L.Substations).count() == 44
```

!!! note "Nordic44 is licensed CC BY-NC-SA 4.0"

    It is downloaded rather than bundled, and it is non-commercial. See
    [The demo models](demo-data.md).

!!! tip "Expect one `NamespaceAliasWarning`"

    The first query on Nordic44 warns that two `eu` namespaces are being treated
    as one. It is harmless; [The demo models](demo-data.md#the-nordic44-model)
    shows how to silence it.

## Next

- [Tour of the API](tour.md) — everything LazyCIM can do, in one page.
- [Bring your own model](your-data.md) — point it at your own CIM/XML.
- [Filtering with F](../guide/filtering.md) — the full filter vocabulary.
