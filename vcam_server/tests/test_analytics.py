"""Analytics (Profile M simulation): geometry, rule engine, metadata XML, RTP, ONVIF rule round trip."""
from datetime import datetime, timezone

from lxml import etree

from app.analytics.geometry import crossing, point_in_polygon
from app.analytics.metadata import frame_xml
from app.analytics.models import AnalyticsRule, AnalyticsState, MetadataSettings, default_analytics
from app.analytics.muxer import build_announce_sdp
from app.analytics.rtp_meta import MAX_PAYLOAD, MetadataPacketizer, depacketize
from app.analytics.rules import RuleEngine
from app.analytics.scene import Scene, SimObject
from app.cameras.state import CameraState
from app.onvif.handlers.analytics_common import parse_rule, rule_xml

TT = "{http://www.onvif.org/ver10/schema}"
SQUARE = [(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)]


class FakeBroker:
    def __init__(self):
        self.sent = []

    def publish(self, key, source, data, origin="x", item_key=()):
        self.sent.append((key, dict(source)["Rule"], dict(data), dict(item_key)))
        return object()

    def forget(self, *a, **kw):
        pass


class FakeRt:
    def __init__(self, rules):
        self.state = CameraState(analytics=AnalyticsState(enabled=True, rules=rules, motion_from_objects=False))
        self.broker = FakeBroker()

    def trigger(self, *a, **kw):
        pass


def obj(oid, path, cls="Human"):
    return SimObject(id=oid, cls=cls, waypoints=path, pauses=[0] * len(path), speed=1.0, likelihood=0.9)


def run(engine, objects, steps=40, dt=0.1):
    for _ in range(steps):
        for o in objects:
            o.step(dt)
        engine.evaluate([o for o in objects if not o.done], dt)


def test_point_in_polygon_and_crossing():
    assert point_in_polygon((0, 0), SQUARE)
    assert not point_in_polygon((0.9, 0), SQUARE)
    line = [(-1, 0), (1, 0)]
    assert crossing((0, -0.1), (0, 0.1), line) == 1  # moving up crosses to the left of a left->right line
    assert crossing((0, 0.1), (0, -0.1), line) == -1
    assert crossing((0, 0.1), (0, 0.2), line) == 0


def test_field_rule_inside_then_outside():
    rt = FakeRt([AnalyticsRule(token="Z", type="field", polygon=SQUARE)])
    eng = RuleEngine(rt)
    run(eng, [obj(1, [(-1.2, 0.0), (1.2, 0.0)])], steps=30)
    seq = [(d["IsInside"], k["ObjectId"]) for key, _, d, k in rt.broker.sent if key == "ai_field"]
    assert seq == [("true", "1"), ("false", "1")]


def test_line_direction_filter_and_counting():
    line = [(-1, 0), (1, 0)]
    rt = FakeRt([AnalyticsRule(token="L", type="line", line=line, direction="Left"),
                 AnalyticsRule(token="C", type="counting", line=line)])
    eng = RuleEngine(rt)
    up, down = obj(1, [(0, -0.5), (0, 0.5)]), obj(2, [(0.2, 0.5), (0.2, -0.5)])
    run(eng, [up, down], steps=15)
    crossed = [d["ObjectId"] for key, _, d, _ in rt.broker.sent if key == "ai_line"]
    assert crossed == ["1"]  # only the object crossing to the left side
    counts = [d for key, _, d, _ in rt.broker.sent if key == "ai_count"]
    assert counts[-1] == {"Count": "2", "In": "1", "Out": "1"}


def test_loitering_needs_time_threshold():
    rule = AnalyticsRule(token="Lo", type="loitering", polygon=SQUARE, time_threshold_s=2)
    rt = FakeRt([rule])
    eng = RuleEngine(rt)
    o = SimObject(id=5, cls="Human", waypoints=[(0, 0), (0, 0)], pauses=[5, 0], speed=1, likelihood=0.9)
    run(eng, [o], steps=15)  # 1.5 s: not yet
    assert not [s for s in rt.broker.sent if s[0] == "ai_loiter"]
    run(eng, [o], steps=10)  # 2.5 s
    assert [s[2] for s in rt.broker.sent if s[0] == "ai_loiter"] == [{"IsLoitering": "true"}]


def test_class_filter_and_min_likelihood():
    rt = FakeRt([AnalyticsRule(token="Z", type="field", polygon=SQUARE, classes=["Vehicle"], min_likelihood=0.95)])
    eng = RuleEngine(rt)
    run(eng, [obj(1, [(-1.2, 0), (1.2, 0)]), obj(2, [(-1.2, 0.1), (1.2, 0.1)], "Vehicle")], steps=30)
    assert rt.broker.sent == []  # human filtered by class, vehicle by likelihood (0.9 < 0.95)


def test_scene_is_deterministic_for_a_seed():
    an = default_analytics()

    def snapshot(seed):
        s = Scene(seed)
        for _ in range(300):
            s.tick(0.1, an)
        return sorted((o.id, o.cls, round(o.pos[0], 3)) for o in s.objects.values())

    assert snapshot(7) == snapshot(7)


def test_metadata_xml_is_valid_onvif_shape():
    o = obj(17, [(0, -0.5), (0, 0.5)], "Vehicle")
    o.attrs = {"type": "Car", "plate": "MH12AB1234", "country": "IN"}
    xml = frame_xml(datetime(2026, 1, 1, tzinfo=timezone.utc), [o], MetadataSettings(), "VideoAnalyticsConfig_1", [3], [], None, None)
    root = etree.fromstring(xml.encode())
    frame = root.find(f"{TT}VideoAnalytics/{TT}Frame")
    assert frame.get("UtcTime") == "2026-01-01T00:00:00.000Z"
    box = frame.find(f".//{TT}BoundingBox")
    assert float(box.get("top")) > float(box.get("bottom"))  # y up
    assert frame.find(f".//{TT}Type").text == "Vehicle"
    assert frame.find(f".//{TT}PlateNumber").text == "MH12AB1234"
    assert frame.find(f"{TT}ObjectTree/{TT}Delete").get("ObjectId") == "3"


def test_rtp_packetize_roundtrip_and_marker():
    p = MetadataPacketizer()
    doc = b"<x>" + b"a" * (MAX_PAYLOAD * 2 + 10) + b"</x>"
    pkts = p.packetize(doc)
    assert len(pkts) == 3
    assert [bool(x[1] & 0x80) for x in pkts] == [False, False, True]
    assert depacketize(pkts) == [doc]
    assert len(p.sender_report()) == 28


def test_announce_sdp_adds_metadata_track():
    sdp, idx = build_announce_sdp([["m=video 0 RTP/AVP 96", "a=control:streamid=0", "a=rtpmap:96 H264/90000"]], "x")
    assert idx == 1
    assert "a=rtpmap:107 vnd.onvif.metadata/90000" in sdp
    assert "a=control:trackID=0" in sdp and "streamid" not in sdp


def test_onvif_rule_xml_round_trip():
    r = AnalyticsRule(token="Gate", type="line", line=[(-0.5, 0.1), (0.5, 0.1)], direction="Right", classes=["Vehicle"])
    xml = rule_xml("tt:Rule", r)
    node = etree.fromstring(f'<root xmlns:tt="http://www.onvif.org/ver10/schema">{xml}</root>'.encode())[0]
    back = parse_rule(node)
    assert back.type == "line" and back.direction == "Right" and back.classes == ["Vehicle"]
    assert back.line == [(-0.5, 0.1), (0.5, 0.1)]
