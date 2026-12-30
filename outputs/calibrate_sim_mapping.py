"""Calibrate MANUS glove angles to MuJoCo target poses without moving WUJI."""
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from auto_calibrate import POSES, POSE_LABELS, median_glove, OUT


def fit(samples, targets):
    x = np.asarray(samples, dtype=float)
    y = np.radians(np.asarray(targets, dtype=float))
    params = np.asarray([
        np.linalg.lstsq(np.column_stack([x[:, j], np.ones(len(x))]),
                        y[:, j], rcond=None)[0]
        for j in range(20)
    ])
    scale, offset = params[:, 0], params[:, 1]
    if not np.isfinite(scale).all() or not np.isfinite(offset).all():
        raise RuntimeError("标定拟合无效")
    if np.allclose(scale, 0, atol=.05) or np.mean((scale < .25) | (scale > 2.5)) > .5:
        raise RuntimeError("手套姿态没有明显变化，请每个姿态都实际摆好后再采样")
    scale = np.clip(scale, .25, 2.5)
    return scale, offset


def main():
    names = ("open", "half", "fist", "pinch")
    samples, targets = [], []
    print("仿真标定不会移动真手，只采集手套。")
    for name in names:
        print(f"\n请把手套摆成【{POSE_LABELS[name]}】，对应 MuJoCo 目标姿态")
        input("保持不动后按回车采样...")
        glove, count = median_glove()
        samples.append(glove)
        targets.append(POSES[name])
        print(f"采样 {count} 帧")
    scale, offset = fit(samples, targets)
    data = {"scale": scale.tolist(), "offset": offset.tolist(),
            "poses": list(names), "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "method": "mujoco_preset_least_squares"}
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(f"已保存仿真映射：{OUT}")
    print("scale %.3f..%.3f，offset 最大 %.1f°" %
          (float(scale.min()), float(scale.max()), math.degrees(float(np.abs(offset).max()))))


if __name__ == "__main__":
    main()
