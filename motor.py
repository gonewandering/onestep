"""
Stepper Motor Control with threading support.

Provides continuous motor operation with thread-safe start/stop commands.
"""

import threading
import time
from enum import Enum, auto

from .gpio import GPIOPin, find_gpio_base


class MotorState(Enum):
    """Motor state enumeration."""

    STOPPED = auto()
    FORWARD = auto()
    REVERSE = auto()


class StepperMotor:
    """
    Stepper motor controller for A4988 driver.

    Uses a background thread for continuous stepping, with thread-safe
    control methods for starting, stopping, and changing direction.

    The A4988 driver uses:
    - STEP pin: Pulse to advance one step
    - DIR pin: HIGH = forward, LOW = reverse
    - ENABLE pin: LOW = enabled, HIGH = disabled

    Example:
        motor = StepperMotor(step_pin=18, dir_pin=23, enable_pin=24)
        motor.start()
        try:
            motor.forward()
            time.sleep(5)
            motor.reverse()
            time.sleep(5)
            motor.stop()
        finally:
            motor.cleanup()
    """

    def __init__(
        self,
        step_pin: int = 17,
        dir_pin: int = 27,
        enable_pin: int = 22,
        step_delay: float = 0.003,
        gpio_base: int | None = None,
    ):
        """
        Initialize the stepper motor controller.

        Args:
            step_pin: BCM pin number for STEP signal.
            dir_pin: BCM pin number for DIR signal.
            enable_pin: BCM pin number for ENABLE signal.
            step_delay: Delay between steps in seconds (controls speed).
            gpio_base: GPIO base offset. If None, auto-detected.
        """
        self.step_pin = step_pin
        self.dir_pin = dir_pin
        self.enable_pin = enable_pin
        self.step_delay = step_delay
        self.gpio_base = gpio_base if gpio_base is not None else find_gpio_base()

        # Thread synchronization
        self._state = MotorState.STOPPED
        self._state_lock = threading.Lock()
        self._run_event = threading.Event()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        # GPIO pins (initialized in start())
        self._step_gpio: GPIOPin | None = None
        self._dir_gpio: GPIOPin | None = None
        self._enable_gpio: GPIOPin | None = None
        self._pins_initialized = False

    @property
    def state(self) -> MotorState:
        """Get the current motor state (thread-safe)."""
        with self._state_lock:
            return self._state

    def _set_state(self, state: MotorState) -> None:
        """Set the motor state (thread-safe)."""
        with self._state_lock:
            self._state = state

    def _init_pins(self) -> None:
        """Initialize GPIO pins."""
        if self._pins_initialized:
            return

        print(f"GPIO base: {self.gpio_base}")
        print(f"Pins: STEP={self.step_pin} ({self.gpio_base + self.step_pin}), "
              f"DIR={self.dir_pin} ({self.gpio_base + self.dir_pin}), "
              f"ENABLE={self.enable_pin} ({self.gpio_base + self.enable_pin})")

        self._step_gpio = GPIOPin(self.step_pin, "out", self.gpio_base)
        self._dir_gpio = GPIOPin(self.dir_pin, "out", self.gpio_base)
        self._enable_gpio = GPIOPin(self.enable_pin, "out", self.gpio_base)

        # Export all pins
        self._step_gpio.__enter__()
        self._dir_gpio.__enter__()
        self._enable_gpio.__enter__()

        # Enable the motor driver (ENABLE is active LOW on A4988)
        self._enable_gpio.low()

        # Initialize STEP pin low
        self._step_gpio.low()

        self._pins_initialized = True

    def _cleanup_pins(self) -> None:
        """Clean up GPIO pins."""
        if not self._pins_initialized:
            return

        # Disable the motor driver
        if self._enable_gpio:
            self._enable_gpio.high()
            self._enable_gpio.__exit__(None, None, None)

        if self._step_gpio:
            self._step_gpio.__exit__(None, None, None)

        if self._dir_gpio:
            self._dir_gpio.__exit__(None, None, None)

        self._pins_initialized = False

    def _motor_loop(self) -> None:
        """
        Background thread loop for continuous motor stepping.

        Waits on _run_event when stopped, steps continuously when running.
        Exits when _stop_event is set.
        """
        while not self._stop_event.is_set():
            # Wait for run signal or stop signal
            self._run_event.wait(timeout=0.1)

            if self._stop_event.is_set():
                break

            if not self._run_event.is_set():
                continue

            # Perform one step
            if self._step_gpio:
                self._step_gpio.high()
                time.sleep(self.step_delay / 2)
                self._step_gpio.low()
                time.sleep(self.step_delay / 2)

    def start(self) -> None:
        """
        Start the motor control system.

        Initializes GPIO pins and starts the background stepping thread.
        The motor remains stopped until forward() or reverse() is called.
        """
        if self._thread is not None and self._thread.is_alive():
            return

        self._init_pins()
        self._stop_event.clear()
        self._run_event.clear()
        self._set_state(MotorState.STOPPED)

        self._thread = threading.Thread(target=self._motor_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop the motor (but keep the control system running)."""
        self._run_event.clear()
        self._set_state(MotorState.STOPPED)

    def forward(self) -> None:
        """
        Start or continue motor in forward direction.

        If motor is running in reverse, stops briefly before changing direction.
        """
        if self.state == MotorState.REVERSE:
            self._run_event.clear()
            time.sleep(self.step_delay * 2)  # Brief pause for direction change

        if self._dir_gpio:
            self._dir_gpio.high()

        self._set_state(MotorState.FORWARD)
        self._run_event.set()

    def reverse(self) -> None:
        """
        Start or continue motor in reverse direction.

        If motor is running forward, stops briefly before changing direction.
        """
        if self.state == MotorState.FORWARD:
            self._run_event.clear()
            time.sleep(self.step_delay * 2)  # Brief pause for direction change

        if self._dir_gpio:
            self._dir_gpio.low()

        self._set_state(MotorState.REVERSE)
        self._run_event.set()

    def cleanup(self) -> None:
        """
        Shut down the motor control system.

        Stops the motor, terminates the background thread, and releases GPIO pins.
        """
        # Signal thread to stop
        self._run_event.clear()
        self._stop_event.set()

        # Wait for thread to finish
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)

        # Clean up GPIO
        self._cleanup_pins()
        self._set_state(MotorState.STOPPED)

    def test_steps(self, count: int = 200, delay: float = 0.005) -> None:
        """
        Perform a test sequence of steps to verify GPIO is working.

        This bypasses the threading and directly pulses the STEP pin.

        Args:
            count: Number of steps to perform.
            delay: Delay between steps in seconds.
        """
        from pathlib import Path

        if not self._pins_initialized:
            self._init_pins()

        # Verify GPIO files exist and show their paths
        step_sysfs = self.gpio_base + self.step_pin
        value_path = Path(f"/sys/class/gpio/gpio{step_sysfs}/value")
        print(f"STEP pin value file: {value_path}")
        print(f"  Exists: {value_path.exists()}")

        if value_path.exists():
            current = value_path.read_text().strip()
            print(f"  Current value: {current}")

        print(f"Testing {count} steps with {delay}s delay...")

        # Set direction forward
        if self._dir_gpio:
            self._dir_gpio.high()

        # Perform steps directly (not via thread)
        for i in range(count):
            if self._step_gpio:
                self._step_gpio.high()
                time.sleep(delay / 2)
                self._step_gpio.low()
                time.sleep(delay / 2)

            if (i + 1) % 50 == 0:
                print(f"  Step {i + 1}/{count}")

        print("Test complete.")

    def __enter__(self) -> "StepperMotor":
        """Context manager entry - starts the motor control system."""
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Context manager exit - cleans up resources."""
        self.cleanup()
