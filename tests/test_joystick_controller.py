"""Tests de la lecture du joystick, sur un fichier qui imite /dev/input/js0."""

import struct

from joystickController import JoystickReader


def test_events_are_decoded_in_order(tmp_path):
    device = tmp_path / "js0"
    device.write_bytes(struct.pack("IhBB", 10, -32767, 2, 3) + struct.pack("IhBB", 20, 1, 1, 0))
    assert list(JoystickReader(str(device)).read_events()) == [
        {"time": 10, "value": -32767, "type": 2, "number": 3},
        {"time": 20, "value": 1, "type": 1, "number": 0},
    ]


def test_a_missing_controller_is_reported_not_raised(tmp_path, capsys):
    assert list(JoystickReader(str(tmp_path / "absent")).read_events()) == []
    assert "not found" in capsys.readouterr().out


def test_a_controller_still_missing_is_reported_once(tmp_path, capsys):
    reader = JoystickReader(str(tmp_path / "absent"))
    for _ in range(3):
        list(reader.read_events())
    assert capsys.readouterr().out.count("not found") == 1


def test_an_unreadable_device_is_reported_not_raised(tmp_path, capsys):
    assert list(JoystickReader(str(tmp_path)).read_events()) == []
    assert "Error accessing" in capsys.readouterr().out
