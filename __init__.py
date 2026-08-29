"""
Stepper Motor Web Control Library

A Python library that exposes a web interface to control a stepper motor
attached to a Raspberry Pi via an A4988 driver.

Uses only Python standard library modules.
"""

from .gpio import GPIOPin, export_gpio, unexport_gpio, write_gpio, find_gpio_base
from .motor import StepperMotor, MotorState
from .server import MotorServer, run

__all__ = [
    "GPIOPin",
    "export_gpio",
    "unexport_gpio",
    "write_gpio",
    "find_gpio_base",
    "StepperMotor",
    "MotorState",
    "MotorServer",
    "run",
]

__version__ = "0.1.0"
