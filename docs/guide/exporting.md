# Exporting

A CGMES model arrives as several files — EQ, TP, SSH, SV, GL — and LazyCIM
merges them into one graph so you can query and edit it as one model.
`CIMRepository.export()` undoes the merge: it writes the model back out as the
files it was loaded from, and changes only what you edited.

## Load with KGraphPyBackend

Export needs to know which file every statement came from, so the model has to
be loaded through `KGraphPyBackend`, which records that as it loads. Pass the
RDFS vocabularies too: they say which profile a new statement belongs to.

```python
import tempfile
from pathlib import Path

from lazycim import CIMRepository, F, KGraphPyBackend, L
from lazycim.demo import CIM100, cgmes_profile_files, nordic44_files


def load():
    backend = KGraphPyBackend(
        "nordic44",
        files=[str(path) for path in nordic44_files()],
        ontology=[str(path) for path in cgmes_profile_files()],
    )
    return CIMRepository(backend, default_namespace=CIM100)


repo = load()
out = Path(tempfile.mkdtemp())
```

## Nothing edited, nothing changed

Exported without edits, every file comes back byte for byte:

```python
report = repo.export(out / "unedited")

for source in nordic44_files():
    assert (out / "unedited" / source.name).read_bytes() == source.read_bytes()

assert report.changed == []
```

## An edit changes its own lines

Edit, commit, export. An EQ attribute changes in the EQ file and an SSH
attribute in the SSH file; every other line, and every other file, is left
exactly as it was:

```python
line = repo.query(L.ACLineSegments).where(F.name.contains("ARENDAL")).first()
line.r = 0.123
line.inService = False
repo.commit()

report = repo.export(out / "edited")

assert [file.source.name for file in report.changed] == [
    "Nordic44-HV_EQ.xml",
    "Nordic44-HV_SSH.xml",
]
eq = report.changed[0]
assert len(eq.added) == len(eq.removed) == 1
```

The report lists, per file, the statements added and removed. In the file
itself that is one line rewritten in place:

```diff
-		<cim:ACLineSegment.r>0</cim:ACLineSegment.r>
+		<cim:ACLineSegment.r>0.123</cim:ACLineSegment.r>
```

Export refuses to run with uncommitted changes, so the files always reflect
what the store holds:

```python
from lazycim.export import PendingChangesError

line.name = "NOT YET COMMITTED"
try:
    repo.export(out / "pending")
except PendingChangesError:
    repo.rollback()
else:
    raise AssertionError("expected PendingChangesError")
```

## Where new statements go

A statement that was already in a file stays in that file, and an edited value
goes back where the old one was. Only genuinely new statements — a created
object, a field that was never set — need a home, and they go to the file whose
profile *declares* them:

- the file whose RDFS vocabulary declares the predicate and can type the
  subject;
- among several, a file that already describes the subject;
- then the profile ranked first in `precedence` — EQ, TP, SSH, SV, GL, OP by
  default.

A created object is therefore split across profiles just as CGMES splits one:

```python
breaker = repo.L.Breaker(name="BRK-NEW", normalOpen=False, open=True)
repo.commit()

report = repo.export(out / "created")

added = {file.source.name: len(file.added) for file in report.changed}
assert set(added) == {"Nordic44-HV_EQ.xml", "Nordic44-HV_SSH.xml"}
```

`normalOpen` is an EQ attribute and `open` an SSH one, so the breaker gets a
block in each file, typed the way that file's profile types it.

### When no file can take a statement

A statement whose profile has no file loaded — an `Analog` belongs to the
Operation profile, which Nordic44 does not include — is never dropped silently:

```python
from lazycim.export import UnroutableTriplesError

repo = load()
repo.L.Analog(name="PMU", PowerSystemResource=repo.query(L.ACLineSegments).first())
repo.commit()

try:
    repo.export(out / "refused")
except UnroutableTriplesError as error:
    assert "Analog" in str(error)
else:
    raise AssertionError("expected UnroutableTriplesError")
```

To create a file for the missing profile instead, opt in with
`create_missing_profiles=True`. LazyCIM creates a sibling filename using the
exchange naming pattern (for example, `Nordic44-HV_OP.xml`) and writes a new
model header for that profile. Only profiles that receive new statements are
created:

```python
repo = load()
repo.L.Analog(
    name="PMU",
    PowerSystemResource=repo.query(L.ACLineSegments).first(),
)
repo.commit()

report = repo.export(out / "with-op", create_missing_profiles=True)
assert (out / "with-op" / "Nordic44-HV_OP.xml").exists()
```

Pass `route` to decide instead. It receives the statement and the files it tied
between, and returns the path of a loaded file — or `None` to drop it:

```python
eq_file = next(path for path in nordic44_files() if path.name.endswith("_EQ.xml"))

report = repo.export(out / "routed", route=lambda triple, candidates: eq_file)

assert [file.source.name for file in report.changed] == ["Nordic44-HV_EQ.xml"]
```

## Model headers

Each file's `md:FullModel` header is written back as it was read. To publish the
export as new model versions instead, bump the headers: every file gets a new
identity that `md:Model.Supersedes` the old one, a fresh `md:Model.created`, an
incremented `md:Model.version`, and `md:Model.DependentOn` pointing at the new
identities of the other files:

```python
repo = load()
report = repo.export(out / "bumped", bump_header=True)

text = (out / "bumped" / "Nordic44-HV_SSH.xml").read_text(encoding="utf-8")
assert "<md:Model.Supersedes" in text
assert "<md:Model.version>2</md:Model.version>" in text
```

## Patch or rewrite

By default export **patches** each file: it edits the file's own text, so every
line an edit does not touch stays byte-identical. That relies on the flat layout
CGMES files have — one property per line — and export checks each file actually
reads back to what was loaded before patching it.

A file that is not laid out that way is written whole instead, through
kgraphpy's CIM/XML serializer, with a warning; its entry in the report has
`rewritten=True`. Pass `strict=True` to refuse such a file rather than rewrite
it, or `mode="rewrite"` to write every file whole:

```python
report = repo.export(out / "rewritten", mode="rewrite")

assert all(file.rewritten for file in report.files.values())
```

A rewritten file holds the same statements, but kgraphpy lays it out its own
way — subjects grouped by type, properties sorted — so a text diff against the
original touches nearly every line.

## Export from an Oxigraph store

`KGraphPyBackend` is not the only way in. Any backend that can describe its
profile graphs as files, which the embedded `OxigraphBackend` and the
`OxigraphServerBackend` do, exports the same way. The store keeps each profile
in a named graph, so a file the backend loaded itself is remembered and patched
byte for byte, just as above:

```python
from lazycim.demo import load_nordic44

oxi = load_nordic44(backend="oxigraph")
line = oxi.query(L.ACLineSegments).where(F.name.contains("ARENDAL")).first()
line.r = 0.123
oxi.commit()

report = oxi.export(out / "oxigraph")

assert [file.source.name for file in report.changed] == ["Nordic44-HV_EQ.xml"]
assert not report.changed[0].rewritten
```

A profile graph the backend has no file for, because a server holds it or
another process filled it, is written whole as the one file its profile would
be, named after the backend and the profile (`nordic44_EQ.xml`) and keeping the
model header the graph holds. Such a file has nothing to patch, so its entry in
the report has `rewritten=True`:

```python
oxi.db.forget_loaded_files()

report = oxi.export(out / "oxigraph-whole")

assert (out / "oxigraph-whole" / "nordic44_EQ.xml").exists()
assert all(file.rewritten for file in report.files.values())
```

## Checking the result with KGVerifyPy

The written files are ordinary CIM/XML, so any CGMES validator can check them.
With [KGVerifyPy](https://github.com/statnett/KGVerifyPy) (the `validation`
extra) and ENTSO-E's SHACL shapes, a check looks like this:

```py
from kgraphpy.jsonld_utilities import DEFAULT_CONTEXT_LINK, load_json_from_url
from kgverifypy.data_handler import DataHandler
from kgverifypy.validation_service import ShaclValidationService
from rdflib import Graph

handler = DataHandler()
handler.set_data_files([str(out / "EQ.xml"), str(out / "EQ_BD.xml")], "cimxml")
handler.load_data_files()

service = ShaclValidationService()
service.prepare_data_for_validation(
    handler.data_graph,
    None,
    add_datatypes=True,  # CIM/XML literals carry no datatype
    context_data=load_json_from_url(DEFAULT_CONTEXT_LINK),
)
shapes = Graph().parse("61970-600-2_Equipment-AP-Con-Simple-SHACL.ttl")
result = service.validate_graphs(handler.data_graph, shapes, None)
```

Compare the result with the same validation of the **source** files rather
than expecting `result.conforms`: real models, ENTSO-E's own test models
included, often arrive with a few violations, and an export can only be held to
not adding any. `tests/integration/test_microgrid_export.py` does exactly this
for an edited MicroGrid; this block is illustrative because it needs the
`validation` extra and the online JSON-LD context.

## Safety

- Existing files in the target directory are never overwritten unless you pass
  `overwrite=True`, and export checks all of them before writing any.
- A source file that changed on disk since it was loaded raises
  `SourceChangedError`: reload the model, or the export could write over the
  change.

## Dumping one merged graph

`InMemoryGraphBackend.serialize()` still writes the whole merged graph as a
single file, ontology included. That is useful for inspection or a round trip
through a format you control, but it is not a CGMES file set:

```python
from lazycim.demo import load_toy

toy = load_toy()

assert "NORTH-SOUTH-1" in toy.db.serialize(format="turtle")
```
