"""
GPIO Control Layer using sysfs interface.

Provides low-level GPIO access for Raspberry Pi without external dependencies.
"""

import os
import time
from pathlib import Path

GPIO_SYSFS_PATH = Path("/sys/class/gpio")


def find_gpio_base() -> int:
    """
    Find the GPIO base number for the BCM GPIO controller.

    Returns:
        The GPIO base number (typically 512 on Pi 4/5, 0 on older Pis).

    Raises:
        RuntimeError: If no GPIO controller is found.
    """
    # Method 1: Check /sys/class/gpio for gpiochip directories
    # This is the most reliable method across kernel versions
    for entry in sorted(GPIO_SYSFS_PATH.iterdir()):
        if entry.name.startswith("gpiochip"):
            label_file = entry / "label"
            base_file = entry / "base"
            ngpio_file = entry / "ngpio"

            if base_file.exists():
                try:
                    base = int(base_file.read_text().strip())
                    # Check if this is the main GPIO controller (has ~28+ GPIOs)
                    if ngpio_file.exists():
                        ngpio = int(ngpio_file.read_text().strip())
                        if ngpio >= 28:  # BCM GPIO controllers have 28+ pins
                            return base
                    # Check label for BCM controllers
                    if label_file.exists():
                        label = label_file.read_text().strip().lower()
                        if "bcm" in label or "pinctrl" in label:
                            return base
                except (ValueError, OSError):
                    continue

    # Method 2: Check /sys/bus/gpio/devices (alternative location)
    gpio_bus_path = Path("/sys/bus/gpio/devices")
    if gpio_bus_path.exists():
        for chip_dir in gpio_bus_path.iterdir():
            label_file = chip_dir / "label"
            base_file = chip_dir / "base"

            if label_file.exists() and base_file.exists():
                try:
                    label = label_file.read_text().strip().lower()
                    if "bcm" in label or "pinctrl" in label:
                        return int(base_file.read_text().strip())
                except (ValueError, OSError):
                    continue

    # Method 3: Check for known Pi 4/5 base (512)
    # If gpiochip512 exists, use 512 as base
    if (GPIO_SYSFS_PATH / "gpiochip512").exists():
        return 512

    # Default fallback for older Pis (Pi 1/2/3)
    return 0


def export_gpio(pin: int, direction: str = "out") -> None:
    """
    Export a GPIO pin and set its direction.

    Args:
        pin: The sysfs GPIO pin number (BCM pin + base offset).
        direction: Pin direction, either "in" or "out".

    Raises:
        OSError: If the pin cannot be exported or configured.
    """
    export_path = GPIO_SYSFS_PATH / "export"
    pin_path = GPIO_SYSFS_PATH / f"gpio{pin}"
    direction_path = pin_path / "direction"

    # Export the pin if not already exported
    if not pin_path.exists():
        try:
            export_path.write_text(str(pin))
        except OSError as e:
            # EBUSY (16) means pin is already exported
            # EINVAL (22) means invalid pin number
            if e.errno == 22:
                raise OSError(
                    f"Invalid GPIO pin number {pin}. "
                    f"Check that the GPIO base is correct for your Pi model."
                ) from e
            raise

        # Wait for sysfs to create the gpio directory
        for _ in range(50):  # Wait up to 500ms
            if pin_path.exists():
                break
            time.sleep(0.01)

    # Wait for direction file to be writable
    for _ in range(50):
        if direction_path.exists():
            break
        time.sleep(0.01)

    # Set direction
    direction_path.write_text(direction)


def write_gpio(pin: int, value: int) -> None:
    """
    Write a value to a GPIO pin.

    Args:
        pin: The sysfs GPIO pin number.
        value: 0 for low, 1 for high.
    """
    value_path = GPIO_SYSFS_PATH / f"gpio{pin}" / "value"
    value_path.write_text(str(value))


def read_gpio(pin: int) -> int:
    """
    Read the current value of a GPIO pin.

    Args:
        pin: The sysfs GPIO pin number.

    Returns:
        0 for low, 1 for high.
    """
    value_path = GPIO_SYSFS_PATH / f"gpio{pin}" / "value"
    return int(value_path.read_text().strip())


def unexport_gpio(pin: int) -> None:
    """
    Unexport a GPIO pin, releasing it back to the system.

    Args:
        pin: The sysfs GPIO pin number.
    """
    unexport_path = GPIO_SYSFS_PATH / "unexport"
    pin_path = GPIO_SYSFS_PATH / f"gpio{pin}"

    if pin_path.exists():
        unexport_path.write_text(str(pin))


class GPIOPin:
    """
    Context manager for GPIO pin lifecycle management.

    Automatically exports the pin on entry and unexports on exit.

    Example:
        with GPIOPin(18, direction="out") as pin:
            pin.write(1)
            time.sleep(0.5)
            pin.write(0)
    """

    def __init__(self, bcm_pin: int, direction: str = "out", base: int | None = None):
        """
        Initialize a GPIO pin.

        Args:
            bcm_pin: The BCM GPIO pin number (e.g., 18 for GPIO18).
            direction: Pin direction, either "in" or "out".
            base: GPIO base offset. If None, auto-detected.
        """
        self.bcm_pin = bcm_pin
        self.direction = direction
        self.base = base if base is not None else find_gpio_base()
        self.sysfs_pin = self.base + bcm_pin
        self._exported = False

    def __enter__(self) -> "GPIOPin":
        """Export and configure the pin."""
        export_gpio(self.sysfs_pin, self.direction)
        self._exported = True
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Unexport the pin."""
        if self._exported:
            try:
                unexport_gpio(self.sysfs_pin)
            except OSError:
                pass  # Best effort cleanup
            self._exported = False

    def write(self, value: int) -> None:
        """
        Write a value to the pin.

        Args:
            value: 0 for low, 1 for high.
        """
        write_gpio(self.sysfs_pin, value)

    def read(self) -> int:
        """
        Read the current pin value.

        Returns:
            0 for low, 1 for high.
        """
        return read_gpio(self.sysfs_pin)

    def high(self) -> None:
        """Set the pin high."""
        self.write(1)

    def low(self) -> None:
        """Set the pin low."""
        self.write(0)
