"""Printing what a CIM object holds, how much of it is loaded, and why it has it."""

from __future__ import annotations

from typing import Any

from lazycim.lazy import LazyList, LazyObject


def debug_object(obj: Any) -> None:
    """Print an inspection summary of a DynamicCIMObject and its lazy fields.

    Each field is listed with its state -- loaded, or still a proxy -- and its
    provenance: ONTOLOGY when the ontology declares it, DISCOVERED when only
    the data has it, TRAVERSAL for a link the class does not declare, and
    UNKNOWN when the repository has no namespace to tell them apart.
    """
    if isinstance(obj, LazyObject):
        print(f"\n<LazyObject uri={obj._target_uri}> [{_state(obj)}]")
        debug_object(obj.load())
        return

    if isinstance(obj, LazyList):
        print(f"\n{obj} [{_state(obj)}]")
        for index, element in enumerate(obj):
            print(f"[{index}]")
            debug_object(element)
        return

    print(f"\n{type(obj).__name__}")
    ontology_fields = type(obj)._ontology_fields
    for name, value in obj._field_values().items():
        provenance = _provenance(name, ontology_fields, value)
        label = f"{name}{_namespace_mark(obj, name, value)}"
        print(f"{label:30} {_state(value):12} {provenance:10} {value}")
        if isinstance(value, LazyList) and value.is_loaded:
            for index, element in enumerate(value):
                print(f"    [{index}] {element}")


def _state(value: Any) -> str:
    """How much of `value` is loaded, with the counts for a list."""
    if isinstance(value, LazyObject):
        return "LAZY" if value._cached is None else "LOADED"
    if isinstance(value, LazyList):
        counts = f"({value.loaded_count}/{len(value)})"
        return f"LOADED {counts}" if value.is_loaded else f"LAZY_LIST {counts}"
    return "LOADED"


def _namespace_mark(obj: Any, name: str, value: Any) -> str:
    """``  [eu]`` for a field stated in another namespace than its class's, else nothing."""
    repo = obj._repo
    class_iri = obj._type_iri()
    if repo is None or class_iri is None:
        return ""
    predicate = repo._predicate_shown(obj, name, value)
    if predicate is None:
        return ""
    registry = repo._registry
    namespace = registry.split(predicate)[0]
    if namespace == registry.split(class_iri)[0]:
        return ""
    return f"  [{registry.prefix_of(namespace)}]"


def _provenance(name: str, ontology_fields: frozenset[str], value: Any) -> str:
    """Where the field `name` holding `value` comes from."""
    if not ontology_fields:
        return "UNKNOWN"
    if name in ontology_fields:
        return "ONTOLOGY"
    # Links not declared on this class are Python-side graph-walking
    # conveniences (e.g. reverse links), not ontology gaps.
    return "TRAVERSAL" if isinstance(value, (LazyObject, LazyList)) else "DISCOVERED"


__all__ = ["debug_object"]
