#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
if [[ " $* " == *" --source manus "* ]] && ! systemctl --user is-active --quiet manus-right.service; then
    systemd-run --user --unit=manus-right --collect --property=KillSignal=SIGINT "$PWD/.venv/bin/python" -I "$PWD/outputs/glove.py"
fi
if ! systemctl --user is-active --quiet hand2-mujoco.service; then
    systemd-run --user --unit=hand2-mujoco --collect --setenv=DISPLAY="${DISPLAY:-:0}" --working-directory="$PWD/work" "$PWD/.venv/bin/python" -I "$PWD/outputs/hand_sim.py" "$@"
fi
