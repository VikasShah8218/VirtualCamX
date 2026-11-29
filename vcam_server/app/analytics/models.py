"""Analytics configuration of one camera (part of the camera document, CameraState.analytics).

Coordinates are ONVIF normalized: x -1 (left) .. 1 (right), y -1 (bottom) .. 1 (top).
See plan/ANALYTICS_IMPLEMENTATION_PLAN.md.
"""
from typing import Literal

from pydantic import Field

from app.cameras.base import BaseModel

ObjectClass = Literal["Human", "Face", "Vehicle", "Bike", "Animal"]
RuleType = Literal["field", "line", "counting", "loitering", "region_motion", "face", "lpr"]
ModuleType = Literal["cell_motion", "object_detection", "face_recognition", "lpr"]
Point = tuple[float, float]

VA_TOKEN = "VideoAnalyticsConfig_1"
META_TOKEN = "MetadataConfig_1"


class AnalyticsModule(BaseModel):
    token: str  # ONVIF module Name
    type: ModuleType
    enabled: bool = True
    sensitivity: int = 50  # 0..100
    classes: list[ObjectClass] = Field(default_factory=list)  # object_detection: what it can see


class AnalyticsRule(BaseModel):
    token: str  # ONVIF rule Name (unique per camera)
    type: RuleType
    enabled: bool = True
    classes: list[ObjectClass] = Field(default_factory=list)  # empty = every class the rule supports
    polygon: list[Point] = Field(default_factory=list)  # field / loitering / region_motion
    line: list[Point] = Field(default_factory=list)  # line / counting: polyline, >= 2 points
    direction: Literal["Any", "Left", "Right"] = "Any"  # crossing side, seen walking along the line
    time_threshold_s: float = 10.0  # loitering
    report_interval_s: float = 0.0  # counting: 0 = report on every change
    min_likelihood: float = 0.0  # ignore detections below this confidence


class MetadataSettings(BaseModel):
    name: str = "MetadataConfig_1"
    fps: int = Field(10, ge=1, le=25)
    analytics: bool = True  # objects (tt:VideoAnalytics) in the stream
    events: bool = True  # tt:Event in the stream
    ptz_status: bool = False
    image_mode: Literal["none", "ref", "inline"] = "none"
    class_schema: Literal["type", "candidate"] = "type"  # tt:Class/tt:Type (Analytics 2.x) or tt:ClassCandidate (legacy)
    session_timeout_s: int = 60


class ScenarioSettings(BaseModel):
    key: str | None = None  # None = idle (only manual spawns)
    density: float = Field(1.0, ge=0.1, le=5.0)  # multiplier on spawn rates
    speed: float = Field(1.0, ge=0.2, le=5.0)
    seed: int | None = None  # same seed = same scene, every run
    likelihood_min: float = Field(0.75, ge=0.0, le=1.0)
    likelihood_max: float = Field(0.98, ge=0.0, le=1.0)
    false_positive_rate: float = Field(0.0, ge=0.0, le=1.0)  # fraction of low-confidence ghost detections


class FaceEntry(BaseModel):
    id: str
    name: str
    list: Literal["allow", "block"] = "allow"


class PlateEntry(BaseModel):
    plate: str
    country: str = "IN"
    owner: str = ""
    list: Literal["allow", "block"] = "allow"


class AnalyticsState(BaseModel):
    enabled: bool = False
    dialect: Literal["onvif"] = "onvif"
    va_name: str = "VideoAnalyticsConfig_1"
    modules: list[AnalyticsModule] = Field(default_factory=list)
    rules: list[AnalyticsRule] = Field(default_factory=list)
    metadata: MetadataSettings = Field(default_factory=MetadataSettings)
    scenario: ScenarioSettings = Field(default_factory=ScenarioSettings)
    motion_from_objects: bool = True  # moving objects also raise the classic motion events
    draw_objects: bool = False  # draw boxes on the video (encode mode)
    faces: list[FaceEntry] = Field(default_factory=list)
    plates: list[PlateEntry] = Field(default_factory=list)

    def rule(self, token: str) -> AnalyticsRule | None:
        return next((r for r in self.rules if r.token == token), None)

    def module(self, token: str) -> AnalyticsModule | None:
        return next((m for m in self.modules if m.token == token), None)

    def detectable_classes(self) -> set[str]:
        out: set[str] = set()
        for m in self.modules:
            if not m.enabled:
                continue
            if m.type == "object_detection":
                out |= set(m.classes or ["Human", "Vehicle"])
            elif m.type == "face_recognition":
                out |= {"Human", "Face"}
            elif m.type == "lpr":
                out.add("Vehicle")
        return out


def default_analytics(kind: str = "ai") -> AnalyticsState:
    """Modules + rules for the AI templates. kind: ai | lpr | face."""
    modules = [
        AnalyticsModule(token="MyCellMotionModule", type="cell_motion"),
        AnalyticsModule(token="MyObjectDetector", type="object_detection", classes=["Human", "Vehicle", "Bike", "Animal"]),
    ]
    rules = [
        AnalyticsRule(token="Intrusion-1", type="field", classes=["Human", "Vehicle"],
                      polygon=[(-0.9, -0.95), (0.9, -0.95), (0.9, 0.2), (-0.9, 0.2)]),
        AnalyticsRule(token="LineCrossing-1", type="line", classes=["Human"], line=[(-0.95, -0.3), (0.95, -0.3)]),
        AnalyticsRule(token="Counter-1", type="counting", classes=["Human"], line=[(0.0, -0.95), (0.0, 0.6)]),
        AnalyticsRule(token="Loitering-1", type="loitering", classes=["Human"], time_threshold_s=10,
                      polygon=[(0.3, -0.9), (0.9, -0.9), (0.9, 0.0), (0.3, 0.0)]),
    ]
    scenario = "busy_street"
    if kind == "lpr":
        modules.append(AnalyticsModule(token="MyPlateReader", type="lpr"))
        rules = [
            AnalyticsRule(token="LPR-1", type="lpr", classes=["Vehicle"], polygon=[(-0.8, -0.9), (0.8, -0.9), (0.8, 0.1), (-0.8, 0.1)]),
            AnalyticsRule(token="GateLine-1", type="line", classes=["Vehicle"], line=[(-0.95, -0.2), (0.95, -0.2)]),
        ]
        scenario = "parking_lot"
    elif kind == "face":
        modules.append(AnalyticsModule(token="MyFaceRecognizer", type="face_recognition"))
        rules = [
            AnalyticsRule(token="Face-1", type="face", classes=["Face"], polygon=[(-0.9, -0.9), (0.9, -0.9), (0.9, 0.9), (-0.9, 0.9)]),
            AnalyticsRule(token="Entrance-1", type="field", classes=["Human"], polygon=[(-0.6, -0.95), (0.6, -0.95), (0.6, 0.3), (-0.6, 0.3)]),
        ]
        scenario = "quiet_entrance"
    return AnalyticsState(
        enabled=True,
        modules=modules,
        rules=rules,
        scenario=ScenarioSettings(key=scenario),
        faces=[FaceEntry(id="P001", name="Aarav Mehta"), FaceEntry(id="P002", name="Priya Nair"),
               FaceEntry(id="B001", name="Unknown suspect", list="block")],
        plates=[PlateEntry(plate="MH12AB1234", owner="Staff car"), PlateEntry(plate="DL3CAF0001", owner="Visitor"),
                PlateEntry(plate="KA05XY9999", owner="Blocked vehicle", list="block")],
    )
