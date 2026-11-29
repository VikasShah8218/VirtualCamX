"""Minimal RTSP/1.0 client over TCP (interleaved RTP) - just enough to read a stream from MediaMTX
and to publish one back (ANNOUNCE/SETUP/RECORD). Basic auth only (MediaMTX allows it locally)."""
import asyncio
import base64
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

USER_AGENT = "VirtualCamX-analytics/1.0"


class RtspError(Exception):
    pass


@dataclass
class RtspResponse:
    status: int
    reason: str
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""


class RtspClient:
    def __init__(self, url: str, timeout: float = 10.0):
        parts = urlsplit(url)
        self.host = parts.hostname or "127.0.0.1"
        self.port = parts.port or 554
        netloc = f"{self.host}:{self.port}"
        self.url = urlunsplit((parts.scheme, netloc, parts.path, parts.query, ""))  # no credentials in request URLs
        self._auth = None
        if parts.username is not None:
            cred = f"{parts.username}:{parts.password or ''}".encode()
            self._auth = "Basic " + base64.b64encode(cred).decode()
        self.timeout = timeout
        self.cseq = 0
        self.session: str | None = None
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None

    async def connect(self) -> None:
        self.reader, self.writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), self.timeout)

    def close(self) -> None:
        if self.writer is not None:
            self.writer.close()
            self.writer = None

    # ---- requests ----------------------------------------------------------------------------
    async def request(self, method: str, url: str, headers: dict | None = None, body: bytes = b"") -> RtspResponse:
        assert self.writer and self.reader
        self.cseq += 1
        lines = [f"{method} {url} RTSP/1.0", f"CSeq: {self.cseq}", f"User-Agent: {USER_AGENT}"]
        if self._auth:
            lines.append(f"Authorization: {self._auth}")
        if self.session:
            lines.append(f"Session: {self.session}")
        for k, v in (headers or {}).items():
            lines.append(f"{k}: {v}")
        if body:
            lines.append(f"Content-Length: {len(body)}")
        self.writer.write(("\r\n".join(lines) + "\r\n\r\n").encode() + body)
        await self.writer.drain()
        while True:
            item = await asyncio.wait_for(self.read_item(), self.timeout)
            if isinstance(item, RtspResponse):
                if item.status >= 300:
                    raise RtspError(f"{method} {url} -> {item.status} {item.reason}")
                sess = item.headers.get("session")
                if sess:
                    self.session = sess.split(";", 1)[0].strip()
                return item

    # ---- reading -----------------------------------------------------------------------------
    async def read_item(self) -> RtspResponse | tuple[int, bytes]:
        """Next thing on the wire: an interleaved frame (channel, data) or an RTSP message."""
        assert self.reader
        first = await self.reader.readexactly(1)
        if first == b"$":
            hdr = await self.reader.readexactly(3)
            size = int.from_bytes(hdr[1:3], "big")
            return hdr[0], await self.reader.readexactly(size)
        line = first + await self.reader.readline()
        start = line.decode("latin-1").strip()
        headers: dict[str, str] = {}
        while True:
            h = (await self.reader.readline()).decode("latin-1")
            if h in ("\r\n", "\n", ""):
                break
            k, _, v = h.partition(":")
            headers[k.strip().lower()] = v.strip()
        body = b""
        n = int(headers.get("content-length", "0") or 0)
        if n:
            body = await self.reader.readexactly(n)
        status, reason = 0, start
        if start.startswith("RTSP/"):
            parts = start.split(" ", 2)
            status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
            reason = parts[2] if len(parts) > 2 else ""
        return RtspResponse(status, reason, headers, body)

    def write_frame(self, channel: int, data: bytes) -> None:
        assert self.writer
        self.writer.write(b"$" + bytes([channel]) + len(data).to_bytes(2, "big") + data)

    async def drain_if_needed(self, limit: int = 256 * 1024) -> None:
        if self.writer and self.writer.transport.get_write_buffer_size() > limit:
            await self.writer.drain()


# ---- SDP -----------------------------------------------------------------------------------------

def split_sdp(sdp: str) -> tuple[list[str], list[list[str]]]:
    """-> (session lines, [media section lines...])"""
    session: list[str] = []
    medias: list[list[str]] = []
    for line in sdp.replace("\r\n", "\n").split("\n"):
        if not line:
            continue
        if line.startswith("m="):
            medias.append([line])
        elif medias:
            medias[-1].append(line)
        else:
            session.append(line)
    return session, medias


def media_control(media: list[str]) -> str | None:
    for line in media:
        if line.startswith("a=control:"):
            return line[len("a=control:"):].strip()
    return None


def control_url(base: str, control: str | None, index: int) -> str:
    if not control or control == "*":
        return base
    if control.startswith("rtsp://"):
        return control
    return base.rstrip("/") + "/" + control.lstrip("/")
