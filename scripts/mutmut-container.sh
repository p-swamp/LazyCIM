#!/bin/sh
# Runs inside the container that scripts/mutmut.ps1 starts; not meant to be
# called by hand. The repository is mounted read-only at /src. mutmut works on a
# copy in /work, on the container's own disk: over the bind mount every mutant's
# result rewrote a file on the host, under OneDrive, and each test run read its
# imports through it. /work/mutants is a named volume, so results outlive the
# container and a rerun only retests what changed.
#
#   run, results, show, browse ...   mutmut, with the arguments given
#   confirm                          rerun, without the test cap, the survivors that
#                                    were judged by a capped set of tests
#   export                           write the cicd stats, survivors.txt, capped.txt,
#                                    timings.tsv (the CPU each mutant took; mutmut's own
#                                    fork server records none), killers.tsv (the test that
#                                    killed each mutant) and the .meta files to
#                                    mutants/export/ on the host
set -eu

mm() {
    uv run --quiet --extra tests --extra kgraphpy --extra mutation mutmut "$@"
}

rm -rf /work/src /work/tests
tar -C /src -c --exclude=__pycache__ src tests pyproject.toml README.md LICENSE \
    $(cd /src && ls uv.lock 2>/dev/null) | tar -C /work -x
cd /work

case "${1:-}" in
confirm)
    # `mutmut results` indents each line: "    <mutant>: survived".
    names=$(mm results | sed 's/^ *//' | grep ': survived$' | sed 's/:.*//' |
        grep -Fxf mutants/capped.txt | sort -u | tr '\n' ' ' || true)
    if [ -z "$names" ]; then
        echo "No survivor was judged by a capped set of tests."
    else
        # shellcheck disable=SC2086
        LAZYCIM_MUTATION_CAP=0 mm run $names
    fi
    ;;
export)
    mm export-cicd-stats
    mm results | grep -v ': not checked$' >mutants/survivors.txt || true
    rm -rf /export/*
    cp mutants/mutmut-cicd-stats.json mutants/survivors.txt /export/
    if [ -f mutants/capped.txt ]; then sort -u mutants/capped.txt >/export/capped.txt; fi
    if [ -f mutants/timings.tsv ]; then cp mutants/timings.tsv /export/; fi
    if [ -f mutants/killers.tsv ]; then cp mutants/killers.tsv /export/; fi
    (cd mutants && find src -name '*.meta' | tar -c -T -) | tar -C /export -x
    echo "Exported to mutants/export/"
    ;;
*)
    mm "$@"
    ;;
esac
