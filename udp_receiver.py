"""Windows receiver for the Gyro Steering Android controller."""

import argparse
import ctypes
import json
import socket
import sys
import time
from ctypes import wintypes


ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else wintypes.ULONG


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("payload",)
    _fields_ = [("type", wintypes.DWORD), ("payload", INPUT_UNION)]


class WindowsKeySender:
    """Send letter key transitions to the currently focused Windows app."""

    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002
    SPECIAL_KEYS = {"left_shift": 0xA0, "left_ctrl": 0xA2}

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("keyboard forwarding is only available on Windows")
        self._send_input = ctypes.windll.user32.SendInput
        self._send_input.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self._send_input.restype = wintypes.UINT
        self.held = set()

    def _key_event(self, key: str, down: bool) -> None:
        virtual_key = self.SPECIAL_KEYS.get(key, ord(key.upper()) if len(key) == 1 else None)
        if virtual_key is None:
            raise ValueError(f"Unsupported key: {key}")
        event = INPUT(
            type=self.INPUT_KEYBOARD,
            ki=KEYBDINPUT(
                wVk=virtual_key,
                wScan=0,
                dwFlags=0 if down else self.KEYEVENTF_KEYUP,
                time=0,
                dwExtraInfo=0,
            ),
        )
        if self._send_input(1, ctypes.byref(event), ctypes.sizeof(INPUT)) != 1:
            raise OSError("Windows rejected a simulated key event; keep RaceRoom focused and at the same privilege level")

    def apply(self, keys) -> None:
        desired = {
            key.lower()
            for key in keys
            if isinstance(key, str)
            and (key.lower() in self.SPECIAL_KEYS or (len(key) == 1 and key.isalpha() and key.isascii()))
        }
        for key in self.held - desired:
            self._key_event(key, False)
        for key in desired - self.held:
            self._key_event(key, True)
        self.held = desired

    def release_all(self) -> None:
        for key in tuple(self.held):
            self._key_event(key, False)
        self.held.clear()


def read_packet(payload: bytes):
    """Read the current JSON format and the original CSV steering format."""
    decoded = payload.decode("utf-8").strip()
    if decoded.startswith("{"):
        message = json.loads(decoded)
        angle = int(message.get("a", 0))
        throttle = int(message.get("th", 0))
        brake = int(message.get("br", 0))
        keys = message.get("k", [])
        if not isinstance(keys, list):
            keys = []
    else:
        fields = decoded.split(",")
        if len(fields) != 3:
            raise ValueError("expected three CSV fields")
        int(fields[0])
        int(fields[1])
        angle = int(fields[2])
        throttle, brake, keys = 0, 0, []
    if not -90 <= angle <= 90 or not 0 <= throttle <= 255 or not 0 <= brake <= 255:
        raise ValueError("input outside supported range")
    return angle, throttle, brake, keys


def main() -> None:
    parser = argparse.ArgumentParser(description="Receive phone steering, pedals, and key buttons.")
    parser.add_argument("--port", type=int, default=5005, help="UDP port to listen on (default: 5005)")
    parser.add_argument("--gamepad", action="store_true", help="create a virtual Xbox 360 controller for steering and pedals")
    parser.add_argument("--keyboard", action="store_true", help="forward held phone buttons as letters to the focused Windows app")
    parser.add_argument("--jsonl", action="store_true", help="write live receiver state as newline-delimited JSON for the desktop app")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")

    gamepad = None
    vg = None
    if args.gamepad:
        try:
            import vgamepad as vg

            gamepad = vg.VX360Gamepad()
            print("Virtual Xbox controller ready: steering=left stick, brake/throttle=triggers, shift paddles=LB/RB.")
        except Exception as error:
            raise SystemExit(f"Could not create the virtual gamepad. Install vgamepad and ViGEmBus first. Details: {error}") from error

    key_sender = WindowsKeySender() if args.keyboard else None
    held_gamepad_buttons = set()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(("0.0.0.0", args.port))
        receiver.settimeout(0.1)
        print(f"Listening on UDP port {args.port}. Press Ctrl+C to stop.")
        if key_sender:
            print("Letter buttons go to the focused app. Keep RaceRoom in the foreground while driving.")

        latest_angle = None
        latest_sender = ""
        packet_count = 0
        last_draw = 0.0
        last_packet = 0.0
        inputs_centered = True
        throttle = 0
        brake = 0
        try:
            while True:
                try:
                    payload, sender = receiver.recvfrom(512)
                    angle, throttle, brake, keys = read_packet(payload)
                    latest_angle = angle
                    latest_sender = sender[0]
                    packet_count += 1
                    last_packet = time.monotonic()
                    inputs_centered = False

                    if gamepad is not None:
                        x_value = round(angle / 90 * 32767) if angle >= 0 else round(angle / 90 * 32768)
                        gamepad.left_joystick(x_value=x_value, y_value=0)
                        gamepad.left_trigger(value=brake)
                        gamepad.right_trigger(value=throttle)
                        paddle_buttons = {
                            "left_shift": vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_SHOULDER,
                            "left_ctrl": vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER,
                        }
                        desired_gamepad_buttons = {paddle_buttons[key] for key in keys if key in paddle_buttons}
                        for button in held_gamepad_buttons - desired_gamepad_buttons:
                            gamepad.release_button(button=button)
                        for button in desired_gamepad_buttons - held_gamepad_buttons:
                            gamepad.press_button(button=button)
                        held_gamepad_buttons = desired_gamepad_buttons
                        gamepad.update()
                    if key_sender is not None:
                        key_sender.apply(keys)
                except socket.timeout:
                    pass
                except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
                    continue

                now = time.monotonic()
                if now - last_packet > 1.0 and not inputs_centered:
                    if gamepad is not None:
                        gamepad.left_joystick(x_value=0, y_value=0)
                        gamepad.left_trigger(value=0)
                        gamepad.right_trigger(value=0)
                        for button in held_gamepad_buttons:
                            gamepad.release_button(button=button)
                        held_gamepad_buttons.clear()
                        gamepad.update()
                    if key_sender is not None:
                        key_sender.release_all()
                    inputs_centered = True
                if now - last_draw >= 0.1:
                    connected = latest_angle is not None and now - last_packet <= 1.0
                    if args.jsonl:
                        print(json.dumps({
                            "angle": latest_angle if connected else 0,
                            "throttle": throttle if connected else 0,
                            "brake": brake if connected else 0,
                            "connected": connected,
                            "sender": latest_sender if connected else "",
                            "packets": packet_count,
                        }), flush=True)
                    else:
                        if not connected:
                            line = "Waiting for phone packets…"
                        else:
                            bar_width = 28
                            marker = round((latest_angle + 90) / 180 * bar_width)
                            bar = "".join("●" if i == marker else "─" for i in range(bar_width + 1))
                            line = f"{latest_sender:<15} {latest_angle:+4d}° [{bar}]  throttle {throttle:3d}  brake {brake:3d}  packets {packet_count}"
                        print("\r" + line.ljust(120), end="", flush=True)
                    last_draw = now
        except KeyboardInterrupt:
            print("\nReceiver stopped.")
        finally:
            if key_sender is not None:
                key_sender.release_all()
            if gamepad is not None:
                gamepad.reset()
                gamepad.update()


if __name__ == "__main__":
    main()
