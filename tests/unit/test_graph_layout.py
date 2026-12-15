"""Which named graph holds each CGMES profile, and each vocabulary.

A ``GraphLayout`` is a plain value: built from a mapping, or from the names of
a store's graphs that follow the ``cgmes:model:<keyword>`` and
``cgmes:schema:<keyword>`` convention. It says which graphs a query reads, and
which graph a new value is written to.
"""

import pytest

from lazycim.graphs import GraphLayout, UnownedPredicateError

EQ = "cgmes:model:EQ"
SSH = "cgmes:model:SSH"
EQ_SCHEMA = "cgmes:schema:EQ"


def test_a_layout_lists_its_data_and_schema_graphs():
    layout = GraphLayout(model={"SSH": SSH, "EQ": EQ}, schema={"EQ": EQ_SCHEMA})

    assert layout.data_graphs == (EQ, SSH)
    assert layout.schema_graphs == (EQ_SCHEMA,)


def test_graph_names_that_follow_the_convention_make_a_layout():
    layout = GraphLayout.from_graph_names(
        [EQ, SSH, EQ_SCHEMA, "urn:something:else", "cgmes:model:"]
    )

    assert layout.model == {"EQ": EQ, "SSH": SSH}
    assert layout.schema == {"EQ": EQ_SCHEMA}


def test_the_dataset_of_the_data_names_every_model_graph_twice():
    # FROM makes the graphs the default one; FROM NAMED keeps them reachable by
    # GRAPH ?g, which a query that asks where a value lives needs.
    layout = GraphLayout(model={"EQ": EQ, "SSH": SSH}, schema={"EQ": EQ_SCHEMA})

    assert layout.dataset("data") == (
        f"FROM <{EQ}>\nFROM <{SSH}>\nFROM NAMED <{EQ}>\nFROM NAMED <{SSH}>\n"
    )
    assert layout.dataset("schema") == (
        f"FROM <{EQ_SCHEMA}>\nFROM NAMED <{EQ_SCHEMA}>\n"
    )


def test_a_layout_with_no_schema_graph_reads_the_vocabulary_with_the_data():
    layout = GraphLayout(model={"EQ": EQ})

    assert layout.dataset("schema") == layout.dataset("data")


def test_a_value_of_a_profile_is_written_to_its_graph():
    layout = GraphLayout(model={"EQ": EQ, "SSH": SSH})

    assert layout.write_target("SSH", predicate="cim:Switch.open") == SSH


def test_a_value_no_profile_owns_goes_to_the_unowned_graph_when_there_is_one():
    layout = GraphLayout(model={"EQ": EQ}, unowned="cgmes:model:EXT")

    assert layout.write_target(None, predicate="ext:X.y") == "cgmes:model:EXT"
    assert layout.write_target("OP", predicate="cim:X.y") == "cgmes:model:EXT"


def test_a_value_no_profile_owns_is_an_error_without_an_unowned_graph():
    layout = GraphLayout(model={"EQ": EQ, "SSH": SSH})

    with pytest.raises(UnownedPredicateError) as raised:
        layout.write_target(None, predicate="ext:X.y")

    message = str(raised.value)
    assert "ext:X.y" in message
    assert EQ in message and SSH in message
    assert "unowned=" in message


def test_a_schema_graph_is_never_a_write_target():
    with pytest.raises(ValueError, match="schema"):
        GraphLayout(model={"EQ": EQ_SCHEMA}, schema={"EQ": EQ_SCHEMA})
    with pytest.raises(ValueError, match="schema"):
        GraphLayout(model={"EQ": EQ}, schema={"EQ": EQ_SCHEMA}, unowned=EQ_SCHEMA)


def test_a_layout_needs_a_data_graph():
    with pytest.raises(ValueError, match="model"):
        GraphLayout(model={})


def test_a_layout_is_a_value():
    first = GraphLayout(model={"EQ": EQ})

    assert first == GraphLayout(model={"EQ": EQ})
    assert hash(first) == hash(GraphLayout(model={"EQ": EQ}))


def test_a_layout_outside_the_history_namespace_is_accepted():
    layout = GraphLayout(
        model={"EQ": "cgmes:model:EQ"}, schema={"EQ": "cgmes:schema:EQ"}
    )

    layout.validate_reserved("urn:lazycim:history:")


@pytest.mark.parametrize(
    "layout",
    [
        GraphLayout(model={"EQ": "urn:lazycim:history:EQ"}),
        GraphLayout(
            model={"EQ": "cgmes:model:EQ"}, schema={"EQ": "urn:lazycim:history:s"}
        ),
        GraphLayout(model={"EQ": "cgmes:model:EQ"}, unowned="urn:lazycim:history:x"),
    ],
    ids=["data", "schema", "unowned"],
)
def test_a_graph_inside_the_history_namespace_is_refused(layout):
    with pytest.raises(
        ValueError,
        match=r"^urn:lazycim:history:\S+ is inside the history namespace "
        r"urn:lazycim:history:, which LazyCIM reserves for its own graphs$",
    ):
        layout.validate_reserved("urn:lazycim:history:")
