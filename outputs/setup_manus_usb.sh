#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
rule=/etc/udev/rules.d/70-manus-hand2-3325-0049.rules
if [[ ! -e "$rule" ]]; then
    printf '%s\n' 'SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="3325", ATTR{idProduct}=="0049", TAG+="uaccess"' | sudo tee "$rule" >/dev/null
fi
sudo udevadm control --reload-rules
sudo udevadm trigger --action=change --subsystem-match=usb --attr-match=idVendor=3325 --attr-match=idProduct=0049
udevadm settle
exec .venv/bin/python -I outputs/check_manus.py
