# Run mutmut in a Linux container. mutmut needs fork(), which Windows lacks;
# on Linux, macOS or WSL run `uv run mutmut ...` directly instead.
#
#   .\scripts\mutmut.ps1 run                      # every mutant
#   .\scripts\mutmut.ps1 run "lazycim.query.x*"   # one module
#   .\scripts\mutmut.ps1 results | browse | show <mutant>
#
# The repository is bind-mounted, so mutants/ lands in the working tree (it is
# gitignored) and later calls see the same results. The container keeps its
# own venv in a named volume rather than touching the Windows .venv.

$root = (Resolve-Path "$PSScriptRoot/..").Path
# browse is a TUI and needs a terminal; piped or scripted calls must not ask for one.
$tty = if ([Console]::IsInputRedirected -or [Console]::IsOutputRedirected) { '-i' } else { '-it' }
# Podman takes the same arguments, for machines without Docker Desktop.
$engine = if (Get-Command docker -ErrorAction SilentlyContinue) { 'docker' } else { 'podman' }

& $engine run --rm $tty `
    -v "${root}:/src" -w /src `
    -v lazycim-mutmut-venv:/venv `
    -v lazycim-uv-cache:/root/.cache/uv `
    -e UV_PROJECT_ENVIRONMENT=/venv `
    -e UV_LINK_MODE=copy `
    ghcr.io/astral-sh/uv:python3.12-bookworm `
    uv run --quiet --extra tests --extra kgraphpy --extra mutation mutmut @args
exit $LASTEXITCODE
