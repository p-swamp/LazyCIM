## What and why

<!-- The problem first, then what this changes. -->

## Checks

- [ ] The title follows [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, ...): it becomes the commit message that release-please reads.
- [ ] Tests come with the change, and failed before it.
- [ ] `ruff check`, `ruff format --check`, `mypy` and `pytest` pass; `pytest -m integration` too if the query compiler, the repository or a backend changed.
- [ ] The docs are updated, and their examples still run (`pytest -m docs`).
