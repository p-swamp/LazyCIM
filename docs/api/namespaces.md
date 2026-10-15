# Namespaces

The namespace registry a repository builds, the view of it, and the warnings and
error it raises. See [Namespaces](../guide/namespaces.md) for how names are
settled.

```python
import lazycim

for name in (
    "NamespaceInfo",
    "NamespaceView",
    "NamespaceWarning",
    "AmbiguousNameError",
):
    assert name in lazycim.__all__
```

::: lazycim.namespaces
    options:
      show_root_heading: false
      members_order: source
