"""Local MANUS Integrated SDK check."""
import time
import os
import sys
from manus_sdk import ManusSDK, lib, ffi
from manus_sdk.generated._enums import SDKReturnCode, AxisView, AxisPolarity, Side, DevicePairedState

def check(code):
    if code:
        raise RuntimeError(SDKReturnCode(code).name)

sdk = ManusSDK()
frames = []
snapshot = None

def landscape(data):
    global snapshot
    devices = data.gloveDevices
    dongles = [hex(d.id)
               for d in devices.dongles[0:devices.dongleCount]]
    gloves = [(hex(g.id), g.side, g.batteryPercentage, g.pairedState)
              for g in devices.gloves[0:devices.gloveCount]]
    snapshot = dongles, gloves

def skeleton(info):
    if info.skeletonsCount:
        frames.append(info.skeletonsCount)

# Native SDK logs can include license details.
out = os.dup(1)
with open(os.devnull, "w") as null:
    os.dup2(null.fileno(), 1)
check(lib.CoreSdk_InitializeIntegrated())
try:
    check(sdk.register_landscape_callback(landscape))
    check(sdk.register_raw_skeleton_callback(skeleton))
    coord = ffi.new("CoordinateSystemVUH*")
    coord.view = AxisView.XFromViewer
    coord.up = AxisPolarity.PositiveZ
    coord.handedness = Side.Right
    coord.unitScale = 1
    check(lib.CoreSdk_InitializeCoordinateSystemWithVUH(coord[0], True))
    check(lib.CoreSdk_LookForHosts(1, True))
    count = ffi.new("uint32_t*")
    check(lib.CoreSdk_GetNumberOfAvailableHostsFound(count))
    if count[0] != 1:
        raise RuntimeError(f"Local hosts: {count[0]}")
    hosts = ffi.new("ManusHost[]",1)
    check(lib.CoreSdk_GetAvailableHostsFound(hosts,1))
    check(lib.CoreSdk_ConnectToHost(hosts[0]))
    time.sleep(6)
    result = snapshot
finally:
    lib.CoreSdk_ShutDown()
    sys.stdout.flush()
    os.dup2(out, 1)
    os.close(out)
if result is None:
    raise SystemExit("No MANUS landscape received")
print("接收器", *result[0] or ["未检测到"])
print("手套数量",len(result[1]))
for glove, side, battery, pairing in result[1]:
    hand = {Side.Left:"左手",Side.Right:"右手"}.get(side,"未知侧")
    status = {DevicePairedState.Paired:"已配对",DevicePairedState.Unpaired:"未配对"}.get(pairing,"配对状态未知")
    power = f"{battery}%" if 0 <= battery <= 100 else "未知"
    print(hand,glove,status,"电量",power)
print("非空骨骼帧数",len(frames))
