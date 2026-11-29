"""tt: XML for Profile M configuration types, shared by the Analytics, Media and Media2 services,
plus parsers for the rule / module configs NVRs send (CreateRules, ModifyAnalyticsModules...)."""
from app.analytics.catalog import MODULE_TYPE_BY_ONVIF, MODULE_TYPES, RULE_TYPE_BY_ONVIF, RULE_TYPES
from app.analytics.models import META_TOKEN, VA_TOKEN, AnalyticsModule, AnalyticsRule
from app.cameras.state import CameraState
from app.onvif.faults import OnvifFault
from app.onvif.xml import Xml, child, children, el, local

TOPIC_DIALECT = "http://www.onvif.org/ver10/tev/topicExpression/ConcreteSet"


def _pt(x: float, y: float) -> Xml:
    return el("tt:Point", x=round(x, 4), y=round(y, 4))


def _simple(name: str, value) -> Xml:
    return el("tt:SimpleItem", Name=name, Value=value)


def _dur(seconds: float) -> str:
    return f"PT{seconds:g}S"


def module_xml(tag: str, m: AnalyticsModule) -> Xml:
    params = [_simple("Sensitivity", m.sensitivity)]
    if m.type == "cell_motion":
        params.append(el("tt:ElementItem", el("tt:CellLayout", el("tt:Transformation", el("tt:Translate", x=-1, y=-1),
                                                                  el("tt:Scale", x=0.090909, y=0.111111)), Columns=22, Rows=18),
                         Name="Layout"))
    if m.type == "object_detection":
        params.append(_simple("ClassFilter", " ".join(m.classes or ["Human", "Vehicle"])))
    return el(tag, el("tt:Parameters", params), Name=m.token, Type=MODULE_TYPES[m.type].onvif_type)


def rule_params(r: AnalyticsRule) -> list[Xml]:
    geo = RULE_TYPES[r.type].geometry
    params = []
    if r.classes:
        params.append(_simple("ClassFilter", " ".join(r.classes)))
    if r.type in ("line", "counting"):
        params.append(_simple("Direction", r.direction))
    if r.type == "loitering":
        params.append(_simple("TimeThreshold", _dur(r.time_threshold_s)))
    if r.type == "counting":
        params.append(_simple("ReportTimeInterval", _dur(r.report_interval_s)))
    if r.min_likelihood > 0:
        params.append(_simple("MinLikelihood", r.min_likelihood))
    if geo == "polygon" and r.polygon:
        params.append(el("tt:ElementItem", el("tt:Polygon", [_pt(x, y) for x, y in r.polygon]), Name="Field"))
    if geo == "line" and r.line:
        params.append(el("tt:ElementItem", el("tt:Polyline", [_pt(x, y) for x, y in r.line]), Name="Segments"))
    return params


def rule_xml(tag: str, r: AnalyticsRule) -> Xml:
    return el(tag, el("tt:Parameters", rule_params(r)), Name=r.token, Type=RULE_TYPES[r.type].onvif_type)


def cell_motion_rule_xml(tag: str) -> Xml:
    """The classic motion rule our cell_motion events reference (Rule=MyMotionDetectorRule)."""
    return el(tag, el("tt:Parameters", _simple("MinCount", 5), _simple("AlarmOnDelay", 100), _simple("AlarmOffDelay", 1000),
                      _simple("ActiveCells", "/38=")), Name="MyMotionDetectorRule", Type="tt:CellMotionDetector")


def va_config_xml(tag: str, st: CameraState) -> Xml:
    an = st.analytics
    rules = [rule_xml("tt:Rule", r) for r in an.rules]
    if any(m.type == "cell_motion" for m in an.modules):
        rules.insert(0, cell_motion_rule_xml("tt:Rule"))
    return el(
        tag,
        el("tt:Name", an.va_name),
        el("tt:UseCount", st.use_count("va", VA_TOKEN)),
        el("tt:AnalyticsEngineConfiguration", [module_xml("tt:AnalyticsModule", m) for m in an.modules]),
        el("tt:RuleEngineConfiguration", rules),
        token=VA_TOKEN,
    )


def metadata_config_xml(tag: str, st: CameraState, media2: bool = False) -> Xml:
    md = st.analytics.metadata
    return el(
        tag,
        el("tt:Name", md.name),
        el("tt:UseCount", st.use_count("meta", META_TOKEN)),
        el("tt:PTZStatus", el("tt:Status", md.ptz_status), el("tt:Position", md.ptz_status)) if st.capabilities.has_ptz else None,
        el("tt:Events", el("tt:Filter", el("wsnt:TopicExpression", "tns1:RuleEngine//.|tns1:VideoSource//.|tns1:Device//.",
                                           Dialect=TOPIC_DIALECT))) if md.events else None,
        el("tt:Analytics", md.analytics),
        el("tt:Multicast", el("tt:Address", el("tt:Type", "IPv4"), el("tt:IPv4Address", "0.0.0.0")), el("tt:Port", 0),
           el("tt:TTL", 1), el("tt:AutoStart", False)),
        el("tt:SessionTimeout", f"PT{md.session_timeout_s}S"),
        token=META_TOKEN,
        CompressionType="None" if media2 else None,
    )


def metadata_options_xml(tag: str, st: CameraState) -> Xml:
    ptz = st.capabilities.has_ptz
    return el(
        tag,
        el("tt:PTZStatusFilterOptions", el("tt:PanTiltStatusSupported", ptz), el("tt:ZoomStatusSupported", ptz),
           el("tt:PanTiltPositionSupported", ptz), el("tt:ZoomPositionSupported", ptz)),
        el("tt:Extension", el("tt:CompressionType", "None")),
        GeoLocation=False,
    )


# ---- parsing what NVRs send ---------------------------------------------------------------------

def _points(node) -> list[tuple[float, float]]:
    return [(float(p.get("x", 0)), float(p.get("y", 0))) for p in node.iter() if isinstance(p.tag, str) and local(p.tag) == "Point"]


def _parse_dur(v: str, default: float) -> float:
    from utilities.common import parse_iso_duration

    try:
        return float(parse_iso_duration(v)) if v.upper().startswith("P") else float(v)
    except (TypeError, ValueError):
        return default


def parse_rule(node, existing: AnalyticsRule | None = None) -> AnalyticsRule:
    name = node.get("Name") or (existing.token if existing else None)
    qtype = (node.get("Type") or "").split(":")[-1]
    kind = RULE_TYPE_BY_ONVIF.get(qtype) or (existing.type if existing else None)
    if not name:
        raise OnvifFault("Sender", ["ter:InvalidArgVal", "ter:InvalidRule"], "Rule needs a Name")
    if kind is None:
        raise OnvifFault("Sender", ["ter:InvalidArgVal", "ter:InvalidRule"], f"Rule type {node.get('Type')} is not supported")
    data = existing.model_dump() if existing else {"token": name, "type": kind}
    data["token"], data["type"] = name, kind
    params = child(node, "Parameters")
    for item in children(params, "SimpleItem"):
        n, v = item.get("Name", ""), item.get("Value", "")
        if n == "ClassFilter":
            data["classes"] = [c for c in v.split() if c in ("Human", "Face", "Vehicle", "Bike", "Animal")]
        elif n == "Direction" and v in ("Any", "Left", "Right"):
            data["direction"] = v
        elif n == "TimeThreshold":
            data["time_threshold_s"] = _parse_dur(v, 10.0)
        elif n == "ReportTimeInterval":
            data["report_interval_s"] = _parse_dur(v, 0.0)
        elif n == "MinLikelihood":
            data["min_likelihood"] = float(v or 0)
    for item in children(params, "ElementItem"):
        pts = _points(item)
        if not pts:
            continue
        if RULE_TYPES[kind].geometry == "line":
            data["line"] = pts
        else:
            data["polygon"] = pts
    return AnalyticsRule.model_validate(data)


def parse_module(node, existing: AnalyticsModule | None = None) -> AnalyticsModule:
    name = node.get("Name") or (existing.token if existing else None)
    qtype = (node.get("Type") or "").split(":")[-1]
    kind = MODULE_TYPE_BY_ONVIF.get(qtype) or (existing.type if existing else None)
    if not name or kind is None:
        raise OnvifFault("Sender", ["ter:InvalidArgVal", "ter:InvalidModule"], f"Analytics module type {node.get('Type')} is not supported")
    data = existing.model_dump() if existing else {"token": name, "type": kind}
    data["token"], data["type"] = name, kind
    for item in children(child(node, "Parameters"), "SimpleItem"):
        n, v = item.get("Name", ""), item.get("Value", "")
        if n == "Sensitivity":
            try:
                data["sensitivity"] = max(0, min(100, int(float(v))))
            except ValueError:
                pass
        elif n == "ClassFilter":
            data["classes"] = [c for c in v.split() if c in ("Human", "Face", "Vehicle", "Bike", "Animal")]
    return AnalyticsModule.model_validate(data)


def check_va_token(token: str | None) -> None:
    if token and token != VA_TOKEN:
        raise OnvifFault("Sender", ["ter:InvalidArgVal", "ter:NoConfig"], f"No analytics configuration {token}")
