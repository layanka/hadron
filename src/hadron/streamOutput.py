import io
import threading
from collections.abc import Buffer


# Class to handle streaming output
class StreamingOutput(io.BufferedIOBase):
    def __init__(self) -> None:
        self.frame: bytes | None = None
        self.condition = threading.Condition()

    def write(self, buf: Buffer, /) -> int:
        frame = bytes(buf)
        with self.condition:
            self.frame = frame
            self.condition.notify_all()
        return len(frame)
