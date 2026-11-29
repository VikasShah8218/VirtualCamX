"""RTP packetization for ONVIF metadata (`vnd.onvif.metadata`, 90 kHz clock).

ONVIF Streaming spec: one XML document per access unit, split over as many RTP packets as
needed, marker bit set on the last packet of the document.
"""
import random
import struct
import time

PAYLOAD_TYPE = 107
CLOCK_RATE = 90000
MAX_PAYLOAD = 1200  # stays under typical MTU even with interleaved/TCP headers
NTP_EPOCH_OFFSET = 2208988800  # 1900 -> 1970

SDP_MEDIA = (
    "m=application 0 RTP/AVP {pt}\r\n"
    "a=rtpmap:{pt} vnd.onvif.metadata/{clock}\r\n"
)


class MetadataPacketizer:
    def __init__(self, payload_type: int = PAYLOAD_TYPE):
        self.pt = payload_type
        self.ssrc = random.getrandbits(32)
        self.seq = random.getrandbits(16)
        self._ts_base = random.getrandbits(32)
        self._t0 = time.monotonic()
        self.packets = 0
        self.octets = 0

    def timestamp(self, now: float | None = None) -> int:
        now = time.monotonic() if now is None else now
        return (self._ts_base + int((now - self._t0) * CLOCK_RATE)) & 0xFFFFFFFF

    def packetize(self, doc: bytes, now: float | None = None) -> list[bytes]:
        ts = self.timestamp(now)
        chunks = [doc[i:i + MAX_PAYLOAD] for i in range(0, len(doc), MAX_PAYLOAD)] or [b""]
        out = []
        for i, chunk in enumerate(chunks):
            marker = 0x80 if i == len(chunks) - 1 else 0
            header = struct.pack("!BBHII", 0x80, marker | self.pt, self.seq, ts, self.ssrc)
            self.seq = (self.seq + 1) & 0xFFFF
            out.append(header + chunk)
            self.packets += 1
            self.octets += len(chunk)
        return out

    def sender_report(self, now_wall: float | None = None, now_mono: float | None = None) -> bytes:
        """RTCP SR: maps our RTP clock to wall-clock time so NVRs can align boxes with video."""
        wall = time.time() if now_wall is None else now_wall
        ntp = wall + NTP_EPOCH_OFFSET
        sec = int(ntp)
        frac = int((ntp - sec) * (1 << 32)) & 0xFFFFFFFF
        return struct.pack("!BBHIIIIII", 0x80, 200, 6, self.ssrc, sec & 0xFFFFFFFF, frac, self.timestamp(now_mono),
                           self.packets & 0xFFFFFFFF, self.octets & 0xFFFFFFFF)


def depacketize(packets: list[bytes]) -> list[bytes]:
    """Reassemble documents from RTP packets (used by tests and tools/metadata_probe.py)."""
    docs, buf = [], b""
    for p in packets:
        cc = p[0] & 0x0F
        ext = p[0] & 0x10
        off = 12 + 4 * cc
        if ext:
            ext_len = struct.unpack("!H", p[off + 2:off + 4])[0]
            off += 4 + 4 * ext_len
        buf += p[off:]
        if p[1] & 0x80:
            docs.append(buf)
            buf = b""
    return docs
