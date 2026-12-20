"""Tests du serveur web : routes, WebSocket, flux vidéo et cycle de vie de la caméra."""

import threading
import time
from unittest.mock import MagicMock

import app as server
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def robot(monkeypatch):
    """Un robot qui note les commandes reçues."""

    class Recorder:
        _dummy = False

        def __init__(self):
            self.calls = []

        def __getattr__(self, name):
            return lambda *args: self.calls.append((name, *args))

    recorder = Recorder()
    monkeypatch.setattr(server, "robot", recorder)
    return recorder


@pytest.fixture
def client(robot):
    with TestClient(server.app) as test_client:
        yield test_client


def test_the_page_and_its_stylesheet_are_served(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "Contrôle Hadron" in page.text
    assert client.get("/static/styles.css").status_code == 200


def reply(socket):
    """La prochaine réponse à une commande, sans les états envoyés entre-temps."""
    while "status" not in (message := socket.receive_json()):
        pass
    return message


def send(socket, command):
    """Envoie une commande, et attend que le serveur l'ait traitée."""
    socket.send_json({"command": command})
    return reply(socket)


@pytest.mark.parametrize("direction", ["forward", "backward", "left", "right"])
def test_a_direction_command_moves_the_robot(client, robot, direction):
    with client.websocket_connect("/ws") as socket:
        send(socket, direction)
        assert robot.calls == [(direction, 0.5)]


def test_the_stop_command_stops_the_robot(client, robot):
    with client.websocket_connect("/ws") as socket:
        send(socket, "stop")
        assert robot.calls == [("stop",)]


def test_an_unknown_command_never_reaches_the_robot(client, robot):
    with client.websocket_connect("/ws") as socket:
        send(socket, "explode")
        assert robot.calls == []


@pytest.mark.parametrize("command", ["forward", "steer"])
def test_a_moving_robot_stops_when_its_driver_goes_silent(client, robot, monkeypatch, command):
    monkeypatch.setattr(server, "SILENCE_LIMIT", 0.05)
    with client.websocket_connect("/ws") as socket:
        send(socket, command)
        time.sleep(0.2)
        assert [name for name, *_ in robot.calls] == [command, "stop"]


def test_the_silence_of_an_idle_page_leaves_the_robot_to_others(client, robot, monkeypatch):
    monkeypatch.setattr(server, "SILENCE_LIMIT", 0.05)
    with client.websocket_connect("/ws") as socket:
        send(socket, "stop")
        time.sleep(0.2)
        send(socket, "forward")
        assert robot.calls == [("stop",), ("forward", 0.5)]


def test_websocket_commands_drive_the_robot(client, robot):
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"command": "steer", "speed": 0.4, "direction": -1})
        assert reply(socket)["status"] == "ok"
        socket.send_json({"command": "forward", "value": 0.2})
        assert reply(socket) == {"status": "ok", "command": "forward", "value": 0.2}
    assert robot.calls[:2] == [("steer", 0.4, -1), ("forward", 0.2)]


def test_an_idle_page_keeps_hearing_about_the_robot(client, robot, monkeypatch):
    monkeypatch.setattr(server, "STATE_PERIOD", 0.01)
    with client.websocket_connect("/ws") as socket:
        assert socket.receive_json() == {"motors": True, "controller": False}
        monkeypatch.setattr(server, "joystick_connected", True)
        robot._dummy = True
        while (state := socket.receive_json())["motors"]:
            pass
        assert state == {"motors": False, "controller": True}


def test_an_unreadable_command_stops_the_robot(client, robot, monkeypatch, capsys):
    stopped = threading.Event()
    monkeypatch.setattr(robot, "stop", stopped.set, raising=False)
    with client.websocket_connect("/ws") as socket:
        send(socket, "forward")
        socket.send_text("pas du JSON")
        assert stopped.wait(timeout=2)
    assert "WebSocket error" in capsys.readouterr().out


def test_the_robot_stops_when_the_websocket_drops(client, robot):
    with client.websocket_connect("/ws") as socket:
        socket.receive_json()
    assert robot.calls == [("stop",)]


@pytest.fixture
def camera(monkeypatch):
    """Une caméra neuve, que le serveur ouvrira en créant Picamera2()."""
    fake = MagicMock()
    monkeypatch.setattr(server, "Picamera2", lambda: fake)
    monkeypatch.setattr(server, "camera_manager", server.CameraManager())
    return fake


def test_the_camera_follows_the_life_of_the_server(camera):
    with TestClient(server.app):
        camera.start_recording.assert_called_once()
        camera.close.assert_not_called()
    camera.close.assert_called_once()


def test_a_camera_that_fails_to_stop_does_not_block_the_shutdown(camera, capsys):
    camera.stop_recording.side_effect = RuntimeError("caméra débranchée")
    with TestClient(server.app):
        pass
    assert "caméra débranchée" in capsys.readouterr().out


def test_the_video_stream_wraps_each_frame(monkeypatch, camera):
    server.camera_manager.setup_camera()
    output = server.camera_manager.output
    # L'attente du flux devient l'arrivée d'une image : ni thread, ni délai.
    monkeypatch.setattr(output.condition, "wait", lambda timeout: output.write(b"jpeg"))
    chunk = next(server.generate_videostream())
    assert chunk.startswith(b"--frame\r\n")
    assert b"Content-Length: 4\r\n" in chunk
    assert chunk.endswith(b"\r\njpeg\r\n")


def test_a_large_frame_is_kept_whole():
    output = server.StreamingOutput()
    large_frame = bytes(100_000)
    output.write(large_frame)
    assert output.frame == large_frame


def test_an_open_video_stream_ends_with_the_camera(camera):
    server.camera_manager.setup_camera()
    viewer = threading.Thread(target=lambda: list(server.generate_videostream()), daemon=True)
    viewer.start()
    server.camera_manager.cleanup()
    viewer.join(timeout=3)
    assert not viewer.is_alive()


@pytest.fixture
def film(camera, client):
    """La sortie de la caméra : y écrire une image la propose aux pages."""
    return server.camera_manager.output


def test_the_page_receives_each_frame_it_confirms(client, film):
    with client.websocket_connect("/video") as page:
        for frame in (b"une", b"deux", b"trois", b"quatre", b"cinq"):
            film.write(frame)
            assert page.receive_bytes() == frame
            page.send_text("")


def test_a_late_page_skips_to_the_latest_frame(client, film):
    with client.websocket_connect("/video") as page:
        for _ in range(server.FRAMES_IN_FLIGHT):
            film.write(b"vue")
            page.receive_bytes()
        film.write(b"trop vieille")
        film.write(b"actuelle")
        page.send_text("")
        assert page.receive_bytes() == b"actuelle"


def test_waiting_for_a_frame_gives_up_when_the_camera_is_silent():
    output = server.StreamingOutput()
    output.write(b"jpeg")
    assert output.wait_for_frame(seen=0, timeout=0) == (1, b"jpeg")
    assert output.wait_for_frame(seen=1, timeout=0) == (1, None)


SPEED = {"type": 2, "number": 3, "value": 32767}
STEERING = {"type": 2, "number": 2, "value": -32767}
BUTTON = {"type": 1, "number": 0, "value": 1}


class NoMoreConnections(BaseException):
    """Met fin à la boucle de la manette, que rien d'autre n'arrête."""


@pytest.fixture
def controller(monkeypatch):
    """Donne à la manette une suite de connexions : chacune est la liste de ses événements."""

    def connections(*lists):
        remaining = list(lists)

        def read_events():
            if not remaining:
                raise NoMoreConnections
            return iter(remaining.pop(0))

        monkeypatch.setattr(server.joystick, "read_events", read_events)

    monkeypatch.setattr(server, "joystick_speed", 0.0)
    monkeypatch.setattr(server, "joystick_steering", 0.0)
    monkeypatch.setattr(server, "RECONNECT_DELAY", 0)
    server.stopping.clear()
    return connections


def test_joystick_axes_set_speed_and_steering(controller, robot):
    controller([SPEED, STEERING])
    server.follow_joystick()
    assert robot.calls[:2] == [("steer", 1.0, 0.0), ("steer", 1.0, -1.0)]


def test_the_controller_is_reported_while_it_is_there(controller, robot):
    seen = []

    def events():
        yield SPEED
        seen.append(server.joystick_connected)

    controller(events())
    server.follow_joystick()
    assert seen == [True]
    assert not server.joystick_connected


def test_the_robot_stops_when_the_controller_disappears(controller, robot):
    controller([SPEED])
    server.follow_joystick()
    assert robot.calls == [("steer", 1.0, 0.0), ("stop",)]
    assert server.joystick_speed == 0.0


def test_a_missing_controller_leaves_the_robot_to_the_page(controller, robot):
    controller([])
    server.follow_joystick()
    assert robot.calls == []


def test_a_button_does_not_drive_the_robot(controller, robot):
    controller([BUTTON])
    server.follow_joystick()
    assert robot.calls == [("stop",)]  # la manette disparaît à la fin de ses événements


def test_a_controller_that_comes_back_drives_again(controller, robot):
    controller([], [SPEED], [], [STEERING])
    with pytest.raises(NoMoreConnections):
        server.joystick_control()
    assert robot.calls == [("steer", 1.0, 0.0), ("stop",), ("steer", 0.0, -1.0), ("stop",)]


def test_a_motor_error_does_not_disable_the_controller(controller, robot, monkeypatch, capsys):
    def failing_once(*args):
        monkeypatch.setattr(robot, "steer", lambda *a: robot.calls.append(("steer", *a)))
        raise OSError("carte moteur muette")

    monkeypatch.setattr(robot, "steer", failing_once, raising=False)
    controller([SPEED], [SPEED])
    with pytest.raises(NoMoreConnections):
        server.joystick_control()
    assert robot.calls == [("stop",), ("steer", 1.0, 0.0), ("stop",)]
    assert "carte moteur muette" in capsys.readouterr().out


def test_the_robot_stops_with_the_server(controller, robot):
    controller([SPEED])
    with TestClient(server.app):
        assert robot.calls == []
    assert robot.calls == [("stop",)]
    server.joystick_control()  # la manette ne relance pas le robot
    assert robot.calls == [("stop",)]


def test_a_held_stick_is_ignored_once_the_server_stops(controller, robot):
    def held_stick():
        yield SPEED
        server.stopping.set()
        yield SPEED

    controller(held_stick())
    server.joystick_control()
    assert robot.calls == [("steer", 1.0, 0.0), ("stop",)]


def test_the_final_stop_waits_for_a_command_in_progress(controller, robot, monkeypatch):
    closing = threading.Thread(target=server.halt)

    def slow_steer(*args):
        closing.start()
        closing.join(timeout=0.2)  # le serveur se ferme pendant la commande
        robot.calls.append(("steer", *args))

    monkeypatch.setattr(robot, "steer", slow_steer, raising=False)
    controller([SPEED])
    server.follow_joystick()
    closing.join()
    assert robot.calls[0] == ("steer", 1.0, 0.0)
    assert robot.calls[-1] == ("stop",)


def test_the_camera_is_released_even_if_the_motors_fail(camera, robot, monkeypatch):
    def failing_stop():
        raise OSError("carte moteur muette")

    monkeypatch.setattr(robot, "stop", failing_stop, raising=False)
    with pytest.raises(OSError, match="carte moteur muette"), TestClient(server.app):
        pass
    camera.close.assert_called_once()
