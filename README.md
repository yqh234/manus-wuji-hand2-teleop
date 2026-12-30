# MANUS to WUJI Hand 2 Teleoperation

Linux tools for driving a WUJI Hand 2 dexterous hand from a MANUS Quantum Metaglove. The project provides a 20-joint MANUS data service, MuJoCo visualization, simulation calibration, and an optional real-hand Position-mode controller.

## Architecture

```text
MANUS Quantum Metaglove
        |
        v
outputs/glove.py  ->  http://127.0.0.1:8756/frame
        |
        +--> outputs/hand_sim.py          MuJoCo exact visualization
        |
        +--> outputs/glove_controller.py  WUJI Hand 2 real control
```

The MANUS service uses the Integrated SDK and does not require MANUS Core for the local data path. MANUS licensing still applies. Install the official MANUS SDK package and provide a valid license for the features you use.

## Requirements

- Ubuntu or another Linux distribution with USB and multicast networking
- Python 3.11+
- WUJI SDK for Hand 2
- MANUS Python SDK and a paired MANUS Sensor Dongle/glove
- MuJoCo for visualization

Install the Python dependencies in a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r outputs/requirements.txt
```

Install the official WUJI and MANUS SDK packages separately. The repository does not include vendor binaries or MANUS Core.

## Configuration

Set the WUJI device endpoint when it is not the default:

```bash
export WUJI_ADDRESS=192.168.1.100:50001
export WUJI_SERIAL=YOUR_HAND_SERIAL
```

Select the glove side with `MANUS_GLOVE_SIDE=right` or `MANUS_GLOVE_SIDE=left`. The output format always contains 20 joints and can be mapped to a right-hand WUJI Hand 2.

## Quick Start

Start the direct MANUS data service:

```bash
MANUS_GLOVE_SIDE=right python -I outputs/glove.py
```

Check the stream:

```bash
curl http://127.0.0.1:8756/frame
```

Launch the visual control panel:

```bash
python -I outputs/control_panel_tk.py
```

The panel can connect the glove, start MuJoCo, and start or stop real-hand control. The Qt panel is also available as `outputs/control_panel.py` when the system has the required Qt X11 libraries.

## MuJoCo

Run exact MANUS-to-MuJoCo synchronization:

```bash
python -I outputs/hand_sim.py --source manus --exact
```

To visualize read-only WUJI joint feedback instead:

```bash
python -I outputs/hand_sim.py --source wuji --exact
```

## Simulation Calibration

Calibration does not move the real hand. Wear the glove and sample these four poses when prompted:

```bash
python -I outputs/calibrate_sim_mapping.py
```

The generated mapping file is local device data and is intentionally ignored by Git. Review it before using it for real control.

## Real-Hand Control

The controller is read-only unless `--live` is supplied. Position mode sends absolute angles to all 20 joints:

```bash
python -I outputs/glove_controller.py --live --position
```

Before enabling a real hand, fix it securely, remove loads and obstacles, close other controllers, and keep a physical power cutoff within reach. Stop with `Ctrl-C` or the panel stop button. WUJI SDK and firmware protections remain active.

## Diagnostics

```bash
python -I outputs/check_hand2.py
python -I outputs/check_manus.py
```

If `/frame` reports a timeout, check the glove battery, pairing state, Sensor Dongle, MANUS license, and that no other MANUS process owns the device.

## License

The project code in this repository is provided for development use. WUJI and MANUS SDKs, firmware, models, and licenses remain subject to their respective vendor terms. The hand model files retain the license included in `outputs/model/LICENSE`.
