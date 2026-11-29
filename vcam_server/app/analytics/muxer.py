"""AnalyticsMuxer: adds the ONVIF metadata track to a camera stream.

FFmpeg cannot packetize ONVIF metadata, and an NVR expects video + metadata in ONE RTSP session.
So for every stream whose profile has a MetadataConfiguration we:
  1. read  camNNN/<key>    from MediaMTX (RTSP/TCP, video RTP passed through untouched),
  2. publish camNNN/<key>_ai to MediaMTX with the same video track(s) + a `vnd.onvif.metadata` track.
GetStreamUri returns the `_ai` path for those profiles. Reconnects by itself when FFmpeg restarts.
"""
import asyncio
import logging
import time
from typing import TYPE_CHECKING

from app.analytics.rtp_meta import CLOCK_RATE, PAYLOAD_TYPE, MetadataPacketizer
from app.analytics.rtsp import RtspClient, control_url, media_control, split_sdp

if TYPE_CHECKING:
    from app.runtime.camera_runtime import CameraRuntime

logger = logging.getLogger("vcam.analytics")
BACKOFF = [1, 2, 3, 5]
SR_INTERVAL_S = 2.0


def build_announce_sdp(src_medias: list[list[str]], name: str) -> tuple[str, int]:
    """Session SDP for the `_ai` path: source media sections (controls renumbered) + metadata track."""
    lines = ["v=0", "o=- 0 0 IN IP4 127.0.0.1", f"s={name}", "c=IN IP4 0.0.0.0", "t=0 0"]
    for i, media in enumerate(src_medias):
        lines.append(media[0])
        lines += [ln for ln in media[1:] if not ln.startswith(("a=control:", "c="))]
        lines.append(f"a=control:trackID={i}")
    n = len(src_medias)
    lines += [f"m=application 0 RTP/AVP {PAYLOAD_TYPE}", f"a=rtpmap:{PAYLOAD_TYPE} vnd.onvif.metadata/{CLOCK_RATE}",
              f"a=control:trackID={n}"]
    return "\r\n".join(lines) + "\r\n", n


class AnalyticsMuxer:
    def __init__(self, rt: "CameraRuntime", stream_key: str):
        self.rt = rt
        self.key = stream_key
        self.task: asyncio.Task | None = None
        self.status = "stopped"
        self.last_error: str | None = None
        self.connected_since: float | None = None
        self.video_packets = 0
        self.meta_packets = 0
        self._clients: list[RtspClient] = []

    @property
    def path(self) -> str:
        return f"{self.rt.path_prefix}/{self.key}_ai"

    def start(self) -> None:
        if self.task is None:
            self.task = asyncio.ensure_future(self._run())

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass
            self.task = None
        self._close()
        self.status = "stopped"

    def _close(self) -> None:
        for c in self._clients:
            c.close()
        self._clients.clear()

    def info(self) -> dict:
        return {"path": self.path, "status": self.status, "error": self.last_error, "video_packets": self.video_packets,
                "meta_packets": self.meta_packets, "since": self.connected_since}

    async def _run(self) -> None:
        failures = 0
        while True:
            try:
                self.status = "connecting"
                await self._session()
                failures = 0
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # source not up yet, FFmpeg restarted, MediaMTX restarted...
                failures += 1
                self.last_error = str(exc) or exc.__class__.__name__
                if failures in (1, 10) or failures % 60 == 0:
                    logger.info("[%s] metadata muxer %s: %s (retrying)", self.rt.name, self.path, self.last_error)
            finally:
                self._close()
                self.connected_since = None
            self.status = "retrying"
            await asyncio.sleep(BACKOFF[min(failures, len(BACKOFF) - 1)])

    async def _session(self) -> None:
        base = self.rt.manager.mediamtx.publish_base()
        prefix = self.rt.path_prefix

        src = RtspClient(f"{base}/{prefix}/{self.key}")
        self._clients.append(src)
        await src.connect()
        r = await src.request("DESCRIBE", src.url, {"Accept": "application/sdp"})
        content_base = r.headers.get("content-base", src.url + "/")
        _, medias = split_sdp(r.body.decode("utf-8", "replace"))
        if not medias:
            raise RuntimeError("source has no tracks")
        for i, m in enumerate(medias):
            await src.request("SETUP", control_url(content_base, media_control(m), i),
                              {"Transport": f"RTP/AVP/TCP;unicast;interleaved={2 * i}-{2 * i + 1}"})

        pub = RtspClient(f"{base}/{self.path}")
        self._clients.append(pub)
        await pub.connect()
        sdp, meta_index = build_announce_sdp(medias, f"{self.rt.name} {self.key} + ONVIF metadata")
        await pub.request("ANNOUNCE", pub.url, {"Content-Type": "application/sdp"}, sdp.encode())
        for i in range(meta_index + 1):
            await pub.request("SETUP", f"{pub.url}/trackID={i}",
                              {"Transport": f"RTP/AVP/TCP;unicast;interleaved={2 * i}-{2 * i + 1};mode=record"})
        await pub.request("RECORD", pub.url, {"Range": "npt=0.000-"})
        await src.request("PLAY", src.url, {"Range": "npt=0.000-"})

        self.status = "streaming"
        self.last_error = None
        self.connected_since = time.time()
        self.rt.log(f"metadata stream up: rtsp .../{self.path}")
        meta_ch = 2 * meta_index
        queue = self.rt.analytics.add_reader()
        packetizer = MetadataPacketizer()
        tasks = [
            asyncio.ensure_future(self._relay(src, pub, meta_ch)),
            asyncio.ensure_future(self._send_metadata(queue, packetizer, pub, meta_ch)),
            asyncio.ensure_future(self._drain(pub)),
        ]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                exc = t.exception()
                if exc:
                    raise exc
            raise RuntimeError("stream ended")
        finally:
            for t in tasks:
                t.cancel()
            self.rt.analytics.remove_reader(queue)

    async def _relay(self, src: RtspClient, pub: RtspClient, meta_ch: int) -> None:
        """Video RTP/RTCP from the source session to the `_ai` session, byte for byte."""
        while True:
            item = await src.read_item()
            if isinstance(item, tuple):
                ch, data = item
                if ch < meta_ch:
                    pub.write_frame(ch, data)
                    if ch % 2 == 0:
                        self.video_packets += 1
                    await pub.drain_if_needed()

    async def _send_metadata(self, queue: asyncio.Queue, packetizer: MetadataPacketizer, pub: RtspClient, ch: int) -> None:
        last_sr = 0.0
        while True:
            try:
                doc = await asyncio.wait_for(queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                doc = None
            if doc is not None:
                for pkt in packetizer.packetize(doc):
                    pub.write_frame(ch, pkt)
                    self.meta_packets += 1
            now = time.monotonic()
            if now - last_sr >= SR_INTERVAL_S and packetizer.packets:
                pub.write_frame(ch + 1, packetizer.sender_report())
                last_sr = now
            await pub.drain_if_needed()

    @staticmethod
    async def _drain(pub: RtspClient) -> None:
        """Read (and ignore) what the server sends on the publish session (RTCP receiver reports)."""
        while True:
            await pub.read_item()
