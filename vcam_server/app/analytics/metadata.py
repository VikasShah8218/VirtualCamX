"""ONVIF metadata stream documents (tt:MetadataStream), one per analysed frame.

Sent as the `vnd.onvif.metadata` RTP track (see rtp_meta.py / muxer.py). Every document is
self-contained: it declares its own namespaces.
"""
import random
from datetime import datetime

from app.analytics.scene import SimObject
from app.events.messages import EventMessage, notification_message_xml
from app.onvif.xml import Xml, el

NSDECL = {
    "xmlns__tt": "http://www.onvif.org/ver10/schema",
    "xmlns__wsnt": "http://docs.oasis-open.org/wsn/b-2",
    "xmlns__tns1": "http://www.onvif.org/ver10/topics",
    "xmlns__wsa": "http://www.w3.org/2005/08/addressing",
}


def iso_ms(dt: datetime) -> str:
    """UtcTime with milliseconds: NVRs match metadata frames to video frames by it."""
    from datetime import timezone

    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _r(v: float) -> float:
    return round(v, 4)


def object_xml(obj: SimObject, settings, image_ref: str | None, jitter: random.Random | None) -> Xml:
    l, t, r, b = obj.box()
    if jitter is not None:  # detector noise: a couple of percent, never the same box twice
        dx = jitter.uniform(-0.01, 0.01)
        dy = jitter.uniform(-0.01, 0.01)
        l, r, t, b = l + dx, r + dx, t + dy, b + dy
    cx, cy = (l + r) / 2, (t + b) / 2
    lik = obj.likelihood if jitter is None else max(0.01, min(0.99, obj.likelihood + jitter.uniform(-0.03, 0.03)))
    if settings.class_schema == "candidate":
        cls = el("tt:Class", el("tt:ClassCandidate", el("tt:Type", obj.cls), el("tt:Likelihood", round(lik, 2))))
    else:
        cls = el("tt:Class", el("tt:Type", obj.cls, Likelihood=round(lik, 2)))
    a = obj.attrs
    extra = []
    if obj.cls == "Vehicle":
        extra.append(el("tt:VehicleInfo", el("tt:Type", a.get("type", "Car"), Likelihood=round(lik, 2))))
        if a.get("plate"):
            extra.append(el("tt:LicensePlateInfo", el("tt:PlateNumber", a["plate"], Likelihood=round(lik, 2)),
                            el("tt:CountryCode", a.get("country", ""))))
    # Human clothing colours: the attribute schema differs between Analytics spec versions/vendors,
    # so they are kept out of the stream for now (shown in the Manager UI only).
    return el(
        "tt:Object",
        el(
            "tt:Appearance",
            el("tt:Shape",
               el("tt:BoundingBox", left=_r(l), top=_r(t), right=_r(r), bottom=_r(b)),
               el("tt:CenterOfGravity", x=_r(cx), y=_r(cy))),
            cls,
            extra,
            el("tt:ImageRef", image_ref) if image_ref else None,
        ),
        ObjectId=obj.id,
        Parent=obj.parent,
    )


def frame_xml(utc: datetime, objects: list[SimObject], settings, source_token: str, ended: list[int],
              events: list[EventMessage], ptz: tuple[float, float, float] | None, jitter: random.Random | None,
              image_ref=None) -> str:
    parts = []
    if settings.analytics:
        objs = [object_xml(o, settings, image_ref(o) if image_ref else None, jitter) for o in objects if o.visible]
        tree = el("tt:ObjectTree", [el("tt:Delete", ObjectId=oid) for oid in ended]) if ended else None
        parts.append(el("tt:VideoAnalytics", el("tt:Frame", objs, tree, UtcTime=iso_ms(utc), Source=source_token)))
    if ptz is not None:
        pan, tilt, zoom = ptz
        parts.append(el("tt:PTZ", el("tt:PTZStatus",
                                     el("tt:Position", el("tt:PanTilt", x=_r(pan), y=_r(tilt)), el("tt:Zoom", x=_r(zoom))),
                                     el("tt:UtcTime", iso_ms(utc)))))
    if settings.events and events:
        parts.append(el("tt:Event", [notification_message_xml(m) for m in events]))
    return '<?xml version="1.0" encoding="UTF-8"?>' + el("tt:MetadataStream", parts, **NSDECL)
