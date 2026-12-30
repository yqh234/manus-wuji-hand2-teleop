"""Preset-pose MANUS to WUJI calibration.

Default mode is simulation-only: it does not connect to WUJI and uses the
same preset targets that MuJoCo uses.  Add --live to command the real hand.
"""
import argparse
import json
import math
import os
import time
import urllib.request
from pathlib import Path

import numpy as np
from wuji_sdk import ControlMode, JointCommand, SdkManager, WujiHand2

ADDRESS = os.environ.get("WUJI_ADDRESS", "192.168.1.100:50001")
OUT = Path(__file__).with_name("manus_mapping_calibration.json")
POSES = {
    # 20 joints, ordered thumb/index/middle/ring/pinky, S1..S4.
    "open":  [0, 0, 0, 0] * 5,
    "half":  [8, 0, 20, 20] + [0, 0, 20, 20] * 4,
    "fist":  [15, 0, 42, 42] + [0, 0, 48, 48] * 4,
    "pinch": [25, 0, 35, 35] + [0, 0, 18, 18] * 4,
}
POSE_LABELS = {"open": "张开", "half": "半握", "fist": "握拳", "pinch": "捏合"}


def read_glove():
    with urllib.request.urlopen("http://127.0.0.1:8756/frame", timeout=.25) as response:
        frame = json.loads(response.read())
    age = float(frame.get("age", 999))
    q = np.asarray(frame.get("q_rad", []), dtype=float)
    if frame.get("error") or age >= .15 or q.shape != (20,) or not np.isfinite(q).all():
        raise RuntimeError(frame.get("error") or "MANUS 数据超时或不完整")
    return q


def median_glove(seconds=.9):
    samples = []
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            samples.append(read_glove())
        except Exception:
            pass
        time.sleep(.01)
    if len(samples) < 10:
        raise RuntimeError("MANUS 有效采样不足，请确认手套服务和右手手套")
    return np.median(np.asarray(samples), axis=0), len(samples)


class RealHand:
    def __init__(self):
        self.manager = SdkManager.instance()
        self.hand = self.manager.connect(address=ADDRESS, device_name="auto_mapping")
        if not isinstance(self.hand, WujiHand2):
            raise RuntimeError("未发现 WUJI Hand 2")
        self.states = self.hand.joint_states().subscribe()
        self.publisher = None

    def latest(self, timeout=.4):
        end = time.monotonic() + timeout
        latest = None
        nids = [WujiHand2.joint_index_to_nid(i) for i in range(20)]
        while time.monotonic() < end:
            frame = self.states.recv()
            if frame is not None:
                by = {j.nid: j for j in frame.joints}
                if all(nid in by for nid in nids):
                    latest = np.asarray([by[nid].position for nid in nids], dtype=float)
            if latest is not None:
                return latest
            time.sleep(.002)
        raise RuntimeError("WUJI 关节反馈超时")

    def move(self, target_deg, seconds=2.5):
        self.hand.disable()
        self.hand.control_mode().set(ControlMode.Position)
        self.hand.effort_limit().set([.2] * 20)
        self.hand.enable(joints=[1] * 20)
        start = self.latest()
        target = np.radians(np.asarray(target_deg, dtype=float))
        self.publisher = self.hand.joint_command().publish()
        began = time.monotonic()
        try:
            while True:
                t = min(1., (time.monotonic() - began) / seconds)
                # Smoothstep avoids a command step while retaining absolute position mode.
                u = t * t * (3 - 2 * t)
                q = start + (target - start) * u
                self.publisher.send([JointCommand(float(v), 0., 0.) for v in q])
                if t >= 1.:
                    break
                time.sleep(.01)
            time.sleep(.45)
            return self.latest()
        finally:
            self.publisher.close()
            self.publisher = None

    def close(self):
        try:
            self.hand.disable()
            self.hand.control_mode().set(ControlMode.MitV2)
            self.hand.effort_limit().set([.04] * 20)
        finally:
            self.manager.disconnect_all()


def fit(samples, targets):
    x = np.asarray(samples)
    y = np.radians(np.asarray(targets))
    # y = scale*x + offset, fitted independently for each joint.
    design = np.column_stack([x, np.ones(len(x))])
    params, *_ = np.linalg.lstsq(design, y, rcond=None)
    scale = np.clip(params[0], .25, 2.5)
    offset = params[1]
    return scale, offset


def main():
    parser = argparse.ArgumentParser(description="自动预设动作标定 MANUS -> WUJI")
    parser.add_argument("--live", action="store_true", help="连接并移动真实 WUJI Hand 2")
    parser.add_argument("--poses", nargs="+", choices=POSES, default=list(POSES),
                        help="要执行的动作，默认 open half fist pinch")
    parser.add_argument("--seconds", type=float, default=2.5,
                        help="每个实机姿态的平滑到达时间，默认 2.5 秒")
    args = parser.parse_args()
    if args.live:
        print("即将移动真实右手。确认固定、空载、净空，并能立即断电。")
        if input("输入 LIVE 继续，其它内容退出: ").strip() != "LIVE":
            print("已取消")
            return

    hand = RealHand() if args.live else None
    samples, targets = [], []
    try:
        for name in args.poses:
            target = POSES[name]
            print(f"\n[{POSE_LABELS[name]}] 目标角度已设定")
            if hand is not None:
                hand.move(target, max(.2, args.seconds))
            input("请让 MANUS 手套与当前姿态一致，保持不动后按回车采样...")
            glove, count = median_glove()
            samples.append(glove)
            targets.append(target)
            print(f"采样 {count} 帧，完成 {POSE_LABELS[name]}")
        scale, offset = fit(samples, targets)
        data = {"scale": scale.tolist(), "offset": offset.tolist(),
                "poses": args.poses, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                "method": "preset_pose_least_squares"}
        OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        print(f"\n已保存并供 glove.py 自动加载: {OUT}")
        print("scale 范围 %.3f..%.3f，offset 最大 %.1f°" %
              (float(scale.min()), float(scale.max()), math.degrees(float(np.abs(offset).max()))))
    finally:
        if hand is not None:
            hand.close()


if __name__ == "__main__":
    main()
