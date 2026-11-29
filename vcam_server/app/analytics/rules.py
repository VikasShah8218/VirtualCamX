"""Rule engine: evaluates the scene every tick and publishes Profile M events through the broker.

Like a real camera, per-object rules (field, loitering) keep a property per ObjectId and send
IsInside/IsLoitering true -> false; line crossing, face and plate recognition are one-shot events;
counters are properties with running totals.
"""
from dataclasses import dataclass, field

from app.analytics.catalog import RULE_TOPIC, RULE_TYPES, rule_source
from app.analytics.geometry import crossing, point_in_polygon
from app.analytics.models import AnalyticsRule
from app.analytics.scene import SimObject

ORIGIN = "analytics"
RECOGNITION_DELAY_S = 0.5  # time in the zone before a face/plate is "read"
REGION_MOTION_HOLD_S = 1.0


@dataclass
class RuleRuntime:
    inside: set[int] = field(default_factory=set)  # field: objects reported inside
    timers: dict[int, float] = field(default_factory=dict)  # loitering: seconds inside; recognition: seconds in zone
    loitering: set[int] = field(default_factory=set)
    recognized: set[int] = field(default_factory=set)
    count_in: int = 0
    count_out: int = 0
    reported: tuple[int, int] = (0, 0)
    since_report: float = 0.0
    region_active: bool = False
    region_idle: float = 0.0


class RuleEngine:
    def __init__(self, rt):
        self.rt = rt
        self.state: dict[str, RuleRuntime] = {}
        self._motion_active = False
        self._motion_idle = 0.0
        self.last_event: dict[str, str] = {}  # rule token -> short text (for the UI)

    def reset(self) -> None:
        self.state.clear()

    def counters(self) -> dict[str, dict]:
        return {tok: {"in": s.count_in, "out": s.count_out, "inside": len(s.inside), "loitering": len(s.loitering)}
                for tok, s in self.state.items()}

    def reset_counter(self, token: str) -> None:
        s = self.state.get(token)
        if s:
            s.count_in = s.count_out = 0
            s.reported = (-1, -1)

    # ---- helpers -----------------------------------------------------------------------------
    @staticmethod
    def _applies(rule: AnalyticsRule, obj: SimObject) -> bool:
        classes = rule.classes or list(RULE_TYPES[rule.type].default_classes)
        return obj.cls in classes and obj.likelihood >= rule.min_likelihood and obj.visible

    def _publish(self, rule: AnalyticsRule, data: list[tuple[str, str]], item_key=()) -> None:
        st = self.rt.state
        msg = self.rt.broker.publish(RULE_TOPIC[rule.type], rule_source(st, rule.token), data, ORIGIN, item_key)
        if msg is not None:
            self.last_event[rule.token] = " ".join(f"{k}={v}" for k, v in data)

    def _end_object(self, rule: AnalyticsRule, rs: RuleRuntime, oid: int) -> None:
        key = RULE_TOPIC[rule.type]
        item = [("ObjectId", str(oid))]
        if rule.type == "field" and oid in rs.inside:
            rs.inside.discard(oid)
            self._publish(rule, [("IsInside", "false")], item)
            self.rt.broker.forget(key, rule_source(self.rt.state, rule.token), item)
        if rule.type == "loitering":
            rs.timers.pop(oid, None)
            if oid in rs.loitering:
                rs.loitering.discard(oid)
                self._publish(rule, [("IsLoitering", "false")], item)
                self.rt.broker.forget(key, rule_source(self.rt.state, rule.token), item)

    # ---- main --------------------------------------------------------------------------------
    def evaluate(self, objects: list[SimObject], dt: float) -> None:
        an = self.rt.state.analytics
        alive = {o.id: o for o in objects}
        for rule in an.rules:
            rs = self.state.setdefault(rule.token, RuleRuntime())
            if not rule.enabled:
                continue
            # objects that left the scene or became hidden end their per-object properties
            for oid in list(rs.inside | set(rs.timers) | rs.loitering):
                if oid not in alive or not alive[oid].visible:
                    self._end_object(rule, rs, oid)
                    rs.timers.pop(oid, None)
            handler = getattr(self, f"_rule_{rule.type}")
            handler(rule, rs, [o for o in objects if self._applies(rule, o)], dt)
        for tok in [t for t in self.state if not an.rule(t)]:
            self.state.pop(tok, None)
        if an.motion_from_objects:
            self._classic_motion(objects, dt)

    def _rule_field(self, rule, rs, objs, dt):
        for o in objs:
            inside = point_in_polygon(o.foot(), rule.polygon)
            item = [("ObjectId", str(o.id))]
            if inside and o.id not in rs.inside:
                rs.inside.add(o.id)
                self._publish(rule, [("IsInside", "true")], item)
            elif not inside and o.id in rs.inside:
                self._end_object(rule, rs, o.id)

    def _crossings(self, rule, objs):
        for o in objs:
            side = crossing(o.prev_pos, o.pos, rule.line)
            if side and (rule.direction == "Any" or (rule.direction == "Left") == (side > 0)):
                yield o, side

    def _rule_line(self, rule, rs, objs, dt):
        for o, _side in self._crossings(rule, objs):
            self._publish(rule, [("ObjectId", str(o.id)), ("ClassTypes", o.cls)])

    def _rule_counting(self, rule, rs, objs, dt):
        for o, side in self._crossings(rule, objs):
            if side > 0:
                rs.count_in += 1
            else:
                rs.count_out += 1
        rs.since_report += dt
        now = (rs.count_in, rs.count_out)
        if now != rs.reported and (rule.report_interval_s <= 0 or rs.since_report >= rule.report_interval_s):
            rs.reported, rs.since_report = now, 0.0
            self._publish(rule, [("Count", str(sum(now))), ("In", str(now[0])), ("Out", str(now[1]))])

    def _rule_loitering(self, rule, rs, objs, dt):
        for o in objs:
            item = [("ObjectId", str(o.id))]
            if point_in_polygon(o.foot(), rule.polygon):
                t = rs.timers[o.id] = rs.timers.get(o.id, 0.0) + dt
                if t >= rule.time_threshold_s and o.id not in rs.loitering:
                    rs.loitering.add(o.id)
                    self._publish(rule, [("IsLoitering", "true")], item)
            elif o.id in rs.timers:
                self._end_object(rule, rs, o.id)

    def _rule_region_motion(self, rule, rs, objs, dt):
        moving = any(o.moving and point_in_polygon(o.foot(), rule.polygon) for o in objs)
        if moving:
            rs.region_idle = 0.0
            if not rs.region_active:
                rs.region_active = True
                self._publish(rule, [("State", "true")])
        elif rs.region_active:
            rs.region_idle += dt
            if rs.region_idle >= REGION_MOTION_HOLD_S:
                rs.region_active = False
                self._publish(rule, [("State", "false")])

    def _in_zone(self, rule, o) -> bool:
        return not rule.polygon or point_in_polygon(o.center(), rule.polygon)

    def _rule_face(self, rule, rs, objs, dt):
        for o in objs:
            if o.id in rs.recognized or not self._in_zone(rule, o):
                continue
            t = rs.timers[o.id] = rs.timers.get(o.id, 0.0) + dt
            if t >= RECOGNITION_DELAY_S:
                rs.recognized.add(o.id)
                a = o.attrs
                self._publish(rule, [("ObjectId", str(o.id)), ("PersonId", a.get("person_id", "")), ("Name", a.get("name", "Unknown")),
                                     ("Likelihood", f"{o.likelihood:.2f}"), ("List", a.get("list", "unknown"))])
        self._trim(rs, objs)

    def _rule_lpr(self, rule, rs, objs, dt):
        for o in objs:
            if o.id in rs.recognized or "plate" not in o.attrs or not self._in_zone(rule, o):
                continue
            t = rs.timers[o.id] = rs.timers.get(o.id, 0.0) + dt
            if t >= RECOGNITION_DELAY_S:
                rs.recognized.add(o.id)
                a = o.attrs
                self._publish(rule, [("ObjectId", str(o.id)), ("PlateNumber", a["plate"]), ("Country", a.get("country", "")),
                                     ("Likelihood", f"{o.likelihood:.2f}"), ("List", a.get("list", "unknown"))])
        self._trim(rs, objs)

    @staticmethod
    def _trim(rs: RuleRuntime, objs) -> None:
        if len(rs.recognized) > 2000:
            alive = {o.id for o in objs}
            rs.recognized &= alive

    def _classic_motion(self, objects, dt) -> None:
        moving = any(o.moving and o.visible and not o.ghost for o in objects)
        if moving:
            self._motion_idle = 0.0
            if not self._motion_active:
                self._motion_active = True
                self.rt.trigger("motion", True, origin=ORIGIN)
        elif self._motion_active:
            self._motion_idle += dt
            if self._motion_idle >= 2.0:
                self._motion_active = False
                self.rt.trigger("motion", False, origin=ORIGIN)

    def stop(self) -> None:
        """Camera/analytics stopping: close open per-object properties quietly."""
        self.state.clear()
        if self._motion_active:
            self._motion_active = False
