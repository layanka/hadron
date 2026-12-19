"""Faux matériel : les modules du Raspberry Pi sont remplacés avant l'import du code du robot."""

import sys
from unittest.mock import MagicMock

import pytest

HARDWARE_MODULES = (
    "adafruit_crickit",
    "libcamera",
    "picamera2",
    "picamera2.encoders",
    "picamera2.outputs",
)
for name in HARDWARE_MODULES:
    sys.modules[name] = MagicMock(name=name)


@pytest.fixture
def crickit():
    """La carte moteur : le moteur 1 est à droite, le moteur 2 à gauche, monté à l'envers."""
    board = sys.modules["adafruit_crickit"].crickit
    board.dc_motor_1.throttle = 0
    board.dc_motor_2.throttle = 0
    return board
