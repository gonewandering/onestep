"""
Web Server for Stepper Motor Control.

Provides HTTP endpoints and an HTML interface for controlling the motor.
"""

import json
import select
import signal
import sys
import termios
import threading
import tty
from http.server import HTTPServer, BaseHTTPRequestHandler

from .motor import StepperMotor, MotorState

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


class KeyboardListener:
    """
    Listens for keyboard input to control the motor.

    Space bar toggles motor on/off.
    'f' starts forward, 'r' starts reverse, 's' stops.
    'q' quits the application.
    """

    def __init__(self, motor: StepperMotor, on_quit: callable = None):
        self.motor = motor
        self.on_quit = on_quit
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._old_settings = None

    def _setup_terminal(self):
        """Set terminal to raw mode for single keypress reading."""
        if sys.stdin.isatty():
            self._old_settings = termios.tcgetattr(sys.stdin)
            tty.setcbreak(sys.stdin.fileno())

    def _restore_terminal(self):
        """Restore terminal to original settings."""
        if self._old_settings is not None:
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self._old_settings)
            self._old_settings = None

    def _read_key(self) -> str | None:
        """Read a single keypress, non-blocking."""
        if not sys.stdin.isatty():
            return None
        # Use select to check if input is available (100ms timeout)
        ready, _, _ = select.select([sys.stdin], [], [], 0.1)
        if ready:
            return sys.stdin.read(1)
        return None

    def _listener_loop(self):
        """Main loop for keyboard listening."""
        try:
            self._setup_terminal()
            print("\nKeyboard controls: SPACE=toggle, F=forward, R=reverse, S=stop, T=test, Q=quit")

            while not self._stop_event.is_set():
                key = self._read_key()
                if key is None:
                    continue

                key = key.lower()

                if key == ' ':
                    # Toggle: if running, stop; if stopped, start forward
                    if self.motor.state == MotorState.STOPPED:
                        self.motor.forward()
                        print("\r[FORWARD]  ", end="", flush=True)
                    else:
                        self.motor.stop()
                        print("\r[STOPPED]  ", end="", flush=True)
                elif key == 'f':
                    self.motor.forward()
                    print("\r[FORWARD]  ", end="", flush=True)
                elif key == 'r':
                    self.motor.reverse()
                    print("\r[REVERSE]  ", end="", flush=True)
                elif key == 's':
                    self.motor.stop()
                    print("\r[STOPPED]  ", end="", flush=True)
                elif key == 't':
                    # Stop continuous mode and run test steps
                    self.motor.stop()
                    print("\r[TESTING]  ")
                    self.motor.test_steps(count=200, delay=0.005)
                    print("[STOPPED]  ", end="", flush=True)
                elif key == 'q':
                    print("\r[QUIT]     ")
                    if self.on_quit:
                        self.on_quit()
                    break
        finally:
            self._restore_terminal()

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
        self._restore_terminal()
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

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 8080,
        step_pin: int = 18,
        dir_pin: int = 23,
        enable_pin: int = 24,
        step_delay: float = 0.001,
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
        # Set up signal handler for graceful shutdown
        def signal_handler(signum, frame):
            print("\nShutting down...")
            self.shutdown()
            sys.exit(0)

        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)

        # Start motor control system
        print("Initializing motor...")
        self.motor.start()

        # Set motor reference on handler class
        MotorRequestHandler.motor = self.motor

        # Start keyboard listener
        self._keyboard = KeyboardListener(self.motor, on_quit=lambda: self.shutdown())
        self._keyboard.start()

        # Create and start HTTP server
        self._server = HTTPServer((self.host, self.port), MotorRequestHandler)
        print(f"Server running at http://{self.host}:{self.port}")
        print("Press Ctrl+C to stop")

        try:
            self._server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        """Shut down the server and clean up resources."""
        if self._keyboard:
            self._keyboard.stop()
            self._keyboard = None

        if self._server:
            self._server.shutdown()
            self._server = None

        print("Cleaning up motor...")
        self.motor.cleanup()
        print("Shutdown complete")


def run(
    host: str = "0.0.0.0",
    port: int = 8080,
    step_pin: int = 18,
    dir_pin: int = 23,
    enable_pin: int = 24,
    step_delay: float = 0.001,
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
    parser.add_argument("--step-pin", type=int, default=18, help="STEP pin BCM number (default: 18)")
    parser.add_argument("--dir-pin", type=int, default=23, help="DIR pin BCM number (default: 23)")
    parser.add_argument("--enable-pin", type=int, default=24, help="ENABLE pin BCM number (default: 24)")
    parser.add_argument("--step-delay", type=float, default=0.001, help="Step delay in seconds (default: 0.001)")

    args = parser.parse_args()

    run(
        host=args.host,
        port=args.port,
        step_pin=args.step_pin,
        dir_pin=args.dir_pin,
        enable_pin=args.enable_pin,
        step_delay=args.step_delay,
    )
