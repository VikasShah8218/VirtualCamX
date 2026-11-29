"""ONVIF Analytics service (ver20/analytics/wsdl), Profile M: analytics modules + rules.

The same rules/modules are editable in the Manager UI; both write CameraState.analytics.
"""
from app.analytics.catalog import MODULE_TYPES, RULE_TOPIC, RULE_TYPES
from app.events.topics import TOPICS
from app.onvif import namespaces as NS
from app.onvif.dispatcher import Access, OnvifContext, onvif_operation
from app.onvif.faults import OnvifFault
from app.onvif.handlers import service_caps
from app.onvif.handlers.analytics_common import check_va_token, module_xml, parse_module, parse_rule, rule_xml
from app.onvif.xml import children, el, text

A = NS.ANALYTICS
SCHEMA_LOCATION = "http://www.onvif.org/ver10/schema/onvif.xsd"


def _resp(op: str, *content):
    return el(f"tan:{op}Response", *content)


def _need_analytics(ctx: OnvifContext) -> None:
    if not ctx.state.capabilities.has_analytics:
        raise OnvifFault("Receiver", ["ter:ActionNotSupported", "ter:AnalyticsNotSupported"], "This camera has no analytics")
    check_va_token(text(ctx.body, "ConfigurationToken"))


def _item_desc(kind: str, name: str, typ: str):
    return el(f"tt:{kind}ItemDescription", Name=name, Type=typ)


@onvif_operation(A, "GetServiceCapabilities", Access.PRE_AUTH)
async def get_service_capabilities(ctx: OnvifContext):
    return _resp("GetServiceCapabilities", service_caps.analytics_caps(ctx))


# ---- rules ------------------------------------------------------------------------------------

def _rule_description(key: str):
    d = RULE_TYPES[key]
    topic = TOPICS[RULE_TOPIC[key]]
    params = [_item_desc("Simple", "ClassFilter", "xs:string")]
    if d.geometry == "polygon":
        params.append(_item_desc("Element", "Field", "tt:Polygon"))
    elif d.geometry == "line":
        params.append(_item_desc("Element", "Segments", "tt:Polyline"))
        params.append(_item_desc("Simple", "Direction", "tt:Direction"))
    if key == "loitering":
        params.append(_item_desc("Simple", "TimeThreshold", "xs:duration"))
    if key == "counting":
        params.append(_item_desc("Simple", "ReportTimeInterval", "xs:duration"))
    messages = el(
        "tt:Messages",
        el("tt:Source", [_item_desc("Simple", n, t) for n, t in topic.source]),
        el("tt:Key", [_item_desc("Simple", n, t) for n, t in topic.key_items]) if topic.key_items else None,
        el("tt:Data", [_item_desc("Simple", n, t) for n, t in topic.data]),
        el("tt:ParentTopic", f"tns1:{topic.path}"),
        IsProperty=topic.is_property,
    )
    return el("tt:RuleDescription", el("tt:Parameters", params), messages, Name=d.onvif_type, fixed=False, maxInstances=d.max_instances)


@onvif_operation(A, "GetSupportedRules", Access.READ_MEDIA)
async def get_supported_rules(ctx: OnvifContext):
    _need_analytics(ctx)
    return _resp(
        "GetSupportedRules",
        el("tan:SupportedRules", el("tt:RuleContentSchemaLocation", SCHEMA_LOCATION), [_rule_description(k) for k in RULE_TYPES]),
    )


@onvif_operation(A, "GetRules", Access.READ_MEDIA)
async def get_rules(ctx: OnvifContext):
    _need_analytics(ctx)
    return _resp("GetRules", [rule_xml("tan:Rule", r) for r in ctx.state.analytics.rules])


@onvif_operation(A, "GetRuleOptions", Access.READ_MEDIA)
async def get_rule_options(ctx: OnvifContext):
    _need_analytics(ctx)
    qtype = (text(ctx.body, "RuleType") or "").split(":")[-1]
    keys = [k for k, d in RULE_TYPES.items() if not qtype or d.onvif_type.endswith(qtype)]
    opts = []
    for k in keys:
        g = RULE_TYPES[k].geometry
        if g == "polygon":
            opts.append(el("tan:RuleOptions", el("tt:PolygonOptions", el("tt:VertexLimits", el("tt:Min", 3), el("tt:Max", 10))),
                           Name="Field", Type="tt:PolygonOptions", RuleType=RULE_TYPES[k].onvif_type))
        elif g == "line":
            opts.append(el("tan:RuleOptions", el("tt:PolylineOptions", el("tt:VertexLimits", el("tt:Min", 2), el("tt:Max", 8))),
                           Name="Segments", Type="tt:PolylineOptions", RuleType=RULE_TYPES[k].onvif_type))
    return _resp("GetRuleOptions", opts)


async def _save_rules(ctx: OnvifContext, create: bool):
    nodes = children(ctx.body, "Rule")
    an = ctx.state.analytics
    new_rules = []
    for n in nodes:
        name = n.get("Name")
        existing = an.rule(name or "")
        if create and existing:
            raise OnvifFault("Sender", ["ter:InvalidArgVal", "ter:RuleAlreadyExistent"], f"Rule {name} already exists")
        if not create and not existing:
            raise OnvifFault("Sender", ["ter:InvalidArgVal", "ter:RuleNotExistent"], f"Rule {name} does not exist")
        new_rules.append(parse_rule(n, existing))
    if create:
        for kind in {r.type for r in new_rules}:
            if sum(1 for r in an.rules if r.type == kind) + sum(1 for r in new_rules if r.type == kind) > RULE_TYPES[kind].max_instances:
                raise OnvifFault("Receiver", ["ter:Action", "ter:TooManyRules"], f"Too many {kind} rules")

    def mut(st):
        by_token = {r.token: r for r in new_rules}
        st.analytics.rules = [by_token.pop(r.token, r) for r in st.analytics.rules] + list(by_token.values())

    await ctx.runtime.update(mut, {"analytics"})
    ctx.runtime.log(f"ONVIF {'created' if create else 'modified'} analytics rules: {', '.join(r.token for r in new_rules)}")


@onvif_operation(A, "CreateRules", Access.ACTUATE)
async def create_rules(ctx: OnvifContext):
    _need_analytics(ctx)
    await _save_rules(ctx, create=True)
    return _resp("CreateRules")


@onvif_operation(A, "ModifyRules", Access.ACTUATE)
async def modify_rules(ctx: OnvifContext):
    _need_analytics(ctx)
    await _save_rules(ctx, create=False)
    return _resp("ModifyRules")


@onvif_operation(A, "DeleteRules", Access.ACTUATE)
async def delete_rules(ctx: OnvifContext):
    _need_analytics(ctx)
    names = {(c.text or "").strip() for c in children(ctx.body, "RuleName")}
    missing = names - {r.token for r in ctx.state.analytics.rules}
    if missing:
        raise OnvifFault("Sender", ["ter:InvalidArgVal", "ter:RuleNotExistent"], f"Rule {sorted(missing)[0]} does not exist")
    await ctx.runtime.update(lambda st: setattr(st.analytics, "rules", [r for r in st.analytics.rules if r.token not in names]), {"analytics"})
    return _resp("DeleteRules")


# ---- analytics modules ------------------------------------------------------------------------

def _module_description(key: str):
    params = [_item_desc("Simple", "Sensitivity", "xs:integer")]
    if key == "cell_motion":
        params.append(_item_desc("Element", "Layout", "tt:CellLayout"))
    if key == "object_detection":
        params.append(_item_desc("Simple", "ClassFilter", "xs:string"))
    return el("tt:AnalyticsModuleDescription", el("tt:Parameters", params), Name=MODULE_TYPES[key].onvif_type, fixed=False,
              maxInstances=1)


@onvif_operation(A, "GetSupportedAnalyticsModules", Access.READ_MEDIA)
async def get_supported_modules(ctx: OnvifContext):
    _need_analytics(ctx)
    return _resp(
        "GetSupportedAnalyticsModules",
        el("tan:SupportedAnalyticsModules", el("tt:AnalyticsModuleContentSchemaLocation", SCHEMA_LOCATION),
           [_module_description(k) for k in MODULE_TYPES]),
    )


@onvif_operation(A, "GetAnalyticsModules", Access.READ_MEDIA)
async def get_modules(ctx: OnvifContext):
    _need_analytics(ctx)
    return _resp("GetAnalyticsModules", [module_xml("tan:AnalyticsModule", m) for m in ctx.state.analytics.modules])


@onvif_operation(A, "GetAnalyticsModuleOptions", Access.READ_MEDIA)
async def get_module_options(ctx: OnvifContext):
    _need_analytics(ctx)
    return _resp("GetAnalyticsModuleOptions", el("tan:Options", el("tt:IntRange", el("tt:Min", 0), el("tt:Max", 100)), Name="Sensitivity"))


async def _save_modules(ctx: OnvifContext, create: bool):
    an = ctx.state.analytics
    new = []
    for n in children(ctx.body, "AnalyticsModule"):
        existing = an.module(n.get("Name") or "")
        if create and existing:
            raise OnvifFault("Sender", ["ter:InvalidArgVal", "ter:NameAlreadyExistent"], f"Module {existing.token} already exists")
        if not create and not existing:
            raise OnvifFault("Sender", ["ter:InvalidArgVal", "ter:NameNotExistent"], f"Module {n.get('Name')} does not exist")
        new.append(parse_module(n, existing))

    def mut(st):
        by_token = {m.token: m for m in new}
        st.analytics.modules = [by_token.pop(m.token, m) for m in st.analytics.modules] + list(by_token.values())

    await ctx.runtime.update(mut, {"analytics"})


@onvif_operation(A, "CreateAnalyticsModules", Access.ACTUATE)
async def create_modules(ctx: OnvifContext):
    _need_analytics(ctx)
    await _save_modules(ctx, create=True)
    return _resp("CreateAnalyticsModules")


@onvif_operation(A, "ModifyAnalyticsModules", Access.ACTUATE)
async def modify_modules(ctx: OnvifContext):
    _need_analytics(ctx)
    await _save_modules(ctx, create=False)
    return _resp("ModifyAnalyticsModules")


@onvif_operation(A, "DeleteAnalyticsModules", Access.ACTUATE)
async def delete_modules(ctx: OnvifContext):
    _need_analytics(ctx)
    names = {(c.text or "").strip() for c in children(ctx.body, "AnalyticsModuleName")}
    await ctx.runtime.update(lambda st: setattr(st.analytics, "modules", [m for m in st.analytics.modules if m.token not in names]),
                             {"analytics"})
    return _resp("DeleteAnalyticsModules")


@onvif_operation(A, "GetSupportedMetadata", Access.READ_MEDIA)
async def get_supported_metadata(ctx: OnvifContext):
    if not ctx.state.capabilities.has_analytics:
        raise OnvifFault("Receiver", ["ter:ActionNotSupported", "ter:AnalyticsNotSupported"], "This camera has no analytics")
    classes = sorted(ctx.state.analytics.detectable_classes() or {"Human", "Vehicle"})
    return _resp(
        "GetSupportedMetadata",
        el("tan:AnalyticsModule", [el("tt:ObjectClassification", el("tt:Type", c)) for c in classes], Type=MODULE_TYPES["object_detection"].onvif_type),
    )
