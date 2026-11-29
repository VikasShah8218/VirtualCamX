"""Draw the simulated objects on the video (encode mode), so the boxes an NVR draws from the
metadata sit on something visible in the picture.

FFmpeg has a fixed pool of `drawbox@aiN` filters (hidden off-frame); every analytics tick we move
them over ZMQ (`drawbox` options are runtime commands). Only changed values are sent.
"""
import asyncio

from app.analytics.geometry import to_pixels

POOL_SIZE = 8
HIDDEN = {"x": "-100", "y": "-100", "w": "1", "h": "1"}
CLASS_COLOR = {"Human": "lime@0.9", "Vehicle": "orange@0.9", "Face": "cyan@0.9", "Bike": "yellow@0.9", "Animal": "magenta@0.9"}
GHOST_COLOR = "gray@0.7"


def filter_chain(n: int, height: int) -> list[str]:
    t = max(2, height // 270)
    return [f"drawbox@ai{i}=x=-100:y=-100:w=1:h=1:color=lime@0.9:t={t}" for i in range(n)]


class BoxOverlay:
    def __init__(self, zmq, width: int, height: int, size: int = POOL_SIZE):
        self.zmq = zmq
        self.w, self.h = width, height
        self.size = size
        self.slots: dict[int, int] = {}  # object id -> slot
        self.sent: list[dict] = [dict(HIDDEN, color="") for _ in range(size)]
        self._busy = False

    def _want(self, objects) -> list[dict]:
        alive = {o.id: o for o in objects}
        self.slots = {oid: s for oid, s in self.slots.items() if oid in alive}
        free = [s for s in range(self.size) if s not in self.slots.values()]
        for o in sorted(objects, key=lambda o: o.id):
            if o.id not in self.slots and free:
                self.slots[o.id] = free.pop(0)
        want = [dict(HIDDEN, color=self.sent[i]["color"]) for i in range(self.size)]
        for oid, slot in self.slots.items():
            o = alive[oid]
            l, t, r, b = o.box()
            x1, y1 = to_pixels(l, t, self.w, self.h)
            x2, y2 = to_pixels(r, b, self.w, self.h)
            want[slot] = {"x": str(x1), "y": str(y1), "w": str(max(2, x2 - x1)), "h": str(max(2, y2 - y1)),
                          "color": GHOST_COLOR if o.ghost else CLASS_COLOR.get(o.cls, "white@0.9")}
        return want

    def update(self, objects) -> None:
        if self._busy:  # previous batch still in flight: skip this tick, the next one carries the latest
            return
        want = self._want(objects)
        cmds = []
        for i, (w, s) in enumerate(zip(want, self.sent)):
            for k in ("color", "x", "y", "w", "h"):
                if w[k] != s.get(k) and w[k]:
                    cmds.append(f"drawbox@ai{i} {k} {w[k]}")
        if not cmds:
            return
        self._busy = True

        async def send():
            try:
                if await self.zmq.send(cmds):
                    self.sent = want
            finally:
                self._busy = False

        asyncio.ensure_future(send())
