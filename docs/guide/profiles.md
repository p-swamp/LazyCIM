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

The RDFS vocabularies state it, one vocabulary file per profile. Each file's
ontology header names its profile — a short `dcat:keyword` and the versioned
`owl:versionIRI` that instance files quote in their `md:Model.profile`:

```xml
<rdf:Description rdf:about="http://iec.ch/TC57/ns/CIM/CoreEquipment-EU#Ontology">
    <dcat:keyword>EQ</dcat:keyword>
    <owl:versionIRI rdf:resource="http://iec.ch/TC57/ns/CIM/CoreEquipment-EU/3.0"/>
</rdf:Description>
```

A property carries no profile of its own: it belongs to whichever vocabulary
*declares* it, and a shared one belongs to several — `IdentifiedObject.mRID` is
declared by all seven. Once the vocabularies are merged into one graph that
information is gone, so export reads each vocabulary file on its own to keep
it.

For everyday use the rule of thumb is enough:

| Field | Profile |
| --- | --- |
| `IdentifiedObject.name`, `mRID` | EQ (and declared by others) |
| `ACLineSegment.r`, `.x`, `Conductor.length` | EQ |
| `Substation`, `VoltageLevel`, `BaseVoltage` | EQ |
| `Terminal.ConnectivityNode`, `Equipment.normallyInService` | EQ |
| `Terminal.TopologicalNode` | TP |
| `Equipment.inService` | SSH |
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
line.inService = False  # an SSH attribute

assert repo.status().has_changes
repo.commit()
```

Both writes succeed and both are correct. They simply belong to different
profiles, which matters the moment you write the model out again.

## Writing the profiles back

`CIMRepository.export()` writes an edited model back as the files it was loaded
from: each statement stays in its own file, a new one goes to the file whose
profile declares it, and only the edited lines change. It needs the model
loaded through `KGraphPyBackend`, which remembers which file every statement
came from. See [Exporting](exporting.md).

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

The demo loads seven RDFS profiles: the six the test suite uses plus Operation,
so the Measurement classes have a schema:

```python
from lazycim.demo import cgmes_profile_files

assert len(cgmes_profile_files()) == 7
```

Nordic44's *instance* data covers EQ, GL, TP, SSH and SV — there is no
Operation data, which is why `Analog` has a schema but no members until you
create one.
