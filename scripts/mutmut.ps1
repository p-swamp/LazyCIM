# Run mutmut in a Linux container. mutmut needs fork(), which Windows lacks;
# on Linux, macOS or WSL run `uv run mutmut ...` directly instead.
#
#   .\scripts\mutmut.ps1 run                      # every mutant
#   .\scripts\mutmut.ps1 run "lazycim.query.x*"   # one module
#   .\scripts\mutmut.ps1 results | browse | show <mutant>
#   .\scripts\mutmut.ps1 confirm                  # rerun capped survivors without the cap
#   .\scripts\mutmut.ps1 export                   # results to mutants\export\
#   .\scripts\mutmut.ps1 reset                    # forget every result
#
# $env:LAZYCIM_MUTATION_CAP = 300 judges each mutant by at most its first 300
# tests, which bounds what a survivor costs; see tests/_mutation_order.py.
#
# The repository is mounted read-only and copied into the container for each
# call. Results live in the named volume lazycim-mutants, not in the working
# tree; `export` copies the useful part out. The container also keeps its own
# venv in a named volume rather than touching the Windows .venv.

$root = (Resolve-Path "$PSScriptRoot/..").Path
# browse is a TUI and needs a terminal; piped or scripted calls must not ask for one.
$tty = if ([Console]::IsInputRedirected -or [Console]::IsOutputRedirected) { '-i' } else { '-it' }
# Podman takes the same arguments, for machines without Docker Desktop.
$engine = if (Get-Command docker -ErrorAction SilentlyContinue) { 'docker' } else { 'podman' }

if ($args.Count -gt 0 -and $args[0] -eq 'reset') {
    & $engine volume rm -f lazycim-mutants
    exit $LASTEXITCODE
}

$mounts = @()
if ($args.Count -gt 0 -and $args[0] -eq 'export') {
    $out = Join-Path $root 'mutants/export'
    New-Item -ItemType Directory -Force $out | Out-Null
    $mounts = @('-v', "${out}:/export")
}

& $engine run --rm $tty `
    -v "${root}:/src:ro" -w /work `
    -v lazycim-mutants:/work/mutants `
    -v lazycim-mutmut-venv:/venv `
    -v lazycim-uv-cache:/root/.cache/uv `
    @mounts `
    -e UV_PROJECT_ENVIRONMENT=/venv `
    -e UV_LINK_MODE=copy `
    -e LAZYCIM_MUTATION_CAP `
    ghcr.io/astral-sh/uv:python3.12-bookworm `
    sh /src/scripts/mutmut-container.sh @args
exit $LASTEXITCODE
