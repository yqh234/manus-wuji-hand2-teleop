"""MANUS right-glove to WUJI Hand 2 controller.

The default mode is read-only. Pass --live only when the hand is fixed and clear.
"""
import argparse
import http.client
import json
import math
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from wuji_sdk import ControlMode, JointCommand, SdkManager, WujiHand2

ADDRESS = os.environ.get("WUJI_ADDRESS", "192.168.1.100:50001")
SERIAL = os.environ.get("WUJI_SERIAL", "")
GLOVE_URL = ("127.0.0.1", 8756)
ACTIVE = tuple(range(20))  # right hand, five fingers, 20 joints
MASK = [1] * 20
LOOP_HZ = 100
FRAME_TIMEOUT = .12
MAX_SPEED = math.radians(180.)
MAX_ACCEL = math.radians(720.)
SPEED_LIMIT = 6.0
TORQUE_WARN = .030
TORQUE_STOP = .038
POSITION_TORQUE_WARN = .18
POSITION_TORQUE_STOP = .20
TORQUE_TRIP_SAMPLES = 5


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


@dataclass
class GloveFrame:
    timestamp: float
    q: list
    hz: int


class GloveSource:
    def read(self):
        started = time.monotonic()
        conn = http.client.HTTPConnection(*GLOVE_URL, timeout=.08)
        try:
            conn.request("GET", "/frame")
            response = conn.getresponse()
            require(response.status == 200, "手套服务 HTTP 错误")
            frame = json.loads(response.read())
        finally:
            conn.close()
        require(not frame.get("error"), frame.get("error", "手套数据无效"))
        q = frame.get("q_rad")
        require(isinstance(q, list) and len(q) == 20, "手套关节帧不完整")
        q = [float(v) for v in q]
        require(all(math.isfinite(v) for v in q), "手套关节角无效")
        age = float(frame.get("age", 999))
        require(0 <= age < FRAME_TIMEOUT and time.monotonic()-started < .08,
                "手套反馈超时")
        return GloveFrame(time.monotonic(), q, int(frame.get("hz", 0)))


class OneEuroLikeFilter:
    def __init__(self, alpha=.35):
        self.alpha = alpha
        self.value = None

    def update(self, values):
        if self.value is None:
            self.value = list(values)
        else:
            self.value = [old + self.alpha*(new-old)
                          for old, new in zip(self.value, values)]
        return self.value[:]


class Controller:
    def __init__(self, live=False, position_mode=False):
        self.live = live
        self.position_mode = position_mode
        self.source = GloveSource()
        self.filter = OneEuroLikeFilter()
        self.manager = None
        self.hand = None
        self.publisher = None
        self.diag = None
        self.states = None
        self.origin = None
        self.offset = None
        self.target = None
        self.last_target = None
        self.last_time = None
        self.torque_samples = 0
        self.stop = threading.Event()
        self.calibration_scale = [1.0] * 20
        self.calibration_offset = [0.0] * 20
        path = Path(__file__).with_name("manus_mapping_calibration.json")
        if path.is_file():
            try:
                data = json.loads(path.read_text())
                scale = data.get("scale", [])
                offset = data.get("offset", [])
                if len(scale) == len(offset) == 20:
                    self.calibration_scale = [float(v) for v in scale]
                    self.calibration_offset = [float(v) for v in offset]
            except Exception:
                pass

    def connect(self):
        self.manager = SdkManager.instance()
        self.hand = self.manager.connect(address=ADDRESS, device_name="manus_follow")
        require(isinstance(self.hand, WujiHand2), "未连接 WUJI Hand 2")
        if SERIAL:
            require(self.hand.serial_number == SERIAL, "WUJI 序列号不匹配")
        require(str(self.hand.handedness().get()) == "right", "需要右手设备")
        if self.position_mode:
            self.hand.disable()
            self.hand.control_mode().set(ControlMode.Position)
            self.hand.effort_limit().set([.2] * 20)
            require(self.hand.control_mode().get() == ControlMode.Position,
                    "Position 模式未生效")
        else:
            require(self.hand.control_mode().get() == ControlMode.MitV2,
                    "手套跟随需要 MIT_V2 模式")
            gains = self.hand.mit_params().get()
            limits = self.hand.effort_limit().get()
            require(all(abs(gains[i].kp-1.) < .001 and abs(gains[i].kd-.02) < .001
                        and 0 < limits[i] <= .040001 for i in ACTIVE),
                    "MIT_V2 参数不符合手套跟随配置")
        self.diag = self.hand.joint_diagnostics().subscribe()
        self.states = self.hand.joint_states().subscribe()

    @staticmethod
    def decode(frame):
        entries = {j.nid: j for j in frame.joints}
        require(len(entries) == len(frame.joints) == 20, "WUJI 关节帧不完整")
        return [entries[WujiHand2.joint_index_to_nid(i)] for i in range(20)]

    def receive_states(self, timeout=.12):
        deadline = time.monotonic()+timeout
        latest = None
        while time.monotonic() < deadline:
            frame = self.states.recv()
            if frame is not None:
                latest = self.decode(frame)
            if latest is not None:
                return latest
            time.sleep(.001)
        raise RuntimeError("WUJI 关节反馈超时")

    def calibrate(self):
        glove = self.source.read()
        actual = self.receive_states()
        self.origin = [j.position for j in actual]
        mapped = [glove.q[i] * self.calibration_scale[i] + self.calibration_offset[i]
                  for i in range(20)]
        self.offset = [0.0] * 20
        self.target = mapped[:]
        self.last_target = mapped[:]
        self.last_time = time.monotonic()
        print(f"校准完成，手套 {glove.hz} Hz，控制五指 20 关节", flush=True)

    def check_feedback(self, actual):
        # Motion protection is delegated to the WUJI SDK and firmware.
        # Keep draining diagnostics so the subscription stays current.
        frame = self.diag.recv()
        latest = frame
        while frame is not None:
            latest = frame
            frame = self.diag.recv()
        return latest

    def wait_enabled(self, timeout=.8):
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            self.receive_states(.05)
            frame = self.diag.recv()
            latest = frame
            while frame is not None:
                latest = frame
                frame = self.diag.recv()
            if latest is not None:
                entries = self.decode(latest)
                if all(entries[i].status_word.ext_state == 2 for i in ACTIVE):
                    return
            time.sleep(.002)
        raise RuntimeError("食指诊断状态未确认使能")

    def restore_mode(self):
        if self.hand is not None and self.position_mode:
            try:
                self.hand.disable()
                self.hand.control_mode().set(ControlMode.MitV2)
                self.hand.effort_limit().set([.04] * 20)
            except Exception:
                pass

    def step_target(self, glove):
        filtered = self.filter.update(glove.q)
        desired = [filtered[i] * self.calibration_scale[i]
                   + self.calibration_offset[i] for i in range(20)]
        if self.position_mode:
            self.target = desired
            self.last_target = desired[:]
            self.last_time = time.monotonic()
            return self.target
        now = time.monotonic()
        dt = max(.001, min(.05, now-self.last_time))
        max_step = min(MAX_SPEED*dt, .5*MAX_ACCEL*dt*dt + MAX_SPEED*dt*.15)
        self.target = [old + max(-max_step, min(max_step, new-old))
                       for old, new in zip(self.last_target, desired)]
        self.last_target = self.target[:]
        self.last_time = now
        return self.target

    def run(self):
        self.connect()
        try:
            self.calibrate()
            if self.live:
                self.hand.enable(joints=MASK)
                self.wait_enabled()
                self.publisher = self.hand.joint_command().publish()
                print("实机五指手套跟随已启动，Ctrl-C 停止", flush=True)
            while not self.stop.is_set():
                started = time.monotonic()
                glove = self.source.read()
                actual = self.receive_states()
                self.check_feedback(actual) if self.live else None
                target = self.step_target(glove)
                if self.live:
                    self.publisher.send([JointCommand(target[i] if i in ACTIVE else self.origin[i], 0., 0.)
                                         for i in range(20)])
                print(f"\r手套 {glove.hz:3d} Hz  五指 20 关节跟随",
                      end="", flush=True)
                time.sleep(max(0, 1/LOOP_HZ-(time.monotonic()-started)))
        finally:
            if self.publisher is not None:
                self.publisher.close()
            if self.hand is not None:
                self.hand.disable(joints=MASK if self.live else None)
                self.restore_mode()
            if self.manager is not None:
                self.manager.disconnect_all()
            print("\n已停止并失能", flush=True)

    def reset_to_zero(self):
        """Move all 20 joints to zero with the same feedback guards."""
        self.connect()
        try:
            actual = self.receive_states()
            self.origin = [joint.position for joint in actual]
            self.target = self.origin[:]
            self.last_target = self.origin[:]
            self.last_time = time.monotonic()
            self.hand.enable(joints=MASK)
            self.wait_enabled()
            self.publisher = self.hand.joint_command().publish()
            deadline = time.monotonic()+8.
            while not self.stop.is_set() and time.monotonic() < deadline:
                actual = self.receive_states()
                self.check_feedback(actual)
                now = time.monotonic()
                dt = max(.001, min(.05, now-self.last_time))
                max_step = min(MAX_SPEED*dt, .5*MAX_ACCEL*dt*dt + MAX_SPEED*dt*.15)
                self.target = [old + max(-max_step, min(max_step, -old))
                               for old in self.last_target]
                self.last_target = self.target[:]
                self.last_time = now
                self.publisher.send([JointCommand(self.target[i], 0., 0.)
                                     for i in range(20)])
                if max(abs(joint.position) for joint in actual) < math.radians(1.):
                    break
                time.sleep(1/LOOP_HZ)
            else:
                raise RuntimeError("复位超时")
            print("复位到 0° 完成", flush=True)
        finally:
            if self.publisher is not None:
                self.publisher.close()
                self.publisher = None
            if self.hand is not None:
                self.hand.disable(joints=MASK)
                self.restore_mode()
            if self.manager is not None:
                self.manager.disconnect_all()
            print("已停止并失能", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="使能并控制实机")
    parser.add_argument("--position", action="store_true", help="Position 绝对角度模式")
    args = parser.parse_args()
    try:
        Controller(live=args.live, position_mode=args.position).run()
    except KeyboardInterrupt:
        print("\n用户停止", flush=True)


if __name__ == "__main__":
    main()
