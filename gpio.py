"""
GPIO Control Layer using sysfs interface.

Provides low-level GPIO access for Raspberry Pi without external dependencies.
"""

import os
from pathlib import Path

GPIO_SYSFS_PATH = Path("/sys/class/gpio")


def find_gpio_base() -> int:
    """
    Find the GPIO base number for the BCM2711 controller (Raspberry Pi 4).

    Returns:
        The GPIO base number (typically 512 on Pi 4, 0 on older Pis).

    Raises:
        RuntimeError: If no GPIO controller is found.
    """
    gpio_path = Path("/sys/bus/gpio/devices")

    if not gpio_path.exists():
        # Fallback for older kernel/sysfs layout
        return 0

    for chip_dir in gpio_path.iterdir():
        label_file = chip_dir / "label"
        base_file = chip_dir / "base"

        if label_file.exists() and base_file.exists():
            label = label_file.read_text().strip()
            # BCM2711 is the GPIO controller on Raspberry Pi 4
            # BCM2835 is used on older Pis
            if "bcm2711" in label.lower() or "bcm2835" in label.lower():
                return int(base_file.read_text().strip())

    # Default fallback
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
        export_path.write_text(str(pin))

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
