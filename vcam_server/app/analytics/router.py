"""Manager REST API for camera analytics (Profile M simulation)."""
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.analytics.catalog import MODULE_TYPES, RULE_TYPES
from app.analytics.models import AnalyticsState, ObjectClass, Point
from app.analytics.scene import SCENARIOS, SPAWN_PATHS
from app.auth.deps import AdminDep
from app.cameras.responses import OkOut
from app.runtime.manager import manager
from app.templates.builtin import enable_analytics

router = APIRouter(prefix="/api/v1", tags=["analytics"], dependencies=[AdminDep])


# ---- schemas ------------------------------------------------------------------------------------

class EnableIn(BaseModel):
    kind: Literal["ai", "face", "lpr"] = "ai"


class SpawnIn(BaseModel):
    cls: ObjectClass = "Human"
    path: str = Field("walk", description="walk | drive | cross_line | enter_zone | loiter | gate | park | approach")
    rule: str | None = None  # rule token the path should exercise (cross_line / enter_zone / loiter)
    attrs: dict[str, Any] | None = None  # e.g. {"plate": "KA05XY9999"} or {"face": "P001"} / {"face": "unknown"}
    waypoints: list[Point] | None = None  # custom path (normalized coords)
    count: int = Field(1, ge=1, le=50)


class SpawnOut(BaseModel):
    ids: list[int]


class BulkAnalyticsIn(BaseModel):
    ids: list[int]
    enable: Literal["ai", "face", "lpr"] | None = None
    disable: bool = False
    scenario: str | None = None  # scenario key, "" = idle
    density: float | None = Field(None, ge=0.1, le=5.0)


class ResultsCountOut(BaseModel):
    updated: int


class LiveObject(BaseModel):
    id: int
    cls: str
    box: list[float]
    likelihood: float
    visible: bool
    ghost: bool
    parent: int | None
    attrs: dict[str, Any]


class LiveOut(BaseModel):
    camera_id: int
    running: bool
    objects: list[LiveObject]
    counters: dict[str, dict[str, int]]
    last_event: dict[str, str]
    readers: int
    muxers: dict[str, dict[str, Any]]
    frames: int
    bytes: int


class MetadataDoc(BaseModel):
    utc_time: str
    xml: str


class AnalyticsEventOut(BaseModel):
    utc_time: str
    topic: str
    operation: str
    source: dict[str, str]
    data: dict[str, str]


class NamedItem(BaseModel):
    key: str
    label: str
    desc: str = ""
    onvif_type: str = ""
    geometry: str = ""
    classes: list[str] = []


class CatalogOut(BaseModel):
    classes: list[str]
    rule_types: list[NamedItem]
    module_types: list[NamedItem]
    scenarios: list[NamedItem]
    spawn_paths: list[str]


# ---- helpers ------------------------------------------------------------------------------------

def _rt(camera_id: int):
    rt = manager.get(camera_id)
    if rt is None:
        raise HTTPException(404, "Camera not found")
    return rt


def _validate(an: AnalyticsState) -> None:
    tokens = [r.token for r in an.rules]
    if len(tokens) != len(set(tokens)):
        raise HTTPException(422, "Rule names must be unique")
    for r in an.rules:
        geo = RULE_TYPES[r.type].geometry
        if geo == "polygon" and r.polygon and len(r.polygon) < 3:
            raise HTTPException(422, f"Rule {r.token}: a zone needs at least 3 points")
        if geo == "line" and len(r.line) < 2:
            raise HTTPException(422, f"Rule {r.token}: a line needs at least 2 points")
        if geo == "polygon" and not r.polygon and r.type not in ("face", "lpr"):
            raise HTTPException(422, f"Rule {r.token}: draw a zone first")
    if an.scenario.key and an.scenario.key not in SCENARIOS:
        raise HTTPException(422, f"Unknown scenario {an.scenario.key}")


async def _enable(rt, kind: str) -> None:
    await rt.update(lambda st: enable_analytics(st, kind), {"analytics", "profiles", "scopes"})


# ---- endpoints ----------------------------------------------------------------------------------

@router.get("/analytics/catalog", response_model=CatalogOut)
async def catalog():
    return {
        "classes": ["Human", "Face", "Vehicle", "Bike", "Animal"],
        "rule_types": [{"key": k, "label": d.label, "onvif_type": d.onvif_type, "geometry": d.geometry, "classes": list(d.default_classes)}
                       for k, d in RULE_TYPES.items()],
        "module_types": [{"key": k, "label": d.label, "onvif_type": d.onvif_type} for k, d in MODULE_TYPES.items()],
        "scenarios": [{"key": k, "label": v["label"], "desc": v["desc"]} for k, v in SCENARIOS.items()],
        "spawn_paths": SPAWN_PATHS,
    }


@router.get("/cameras/{camera_id}/analytics", response_model=AnalyticsState)
async def get_analytics(camera_id: int):
    return _rt(camera_id).state.analytics


@router.put("/cameras/{camera_id}/analytics", response_model=AnalyticsState)
async def put_analytics(camera_id: int, body: AnalyticsState):
    rt = _rt(camera_id)
    if not rt.state.capabilities.has_analytics:
        raise HTTPException(409, "Analytics is not enabled on this camera (POST .../analytics/enable first)")
    _validate(body)
    await rt.update(lambda st: setattr(st, "analytics", body), {"analytics"})
    return rt.state.analytics


@router.post("/cameras/{camera_id}/analytics/enable", response_model=AnalyticsState)
async def enable(camera_id: int, body: EnableIn):
    rt = _rt(camera_id)
    await _enable(rt, body.kind)
    return rt.state.analytics


@router.post("/cameras/{camera_id}/analytics/disable", response_model=AnalyticsState)
async def disable(camera_id: int):
    rt = _rt(camera_id)
    await rt.update(lambda st: setattr(st.analytics, "enabled", False), {"analytics"})
    return rt.state.analytics


@router.post("/cameras/{camera_id}/analytics/spawn", response_model=SpawnOut)
async def spawn(camera_id: int, body: SpawnIn):
    rt = _rt(camera_id)
    if body.path not in SPAWN_PATHS and not body.waypoints:
        raise HTTPException(422, f"Unknown path {body.path}")
    try:
        ids = rt.analytics.spawn(body.cls, body.path, body.rule, body.attrs, body.waypoints, body.count)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from None
    return {"ids": ids}


@router.post("/cameras/{camera_id}/analytics/clear", response_model=OkOut)
async def clear(camera_id: int):
    _rt(camera_id).analytics.clear()
    return {"ok": True}


@router.post("/cameras/{camera_id}/analytics/counters/{rule}/reset", response_model=OkOut)
async def reset_counter(camera_id: int, rule: str):
    _rt(camera_id).analytics.rules.reset_counter(rule)
    return {"ok": True}


@router.get("/cameras/{camera_id}/analytics/live", response_model=LiveOut)
async def live(camera_id: int, watch: bool = True):
    rt = _rt(camera_id)
    if watch:
        rt.analytics.watch()  # also stream analytics.frame over the WebSocket for the next seconds
    return rt.analytics.live()


@router.get("/cameras/{camera_id}/analytics/metadata", response_model=list[MetadataDoc])
async def metadata(camera_id: int, limit: int = 5):
    rt = _rt(camera_id)
    return [{"utc_time": t, "xml": x} for t, x in list(rt.analytics.recent)[: max(1, min(limit, 20))]]


@router.get("/cameras/{camera_id}/analytics/events", response_model=list[AnalyticsEventOut])
async def events(camera_id: int, limit: int = 50):
    return list(_rt(camera_id).analytics.recent_events)[: max(1, min(limit, 50))]


@router.post("/analytics/bulk", response_model=ResultsCountOut)
async def bulk(body: BulkAnalyticsIn):
    n = 0
    for cid in body.ids:
        rt = manager.get(cid)
        if rt is None:
            continue
        if body.enable:
            await _enable(rt, body.enable)
        if body.disable:
            await rt.update(lambda st: setattr(st.analytics, "enabled", False), {"analytics"})
        if body.scenario is not None or body.density is not None:
            if body.scenario and body.scenario not in SCENARIOS:
                raise HTTPException(422, f"Unknown scenario {body.scenario}")

            def mut(st, sc=body.scenario, d=body.density):
                if sc is not None:
                    st.analytics.scenario.key = sc or None
                if d is not None:
                    st.analytics.scenario.density = d

            await rt.update(mut, {"analytics"})
        n += 1
    return {"updated": n}
