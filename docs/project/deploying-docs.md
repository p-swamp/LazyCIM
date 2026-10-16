# Deploying the docs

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

## The address

The site is published at `https://p-swamp.github.io/LazyCIM/`. GitHub Pages
treats the path as case-sensitive, so `/lazycim/` is a different, empty site.
The address is written in these places, and has to change in all of them if it
moves:

- `site_url` in `mkdocs.yml`, which sets the canonical links and the sitemap;
- `Documentation` under `[project.urls]` in `pyproject.toml`, which PyPI shows;
- the badge and the links in `README.md`, absolute because PyPI cannot resolve
  relative ones;
- the link in `CONTRIBUTING.md`;
- the documentation links in the notebooks under `examples/`.

## Per-PR preview URLs

Not set up. Real per-PR URLs need either the `gh-pages` subdirectory model,
which is incompatible with the artifact flow, or an external host such as
Netlify or Cloudflare Pages. At this stage the downloadable `site-preview`
artifact plus `--strict` covers review. Revisit if external contributors start
landing documentation changes regularly.

## Versioned docs

Not set up either. [`mike`](https://github.com/jimporter/mike) requires the
`gh-pages` push model, adds a version selector with a single entry, and
prefixes every URL with a version.

**Adopt `mike` at the first release that breaks API compatibility.** Migrating
then costs one workflow file and a `site_url` change; adopting it now taxes
every documentation change until then.
