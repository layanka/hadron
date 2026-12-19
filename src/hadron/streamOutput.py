import io
import threading
from collections.abc import Buffer


# Class to handle streaming output
class StreamingOutput(io.BufferedIOBase):
    def __init__(self) -> None:
        self.frame: bytes | None = None
        self.condition = threading.Condition()
        self.buffer_size = 65536  # 64KB buffer

    def write(self, buf: Buffer, /) -> int:
        frame = bytes(buf)
        with self.condition:
            self.frame = frame[: self.buffer_size]  # Limite la taille du buffer
            self.condition.notify_all()
        return len(frame)
