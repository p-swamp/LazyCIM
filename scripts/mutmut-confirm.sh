#!/bin/sh
# Reruns, without the test cap, the survivors that this run judged by a capped
# set of tests, and records them in mutants/confirmed.txt. A capped survivor is
# often killed by a test far down the order, so until it is confirmed it is only
# "survived at the cap". Used by .github/workflows/mutation.yml on pull requests.
#
# CAPPED_FROM is the number of lines mutants/capped.txt had before the run, so
# survivors that earlier runs capped are not rerun.
set -eu

scratch=${RUNNER_TEMP:-/tmp}
[ -f mutants/capped.txt ] || { echo "No mutant was judged by a capped set of tests."; exit 0; }

tail -n +"$(( ${CAPPED_FROM:-0} + 1 ))" mutants/capped.txt | sort -u >"$scratch/capped-now.txt"

# `mutmut results` indents each line: "    <mutant>: survived".
uv run --no-sync mutmut results | sed 's/^ *//' | grep ': survived$' | sed 's/:.*//' |
    grep -Fxf "$scratch/capped-now.txt" | sort -u >"$scratch/to-confirm.txt" || true

if [ ! -s "$scratch/to-confirm.txt" ]; then
    echo "No survivor of this run was judged by a capped set of tests."
    exit 0
fi

echo "Confirming $(wc -l <"$scratch/to-confirm.txt") capped survivors without the cap."
# shellcheck disable=SC2046
LAZYCIM_MUTATION_CAP=0 uv run --no-sync mutmut run $(tr '\n' ' ' <"$scratch/to-confirm.txt")
cat "$scratch/to-confirm.txt" >>mutants/confirmed.txt
