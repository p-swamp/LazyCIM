"""One rule settles a short name that several namespaces declare.

In order: the first namespace of ``search_order`` that has it; else the default
namespace's; else it is an error that lists the qualified spellings. Names in
one namespace only are never ambiguous. The rule depends on the configuration
and the vocabulary only, so every reader of one store resolves alike, and it
never warns: a name either resolves or says how to write it.
"""

import warnings

import pytest

from lazycim import AmbiguousNameError, CIMRepository
from lazycim._namespaces import NamespaceRegistry

CIM = "http://iec.ch/TC57/CIM100#"
CU = "https://cim.ucaiug.io/ns#"
EU = "http://iec.ch/TC57/CIM100-European#"

CIM_X = f"{CIM}Equipment"
CU_X = f"{CU}Equipment"
EU_X = f"{EU}Equipment"


def registry(**options) -> NamespaceRegistry:
    options.setdefault("namespaces", {"cim": CIM, "cu": CU, "eu": EU})
    return NamespaceRegistry(lambda *a, **k: [], None, mode="explicit", **options)


@pytest.mark.parametrize(
    ("options", "candidates", "expected"),
    [
        pytest.param({}, [CIM_X], CIM_X, id="one-candidate"),
        pytest.param({"default_namespace": CIM}, [CU_X, CIM_X], CIM_X, id="default"),
        pytest.param(
            {"default_namespace": CIM, "search_order": ["cu"]},
            [CIM_X, CU_X],
            CU_X,
            id="search-order-before-default",
        ),
        pytest.param(
            {"search_order": ["eu", "cu"]}, [CIM_X, CU_X], CU_X, id="first-in-order"
        ),
        pytest.param(
            {"default_namespace": CIM, "search_order": ["eu"]},
            [CIM_X, CU_X],
            CIM_X,
            id="order-has-none-default-has",
        ),
    ],
)
def test_a_short_name_resolves_by_the_rule(options, candidates, expected):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert registry(**options).choose("Equipment", candidates) == expected


def test_with_neither_an_order_nor_a_default_it_is_an_error_naming_the_spellings():
    with pytest.raises(AmbiguousNameError) as raised:
        registry().choose("Equipment", [CU_X, CIM_X])

    message = str(raised.value)
    assert "'cim:Equipment'" in message
    assert "'cu:Equipment'" in message
    assert "search_order" in message


def test_several_candidates_in_one_namespace_are_not_ambiguous():
    first, second = f"{CIM}A.name", f"{CIM}B.name"

    assert registry().choose("name", [first, second], legacy_pick=second) == second


def test_the_choice_does_not_depend_on_the_order_the_candidates_come_in():
    forward = registry(default_namespace=CIM).choose("Equipment", [CIM_X, CU_X])
    backward = registry(default_namespace=CIM).choose("Equipment", [CU_X, CIM_X])

    assert forward == backward == CIM_X


def test_the_ambiguity_setting_is_gone():
    with pytest.raises(TypeError, match="ambiguity"):
        CIMRepository(None, ambiguity="warn")
