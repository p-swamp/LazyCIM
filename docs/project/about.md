# About

## The project

LazyCIM is a Python library for querying, navigating and editing CIM/CGMES
power system models as native Python objects.

It is developed at [SINTEF Energy Research](https://www.sintef.no/en/), for
**p-SWAMP**, a project hosted by [LF Energy](https://lfenergy.org/), and funded
by [Statnett](https://www.statnett.no/en/).

LazyCIM is a toolbox used by p-SWAMP rather than p-SWAMP itself — this
repository is one component, not the project as a whole.

## Licence

Apache-2.0. See `LICENSE` in the repository.

The demo data is licensed separately and more restrictively — see
[Data licensing](data-licensing.md).

## Code of conduct

Contributors follow the
[LF Code of Conduct](https://lfprojects.org/policies/code-of-conduct/).

See also the LF Projects [policies](https://lfprojects.org/policies/) and
[trademark policy](https://lfprojects.org/policies/trademark-policy/).

## Authors

- Louis Pauchet, SINTEF Energy Research
- Hallvar Haugdal, SINTEF Energy Research

Contributions are welcome — see [Contributing](contributing.md).

## How it was built

This software was developed with the assistance of Claude Code. The code has
not been reviewed line by line. Confidence in its behaviour rests on functional
review, a large automated test suite (a 95% coverage gate, integration tests
against real CGMES models and triple stores, mutation testing) and static
tooling: linting everywhere, and type checking on the part of the code base
that already passes it. The authors remain responsible for it; please report
any problem you find as an issue.

## The design, in one paragraph

LazyCIM reads the ontology rather than assuming one, so it adapts to whichever
CIM or CGMES profile you load without generated code. It defers everything it
can — a relationship is a proxy until something touches it — and it treats
round trips to the store as the cost that matters, because over a remote triple
store that is what you wait for. The
[Internals](../internals/architecture.md) track explains how.
