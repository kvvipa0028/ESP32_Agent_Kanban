from __future__ import annotations

from desk_agent_display.errors import SerialError, UsageError


def open_port(port: str):
    try:
        import serial
    except ImportError as exc:
        raise UsageError("把回放发到串口需要安装 pyserial") from exc
    return PacedSerial(serial.Serial(port, 115200, timeout=0, write_timeout=1))


class PacedSerial:
    """USB CDC 的接收缓冲很小，整帧一次写会被丢掉。"""

    def __init__(self, raw, chunk=16, gap=0.008):
        self.raw = raw
        self.chunk = chunk
        self.gap = gap

    def drain(self) -> None:
        raw = self.raw
        waiting = getattr(raw, "in_waiting", None)
        read = getattr(raw, "read", None)
        if waiting is None or read is None:
            return
        try:
            count = waiting() if callable(waiting) else int(waiting)
            if count > 0:
                read(count)
        except Exception:
            return

    def write(self, data: bytes) -> int:
        import time

        view = bytes(data)
        offset = 0
        while offset < len(view):
            self.drain()
            piece = view[offset : offset + self.chunk]
            self.raw.write(piece)
            self.raw.flush()
            offset += len(piece)
            if offset < len(view):
                time.sleep(self.gap)
        self.drain()
        return len(view)

    def flush(self) -> None:
        self.raw.flush()

    def close(self) -> None:
        self.raw.close()


class SerialLink:
    """只打开调用方给出的端口。不扫描、不猜测、不烧录。"""

    def __init__(self, port: str, opener=None, attempts: int = 3):
        cleaned = "" if port is None else str(port).strip()
        if not cleaned or cleaned.lower() == "auto":
            raise UsageError("必须用 --port 显式指定串口，不会自动选择")
        self.port = cleaned
        self.opener = opener or open_port
        self.attempts = attempts
        self._ser = None

    def send(self, data: bytes) -> None:
        error = None
        for _ in range(self.attempts):
            try:
                if self._ser is None:
                    self._ser = self.opener(self.port)
                self._ser.write(data)
                flush = getattr(self._ser, "flush", None)
                if flush is not None:
                    flush()
                return
            except UsageError:
                raise
            except Exception as exc:
                error = exc
                self._drop()
        raise SerialError("串口发送失败") from error

    def drain(self) -> None:
        ser = self._ser
        if ser is None:
            return
        drain = getattr(ser, "drain", None)
        if not callable(drain):
            return
        try:
            drain()
        except Exception:
            return

    def close(self) -> None:
        self._drop()

    def _drop(self) -> None:
        ser = self._ser
        self._ser = None
        if ser is None:
            return
        closer = getattr(ser, "close", None)
        if closer is None:
            return
        try:
            closer()
        except Exception:
            return
