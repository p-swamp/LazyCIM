<!--
  REVISE WITH PROFILE-AWARE EXPORT.
  This page and guide/exporting.md both document the limitation below. When
  `serialize_profiles()` lands, both must be updated together, along with
  the export rows in project/related-tools.md.
-->

# CGMES profiles

A CGMES model is not one file. A single object's attributes are spread across
several, and which file an attribute belongs to is part of the standard, not a
packaging detail. If you intend to write a model back out, this is the page
that matters.

```python
from lazycim import F, L
from lazycim.demo import load_nordic44

repo = load_nordic44()
```

## What the profiles are

| Profile | Short | Holds |
| --- | --- | --- |
| Equipment | EQ | The physical network: what exists, and its electrical parameters. |
| Topology | TP | How it is connected: terminals to connectivity nodes. |
| Steady State Hypothesis | SSH | The operator's inputs: setpoints, switch positions, in-service flags. |
| State Variables | SV | A solved power flow: voltages, angles, flows. |
| Geographical Location | GL | Coordinates. |
| Operation | OP | Measurements: `Analog`, `Discrete`. |

One `ACLineSegment` therefore has its impedance in EQ, its connectivity in TP,
its in-service flag in SSH and its solved flow in SV. All four describe the
same resource, identified by the same URI.

This is why every profile file has to be loaded into **one** graph — see
[Bring your own model](../start/your-data.md#load-every-profile-into-one-graph).

## Which profile an attribute belongs to

The RDFS profiles state it, and the statement is machine-readable. Each class
and property carries a `cims:belongsToCategory` pointing at a package, and each
profile's ontology header carries a `dcat:keyword` giving its short name:

```xml
<rdf:Description rdf:about="http://iec.ch/TC57/ns/CIM/CoreEquipment-EU#Ontology">
    <dcat:keyword>EQ</dcat:keyword>
</rdf:Description>

<rdf:Description rdf:about="#ACLineSegment">
    <cims:belongsToCategory
        rdf:resource="...#Package_CoreEquipmentProfile"/>
</rdf:Description>
```

So a predicate's profile is a two-hop lookup in the ontology you already
loaded, with no guessing involved.

For everyday use the rule of thumb is enough:

| Field | Profile |
| --- | --- |
| `IdentifiedObject.name`, `mRID` | EQ |
| `ACLineSegment.r`, `.x`, `Conductor.length` | EQ |
| `Substation`, `VoltageLevel`, `BaseVoltage` | EQ |
| `Terminal.ConnectivityNode` | TP |
| `Equipment.normallyInService` | SSH |
| `SvPowerFlow.p`, `SvVoltage.v` | SV |
| `Location`, `PositionPoint` | GL |
| `Analog`, `Discrete`, `Measurement.*` | OP |

## Why it matters for writing

An edit lands in whichever profile owns the attribute. Changing a line's
resistance is an EQ change; switching it out of service is an SSH change; the
two belong in different files even though they touch the same object.

```python
line = repo.query(L.ACLineSegments).where(F.name.contains("ARENDAL")).first()

line.r = 0.06  # an EQ attribute
line.normallyInService = False  # an SSH attribute

assert repo.status().has_changes
repo.commit()
```

Both writes succeed and both are correct. They simply belong to different
profiles, which matters the moment you try to write the model out again.

## The current limitation

!!! warning "LazyCIM does not yet split writes back into profile files"

    It reads and writes **one merged graph**. `serialize()` dumps that graph as
    a single file, ontology included. That file is not a conformant CGMES
    profile set, and feeding it to a tool that expects one will not work.

    Profile-aware export — partitioning the graph by each predicate's profile
    and writing one conformant file per profile with the right header — is
    planned. The machinery it needs is already in the ontology, as shown above.

    Until then:

    - **Reading and analysis**: unaffected. Load all your profiles, query
      freely.
    - **Editing in place**: fine if your store *is* the system of record, such
      as a GraphDB repository the rest of your tooling reads from.
    - **Round-tripping CGMES files**: not supported. Edit the profile files
      with a CGMES-aware tool, or keep the model in a triple store.
      [Related tools](../project/related-tools.md#object-apis) lists the
      tools that can write a profile set.

See [Exporting](exporting.md) for what `serialize()` does do.

## Loading only the profiles you need

Loading fewer profiles is legitimate and often faster. It just means the
attributes in the ones you skipped are absent:

```python
lines = repo.query(L.ACLineSegments).all()

assert len(lines) == 68
```

If a field you expect reads as `None`, the profile that declares it may simply
not be loaded — that is the first thing to check. See
[Troubleshooting](troubleshooting.md).

## The demo model's profiles

The demo loads eight RDFS profiles: the seven the test suite uses plus Operation,
so the Measurement classes have a schema:

```python
from lazycim.demo import cgmes_profile_files

assert len(cgmes_profile_files()) == 8
```

Nordic44's *instance* data covers EQ, GL, TP, SSH, SV and DL (the diagram
layout) — there is no
Operation data, which is why `Analog` has a schema but no members until you
create one.
