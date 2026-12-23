#!/bin/bash
set -eu
cp "/app/sim/config/${SIM_NODE}.toml" /etc/monty/monty.toml
python -m sim.bootstrap hub hub
python -m sim.hub &
monty-fleet &
wait -n
exit 1
