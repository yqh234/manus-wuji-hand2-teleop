"""MuJoCo right hand synchronized from WUJI Hand 2 or MANUS."""
import argparse
import http.client
import json
import math
import os
from pathlib import Path
from queue import SimpleQueue
from threading import Event, Thread
from time import monotonic, sleep

import mujoco as mj
import numpy as np

MODEL = Path(__file__).resolve().parent / "model" / "hand2_scene.xml"
JOINTS = ["r_thumb_" + k for k in ("cmc_flex", "cmc_abd", "mcp", "ip")]
JOINTS.extend(f"r_{finger}_{joint}" for finger in
              ("index_finger", "middle_finger", "ring_finger", "pinky")
              for joint in ("mcp_flex", "mcp_abd", "pip", "dip"))


def receive():
    start = monotonic()
    conn = http.client.HTTPConnection("127.0.0.1", 8756, timeout=.18)
    try:
        conn.request("GET", "/frame")
        response = conn.getresponse()
        if response.status != 200:
            return None
        f = json.loads(response.read())
    finally:
        conn.close()
    if f.get("error"):
        return None
    q = np.array(f["q_rad"], dtype=float)
    age = float(f["age"])
    if q.shape != (20,) or not np.isfinite(q).all() or not 0 <= age < .2:
        return None
    return start-age, q, int(f["hz"])


class Input:
    sample = None

    def __init__(self):
        self.stop = Event()

    def poll(self):
        while not self.stop.is_set():
            try:
                result = receive()
                if result is not None:
                    self.sample = result
            except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
                pass
            self.stop.wait(.014)


class WujiInput:
    """Read-only WUJI joint positions and expose the same sample shape."""
    sample = None

    def __init__(self):
        self.stop = Event()
        self.manager = None

    def poll(self):
        from wuji_sdk import SdkManager, WujiHand2
        self.manager = SdkManager.instance()
        while not self.stop.is_set():
            hand = stream = None
            try:
                hand = self.manager.connect(address=os.environ.get("WUJI_ADDRESS", "192.168.1.100:50001"),
                                            device_name="mujoco_readonly")
                expected_serial = os.environ.get("WUJI_SERIAL", "")
                if not isinstance(hand, WujiHand2) or (expected_serial and hand.serial_number != expected_serial):
                    raise RuntimeError("未找到目标 WUJI Hand 2")
                stream = hand.joint_states().subscribe()
                last = None
                while not self.stop.is_set():
                    frame = stream.recv()
                    if frame is None:
                        self.stop.wait(.004)
                        continue
                    q = np.full(20, np.nan, dtype=float)
                    for joint in frame.joints:
                        index = WujiHand2.nid_to_joint_index(joint.nid)
                        if 0 <= index < 20:
                            q[index] = float(joint.position)
                    if np.isfinite(q).all():
                        now = monotonic()
                        hz = 0 if last is None else round(1 / max(now-last, 1e-6))
                        self.sample = now, q, hz
                        last = now
            except Exception as exc:
                print(f"WUJI 输入重试: {exc}", flush=True)
                self.stop.wait(5.)
            finally:
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
                try:
                    self.manager.disconnect_all()
                except Exception:
                    pass


class Simulation:
    def __init__(self, exact=False):
        self.m = mj.MjModel.from_xml_path(str(MODEL))
        self.d = mj.MjData(self.m)
        m = self.m
        names = [m.joint(i).name for i in m.actuator_trnid[:, 0]]
        if names != JOINTS or m.nq != 20 or not np.array_equal(m.jnt_qposadr[m.actuator_trnid[:,0]], np.arange(20)):
            raise ValueError("Check MJCF joint ordering")
        self.low, self.high = m.actuator_ctrlrange.T
        self.goal = np.zeros(20)
        self.mode = "WAITING"
        self.count = 0
        self.exact = exact
        self.calibrated = False
        self.source_label = "MANUS"
        mj.mj_forward(m, self.d)

    def tick(self, sample, demo, n):
        m, d = self.m, self.d
        if demo:
            self.mode = "DEMO"
            self.goal = (.5-.5*math.cos(d.time*1.8))*np.array([.18,-.2,.5,.35]+[.78,0,1.1,.6]*4)
        elif sample and monotonic()-sample[0] < .22:
            self.mode = (f"{self.source_label} 精确同步   {sample[2]} Hz"
                         if self.exact else f"{self.source_label} 动力学跟随   {sample[2]} Hz")
            self.goal = np.clip(sample[1], self.low, self.high)
            self.count += 1
        else:
            self.mode = "HOLD  /  NO GLOVE"
            self.goal = d.ctrl.copy()
        if self.exact and sample and monotonic()-sample[0] < .22:
            self.d.qpos[:] = self.goal
            self.d.qvel[:] = 0
            self.calibrated = True
            self.d.ctrl[:] = self.goal
            mj.mj_forward(m, d)
            return
        step = 6.0*m.opt.timestep
        for _ in range(n):
            d.ctrl[:] += np.clip(self.goal-d.ctrl, -step, step)
            mj.mj_step(m,d)
        if not np.isfinite(d.qpos).all() or not np.isfinite(d.qvel).all():
            raise RuntimeError("Simulation diverged")

    def stats(self):
        rms = np.linalg.norm(np.degrees(self.goal-self.d.qpos))/math.sqrt(20)
        return f"{self.mode}    |    RMS {rms:.1f} deg    |    Contacts {self.d.ncon}"


def run(sim, source, demo):
    import mujoco.viewer
    events = SimpleQueue()
    m,d = sim.m,sim.d
    pause = False
    with mujoco.viewer.launch_passive(m,d,key_callback=events.put,
                                    show_left_ui=False,show_right_ui=False) as view:
        def camera():
            view.cam.lookat[:] = [0, .012, .108]
            view.cam.distance = .34
            view.cam.azimuth = -68
            view.cam.elevation = -11
        with view.lock():
            camera()
            view.opt.geomgroup[2] = 0
        last = monotonic()
        next_report = last + 3
        while view.is_running():
            now = monotonic()
            while not events.empty():
                code = events.get()
                if code == ord("D"):
                    demo = not demo
                elif code == ord("P"):
                    pause = not pause
                elif code == ord("R"):
                    with view.lock():
                        camera()
            n = min(40, int((now-last)/m.opt.timestep))
            if not pause and n:
                sim.tick(source.sample,demo,n)
            last = now if pause or n==40 else last + n*m.opt.timestep
            status = "PAUSED" if pause else sim.stats()
            view.set_texts((None,None,"WUJI Hand 2    /    SIMULATION     "+status,""))
            view.sync()
            if now >= next_report:
                print(f"t={d.time:.2f}  {status}   live_frames={sim.count}   index_S3={np.degrees(d.qpos[6]):.2f}",flush=True)
                next_report=now+15
            sleep(max(0, 1/60-(monotonic()-now)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo",action="store_true")
    parser.add_argument("--source",choices=("wuji","manus"),default="wuji",
                        help="实时输入来源，默认读取 WUJI Hand 2")
    parser.add_argument("--exact",action="store_true",
                        help="直接同步关节状态，适合 MANUS 映射校准")
    args = parser.parse_args()
    sim = Simulation(exact=args.exact)
    sim.source_label = "WUJI" if args.source == "wuji" else "MANUS"
    src = Input() if args.source == "manus" else WujiInput()
    Thread(target=src.poll,daemon=True).start()
    try:
        run(sim,src,args.demo)
    finally:
        src.stop.set()
