# Profile export

How `CIMRepository.export()` turns one merged graph back into the CGMES files it
was loaded from, changing only the lines an edit touched.

## The pieces

```mermaid
flowchart LR
    L[KGraphPyBackend load] --> S[SourceFile per file]
    S --> P[plan_export]
    V[vocabulary sources] --> I[ProfileIndex] --> P
    G[(live merged graph)] --> P
    P --> H[plan_headers]
    P --> T{patch?}
    T -->|flat layout| X[scan · verify · patch]
    T -->|otherwise| W[kgraphpy cimxml writer]
```

| Module | Role |
| --- | --- |
| `lazycim.export` | Pure rdflib: `SourceFile`, `ProfileIndex`, `plan_export`, `plan_headers`, `export_files` |
| `lazycim.cimxml_text` | Pure text: `scan`, `verify`, `patch` |
| `lazycim.backends.kgraphpy` | Records sources at load; `write_cimxml`, `line_renderer`, `rdf_id_attr` |
| `lazycim.backends._kgraphpy_render` | Renders single lines through kgraphpy's serializer |
| `lazycim.backends._store_export` | `export_view`: describes a store of profile graphs as the files export works on |

## Remembering where statements came from

Loading merges everything, so the backend keeps a snapshot of each file as it
loads it — a `SourceFile` holding that file's own statements, its model header
kept apart, the profiles its header conforms to (`md:Model.profile`), its
identifier style, and a SHA-256 of its bytes. kgraphpy rewrites every
identifier to `urn:uuid:` on parse, so whether the file wrote `_x`, `#_x` or
`urn:uuid:x` is read off the raw text.

Vocabularies are recorded the same way. A CGMES property carries no profile of
its own; it belongs to whichever vocabulary *declares* it. Once merged, nothing
says which one did — so each vocabulary is read into its own graph first, and
`ProfileIndex` records predicate → profiles and class → profiles from those.

## Planning each file

`plan_export` compares the live graph with the snapshots. It never looks at
what the edits were.

**Kept statements.** A file keeps every statement it was loaded with that the
live graph still holds. That alone handles changed values' old halves, cleared
fields, deletions and the references a deletion cascades to.

**New statements** — live, but in no snapshot — are routed:

1. A new value for a `(subject, predicate)` some file already stated goes to
   every file that stated it. That is an edited field.
2. Otherwise, the candidates are the files whose profile declares the
   predicate and can state the subject's type. A file already describing the
   subject wins a tie; then the `precedence` order of profile keywords.
3. Anything left — nothing fits, or two files of one profile tie — goes to the
   `route` hook, or is refused in one `UnroutableTriplesError`. Nothing is
   dropped silently.

Statements about headers and about vocabulary resources are not instance data
and are never routed.

**Types.** `rdf:type` is not routed like a statement. A file that gains
statements about a subject it did not describe gets the type *its own profile*
would state: the nearest ancestor-or-self class the profile declares and
stereotypes concrete. That is why a line joining an SSH file is typed
`cim:Equipment` — SSH declares neither `ACLineSegment` nor `Conductor`, and
`ConductingEquipment` is abstract there — exactly as Nordic44's SSH file does.

**Missing profiles.** With `create_missing_profiles=True`, `export_files` does
not leave a statement unroutable when its profile has a vocabulary but no
loaded instance file. For each such profile it builds a new `SourceFile`, named
after the exchange pattern of the loaded files and with a header modelled on
theirs, and routes into it. Only a profile that ends up with statements is
written, and it is written whole even in `mode="patch"`, because there is
nothing to patch. See [Exporting](../guide/exporting.md#when-no-file-can-take-a-statement).

## Headers

`plan_headers` writes each header back unchanged, or with `bump_header` makes
every exported file a new model version: fresh `urn:uuid`, `md:Model.Supersedes`
the old identity, new `md:Model.created`, incremented `md:Model.version`, and
`md:Model.DependentOn` redirected to the other files' new identities.

## Writing: patch, or rewrite

Re-serialising Nordic44 through kgraphpy changes almost every line, even
unedited: kgraphpy sorts subjects by type then identifier, orders header
properties differently, and chooses `rdf:ID` or `rdf:about` from its own table.
So by default export **patches** the original text instead.

`scan` reads the file into prolog, root tag and namespace declarations, header
block, subject blocks and one-property lines. Anything else — a literal over
several lines, a self-closing subject, an attribute on a literal — raises
`Unpatchable`. `verify` then insists the scanned lines state exactly what was
loaded from the file, identifiers normalised the way kgraphpy's parser does;
if not, the scan is not trusted.

`patch` turns the planned difference into line edits, applied in one pass:

| Edit | Lines |
| --- | --- |
| Value changed | its line rewritten in place |
| Statement removed | its line deleted |
| Subject removed (its type goes) | its block deleted, without leaving two blank lines |
| Statement added to a described subject | new line before the block closes |
| New subject | new block before `</rdf:RDF>`, `rdf:ID`/`rdf:about` as that type's blocks use it |
| New namespace | one `xmlns` line in the root tag, in its style |
| Header bumped | header lines patched in place |

Every new line is rendered by kgraphpy's serializer, through `LineRenderer`,
so it reads exactly as kgraphpy would write it. Line endings, encoding and every
untouched byte are kept.

A file that cannot be patched is written whole through kgraphpy instead, with a
warning; `strict=True` refuses instead, and `mode="rewrite"` writes every file
whole.

## Stores that keep profiles in named graphs

Recording sources at load is `KGraphPyBackend`'s way. `export_files` also takes
any backend that has no sources of its own but provides `export_view()`: the
Oxigraph backends do, through `lazycim.backends._store_export`. The view is a
`KGraphPyBackend` filled from the store, one `cgmes:model:` graph per profile
and one `cgmes:schema:` graph per vocabulary, and export then runs on it
unchanged. It raises `TypeError` when the store holds no `cgmes:model:` graph.

A file the backend loaded itself is remembered, with the SHA-256 of its bytes
and the graph it went into. Its graph is exported against that file, re-read
from disk, so the file is patched byte for byte like any other. A profile graph
with no remembered file, such as one a server holds or another process filled,
stands for the one file its profile would be: it is written whole, named after
the backend and the profile keyword, and keeps the model header the graph
holds. The `SourceFile` of such a file has `on_disk` false, so export neither
checks it against the disk nor tries to patch it.

## What this is held to

`tests/integration/test_export_nordic44.py` loads Nordic44 into one graph and
exports it:

- unedited, all five files come back byte for byte;
- one line's `r` and `inService` edited, EQ and SSH each differ by exactly one
  line, and TP, SV and GL are byte-identical;
- a created and a deleted breaker only add and remove lines;
- a bumped export touches only header lines;
- and each file still reads back as its source plus and minus exactly the
  reported statements.

`tests/integration/test_microgrid_export.py` holds it to CGMES conformity on a
model another tool wrote. ENTSO-E's MicroGrid is edited, extended and pruned
across EQ, SSH, TP, SV and GL, exported with bumped headers, and validated by
KGVerifyPy against ENTSO-E's SHACL shapes:

- every file is patched in place, not rewritten;
- a fresh load of the export finds every edit;
- shape sets the source passes still pass, and no other gains a new kind of
  violation.

That test is also where a created `PositionPoint` was found stating an `mRID`
its class does not have — creation now states one only for an
`IdentifiedObject`.
