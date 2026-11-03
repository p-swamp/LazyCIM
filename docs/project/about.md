# About

## The project

LazyCIM is a Python library for querying, navigating and editing CIM/CGMES
power system models as native Python objects.

It is developed at [SINTEF Energy Research](https://www.sintef.no/en/), for
**p-SWAMP**, a project hosted by [LF Energy](https://lfenergy.org/), and funded
by [Statnett](https://www.statnett.no/en/).

LazyCIM is a toolbox used by p-SWAMP.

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

## Status

This is research code. It was written to support our work, not as a polished,
production-ready product. It is provided as is, without warranty of any kind,
and it may contain bugs, incomplete features, or behaviour that changes between
versions. Please validate the results before relying on them, especially in
operational or safety-critical settings.

We welcome feedback and bug reports, but we cannot guarantee support or a
response time.

## How it was built

This software was developed with help from Claude Code, and the code has not
been reviewed line by line. Instead, we rely on functional review, an extensive
automated test suite (95% coverage gate, integration tests against real CGMES
models and triple stores, and mutation testing), and static tooling: linting
across the whole code base, and type checking on the parts that already pass it.
The authors remain responsible for the software. If you find a problem, please
report it as an issue.

## The design, in one paragraph

LazyCIM reads the ontology rather than assuming one, so it adapts to whichever
CIM or CGMES profile you load without generated code. It defers everything it
can — a relationship is a proxy until something touches it — and it treats
round trips to the store as the cost that matters, because over a remote triple
store that is what you wait for. The
[Internals](../internals/architecture.md) track explains how.
