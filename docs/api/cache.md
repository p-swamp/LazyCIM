# Cache expiry

A `CachePolicy` gives each loaded field a time to live; `ProfileIndex` tells
profile rules which CGMES profile declares a predicate. For the narrative, see
[Live data and cache expiry](../guide/caching.md). To see another repository's
commits, use `fresh=True` on a query, `repo.refresh_all()`, or the
`repo.change_token()` probe with `repo.refresh_if_changed()`; they are
documented on [`CIMRepository`](repository.md) and
[`ChangeToken`](changes.md).

```python
from lazycim import CachePolicy, CIMField, L

assert L.ACLineSegment.r == CIMField("ACLineSegment", "r")
assert CachePolicy({L.ACLineSegment.r: 10}).rules == {L.ACLineSegment.r: 10.0}
```

## Policy

::: lazycim.cache.CachePolicy
    options:
      show_root_heading: true
      members_order: source

::: lazycim.cache.ObjectDeletedError
    options:
      show_root_heading: true

::: lazycim.cache.normalize_ttl
    options:
      show_root_heading: true

Field tokens such as `L.ACLineSegment.r` are
[`CIMField`](lazy.md#lazycim.lazy.CIMField)s.

## Profiles

[`ProfileIndex`](export.md#lazycim.export.ProfileIndex) maps each predicate to
the profile whose vocabulary declares it. Profile rules in a cache policy read
one, built with `ProfileIndex.from_files(...)` or `ProfileIndex.from_store(repo)`.
