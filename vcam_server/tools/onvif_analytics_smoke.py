"""ONVIF Profile M smoke test: acts like an AI-aware NVR against one virtual AI camera.

    py tools/onvif_analytics_smoke.py <host> <port> [user] [password] [--seconds 20]

Uses onvif-zeep (its WSDLs validate our responses) for Device / Media / Events / Analytics
(RuleEngine + AnalyticsEngine bindings) and hand-built SOAP for Media2. Then pulls events until
analytics (RuleEngine/...) events arrive, and reads the metadata RTSP track of the stream URI.
Exits 1 if any check fails.
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

from onvif import ONVIFCamera
from onvif.client import ONVIFService

sys.path.insert(0, str(Path(__file__).resolve().parent))
from onvif_smoke import RESULTS, check, raw_soap  # noqa: E402

AN = "http://www.onvif.org/ver20/analytics/wsdl"
TT = "{http://www.onvif.org/ver10/schema}"
M2 = "http://www.onvif.org/ver20/media/wsdl"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("host")
    ap.add_argument("port", type=int)
    ap.add_argument("user", nargs="?", default="admin")
    ap.add_argument("password", nargs="?", default="admin123")
    ap.add_argument("--seconds", type=float, default=20.0, help="how long to wait for analytics events")
    a = ap.parse_args()

    print(f"ONVIF Profile M smoke test against {a.host}:{a.port} as {a.user}")
    cam = ONVIFCamera(a.host, a.port, a.user, a.password)
    dev = cam.devicemgmt
    media = cam.create_media_service()
    wsdl = os.path.join(cam.wsdl_dir, "analytics.wsdl")
    state: dict = {}

    @check("Device.GetCapabilities(Analytics)")
    def _():
        c = dev.GetCapabilities({"Category": "Analytics"})
        assert c.Analytics and c.Analytics.RuleSupport and c.Analytics.AnalyticsModuleSupport, c
        state["xaddr"] = c.Analytics.XAddr
        return c.Analytics.XAddr
    _()

    @check("Device.GetServices lists analytics + Profile M scope")
    def _():
        ns = [s.Namespace for s in dev.GetServices({"IncludeCapability": False})]
        assert AN in ns, ns
        scopes = [s.ScopeItem for s in dev.GetScopes()]
        assert "onvif://www.onvif.org/Profile/M" in scopes, scopes
        return f"{len(ns)} services"
    _()

    rules_svc = ONVIFService(state.get("xaddr", f"http://{a.host}:{a.port}/onvif/analytics_service"), a.user, a.password, wsdl,
                             binding_name=f"{{{AN}}}RuleEngineBinding")
    engine_svc = ONVIFService(state.get("xaddr", f"http://{a.host}:{a.port}/onvif/analytics_service"), a.user, a.password, wsdl,
                              binding_name=f"{{{AN}}}AnalyticsEngineBinding")

    @check("Media.GetProfiles has VideoAnalytics + Metadata configs")
    def _():
        ps = media.GetProfiles()
        with_md = [p for p in ps if p.MetadataConfiguration and p.VideoAnalyticsConfiguration]
        assert with_md, "no profile with metadata"
        state["profile"] = with_md[0].token
        state["va"] = with_md[0].VideoAnalyticsConfiguration.token
        return f"{len(with_md)}/{len(ps)} profiles; VA={state['va']} rules={len(with_md[0].VideoAnalyticsConfiguration.RuleEngineConfiguration.Rule)}"
    _()

    for op in ("GetMetadataConfigurations", "GetVideoAnalyticsConfigurations"):
        check(f"Media.{op}")(lambda op=op: f"{len(getattr(media, op)())} configs")()

    @check("Media.GetMetadataConfigurationOptions")
    def _():
        o = media.GetMetadataConfigurationOptions({"ProfileToken": state["profile"]})
        return f"PTZ status supported={o.PTZStatusFilterOptions.PanTiltStatusSupported}"
    _()

    @check("Media.GetStreamUri (metadata profile -> _ai path)")
    def _():
        req = media.create_type("GetStreamUri")
        req.ProfileToken = state["profile"]
        req.StreamSetup = {"Stream": "RTP-Unicast", "Transport": {"Protocol": "RTSP"}}
        uri = media.GetStreamUri(req).Uri
        assert uri.endswith("_ai"), uri
        state["uri"] = uri
        return uri
    _()

    @check("Media2.GetProfiles(All) / GetMetadataConfigurations / GetAnalyticsConfigurations")
    def _():
        url = f"http://{a.host}:{a.port}/onvif/media2_service"
        root = raw_soap(url, f'<tr2:GetProfiles xmlns:tr2="{M2}"><tr2:Type>All</tr2:Type></tr2:GetProfiles>', a.user, a.password)
        md = root.findall(f".//{{{M2}}}Metadata")
        an = root.findall(f".//{{{M2}}}Analytics")
        root2 = raw_soap(url, f'<tr2:GetMetadataConfigurations xmlns:tr2="{M2}"/>', a.user, a.password)
        root3 = raw_soap(url, f'<tr2:GetAnalyticsConfigurations xmlns:tr2="{M2}"/>', a.user, a.password)
        n2 = len(root2.findall(f".//{{{M2}}}Configurations"))
        n3 = len(root3.findall(f".//{{{M2}}}Configurations"))
        assert md and an and n2 and n3
        return f"profiles with Metadata={len(md)} Analytics={len(an)}; configs {n2}/{n3}"
    _()

    @check("Analytics.GetSupportedRules")
    def _():
        r = rules_svc.GetSupportedRules({"ConfigurationToken": state["va"]})
        names = [d.Name for d in r.RuleDescription]
        return ", ".join(str(n) for n in names)
    _()

    @check("Analytics.GetRules")
    def _():
        rules = rules_svc.GetRules({"ConfigurationToken": state["va"]})
        return ", ".join(f"{r.Name}({r.Type})" for r in rules)
    _()

    @check("Analytics.CreateRules / ModifyRules / DeleteRules (line detector)")
    def _():
        rule = {
            "Name": "SmokeLine",
            "Type": "tt:LineDetector",
            "Parameters": {
                "SimpleItem": [{"Name": "Direction", "Value": "Any"}],
                "ElementItem": [{"Name": "Segments", "_value_1": None}],
            },
        }
        from lxml import etree
        seg = etree.Element(f"{TT}Polyline")
        for x, y in ((-0.5, 0.0), (0.5, 0.0)):
            etree.SubElement(seg, f"{TT}Point", x=str(x), y=str(y))
        rule["Parameters"]["ElementItem"][0]["_value_1"] = seg
        rules_svc.CreateRules({"ConfigurationToken": state["va"], "Rule": [rule]})
        got = {r.Name: r for r in rules_svc.GetRules({"ConfigurationToken": state["va"]})}
        assert "SmokeLine" in got
        rule["Parameters"]["SimpleItem"] = [{"Name": "Direction", "Value": "Left"}]
        rules_svc.ModifyRules({"ConfigurationToken": state["va"], "Rule": [rule]})
        rules_svc.DeleteRules({"ConfigurationToken": state["va"], "RuleName": ["SmokeLine"]})
        left = [r.Name for r in rules_svc.GetRules({"ConfigurationToken": state["va"]})]
        assert "SmokeLine" not in left, left
        return "created, modified, deleted"
    _()

    @check("Analytics.GetSupportedAnalyticsModules / GetAnalyticsModules")
    def _():
        sup = engine_svc.GetSupportedAnalyticsModules({"ConfigurationToken": state["va"]})
        mods = engine_svc.GetAnalyticsModules({"ConfigurationToken": state["va"]})
        return f"supported={[d.Name for d in sup.AnalyticsModuleDescription]} active={[m.Name for m in mods]}"
    _()

    events = cam.create_events_service()

    @check("Events.GetEventProperties lists RuleEngine analytics topics")
    def _():
        p = events.GetEventProperties()
        names = []
        for elm in p.TopicSet._value_1:
            names += [e.tag.split("}")[-1] for e in elm.iter() if isinstance(e.tag, str)]
        assert "RuleEngine" in names, names[:20]
        return f"{len(names)} nodes incl. " + ", ".join(sorted({n for n in names if n.endswith(('Detector', 'Aggregation', 'Recognition'))}))
    _()

    @check(f"Events.PullPoint receives analytics events (<= {a.seconds:g}s)")
    def _():
        events.CreatePullPointSubscription({"InitialTerminationTime": "PT60S"})
        pp = cam.create_pullpoint_service()
        seen: dict[str, int] = {}
        end = time.monotonic() + a.seconds
        while time.monotonic() < end and len(seen) < 2:
            msgs = pp.PullMessages({"Timeout": "PT3S", "MessageLimit": 100}).NotificationMessage
            for m in msgs:
                el = m.Message._value_1
                items = {i.get("Name"): i.get("Value") for i in el.iter(f"{TT}SimpleItem")}
                rule = items.get("Rule")
                if rule and rule != "MyMotionDetectorRule" and el.get("PropertyOperation") == "Changed":
                    data = {i.get("Name"): i.get("Value") for i in el.find(f"{TT}Data").iter(f"{TT}SimpleItem")}
                    seen[rule] = seen.get(rule, 0) + 1
                    state.setdefault("sample", f"{rule}: {data}")
        assert seen, "no analytics event"
        return f"{seen}; e.g. {state.get('sample')}"
    _()

    @check("RTSP metadata track (tools/metadata_probe.py, 4 s)")
    def _():
        uri = state["uri"].replace("rtsp://", f"rtsp://{a.user}:{a.password}@", 1)
        out = subprocess.run([sys.executable, str(Path(__file__).with_name("metadata_probe.py")), uri, "4", "--show", "0"],
                             capture_output=True, text=True, timeout=60)
        assert out.returncode == 0, out.stdout[-500:] + out.stderr[-500:]
        line = next((ln for ln in out.stdout.splitlines() if ln.startswith("metadata packets")), "")
        return line.split(":", 1)[-1].strip()
    _()

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
