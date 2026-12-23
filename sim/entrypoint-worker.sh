#!/bin/bash
set -eu
mkdir -p /tmp/sim
cp "/app/sim/config/${SIM_NODE}.toml" /etc/monty/monty.toml
python -m sim.bootstrap worker "${SIM_NODE}"
while [ ! -s /var/lib/monty/token ]; do
    sleep 0.5
done
while true; do
    python -m sim.worker "${SIM_NODE}" &
    echo $! > /tmp/sim/monty-hw.pid
    status=0
    wait $! || status=$?
    if [ -e /tmp/sim/restart-requested ]; then
        rm -f /tmp/sim/restart-requested
        continue
    fi
    exit "${status}"
done
