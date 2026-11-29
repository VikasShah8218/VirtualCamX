"""Read an RTSP stream like an NVR and check its ONVIF metadata track.

    py tools/metadata_probe.py rtsp://admin:admin123@192.168.1.8:8554/cam001/main_ai [seconds] [--show N]

Prints the SDP, metadata frame rate, objects per frame, events seen, video packets, and the first
N metadata documents (pretty XML). Works against any ONVIF camera that serves metadata over RTSP/TCP
(Basic auth only, which MediaMTX accepts).
"""
import asyncio
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lxml import etree  # noqa: E402

from app.analytics.rtp_meta import depacketize  # noqa: E402
from app.analytics.rtsp import RtspClient, control_url, media_control, split_sdp  # noqa: E402

TT = "{http://www.onvif.org/ver10/schema}"


async def probe(url: str, seconds: float, show: int) -> int:
    c = RtspClient(url)
    await c.connect()
    r = await c.request("DESCRIBE", c.url, {"Accept": "application/sdp"})
    sdp = r.body.decode("utf-8", "replace")
    print("---- SDP ----\n" + sdp.strip())
    base = r.headers.get("content-base", c.url + "/")
    _, medias = split_sdp(sdp)
    meta_ch = None
    for i, m in enumerate(medias):
        if "vnd.onvif.metadata" in " ".join(m):
            meta_ch = 2 * i
        await c.request("SETUP", control_url(base, media_control(m), i), {"Transport": f"RTP/AVP/TCP;unicast;interleaved={2 * i}-{2 * i + 1}"})
    if meta_ch is None:
        print("\nFAIL: no vnd.onvif.metadata track in the SDP")
        return 1
    await c.request("PLAY", c.url, {"Range": "npt=0.000-"})

    packets, video, rtcp = [], 0, 0
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            item = await asyncio.wait_for(c.read_item(), timeout=max(0.1, end - time.monotonic()))
        except asyncio.TimeoutError:
            break
        if isinstance(item, tuple):
            ch, data = item
            if ch == meta_ch:
                packets.append(data)
            elif ch == meta_ch + 1:
                rtcp += 1
            elif ch % 2 == 0:
                video += 1
    c.close()

    docs = depacketize(packets)
    objects, classes, events, bad = [], Counter(), Counter(), 0
    for d in docs:
        try:
            root = etree.fromstring(d)
        except etree.XMLSyntaxError:
            bad += 1
            continue
        objs = root.findall(f".//{TT}Object")
        objects.append(len(objs))
        for o in objs:
            t = o.find(f".//{TT}Type")
            classes[t.text if t is not None else "?"] += 1
        for topic in root.iter("{http://docs.oasis-open.org/wsn/b-2}Topic"):
            events[topic.text] += 1
    print(f"\n---- {seconds:g}s ----")
    print(f"video RTP packets : {video}")
    print(f"metadata packets  : {len(packets)}  -> documents: {len(docs)} ({len(docs) / seconds:.1f}/s), invalid XML: {bad}")
    print(f"metadata RTCP SR  : {rtcp}")
    if objects:
        print(f"objects / frame   : avg {sum(objects) / len(objects):.1f}, max {max(objects)}")
    print(f"classes           : {dict(classes)}")
    print(f"events in stream  : {dict(events)}")
    for d in docs[-show:] if show else []:
        print("\n" + etree.tostring(etree.fromstring(d), pretty_print=True).decode())
    return 0 if docs and not bad else 1


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    show = int(sys.argv[sys.argv.index("--show") + 1]) if "--show" in sys.argv else 1
    if not args:
        print(__doc__)
        sys.exit(2)
    if "--show" in sys.argv:
        args = [a for a in args if a != str(show)]
    sys.exit(asyncio.run(probe(args[0], float(args[1]) if len(args) > 1 else 5.0, show)))
