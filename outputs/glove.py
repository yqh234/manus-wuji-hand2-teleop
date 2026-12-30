"""Local MANUS to virtual WUJI Hand 2. No robot connection."""
from wuji_sdk import HandModel, Handedness, RetargetSession
from threading import Lock
import numpy as np
import json
from pathlib import Path
mapping = RetargetSession.for_hand(HandModel.WujiHand2,Handedness.Right)
lock = Lock()
previous = (0,None,None)
calibration_path = Path(__file__).with_name("manus_mapping_calibration.json")
calibration = None
if calibration_path.is_file():
    try:
        calibration = json.loads(calibration_path.read_text())
    except Exception:
        calibration = None
import time
import os
import sys
from manus_sdk import ManusSDK, lib, ffi
from manus_sdk.generated._enums import SDKReturnCode, AxisView, AxisPolarity, Side, DevicePairedState

def check(code):
    if code:
        raise RuntimeError(SDKReturnCode(code).name)

sdk = ManusSDK()
from manus_sdk.generated._enums import ChainType
import math
from collections import deque
times = deque(maxlen=500)
frame = None
meta = {}
right = {}
GLOVE_SIDE_NAME = os.environ.get("MANUS_GLOVE_SIDE", "right").strip().lower()
if GLOVE_SIDE_NAME not in ("left", "right"):
    raise RuntimeError("MANUS_GLOVE_SIDE 必须是 left 或 right")
GLOVE_SIDE = Side.Left if GLOVE_SIDE_NAME == "left" else Side.Right
GLOVE_SIDE_LABEL = "左" if GLOVE_SIDE_NAME == "left" else "右"
CONNECTION_MODE = os.environ.get("MANUS_CONNECTION_MODE", "integrated").strip().lower()
if CONNECTION_MODE not in ("integrated", "core"):
    raise RuntimeError("MANUS_CONNECTION_MODE 必须是 integrated 或 core")
def landscape(data):
    global right
    d = data.gloveDevices
    right = {j.id:j.batteryPercentage for j in d.gloves[0:d.gloveCount] if j.side==GLOVE_SIDE}
error = ""

def skeleton(stream):
    global frame,error
    try:
        for i in range(stream.skeletonsCount):
            info = ffi.new("RawSkeletonInfo*")
            check(lib.CoreSdk_GetRawSkeletonInfo(i,info))
            n,g = info.nodesCount, info.gloveId
            if g not in right or not 1 <= n <= 128:
                continue
            nodes = ffi.new("SkeletonNode[]",n)
            check(lib.CoreSdk_GetRawSkeletonData(i,nodes,n))
            points = {}
            for node in nodes:
                p = node.transform.position
                xyz = [round(float(v)*1000,3) for v in (p.x,p.y,p.z)]
                if not all(math.isfinite(x) for x in xyz):
                    return
                points[node.id] = xyz
            now = time.monotonic()
            times.append(now)
            frame = now,g,points
            error = ""
    except Exception as exc:
        error = str(exc)

def read():
    global previous
    if not frame:
        return dict(error=error or f"等待{GLOVE_SIDE_LABEL}手手套")
    t,g,points = frame
    if g not in meta:
        arr = ffi.new("NodeInfo[]",len(points))
        check(lib.CoreSdk_GetRawSkeletonNodeInfoArray(g,arr,len(points)))
        meta[g] = {j.nodeId:(j.parentId,ChainType(j.chainType).name) for j in arr}
    now = time.monotonic()
    if now-t>.45:
        return dict(error="右手数据中断")
    if previous[:2] != (t,g):
        if t-previous[0]>.45 or previous[1]!=g:
            mapping.reset()
        ids=[0]
        for finger in ("Thumb","Index","Middle","Ring","Pinky"):
            chain=[]
            parent=0
            for _ in range(4 if finger=="Thumb" else 5):
                matches=[i for i,(p,name) in meta[g].items() if p==parent and name=="Finger"+finger]
                if len(matches)!=1:
                    return dict(error="节点不完整")
                parent=matches[0]
                chain.append(parent)
            ids.extend(chain[-4:])
        xyz=np.asarray([points[i] for i in ids],dtype=np.float32)/1000
        angles=mapping.step(xyz)
        if len(angles)!=20 or not np.isfinite(angles).all():
            return dict(error="映射无效")
        if calibration:
            scale=np.asarray(calibration.get("scale", [1.]*20), dtype=np.float32)
            offset=np.asarray(calibration.get("offset", [0.]*20), dtype=np.float32)
            if scale.shape==(20,) and offset.shape==(20,) and np.isfinite(scale).all() and np.isfinite(offset).all():
                angles=np.asarray(angles, dtype=np.float32)*scale+offset
        previous=(t,g,angles.tolist())
    return dict(q_rad=previous[2],points=points,meta=meta[g],id=hex(g),age=now-t,battery=right.get(g),
                hz=sum(now-x<1 for x in times.copy()),error=error)

# Native SDK logs can include license details.
out = os.dup(1)
with open(os.devnull, "w") as null:
    os.dup2(null.fileno(), 1)
check(lib.CoreSdk_InitializeCore() if CONNECTION_MODE == "core"
      else lib.CoreSdk_InitializeIntegrated())
try:
    check(sdk.register_landscape_callback(landscape))
    check(sdk.register_raw_skeleton_callback(skeleton))
    coord = ffi.new("CoordinateSystemVUH*")
    coord.view = AxisView.XFromViewer
    coord.up = AxisPolarity.PositiveZ
    coord.handedness = GLOVE_SIDE
    coord.unitScale = 1
    check(lib.CoreSdk_InitializeCoordinateSystemWithVUH(coord[0], True))
    count = ffi.new("uint32_t*")
    # Core may advertise on loopback or the LAN depending on how Dashboard
    # was started. Try both discovery scopes before declaring it unavailable.
    check(lib.CoreSdk_LookForHosts(2, True))
    check(lib.CoreSdk_GetNumberOfAvailableHostsFound(count))
    if count[0] == 0 and CONNECTION_MODE == "core":
        check(lib.CoreSdk_LookForHosts(3, False))
        check(lib.CoreSdk_GetNumberOfAvailableHostsFound(count))
    if count[0] != 1:
        raise RuntimeError(f"Local hosts: {count[0]}")
    hosts = ffi.new("ManusHost[]",1)
    check(lib.CoreSdk_GetAvailableHostsFound(hosts,1))
    check(lib.CoreSdk_ConnectToHost(hosts[0]))
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as HTTPServer
    from pathlib import Path
    import json

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def do_GET(self):
            if self.headers.get("Host") not in ("127.0.0.1:8756","localhost:8756"):
                return self.send_error(403)
            if self.path == "/frame":
                try:
                    with lock:
                        data = json.dumps(read()).encode()
                except RuntimeError as exc:
                    data = json.dumps(dict(error=str(exc))).encode()
                mime = "application/json"
            elif self.path.startswith("/model/") and Path(self.path).name.endswith((".STL",".urdf")):
                asset = Path(__file__).parent/"model"/Path(self.path).name
                if not asset.is_file():
                    return self.send_error(404)
                data = asset.read_bytes()
                mime = "application/octet-stream"
            elif self.path in ("/","/hand.js"):
                page = self.path == "/"
                data = Path(__file__).with_name("hand.html" if page else "hand.js").read_bytes()
                mime = "text/html; charset=utf-8" if page else "text/javascript"
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.wfile.write(data)

    with HTTPServer(("127.0.0.1",8756),Handler) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
finally:
    lib.CoreSdk_ShutDown()
    sys.stdout.flush()
    os.dup2(out, 1)
    os.close(out)

