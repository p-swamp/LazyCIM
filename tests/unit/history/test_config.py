from datetime import UTC, datetime

import pytest
from rdflib import Literal

from lazycim.history import (
    BackdatedChangeError,
    BeforeGenesisError,
    DifferenceConflictError,
    HistoryConfig,
    HistoryConflictError,
    HistoryDivergedError,
    HistoryError,
    HistoryLayoutError,
    HistoryNotEnabledError,
    KeepAll,
    ReadOnlyRepositoryError,
    vocab,
)

REV = "urn:uuid:3f0c0000-0000-4000-8000-000000000042"


def test_the_defaults_are_those_of_the_spec():
    config = HistoryConfig()

    assert config.namespace == "urn:lazycim:history:"
    assert dict(config.policy) == {"SV": "snapshot"}
    assert config.default_policy == "diff"
    assert config.checkpoint_every == 500
    assert config.retention == KeepAll()


def test_a_profile_has_its_own_policy_or_the_default():
    config = HistoryConfig(policy={"SSH": "snapshot"}, default_policy="diff")

    assert config.policy_of("SSH") == "snapshot"
    assert config.policy_of("EQ") == "diff"
    assert HistoryConfig().policy_of("SV") == "snapshot"


def test_graph_names_live_under_the_namespace():
    config = HistoryConfig()

    assert config.meta_graph() == "urn:lazycim:history:meta"
    assert (
        config.revision_graph(REV, "SSH", "added")
        == "urn:lazycim:history:rev/3f0c0000-0000-4000-8000-000000000042/SSH/added"
    )
    assert (
        config.delta_node(REV, "SV")
        == "urn:lazycim:history:rev/3f0c0000-0000-4000-8000-000000000042/SV"
    )
    assert config.owns(config.revision_graph(REV, "SV", "snapshot"))
    assert config.owns(config.meta_graph())
    assert not config.owns("cgmes:model:SSH")


def test_a_namespace_under_the_discovery_prefixes_is_refused():
    with pytest.raises(
        ValueError,
        match=r"^The history namespace cgmes:model:hist: is under cgmes:model:, "
        r"so graphs='discover' would read history graphs as profiles$",
    ):
        HistoryConfig(namespace="cgmes:model:hist:")
    with pytest.raises(ValueError, match=r"^The history namespace is empty$"):
        HistoryConfig(namespace="")


def test_checkpoint_every_must_be_positive():
    with pytest.raises(
        ValueError, match=r"^checkpoint_every must be at least 1 or None, got 0$"
    ):
        HistoryConfig(checkpoint_every=0)


def test_every_error_is_a_history_error():
    t = datetime(2026, 12, 8, 10, tzinfo=UTC)
    errors = [
        HistoryNotEnabledError(),
        HistoryLayoutError("no layout"),
        BackdatedChangeError(t, t),
        HistoryConflictError("urn:uuid:a", "urn:uuid:b"),
        HistoryDivergedError("SSH", 3, missing=1, unexpected=0),
        BeforeGenesisError(t, None),
        ReadOnlyRepositoryError("commit"),
        DifferenceConflictError(
            reverse=frozenset(
                {("urn:cim#_a", "urn:p", Literal("x"), "cgmes:model:SSH")}
            )
        ),
    ]

    assert all(isinstance(error, HistoryError) for error in errors)
    assert isinstance(errors[0], RuntimeError)
    assert errors[4].profile == "SSH" and errors[4].seq == 3
    assert errors[3].expected == "urn:uuid:a" and errors[3].observed == "urn:uuid:b"
    assert errors[7].forward == frozenset() and len(errors[7].reverse) == 1
    assert str(errors[7]).startswith("1 reverse difference(s) are not in the store")


def test_the_vocabulary_is_the_lzh_namespace():
    assert vocab.LZH == "urn:lazycim:history:vocab#"
    assert vocab.HEAD == "urn:lazycim:history:vocab#head"
    assert vocab.VALID_TIME == "urn:lazycim:history:vocab#validTime"
    assert vocab.REVISION == "urn:lazycim:history:vocab#Revision"
