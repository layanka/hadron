import io
import threading
from collections.abc import Buffer


# Class to handle streaming output
class StreamingOutput(io.BufferedIOBase):
    def __init__(self) -> None:
        self.frame: bytes | None = None
        self.count = 0  # images reçues de la caméra
        self.condition = threading.Condition()

    def write(self, buf: Buffer, /) -> int:
        frame = bytes(buf)
        with self.condition:
            self.frame = frame
            self.count += 1
            self.condition.notify_all()
        return len(frame)

    def wait_for_frame(self, seen: int, timeout: float) -> tuple[int, bytes | None]:
        """Attend une image plus récente que la n° `seen`. Rend son numéro et la dernière image."""
        with self.condition:
            is_new = self.condition.wait_for(lambda: self.count != seen, timeout)
            return self.count, self.frame if is_new else None
