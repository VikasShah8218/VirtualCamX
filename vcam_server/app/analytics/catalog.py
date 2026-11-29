"""Analytics catalog: object classes, rule/module types and their ONVIF names, event topics.

Everything a vendor could name differently lives here as data (see plan §9 "dialects"), so names
can be corrected after comparing with real cameras without touching the logic.
Names marked VERIFY are from the ONVIF Analytics spec / Profile M as best known and still need a
capture from a real Profile M camera (plan phase A0).
"""
from dataclasses import dataclass

from app.events.topics_base import TopicDef

# ---- event topics ------------------------------------------------------------------------------

RULE_SOURCE = (
    ("VideoSourceConfigurationToken", "tt:ReferenceToken"),
    ("VideoAnalyticsConfigurationToken", "tt:ReferenceToken"),
    ("Rule", "xs:string"),
)
OBJECT_KEY = (("ObjectId", "xs:integer"),)

ANALYTICS_TOPICS = [
    TopicDef("ai_field", "RuleEngine/FieldDetector/ObjectsInside", RULE_SOURCE, (("IsInside", "xs:boolean"),), True, OBJECT_KEY),
    TopicDef("ai_line", "RuleEngine/LineDetector/Crossed", RULE_SOURCE,
             (("ObjectId", "xs:integer"), ("ClassTypes", "tt:ClassType")), False),
    TopicDef("ai_count", "RuleEngine/CountAggregation/Counter", RULE_SOURCE,
             (("Count", "xs:nonNegativeInteger"), ("In", "xs:nonNegativeInteger"), ("Out", "xs:nonNegativeInteger")), True),
    # VERIFY: loitering topic name
    TopicDef("ai_loiter", "RuleEngine/LoiteringDetector/ObjectIsLoitering", RULE_SOURCE, (("IsLoitering", "xs:boolean"),), True, OBJECT_KEY),
    TopicDef("ai_region_motion", "RuleEngine/MotionRegionDetector/Motion", RULE_SOURCE, (("State", "xs:boolean"),), True),
    # VERIFY: recognition topics and item names
    TopicDef("ai_face", "RuleEngine/Recognition/Face", RULE_SOURCE,
             (("ObjectId", "xs:integer"), ("PersonId", "xs:string"), ("Name", "xs:string"), ("Likelihood", "xs:float"), ("List", "xs:string")), False),
    TopicDef("ai_lpr", "RuleEngine/Recognition/LicensePlate", RULE_SOURCE,
             (("ObjectId", "xs:integer"), ("PlateNumber", "xs:string"), ("Country", "xs:string"), ("Likelihood", "xs:float"), ("List", "xs:string")), False),
]

RULE_TOPIC = {
    "field": "ai_field",
    "line": "ai_line",
    "counting": "ai_count",
    "loitering": "ai_loiter",
    "region_motion": "ai_region_motion",
    "face": "ai_face",
    "lpr": "ai_lpr",
}


# ---- rule / module types -----------------------------------------------------------------------

@dataclass(frozen=True)
class RuleTypeDef:
    key: str
    onvif_type: str  # QName used in tt:Rule/@Type and GetSupportedRules
    label: str
    geometry: str  # polygon | line | none
    default_classes: tuple[str, ...]
    max_instances: int = 8


RULE_TYPES: dict[str, RuleTypeDef] = {
    r.key: r
    for r in [
        RuleTypeDef("field", "tt:FieldDetector", "Intrusion / field", "polygon", ("Human", "Vehicle", "Bike", "Animal")),
        RuleTypeDef("line", "tt:LineDetector", "Line crossing", "line", ("Human", "Vehicle", "Bike")),
        RuleTypeDef("counting", "tt:CountAggregation", "Counting (line)", "line", ("Human",)),
        RuleTypeDef("loitering", "tt:LoiteringDetector", "Loitering", "polygon", ("Human",)),  # VERIFY
        RuleTypeDef("region_motion", "tt:MotionRegionDetector", "Region motion", "polygon", ("Human", "Vehicle", "Bike", "Animal")),
        RuleTypeDef("face", "tt:FaceRecognition", "Face recognition", "polygon", ("Face",), 2),  # VERIFY
        RuleTypeDef("lpr", "tt:LicensePlateRecognition", "License plate recognition", "polygon", ("Vehicle",), 2),  # VERIFY
    ]
}
RULE_TYPE_BY_ONVIF = {r.onvif_type.split(":")[-1]: r.key for r in RULE_TYPES.values()}


@dataclass(frozen=True)
class ModuleTypeDef:
    key: str
    onvif_type: str
    label: str


MODULE_TYPES: dict[str, ModuleTypeDef] = {
    m.key: m
    for m in [
        ModuleTypeDef("cell_motion", "tt:CellMotionEngine", "Cell motion engine"),
        ModuleTypeDef("object_detection", "tt:ObjectDetection", "Object detection (human / vehicle)"),  # VERIFY
        ModuleTypeDef("face_recognition", "tt:FaceRecognitionEngine", "Face recognition"),  # VERIFY
        ModuleTypeDef("lpr", "tt:LicensePlateRecognitionEngine", "License plate recognition"),  # VERIFY
    ]
}
MODULE_TYPE_BY_ONVIF = {m.onvif_type.split(":")[-1]: m.key for m in MODULE_TYPES.values()}

OBJECT_CLASSES = ["Human", "Face", "Vehicle", "Bike", "Animal"]
VEHICLE_TYPES = ["Car", "Truck", "Bus", "Motorcycle", "Van"]
COLORS = ["White", "Black", "Silver", "Red", "Blue", "Grey", "Green", "Yellow"]


# ---- helpers used by the event broker ---------------------------------------------------------

def rule_source(st, rule_token: str) -> list[tuple[str, str]]:
    vsc = st.video_source_configs[0].token if st.video_source_configs else "VideoSourceConfig_1"
    from app.analytics.models import VA_TOKEN

    return [("VideoSourceConfigurationToken", vsc), ("VideoAnalyticsConfigurationToken", VA_TOKEN), ("Rule", rule_token)]


def topic_keys_for(analytics) -> list[str]:
    """Analytics topics a camera announces in GetEventProperties (one per rule type in use)."""
    keys = []
    for r in analytics.rules:
        k = RULE_TOPIC[r.type]
        if k not in keys:
            keys.append(k)
    return keys


def initial_properties(st) -> list[tuple[str, list, list]]:
    """Property values every subscriber gets as 'Initialized' (per-object ones start empty)."""
    out = []
    for r in st.analytics.rules:
        if not r.enabled:
            continue
        if r.type == "counting":
            out.append(("ai_count", rule_source(st, r.token), [("Count", "0"), ("In", "0"), ("Out", "0")]))
        elif r.type == "region_motion":
            out.append(("ai_region_motion", rule_source(st, r.token), [("State", "false")]))
    return out
