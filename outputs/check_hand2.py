"""Read WUJI Hand 2 identity without enabling motors."""
import os

os.environ["WUJI_TELEMETRY_DISABLE"] = "1"

from wuji_sdk import SdkManager, WujiHand2


def main():
    manager = SdkManager.instance()
    try:
        hand = manager.connect(address=os.environ.get("WUJI_ADDRESS", "192.168.1.100:50001"), device_name="hand2")
        if not isinstance(hand, WujiHand2):
            raise RuntimeError("Expected WUJI Hand 2")
        print("WUJI Hand 2", hand.serial_number, hand.handedness().get())
        print("Firmware:", hand.firmware_version().get())
        hw = hand.hw_version().get()
        print(f"Hardware: {hw.major}.{hw.minor}.{hw.patch}")
    finally:
        manager.disconnect_all()


if __name__ == "__main__":
    main()
