"""AnalyticsEngine: one per camera. Ticks the scene + rule engine at the metadata rate and feeds
metadata readers (RTP muxers), the Manager UI and the on-video box overlay."""
import asyncio
import logging
import random
import time
from collections import deque
from typing import TYPE_CHECKING

from app.analytics.metadata import frame_xml
from app.analytics.rules import RuleEngine
from app.analytics.scene import Scene
from app.system import hub
from utilities.common import iso_z

if TYPE_CHECKING:
    from app.runtime.camera_runtime import CameraRuntime

logger = logging.getLogger("vcam.analytics")

WS_INTERVAL_S = 0.2  # live boxes to the Manager UI: 5 fps max
WATCH_TTL_S = 15.0
SAMPLE_EVERY_S = 1.0  # keep one metadata document per second for the UI viewer when nobody streams


class AnalyticsEngine:
    def __init__(self, rt: "CameraRuntime"):
        self.rt = rt
        self.scene: Scene | None = None
        self.rules = RuleEngine(rt)
        self.task: asyncio.Task | None = None
        self.readers: set[asyncio.Queue] = set()  # metadata documents (bytes) for RTP muxers
        self.recent: deque[tuple[str, str]] = deque(maxlen=20)  # (utc, xml)
        self.recent_events: deque[dict] = deque(maxlen=50)
        self._pending_events: list = []
        self._watch_until = 0.0
        self._last_ws = 0.0
        self._last_sample = 0.0
        self._prev_visible: set[int] = set()
        self._jitter = random.Random()
        self.frames = 0
        self.bytes = 0
        self.muxers: dict[str, "object"] = {}
        self.draw = None  # BoxOverlay, set by the stream worker in encode mode

    # ---- lifecycle -------------------------------------------------------------------------------
    @property
    def active(self) -> bool:
        return self.rt.state.analytics.enabled

    def start(self) -> None:
        if not self.active or self.task:
            return
        self.scene = Scene(self.rt.state.analytics.scenario.seed)
        self.rules.reset()
        self._prev_visible = set()
        self.task = asyncio.ensure_future(self._loop())
        self.sync_muxers()
        self.rt.log("analytics started")

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass
            self.task = None
            self.rt.log("analytics stopped")
        await self._stop_muxers()
        self.rules.stop()
        self.scene = None

    async def reconfigure(self, before) -> None:
        """Called after the analytics section changed (Manager API or ONVIF)."""
        an = self.rt.state.analytics
        self.rt.broker.refresh_analytics()
        if not an.enabled:
            await self.stop()
            return
        if self.task is None:
            if self.rt.is_running():
                self.start()
            return
        if before is not None and (before.scenario.seed != an.scenario.seed or before.scenario.key != an.scenario.key):
            if before.scenario.seed != an.scenario.seed:
                self.scene = Scene(an.scenario.seed)
        self.sync_muxers()

    # ---- metadata readers ------------------------------------------------------------------------
    def add_reader(self, maxsize: int = 50) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self.readers.add(q)
        return q

    def remove_reader(self, q: asyncio.Queue) -> None:
        self.readers.discard(q)

    def meta_streams(self) -> set[str]:
        """Stream keys whose profile carries a MetadataConfiguration -> they need an `_ai` path."""
        st = self.rt.state
        if not st.analytics.enabled:
            return set()
        out = set()
        for p in st.profiles:
            if p.meta_token and p.vec_token:
                e = st.encoder(p.vec_token)
                if e and e.enabled:
                    out.add(e.stream_key)
        return out

    def sync_muxers(self) -> None:
        from app.analytics.muxer import AnalyticsMuxer

        want = self.meta_streams() if self.task else set()
        for key in list(self.muxers):
            if key not in want:
                asyncio.ensure_future(self.muxers.pop(key).stop())
        for key in want:
            if key not in self.muxers:
                m = AnalyticsMuxer(self.rt, key)
                self.muxers[key] = m
                m.start()

    async def _stop_muxers(self) -> None:
        for key in list(self.muxers):
            await self.muxers.pop(key).stop()

    # ---- inputs ----------------------------------------------------------------------------------
    def on_event(self, msg) -> None:
        """Every event the camera publishes (also classic motion/IO) can ride in the metadata stream."""
        if self.task and self.rt.state.analytics.metadata.events:
            self._pending_events.append(msg)
            if len(self._pending_events) > 200:
                del self._pending_events[:100]
        if msg.topic.startswith("RuleEngine/") and not msg.topic.startswith("RuleEngine/CellMotionDetector"):
            self.recent_events.appendleft({"utc_time": iso_z(msg.utc_time), "topic": msg.topic, "operation": msg.operation,
                                           "source": dict(msg.source + msg.key), "data": dict(msg.data)})

    def watch(self) -> None:
        self._watch_until = time.monotonic() + WATCH_TTL_S

    def spawn(self, cls: str, path: str, rule: str | None = None, attrs: dict | None = None, waypoints=None, count: int = 1) -> list[int]:
        if self.scene is None:
            raise RuntimeError("Analytics is not running on this camera")
        an = self.rt.state.analytics
        sc = an.scenario
        ids = []
        for _ in range(max(1, min(count, 50))):
            o = self.scene.spawn(cls, path, an, likelihood=(sc.likelihood_min, sc.likelihood_max), speed=sc.speed,
                                 attrs=attrs, rule_token=rule, waypoints=waypoints, with_face=1.0 if attrs and "face" in attrs else 0.0)
            if o:
                ids.append(o.id)
        return ids

    def clear(self) -> None:
        if self.scene:
            self.scene.clear()

    # ---- loop ------------------------------------------------------------------------------------
    async def _loop(self) -> None:
        last = time.monotonic()
        while True:
            md = self.rt.state.analytics.metadata
            period = 1.0 / max(1, md.fps)
            now = time.monotonic()
            dt = min(0.5, now - last)
            last = now
            try:
                self._tick(dt, now)
            except Exception:
                logger.exception("[%s] analytics tick failed", self.rt.name)
            await asyncio.sleep(max(0.0, period - (time.monotonic() - now)))

    def _tick(self, dt: float, now: float) -> None:
        an = self.rt.state.analytics
        scene = self.scene
        if scene is None:
            return
        scene.tick(dt, an)
        objects = list(scene.objects.values())
        self.rules.evaluate(objects, dt)
        faults = self.rt.faults.active
        if "ai_event_storm" in faults:
            self._storm(dt, float(faults["ai_event_storm"].params.get("events_per_s", 50)))

        visible = {o.id for o in objects if o.visible}
        ended = sorted(self._prev_visible - visible)
        self._prev_visible = visible
        events, self._pending_events = self._pending_events, []

        watched = now < self._watch_until
        need_doc = bool(self.readers) or now - self._last_sample >= SAMPLE_EVERY_S
        if need_doc:
            ptz = None
            if an.metadata.ptz_status and self.rt.state.capabilities.has_ptz:
                ptz = (self.rt.ptz.pan, self.rt.ptz.tilt, self.rt.ptz.zoom)
            utc = self.rt.clock.now()
            if "ai_metadata_skew" in faults:
                from datetime import timedelta

                utc += timedelta(seconds=float(faults["ai_metadata_skew"].params.get("offset_s", 5)))
            xml = frame_xml(utc, objects, an.metadata, an.va_name, ended, events, ptz, self._jitter)
            data = xml.encode("utf-8")
            if "ai_metadata_malformed" in faults and self._jitter.random() * 100 < float(faults["ai_metadata_malformed"].params.get("percent", 20)):
                data = data[: len(data) // 2]  # truncated document: invalid XML
            if "ai_metadata_gap" in faults:
                data = b""
            if now - self._last_sample >= SAMPLE_EVERY_S:
                self._last_sample = now
                self.recent.appendleft((iso_z(utc), xml))
            for q in list(self.readers) if data else []:
                if q.full():
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                q.put_nowait(data)
            if self.readers:
                self.frames += 1
                self.bytes += len(data)

        if self.draw is not None:
            self.draw.update([o for o in objects if o.visible])

        if watched and now - self._last_ws >= WS_INTERVAL_S:
            self._last_ws = now
            hub.publish("analytics.frame", self.live())

    def _storm(self, dt: float, rate: float) -> None:
        from app.analytics.catalog import rule_source

        rule = next((r for r in self.rt.state.analytics.rules if r.type == "line"), None)
        token = rule.token if rule else "StormRule"
        self._storm_acc = getattr(self, "_storm_acc", 0.0) + rate * dt
        while self._storm_acc >= 1:
            self._storm_acc -= 1
            oid = self._jitter.randint(100000, 999999)
            self.rt.broker.publish("ai_line", rule_source(self.rt.state, token), [("ObjectId", str(oid)), ("ClassTypes", "Human")], "fault")

    # ---- info ------------------------------------------------------------------------------------
    def live(self) -> dict:
        objs = list(self.scene.objects.values()) if self.scene else []
        return {
            "camera_id": self.rt.camera_id,
            "running": self.task is not None,
            "objects": [
                {"id": o.id, "cls": o.cls, "box": [round(v, 4) for v in o.box()], "likelihood": round(o.likelihood, 2),
                 "visible": o.visible, "ghost": o.ghost, "parent": o.parent, "attrs": o.attrs}
                for o in objs
            ],
            "counters": self.rules.counters(),
            "last_event": dict(self.rules.last_event),
            "readers": len(self.readers),
            "muxers": {k: m.info() for k, m in self.muxers.items()},
            "frames": self.frames,
            "bytes": self.bytes,
        }
