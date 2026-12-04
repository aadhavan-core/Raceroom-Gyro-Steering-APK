"""Minimal Windows front end for the phone steering receiver."""

import json
import re
import socket
import subprocess
import sys
import threading
from pathlib import Path
import tkinter as tk
from tkinter import messagebox

try:
    import qrcode
    from PIL import ImageTk
except ImportError:
    qrcode = None
    ImageTk = None


BG = "#0B1017"
CARD = "#121A24"
CARD_HI = "#182331"
TEXT = "#F4F7FB"
MUTED = "#91A0B2"
ACCENT = "#53E0C0"
BLUE = "#61B8FF"
WARNING = "#FFB868"


def adapter_ipv4(adapter_pattern: str) -> str | None:
    """Read the IPv4 address from the matching section in ipconfig /all."""
    if sys.platform != "win32":
        return None
    try:
        result = subprocess.run(
            ["ipconfig.exe", "/all"],
            capture_output=True,
            text=True,
            encoding="mbcs",
            errors="replace",
            timeout=5,
            check=False,
        )
        if result.returncode != 0:
            return None
        for section in re.split(r"\r?\n\s*\r?\n", result.stdout):
            if not re.search(adapter_pattern, section, re.I):
                continue
            match = re.search(r"IPv4[^:]*:\s*((?:\d{1,3}\.){3}\d{1,3})", section, re.I)
            if match and not match.group(1).startswith(("127.", "169.254.")):
                return match.group(1)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def route_ipv4() -> str | None:
    """Prefer the connected Wi-Fi IPv4; fall back to Windows' active route."""
    if sys.platform == "win32":
        address = adapter_ipv4(r"wi[- ]?fi|wireless|wlan")
        if address:
            return address
        # NDIS medium 9 is native 802.11. This keeps QR pairing on the Wi-Fi
        # network the phone is expected to share, even when Ethernet is active.
        command = (
            "Get-NetAdapter -Physical | "
            "Where-Object { $_.NdisPhysicalMedium -eq 9 -and $_.Status -eq 'Up' } | "
            "ForEach-Object { Get-NetIPAddress -InterfaceIndex $_.ifIndex "
            "-AddressFamily IPv4 -ErrorAction SilentlyContinue } | "
            "Where-Object { $_.IPAddress -notlike '169.254.*' -and $_.IPAddress -ne '127.0.0.1' } | "
            "Select-Object -First 1 -ExpandProperty IPAddress"
        )
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", command],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            address = result.stdout.strip().splitlines()
            if result.returncode == 0 and address:
                return address[0].strip()
        except (OSError, subprocess.TimeoutExpired):
            pass

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))  # UDP connect performs route selection; it sends no packet.
            address = probe.getsockname()[0]
        if address and not address.startswith("127."):
            return address
    except OSError:
        pass

    try:
        candidates = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET, socket.SOCK_DGRAM)
        for candidate in candidates:
            address = candidate[4][0]
            if address.startswith(("10.", "192.168.")) or address.startswith("172."):
                return address
    except OSError:
        pass
    return None


def usb_tether_ipv4() -> str | None:
    """Find the laptop IPv4 assigned to an Android USB tether adapter."""
    return adapter_ipv4(r"remote\s+ndis|rndis|usb.*ethernet|ethernet.*usb|android.*adapter|mobile.*adapter|tether")


def console_python() -> str:
    executable = Path(sys.executable)
    if executable.name.lower() == "pythonw.exe":
        candidate = executable.with_name("python.exe")
        if candidate.exists():
            return str(candidate)
    return sys.executable


class GyroDesktop:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Gyro Drive")
        self.root.configure(bg=BG)
        self.root.geometry("900x570")
        self.root.minsize(780, 500)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self.receiver_path = Path(__file__).with_name("udp_receiver.py")
        self.process: subprocess.Popen | None = None
        self.qr_photo = None
        self.ip_address = route_ipv4()
        self.port = tk.StringVar(value="5005")
        self.connection_mode = tk.StringVar(value="wifi")
        self.status_text = tk.StringVar(value="READY · waiting to start receiver")
        self.gamepad_enabled = tk.BooleanVar(value=True)
        self.keyboard_enabled = tk.BooleanVar(value=True)
        self.angle = 0
        self.connected = False
        self.packet_count = 0

        self._build_ui()
        self._refresh_qr()
        self.root.after(350, self.start_receiver)

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=3)
        self.root.columnconfigure(1, weight=2)
        self.root.rowconfigure(1, weight=1)

        header = tk.Frame(self.root, bg=BG)
        header.grid(row=0, column=0, columnspan=2, sticky="ew", padx=28, pady=(22, 12))
        tk.Label(header, text="GYRO", bg=BG, fg=TEXT, font=("Segoe UI", 24, "bold")).pack(side="left")
        tk.Label(header, text=" DRIVE", bg=BG, fg=ACCENT, font=("Segoe UI", 24, "bold")).pack(side="left")
        tk.Label(header, text="WINDOWS RECEIVER", bg=BG, fg=MUTED, font=("Segoe UI", 10, "bold")).pack(side="left", padx=(14, 0), pady=(9, 0))
        self.status_dot = tk.Label(header, text="●", bg=BG, fg=WARNING, font=("Segoe UI", 12, "bold"))
        self.status_dot.pack(side="right", padx=(0, 7), pady=(8, 0))
        tk.Label(header, textvariable=self.status_text, bg=BG, fg=MUTED, font=("Segoe UI", 10, "bold")).pack(side="right", pady=(8, 0))

        left = tk.Frame(self.root, bg=CARD, highlightthickness=1, highlightbackground="#223142")
        left.grid(row=1, column=0, sticky="nsew", padx=(28, 10), pady=(0, 24))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)
        tk.Label(left, text="LIVE STEERING", bg=CARD, fg=MUTED, font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w", padx=22, pady=(18, 0))

        self.gauge = tk.Canvas(left, bg=CARD, highlightthickness=0, width=360, height=340)
        self.gauge.grid(row=1, column=0, sticky="nsew", padx=8, pady=4)
        self.gauge.bind("<Configure>", lambda _event: self._draw_gauge())

        footer = tk.Frame(left, bg=CARD)
        footer.grid(row=2, column=0, sticky="ew", padx=22, pady=(0, 18))
        footer.columnconfigure(0, weight=1)
        tk.Label(footer, text="UDP · 100 Hz INPUT STREAM", bg=CARD, fg=MUTED, font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w")
        tk.Label(footer, text="FAILSAFE CENTERING ON", bg=CARD, fg=ACCENT, font=("Segoe UI", 9, "bold")).grid(row=0, column=1, sticky="e")

        right = tk.Frame(self.root, bg=CARD, highlightthickness=1, highlightbackground="#223142")
        right.grid(row=1, column=1, sticky="nsew", padx=(10, 28), pady=(0, 24))
        right.columnconfigure(0, weight=1)
        tk.Label(right, text="PAIR PHONE", bg=CARD, fg=TEXT, font=("Segoe UI", 13, "bold")).grid(row=0, column=0, sticky="w", padx=20, pady=(18, 2))
        self.pair_help = tk.Label(right, text="Scan this code from Gyro Drive setup", bg=CARD, fg=MUTED, font=("Segoe UI", 9))
        self.pair_help.grid(row=1, column=0, sticky="w", padx=20)

        mode_row = tk.Frame(right, bg=CARD)
        mode_row.grid(row=2, column=0, sticky="ew", padx=20, pady=(10, 0))
        for value, label in (("wifi", "WI-FI"), ("usb", "USB TETHER")):
            tk.Radiobutton(
                mode_row,
                text=label,
                value=value,
                variable=self.connection_mode,
                command=self._refresh_qr,
                bg=CARD,
                fg=TEXT,
                activebackground=CARD,
                activeforeground=ACCENT,
                selectcolor=CARD_HI,
                font=("Segoe UI", 9, "bold"),
                relief="flat",
            ).pack(side="left", padx=(0, 12))

        # With no image Tk interprets width/height as character units, which
        # made this label expand across the window and center its QR offscreen.
        # Let the actual 220px image determine its size; wrap fallback text.
        self.qr_label = tk.Label(right, bg="#FFFFFF", width=0, height=0, wraplength=220, anchor="center", justify="center")
        self.qr_label.grid(row=3, column=0, padx=20, pady=10)
        self.address_label = tk.Label(right, text="", bg=CARD, fg=ACCENT, font=("Segoe UI", 12, "bold"))
        self.address_label.grid(row=4, column=0, pady=(0, 8))

        controls = tk.Frame(right, bg=CARD)
        controls.grid(row=5, column=0, sticky="ew", padx=20)
        tk.Label(controls, text="PORT", bg=CARD, fg=MUTED, font=("Segoe UI", 9, "bold")).pack(side="left")
        self.port_entry = tk.Entry(controls, textvariable=self.port, width=7, bg=CARD_HI, fg=TEXT, insertbackground=TEXT, relief="flat", font=("Segoe UI", 11, "bold"), justify="center")
        self.port_entry.pack(side="left", padx=(8, 10), ipady=5)
        self.refresh_button = tk.Button(controls, text="REFRESH QR", command=self._refresh_qr, bg=CARD_HI, fg=TEXT, activebackground="#24374A", activeforeground=TEXT, relief="flat", font=("Segoe UI", 9, "bold"), padx=8, pady=7, cursor="hand2")
        self.refresh_button.pack(side="left", fill="x", expand=True)

        options = tk.Frame(right, bg=CARD)
        options.grid(row=6, column=0, sticky="ew", padx=20, pady=(10, 2))
        self._check(options, "VIRTUAL GAMEPAD", self.gamepad_enabled).pack(anchor="w")
        self._check(options, "KEY BUTTONS", self.keyboard_enabled).pack(anchor="w", pady=(2, 0))

        self.start_button = tk.Button(right, text="START RECEIVER", command=self.start_receiver, bg=ACCENT, fg="#07110F", activebackground="#7DF2D8", activeforeground="#07110F", relief="flat", font=("Segoe UI", 11, "bold"), pady=11, cursor="hand2")
        self.start_button.grid(row=7, column=0, sticky="ew", padx=20, pady=(7, 12))

        if qrcode is None or ImageTk is None:
            self.qr_label.configure(text="Install desktop requirements\nto display the QR", fg="#17202A", font=("Segoe UI", 10, "bold"))

    @staticmethod
    def _check(parent: tk.Widget, label: str, variable: tk.BooleanVar) -> tk.Checkbutton:
        return tk.Checkbutton(parent, text=label, variable=variable, bg=CARD, fg=MUTED, activebackground=CARD, activeforeground=TEXT, selectcolor=CARD_HI, font=("Segoe UI", 9, "bold"), relief="flat")

    def _refresh_qr(self) -> None:
        mode = self.connection_mode.get()
        self.pair_help.configure(
            text="Enable USB tethering, then scan in Setup" if mode == "usb" else "Keep both devices on the same Wi-Fi"
        )
        self.ip_address = usb_tether_ipv4() if mode == "usb" else route_ipv4()
        try:
            port = int(self.port.get())
            if port < 1 or port > 65535:
                raise ValueError
        except ValueError:
            self.address_label.configure(text="Enter a valid port", fg=WARNING)
            return
        if not self.ip_address:
            message = "Enable USB tethering, then refresh" if mode == "usb" else "Connect laptop to Wi-Fi"
            self.address_label.configure(text="USB network adapter not found" if mode == "usb" else "No active Wi-Fi IPv4 address found", fg=WARNING)
            self.qr_label.configure(image="", text=message, fg="#17202A", font=("Segoe UI", 10, "bold"))
            return
        self.address_label.configure(text=f"{self.ip_address}  ·  {port}", fg=ACCENT)
        self.port_entry.configure(state="disabled" if self.process and self.process.poll() is None else "normal")
        if qrcode is None or ImageTk is None:
            return
        payload = f"gyro://connect?host={self.ip_address}&port={port}&mode={mode}"
        image = qrcode.make(payload).convert("RGB").resize((220, 220))
        self.qr_photo = ImageTk.PhotoImage(image)
        self.qr_label.configure(image=self.qr_photo, text="")

    def start_receiver(self) -> None:
        if self.process and self.process.poll() is None:
            return
        self._refresh_qr()
        if not self.ip_address:
            self.status_text.set("USB TETHER ADAPTER NOT FOUND" if self.connection_mode.get() == "usb" else "NO ACTIVE WI-FI ADDRESS")
            self.status_dot.configure(fg=WARNING)
            return
        try:
            port = int(self.port.get())
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            self.status_text.set("INVALID PORT")
            return

        command = [console_python(), str(self.receiver_path), "--port", str(port), "--jsonl"]
        if self.gamepad_enabled.get():
            command.append("--gamepad")
        if self.keyboard_enabled.get():
            command.append("--keyboard")
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self.process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=flags,
            )
        except Exception as error:
            self.status_text.set(f"START FAILED · {error}")
            self.status_dot.configure(fg=WARNING)
            return

        self.port_entry.configure(state="disabled")
        self.start_button.configure(text="STOP RECEIVER", bg="#FF7482", fg="#210A0D", command=self.stop_receiver)
        self.status_text.set("STARTING RECEIVER")
        self.status_dot.configure(fg=WARNING)
        threading.Thread(target=self._read_output, args=(self.process,), daemon=True).start()

    def stop_receiver(self) -> None:
        process = self.process
        if process and process.poll() is None:
            process.terminate()
        self._set_stopped()

    def _read_output(self, process: subprocess.Popen) -> None:
        assert process.stdout is not None
        last_message = ""
        for line in process.stdout:
            try:
                state = json.loads(line)
            except json.JSONDecodeError:
                last_message = line.strip()
                self.root.after(0, self._show_receiver_message, last_message)
                continue
            self.root.after(0, self._apply_state, state)
        exit_code = process.wait()
        self.root.after(0, self._set_stopped, exit_code, last_message)

    def _show_receiver_message(self, message: str) -> None:
        if message:
            self.status_text.set(message[:52].upper())
            if "error" in message.lower() or "could not" in message.lower() or "address already" in message.lower():
                self.status_dot.configure(fg=WARNING)

    def _apply_state(self, state: dict) -> None:
        self.angle = int(state.get("angle", 0))
        self.connected = bool(state.get("connected", False))
        self.packet_count = int(state.get("packets", 0))
        self.status_text.set("PHONE CONNECTED" if self.connected else "RECEIVER READY · SCAN QR ON PHONE")
        self.status_dot.configure(fg=ACCENT if self.connected else WARNING)
        self._draw_gauge()

    def _draw_gauge(self) -> None:
        if not hasattr(self, "gauge"):
            return
        canvas = self.gauge
        canvas.delete("all")
        width = max(canvas.winfo_width(), 320)
        height = max(canvas.winfo_height(), 300)
        size = min(width - 26, height - 20)
        cx, cy = width / 2, height / 2 + 7
        radius = size * 0.37
        box = (cx - radius, cy - radius, cx + radius, cy + radius)
        canvas.create_arc(box, start=135, extent=270, style="arc", outline="#263645", width=14)
        canvas.create_arc(box, start=270, extent=(self.angle / 90) * 135, style="arc", outline=ACCENT, width=14)
        marker = 270 + (self.angle / 90) * 135
        import math
        radians = math.radians(marker)
        x, y = cx + math.cos(radians) * radius, cy + math.sin(radians) * radius
        canvas.create_oval(x - 8, y - 8, x + 8, y + 8, fill=TEXT, outline="")
        value = f"{self.angle:+d}°"
        canvas.create_text(cx, cy - 2, text=value, fill=TEXT, font=("Segoe UI", 52, "bold"))
        canvas.create_text(cx, cy + 52, text="STEERING ANGLE", fill=MUTED, font=("Segoe UI", 9, "bold"))
        canvas.create_text(cx, cy + radius * 0.64, text="L  ·  CENTER  ·  R", fill="#718396", font=("Segoe UI", 8, "bold"))

    def _set_stopped(self, exit_code: int | None = None, last_message: str = "") -> None:
        if not self.process or self.process.poll() is not None:
            self.process = None
            self.connected = False
            if exit_code not in (None, 0) and last_message:
                self.status_text.set(f"RECEIVER ERROR · {last_message[:38].upper()}")
            else:
                self.status_text.set("RECEIVER STOPPED")
            self.status_dot.configure(fg=MUTED)
            if hasattr(self, "start_button"):
                self.start_button.configure(text="START RECEIVER", bg=ACCENT, fg="#07110F", command=self.start_receiver)
            if hasattr(self, "port_entry"):
                self.port_entry.configure(state="normal")
            self._refresh_qr()

    def close(self) -> None:
        process = self.process
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    GyroDesktop(root)
    root.mainloop()


if __name__ == "__main__":
    main()
