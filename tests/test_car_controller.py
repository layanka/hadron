"""Tests du pilotage des moteurs. Le moteur gauche est monté à l'envers : son signe est inversé."""

import pytest
from carController import RobotCar


@pytest.fixture
def car():
    return RobotCar(stop_at_exit=False)


def throttles(crickit) -> tuple[float, float]:
    """Les consignes (gauche, droite) telles que la carte les reçoit."""
    return crickit.dc_motor_2.throttle, crickit.dc_motor_1.throttle


@pytest.mark.parametrize(
    ("move", "expected"),
    [
        ("forward", (-0.5, 0.5)),
        ("backward", (0.5, -0.5)),
        ("left", (0, 0.5)),
        ("right", (-0.5, 0)),
    ],
)
def test_each_move_drives_both_motors(car, crickit, move, expected):
    getattr(car, move)(0.5)
    assert throttles(crickit) == expected


@pytest.mark.parametrize("move", ["forward", "backward", "left", "right"])
def test_a_timed_move_ends_with_a_stop(car, crickit, move):
    getattr(car, move)(0.5, seconds=0)
    assert throttles(crickit) == (0, 0)


def test_speed_never_exceeds_what_the_motors_accept(car, crickit):
    car.forward(5)
    assert throttles(crickit) == (-1, 1)


def test_trim_compensates_for_uneven_motors(crickit):
    RobotCar(left_trim=0.25, stop_at_exit=False).forward(0.5)
    assert throttles(crickit) == (-0.75, 0.5)


def test_steering_splits_the_direction_between_the_motors(car, crickit):
    car.steer(0.5, 0.5)
    assert throttles(crickit) == (-0.75, 0.25)


@pytest.mark.parametrize(
    ("speed", "direction", "expected"),
    [
        (1, 0.5, (-1, 0.5)),
        (1, 1, (-1, 0)),
        (1, -1, (0, 1)),
        (-1, 1, (0, -1)),
        (-1, -1, (1, 0)),
    ],
)
def test_steering_at_full_speed_turns_as_much_on_both_sides(
    car, crickit, speed, direction, expected
):
    car.steer(speed, direction)
    assert throttles(crickit) == expected
