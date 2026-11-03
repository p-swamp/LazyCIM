# Security policy

## Supported versions

LazyCIM is in alpha (0.x). Only the latest release gets fixes, and breaking
changes can land in any minor release.

## Reporting a vulnerability

Please do not open a public issue for a security problem.

Report it privately through GitHub:
<https://github.com/p-swamp/LazyCIM/security/advisories/new>

If you cannot use GitHub, email <louis.pauchet@sintef.no>.

Include what you found, how to reproduce it, and which version of LazyCIM and
which backend (RDFLib, Oxigraph, GraphDB, ...) it affects. We will acknowledge
the report, work out a fix with you, and credit you in the release notes unless
you prefer otherwise.

## Scope

LazyCIM is a client library: it parses CIM/CGMES files, builds SPARQL queries and
talks to a triple store you point it at. Reports about how it handles untrusted
model files, builds or escapes queries, or handles credentials for a store are in
scope. Vulnerabilities in the triple stores themselves, or in the demo models
LazyCIM can download, should go to their own projects.
