# Deploying the docs

The documentation site **has no published address yet**. This page is the
checklist to work through once it does.

Until then the site builds and can be served locally:

```bash
uv sync --extra docs
uv run mkdocs serve
```

## When the address is decided

Work through these together — several would otherwise be missed.

- [ ] **1. `site_url` in `mkdocs.yml`.** Currently `""`. It affects canonical
      links and the sitemap only, which is why the site builds correctly
      without it.

- [ ] **2. `Documentation` in `pyproject.toml`.** There is a commented-out
      entry under `[project.urls]` pointing at this page. Uncomment and fill
      it, so PyPI links to the docs.

- [ ] **3. GitHub Pages source.** *Settings → Pages → Build and deployment →
      Source* = **GitHub Actions**. Not "Deploy from a branch" — the workflow
      publishes an artifact.

- [ ] **4. The `github-pages` environment.** *Settings → Environments →
      github-pages* → restrict the deployment branch to `main`, so only a merge
      publishes.

- [ ] **5. A custom domain, if any.** Add `docs/CNAME` containing the hostname,
      and the DNS record. MkDocs copies files under `docs/` verbatim.

- [ ] **6. The repository About panel** and a docs badge in `README.md`, which
      currently carries a note saying the site is not published.

- [ ] **7. If the repository moves to an organisation**, also update
      `repo_url` and `repo_name` in `mkdocs.yml`, and `Homepage` and
      `Repository` in `pyproject.toml`.

## How publishing works

`.github/workflows/docs.yml` has two jobs.

**build** runs on every push and pull request: `mkdocs build --strict`, then
uploads the site as a Pages artifact and as a downloadable `site-preview`
artifact for reviewing a PR.

**deploy** runs only on a push to `main`, and calls `actions/deploy-pages`.

`actions/deploy-pages` rather than `mkdocs gh-deploy` means no `gh-pages`
branch polluting the history, no push token in the workflow, atomic deploys,
and the deployed URL shown on the PR.

!!! note "`--strict` is deliberate"

    It turns a broken internal link or an unresolved mkdocstrings reference
    into a failed build. It is the only thing keeping a site this size honest,
    so do not relax it.

    `strict: true` is **not** set in `mkdocs.yml`, so `mkdocs serve` stays
    forgiving while you write.

## Per-PR preview URLs

Not set up. Real per-PR URLs need either the `gh-pages` subdirectory model,
which is incompatible with the artifact flow, or an external host such as
Netlify or Cloudflare Pages. At this stage the downloadable `site-preview`
artifact plus `--strict` covers review. Revisit if external contributors start
landing documentation changes regularly.

## Versioned docs

Not set up either. [`mike`](https://github.com/jimporter/mike) requires the
`gh-pages` push model, adds a version selector that would currently read
`0.1.0` and nothing else, and prefixes every URL with a version.

**Adopt `mike` at the first release that breaks API compatibility.** Migrating
then costs one workflow file and a `site_url` change; adopting it now taxes
every documentation change until then.
