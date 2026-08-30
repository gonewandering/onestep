"""
Web Server for Stepper Motor Control.

Provides HTTP endpoints and an HTML interface for controlling the motor.
"""

import json
import os
import select
import signal
import struct
import sys
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

from .motor import StepperMotor, MotorState


# Linux input event constants
EV_KEY = 0x01
KEY_PRESS = 1
KEY_RELEASE = 0

# Key codes (from linux/input-event-codes.h)
KEY_Q = 16
KEY_R = 19
KEY_S = 31
KEY_T = 20
KEY_F = 33
KEY_SPACE = 57

# HTML page with inline CSS and JavaScript
HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Stepper Motor Control</title>
    <style>
        * {
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }
        body {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            background: #1a1a2e;
            color: #eee;
            min-height: 100vh;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            padding: 20px;
        }
        h1 {
            font-size: 1.8rem;
            margin-bottom: 10px;
            color: #fff;
        }
        .status {
            font-size: 1.1rem;
            margin-bottom: 30px;
            padding: 8px 20px;
            background: #16213e;
            border-radius: 20px;
            border: 1px solid #0f3460;
        }
        .status-value {
            font-weight: bold;
            text-transform: uppercase;
        }
        .status-value.stopped { color: #888; }
        .status-value.forward { color: #4ade80; }
        .status-value.reverse { color: #f97316; }
        .controls {
            display: flex;
            gap: 15px;
            flex-wrap: wrap;
            justify-content: center;
        }
        button {
            font-size: 1.1rem;
            font-weight: 600;
            padding: 15px 40px;
            border: none;
            border-radius: 8px;
            cursor: pointer;
            transition: transform 0.1s, box-shadow 0.1s;
            min-width: 140px;
        }
        button:hover {
            transform: translateY(-2px);
            box-shadow: 0 4px 12px rgba(0,0,0,0.3);
        }
        button:active {
            transform: translateY(0);
        }
        button:disabled {
            opacity: 0.5;
            cursor: not-allowed;
            transform: none;
        }
        .btn-forward {
            background: #22c55e;
            color: #fff;
        }
        .btn-stop {
            background: #64748b;
            color: #fff;
        }
        .btn-reverse {
            background: #ea580c;
            color: #fff;
        }
        .error {
            margin-top: 20px;
            padding: 10px 20px;
            background: #dc2626;
            border-radius: 8px;
            display: none;
        }
    </style>
</head>
<body>
    <h1>Stepper Motor Control</h1>
    <div class="status">
        Status: <span id="status" class="status-value stopped">STOPPED</span>
    </div>
    <div class="controls">
        <button class="btn-forward" onclick="sendCommand('forward')">Forward</button>
        <button class="btn-stop" onclick="sendCommand('stop')">Stop</button>
        <button class="btn-reverse" onclick="sendCommand('reverse')">Reverse</button>
    </div>
    <div id="error" class="error"></div>
    <script>
        async function sendCommand(action) {
            const buttons = document.querySelectorAll('button');
            buttons.forEach(b => b.disabled = true);

            try {
                const response = await fetch('/' + action, { method: 'POST' });
                if (!response.ok) throw new Error('Request failed');
                const data = await response.json();
                updateStatus(data.state);
                hideError();
            } catch (e) {
                showError('Failed to send command: ' + e.message);
            } finally {
                buttons.forEach(b => b.disabled = false);
            }
        }

        function updateStatus(state) {
            const el = document.getElementById('status');
            el.textContent = state.toUpperCase();
            el.className = 'status-value ' + state.toLowerCase();
        }

        function showError(msg) {
            const el = document.getElementById('error');
            el.textContent = msg;
            el.style.display = 'block';
        }

        function hideError() {
            document.getElementById('error').style.display = 'none';
        }

        async function pollStatus() {
            try {
                const response = await fetch('/status');
                if (response.ok) {
                    const data = await response.json();
                    updateStatus(data.state);
                }
            } catch (e) {
                // Ignore polling errors
            }
        }

        // Poll status every 2 seconds
        setInterval(pollStatus, 2000);
        // Initial status fetch
        pollStatus();
    </script>
</body>
</html>
"""


class MotorRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler for motor control endpoints."""

    # Class-level reference to motor (set by MotorServer)
    motor: StepperMotor | None = None

    def log_message(self, format: str, *args) -> None:
        """Override to provide cleaner logging."""
        print(f"[{self.log_date_time_string()}] {args[0]}")

    def _send_json(self, data: dict, status: int = 200) -> None:
        """Send a JSON response."""
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html: str, status: int = 200) -> None:
        """Send an HTML response."""
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _get_state_name(self) -> str:
        """Get the current motor state as a string."""
        if self.motor is None:
            return "stopped"
        return self.motor.state.name.lower()

    def do_GET(self) -> None:
        """Handle GET requests."""
        if self.path == "/":
            self._send_html(HTML_PAGE)
        elif self.path == "/status":
            self._send_json({"state": self._get_state_name()})
        else:
            self._send_json({"error": "Not found"}, 404)

    def do_POST(self) -> None:
        """Handle POST requests."""
        if self.motor is None:
            self._send_json({"error": "Motor not initialized"}, 500)
            return

        if self.path == "/forward":
            self.motor.forward()
            self._send_json({"state": self._get_state_name()})
        elif self.path == "/reverse":
            self.motor.reverse()
            self._send_json({"state": self._get_state_name()})
        elif self.path == "/stop":
            self.motor.stop()
            self._send_json({"state": self._get_state_name()})
        else:
            self._send_json({"error": "Not found"}, 404)


def find_keyboard_device() -> str | None:
    """
    Find the USB keyboard input device.

    Returns:
        Path to the keyboard event device (e.g., /dev/input/event0), or None.
    """
    input_dir = Path("/dev/input")
    by_id_dir = input_dir / "by-id"

    # Method 1: Look for keyboard in /dev/input/by-id
    if by_id_dir.exists():
        for link in by_id_dir.iterdir():
            if "kbd" in link.name.lower() or "keyboard" in link.name.lower():
                target = link.resolve()
                if target.exists():
                    print(f"Found keyboard: {link.name} -> {target}")
                    return str(target)

    # Method 2: Check /sys/class/input for keyboard devices
    sys_input = Path("/sys/class/input")
    if sys_input.exists():
        for event_dir in sorted(sys_input.iterdir()):
            if not event_dir.name.startswith("event"):
                continue
            name_file = event_dir / "device" / "name"
            if name_file.exists():
                name = name_file.read_text().strip().lower()
                # Look for keyboard-like devices
                if "keyboard" in name or "kbd" in name:
                    device_path = input_dir / event_dir.name
                    if device_path.exists():
                        print(f"Found keyboard: {name} at {device_path}")
                        return str(device_path)

    # Method 3: Fallback - try common event devices
    for i in range(10):
        device_path = input_dir / f"event{i}"
        if device_path.exists():
            # Check if it looks like a keyboard by reading its capabilities
            caps_file = Path(f"/sys/class/input/event{i}/device/capabilities/key")
            if caps_file.exists():
                caps = caps_file.read_text().strip()
                # Keyboards have lots of key capabilities
                if len(caps) > 10:
                    print(f"Found likely keyboard at {device_path}")
                    return str(device_path)

    return None


class KeyboardListener:
    """
    Listens for USB keyboard input to control the motor.

    Reads directly from /dev/input/eventX to capture physical keyboard.

    Space bar toggles motor on/off.
    'f' starts forward, 'r' starts reverse, 's' stops.
    'q' quits the application.
    """

    # Input event struct format
    # On 64-bit: struct timeval (16 bytes) + type (2) + code (2) + value (4) = 24 bytes
    # On 32-bit: struct timeval (8 bytes) + type (2) + code (2) + value (4) = 16 bytes
    EVENT_FORMAT_64 = "llHHI"  # long, long, ushort, ushort, uint
    EVENT_FORMAT_32 = "iiHHI"  # int, int, ushort, ushort, uint
    EVENT_SIZE_64 = struct.calcsize(EVENT_FORMAT_64)
    EVENT_SIZE_32 = struct.calcsize(EVENT_FORMAT_32)

    def __init__(self, motor: StepperMotor, on_quit: callable = None, device: str = None):
        self.motor = motor
        self.on_quit = on_quit
        self.device_path = device
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._fd: int | None = None

        # Detect event size based on architecture
        import platform
        self._is_64bit = platform.machine() in ("x86_64", "aarch64", "arm64")
        self._event_format = self.EVENT_FORMAT_64 if self._is_64bit else self.EVENT_FORMAT_32
        self._event_size = self.EVENT_SIZE_64 if self._is_64bit else self.EVENT_SIZE_32

    def _handle_key(self, code: int) -> bool:
        """
        Handle a key press event.

        Returns True if should quit.
        """
        if code == KEY_SPACE:
            if self.motor.state == MotorState.STOPPED:
                self.motor.forward()
                print("[FORWARD]")
            else:
                self.motor.stop()
                print("[STOPPED]")
        elif code == KEY_F:
            self.motor.forward()
            print("[FORWARD]")
        elif code == KEY_R:
            self.motor.reverse()
            print("[REVERSE]")
        elif code == KEY_S:
            self.motor.stop()
            print("[STOPPED]")
        elif code == KEY_T:
            self.motor.stop()
            print("[TESTING]")
            self.motor.test_steps(count=200, delay=0.005)
            print("[STOPPED]")
        elif code == KEY_Q:
            print("[QUIT]")
            return True
        return False

    def _listener_loop(self):
        """Main loop for keyboard listening."""
        # Find keyboard device if not specified
        if not self.device_path:
            self.device_path = find_keyboard_device()

        if not self.device_path:
            print("Warning: No USB keyboard found. Keyboard control disabled.")
            return

        print(f"Opening keyboard device: {self.device_path}")
        print("Keyboard controls: SPACE=toggle, F=forward, R=reverse, S=stop, T=test, Q=quit")

        try:
            self._fd = os.open(self.device_path, os.O_RDONLY | os.O_NONBLOCK)
        except PermissionError:
            print(f"Error: Cannot open {self.device_path}. Run with sudo or add user to 'input' group.")
            return
        except OSError as e:
            print(f"Error opening keyboard: {e}")
            return

        try:
            while not self._stop_event.is_set():
                # Wait for input with timeout
                ready, _, _ = select.select([self._fd], [], [], 0.1)
                if not ready:
                    continue

                try:
                    data = os.read(self._fd, self._event_size)
                except BlockingIOError:
                    continue

                if len(data) < self._event_size:
                    continue

                # Parse the input event
                event = struct.unpack(self._event_format, data)
                # event = (tv_sec, tv_usec, type, code, value)
                ev_type = event[2]
                ev_code = event[3]
                ev_value = event[4]

                # Only handle key press events (not release or repeat)
                if ev_type == EV_KEY and ev_value == KEY_PRESS:
                    if self._handle_key(ev_code):
                        if self.on_quit:
                            self.on_quit()
                        break
        finally:
            if self._fd is not None:
                os.close(self._fd)
                self._fd = None

    def start(self):
        """Start the keyboard listener in a background thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._listener_loop, daemon=True)
        self._thread.start()

    def stop(self):
        """Stop the keyboard listener."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)


class MotorServer:
    """
    Web server for stepper motor control.

    Manages the HTTP server and motor lifecycle.

    Example:
        server = MotorServer(host="0.0.0.0", port=8080)
        server.run()  # Blocks until Ctrl+C
    """

    # Class-level keyboard device path (set from command line)
    _keyboard_device: str | None = None

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 8080,
        step_pin: int = 17,
        dir_pin: int = 27,
        enable_pin: int = 22,
        step_delay: float = 0.003,
    ):
        """
        Initialize the motor server.

        Args:
            host: Host address to bind to.
            port: Port number to listen on.
            step_pin: BCM pin number for STEP signal.
            dir_pin: BCM pin number for DIR signal.
            enable_pin: BCM pin number for ENABLE signal.
            step_delay: Delay between steps in seconds.
        """
        self.host = host
        self.port = port
        self.motor = StepperMotor(
            step_pin=step_pin,
            dir_pin=dir_pin,
            enable_pin=enable_pin,
            step_delay=step_delay,
        )
        self._server: HTTPServer | None = None
        self._keyboard: KeyboardListener | None = None

    def run(self) -> None:
        """
        Start the server and run until interrupted.

        Handles SIGINT (Ctrl+C) for graceful shutdown.
        """
        self._shutting_down = False

        # Set up signal handler for graceful shutdown
        def signal_handler(signum, frame):
            if self._shutting_down:
                return
            print("\nShutting down...")
            # Spawn thread to call shutdown (avoids deadlock)
            threading.Thread(target=self._trigger_shutdown, daemon=True).start()

        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)

        # Start motor control system
        print("Initializing motor...")
        self.motor.start()

        # Set motor reference on handler class
        MotorRequestHandler.motor = self.motor

        # Start keyboard listener
        self._keyboard = KeyboardListener(
            self.motor,
            on_quit=self._trigger_shutdown,
            device=self._keyboard_device
        )
        self._keyboard.start()

        # Create and start HTTP server
        self._server = HTTPServer((self.host, self.port), MotorRequestHandler)
        print(f"Server running at http://{self.host}:{self.port}")
        print("Press Ctrl+C to stop")

        try:
            self._server.serve_forever()
        except KeyboardInterrupt:
            pass

        # Clean up after serve_forever exits
        self._cleanup()

    def _trigger_shutdown(self) -> None:
        """Trigger server shutdown (can be called from any thread)."""
        if self._shutting_down:
            return
        self._shutting_down = True

        # Stop the HTTP server (this will cause serve_forever to return)
        if self._server:
            self._server.shutdown()

    def _cleanup(self) -> None:
        """Clean up all resources."""
        self._shutting_down = True

        if self._keyboard:
            self._keyboard.stop()
            self._keyboard = None

        if self._server:
            self._server.server_close()
            self._server = None

        print("Cleaning up motor...")
        self.motor.cleanup()
        print("Shutdown complete")


def run(
    host: str = "0.0.0.0",
    port: int = 8080,
    step_pin: int = 17,
    dir_pin: int = 27,
    enable_pin: int = 22,
    step_delay: float = 0.003,
) -> None:
    """
    Convenience function to start the motor control server.

    Args:
        host: Host address to bind to.
        port: Port number to listen on.
        step_pin: BCM pin number for STEP signal.
        dir_pin: BCM pin number for DIR signal.
        enable_pin: BCM pin number for ENABLE signal.
        step_delay: Delay between steps in seconds.
    """
    server = MotorServer(
        host=host,
        port=port,
        step_pin=step_pin,
        dir_pin=dir_pin,
        enable_pin=enable_pin,
        step_delay=step_delay,
    )
    server.run()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Stepper Motor Web Control Server")
    parser.add_argument("--host", default="0.0.0.0", help="Host address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8080, help="Port number (default: 8080)")
    parser.add_argument("--step-pin", type=int, default=17, help="STEP pin BCM number (default: 17)")
    parser.add_argument("--dir-pin", type=int, default=27, help="DIR pin BCM number (default: 27)")
    parser.add_argument("--enable-pin", type=int, default=22, help="ENABLE pin BCM number (default: 22)")
    parser.add_argument("--step-delay", type=float, default=0.003, help="Step delay in seconds (default: 0.003)")
    parser.add_argument("--keyboard", type=str, default=None,
                        help="Keyboard device path (e.g., /dev/input/event0). Auto-detected if not specified.")

    args = parser.parse_args()

    # Store keyboard device for MotorServer to use
    MotorServer._keyboard_device = args.keyboard

    run(
        host=args.host,
        port=args.port,
        step_pin=args.step_pin,
        dir_pin=args.dir_pin,
        enable_pin=args.enable_pin,
        step_delay=args.step_delay,
    )
