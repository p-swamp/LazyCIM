# Filtering with F

`F` builds filter expressions. They are compiled into the SPARQL query, so the
database does the work and only the matches come back.

```python
from lazycim import F, L
from lazycim.demo import load_nordic44

repo = load_nordic44()
```

`F.<field>` names a field. Anything you do to it builds an expression rather
than reading a value — `F` is not an object from your model.

## Comparisons

```python
assert repo.query(L.BaseVoltages).where(F.nominalVoltage == 300).count() == 1
assert repo.query(L.BaseVoltages).where(F.nominalVoltage != 300).count() == 2
assert repo.query(L.BaseVoltages).where(F.nominalVoltage >= 300).count() == 2
assert repo.query(L.BaseVoltages).where(F.nominalVoltage > 300).count() == 1
assert repo.query(L.BaseVoltages).where(F.nominalVoltage < 300).count() == 1
assert repo.query(L.BaseVoltages).where(F.nominalVoltage <= 300).count() == 2
```

!!! info "Numbers are compared as numbers"

    CIM/XML stores every value as untyped text, so `"420"` and `"135"` are just
    strings in the graph. LazyCIM casts explicitly when you compare against a
    number, so `>= 300` means what you expect rather than comparing
    alphabetically. A field whose value is not numeric simply never matches a
    numeric comparison.

### Booleans

CIM/XML writes booleans as text, and not always the same text, so `== True`
matches both `"true"` and `"1"`:

```python
in_service = repo.query(L.ACLineSegments).where(F.normallyInService == True)

assert in_service.count() == 67
```

That is 67 of 68 — one line carries no value for the field at all. A filter
matches only what the model actually states.

## Strings

```python
assert repo.query(L.ACLineSegments).where(F.name.contains("ARENDAL")).count() == 4
assert repo.query(L.ACLineSegments).where(F.name.startswith("420")).count() == 52
assert repo.query(L.ACLineSegments).where(F.name.endswith("HVDC")).count() == 1
```

These compile to SPARQL's `CONTAINS`, `STRSTARTS` and `STRENDS`. They are
case-sensitive.

## Combining

Use `&`, `|` and `~`:

```python
both = repo.query(L.ACLineSegments).where(
    F.name.startswith("420") & ~F.name.contains("HJALTA")
)
either = repo.query(L.ACLineSegments).where(
    F.name.contains("HJALTA") | F.name.contains("KRISTIAN")
)

assert both.count() == 45
assert either.count() == 11
```

!!! warning "`and`, `or` and `not` do not work"

    Python cannot overload them: `a and b` would just evaluate `a` for
    truthiness and return one of the two, silently dropping half your filter.
    LazyCIM raises instead of letting that happen:

    ```python
    try:
        bool(F.name.contains("ARENDAL"))
    except TypeError as error:
        assert "truth value" in str(error)
    else:
        raise AssertionError("expected a TypeError")
    ```

    Also mind precedence: `&` binds tighter than `==` and `>`, so comparisons
    need parentheses — `F.a.contains("x") & (F.b > 1)`.

## Relationships

### Does it exist?

`.has()` asks whether a relationship is present at all:

```python
assert repo.query(L.ACLineSegments).where(F.Terminals.has()).count() == 68
assert repo.query(L.ACLineSegments).where(~F.Terminals.has()).count() == 0
```

### How many?

`.count` compares the size of a collection:

```python
assert repo.query(L.ACLineSegments).where(F.Terminals.count == 2).count() == 68
assert repo.query(L.ConnectivityNodes).where(F.Terminals.count >= 2).count() == 89
assert repo.query(L.ConnectivityNodes).where(F.Terminals.count > 4).count() == 31
```

Note there are no brackets — `F.Terminals.count`, not `F.Terminals.count()`.
This compiles to a `GROUP BY` with a `HAVING`, so nothing is loaded to count it.

### Does any member match?

`.any()` takes an expression evaluated against the members of a collection:

```python
matching = repo.query(L.ACLineSegments).where(F.Terminals.any(F.sequenceNumber == 1))

assert matching.count() == 68
```

Inside `.any()`, `F` refers to the collection's members, not the root.

### Following a chain

A path can cross several relationships before it lands on a field:

```python
high = repo.query(L.ACLineSegments).where(F.BaseVoltage.nominalVoltage >= 400)

assert high.count() == 52
```

## Qualified names

A model that mixes namespaces can have the same field name in more than one.
Name the namespace with its prefix, either as an attribute or as a string:

```python
lines = repo.query(L.ACLineSegments)
by_attribute = lines.where(F.cim.name.contains("ARENDAL"))
by_string = lines.where(F["cim:IdentifiedObject.name"].contains("ARENDAL"))

assert by_attribute.count() == by_string.count() == 4
```

`F.eu.shortName` and `F["eu:IdentifiedObject.shortName"]` read the European
extension's field in the same way. The attribute form does not check the
prefix; the string form raises a `KeyError` for one that does not exist. See
[Namespaces](namespaces.md).

## Class of an object

`F.cim_class` and `F.cim_class_uri` expose the RDF type. These are mainly
useful as DataFrame columns:

```python
frame = repo.query(L.Substations).to_dataframe(name=F.name, kind=F.cim_class)

assert set(frame["kind"]) == {"Substation"}
```

## Scope: `F.Path(i)`

After a traversal, a filter defaults to the scope it was added at. `F.Path(i)`
reaches an earlier one:

```python
levels = repo.query(L.Substations).VoltageLevels.where(
    F.Path(0).name.contains("HJALTA")
)

assert levels.count() == 1
```

`F.Path(0)` is the root, also spelled `F._root`. Negative indices count back
from the current scope. See [Querying](querying.md#traversal).

## What cannot go in a filter

Collection indices are rejected:

```python
try:
    repo.query(L.ACLineSegments).where(F.Terminals[0].sequenceNumber == 1)
except ValueError as error:
    assert "dataframe" in str(error).lower()
else:
    raise AssertionError("expected a ValueError")
```

RDF collections are unordered, so "the first terminal" is not a thing the
database can filter on. In a DataFrame projection the objects are already in
hand and an index is well defined, so it is allowed there — see
[DataFrames](dataframes.md#indexing).

Use `.any()` when you mean "some member matches".

## Reference

| Expression | Meaning |
| --- | --- |
| `F.x == v`, `!=`, `<`, `<=`, `>`, `>=` | compare a field |
| `F.x.contains(s)` | substring |
| `F.x.startswith(s)` / `.endswith(s)` | prefix / suffix |
| `F.Xs.has()` | the relationship exists |
| `F.Xs.count <op> n` | size of a collection |
| `F.Xs.any(expr)` | some member matches |
| `a & b`, `a \| b`, `~a` | and, or, not |
| `F.a.b.c` | follow a chain |
| `F.Path(i)`, `F._root` | address a traversal scope |
| `F.cim_class`, `F.cim_class_uri` | the object's RDF type |
