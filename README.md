# Windows UDP receiver

This receiver displays steering packets sent by the Android app. By default it uses only Python's standard library.

## Desktop app and QR pairing

1. Install the QR image dependency once: `py -3 -m pip install -r C:\ur_folder_name\receiver\requirements-desktop.txt`.
2. Double-click [start_gyro_desktop.bat](start_gyro_desktop.bat). It opens a dark desktop dashboard and starts the receiver automatically.
3. Keep the laptop and phone on the same Wi-Fi. The app selects the laptop's active outbound IPv4 address and creates a QR code containing that address and port 5005. Use **Setup → Scan Laptop QR** on the phone; it fills the address and connects.

### USB tethering

1. Connect the phone to the laptop with a USB-C data cable.
2. On Android, enable **USB tethering** in the phone's Hotspot/Tethering settings. Keep the cable connected.
3. In the Windows dashboard, select **USB TETHER** and refresh the QR. It finds the IPv4 address on the USB tether network adapter.
4. In the phone app, choose **USB TETHER** under Setup and scan that QR. The existing UDP control stream then travels over the USB network link; Wi-Fi can remain off.

If Windows Firewall prompts for Python, allow it on the tether network. USB tethering must be enabled before refreshing the QR so Windows has created the USB network adapter.

The desktop app starts gamepad and keyboard forwarding by default. If `vgamepad` or its Windows driver is missing, its output appears in the app status; install the gamepad prerequisites described below, then restart the dashboard.

## Start it

1. Connect the laptop and phone to the same Wi-Fi network.
2. On Windows, open PowerShell in this folder and run `py -3 udp_receiver.py`.
3. If Windows Firewall asks, allow Python on your **Private network**.
4. Run the Android app. Enter the laptop's Wi-Fi IPv4 address and port `5005`, then tap **CONNECT**.

To find the laptop's address, run `ipconfig` in PowerShell and use the **IPv4 Address** under the active Wi-Fi adapter. The receiver listens on all laptop network interfaces at UDP port 5005. Press Ctrl+C in PowerShell to stop it.

The app sends a small UTF-8 JSON packet every 10 ms with steering, throttle, brake, and the currently held letter keys. The receiver also accepts the older three-field CSV steering packet.

## RaceRoom controls

The receiver can expose steering and pedals as a virtual Xbox controller, and send held letter buttons to the focused game:

1. Install `vgamepad`: `py -3 -m pip install vgamepad`. Its installer also prompts to install the ViGEmBus driver; the virtual gamepad mode needs that driver.
2. Start [start_gamepad.bat](start_gamepad.bat), or run `py -3 udp_receiver.py --gamepad --keyboard`.
3. Run `joy.cpl` to check that Windows sees the virtual Xbox controller.
4. In RaceRoom's control settings, bind steering to the left stick X axis, throttle to the right trigger, and brake to the left trigger.
5. In the Gearbox step, bind **Shift Up** and **Shift Down** by pressing the phone paddles. They also send Left Shift and Left Ctrl as keyboard keys, but the virtual Xbox shoulder buttons are more reliable for RaceRoom's controller setup wizard.
6. Bind C to the camera/view action you want.
7. Add extra on-screen letter buttons in Setup, then bind each matching letter to a RaceRoom action.

The phone can switch between **Gyro** and **Manual Wheel** steering. In Manual Wheel mode, drag around the thick outer ring; its center is empty. The accelerator and brake pads are pressure-like vertical touch pads: drag upward for more input and lift to release. Steering maps -90° to full left and +90° to full right. If packets stop for one second, the receiver centers the stick, releases the triggers, and releases held keys. Keep RaceRoom in the foreground for letter-key input.

This prototype uses `vgamepad`, which depends on ViGEmBus. The original ViGEmBus project is archived, so virtual gamepad mode is optional; the UDP receiver and keyboard-button forwarding work without it. See the [vgamepad setup notes](https://github.com/yannbouteiller/vgamepad#installation) and [ViGEmBus project status](https://github.com/nefarius/ViGEmBus).
