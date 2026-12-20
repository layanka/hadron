import struct
from collections.abc import Iterator


class JoystickReader:
    def __init__(self, device_path: str = "/dev/input/js0") -> None:
        self.device_path = device_path
        self.EVENT_FORMAT = "IhBB"  # (time, value, type, number)
        self.EVENT_SIZE = struct.calcsize(self.EVENT_FORMAT)
        self.last_report = ""

    def report(self, message: str) -> None:
        """Affiche l'état de la manette quand il change, et non à chaque essai de connexion."""
        if message != self.last_report:
            print(message)
            self.last_report = message

    def read_events(self) -> Iterator[dict[str, int]]:
        """
        Lit les événements du joystick et les retourne sous forme de dictionnaire.
        """
        try:
            with open(self.device_path, "rb") as device:
                self.report(f"Listening for events on {self.device_path}...")
                while True:
                    event = device.read(self.EVENT_SIZE)
                    if not event:
                        break

                    # Décomposer l'événement
                    time, value, event_type, number = struct.unpack(self.EVENT_FORMAT, event)

                    yield {
                        "time": time,
                        "value": value,
                        "type": event_type,
                        "number": number,
                    }
        except FileNotFoundError:
            self.report(f"Device {self.device_path} not found. Waiting for the controller.")
        except PermissionError:
            self.report("Permission denied. Try running the script with sudo.")
        except OSError as e:
            self.report(f"Error accessing {self.device_path}: {e}")
