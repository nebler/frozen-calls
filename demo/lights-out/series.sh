#!/usr/bin/env bash
# Twenty distinct permutations selected by reproducible random seeds.
set -euo pipefail
photo=$1 control=$2
shift 2
"$@" python3 - <<'PY' > ../../build/lights/seeds
import random
seen=set()
for seed in range(41,1041):
    order=tuple(random.Random(seed).sample('ABCDE',5))
    if order not in seen:
        print(seed)
        seen.add(order)
    if len(seen)==20: break
assert len(seen)==20
PY
batch=()
while read -r seed; do
    if [[ $seed = 41 && ${SKIP_PILOT:-0} = 1 ]]; then continue; fi
    batch+=("$seed")
    if (( ${#batch[@]} == 3 )); then
        "$@" bash -ec 'photo=$1; control=$2; shift 2; for seed; do ./proof lights-out "$photo" --auto --compress --against "$control" --seed "$seed"; done' lights "$photo" "$control" "${batch[@]}"
        batch=()
    fi
done < ../../build/lights/seeds
for seed in "${batch[@]}"; do
    "$@" ./proof lights-out "$photo" --auto --compress --against "$control" --seed "$seed"
done
