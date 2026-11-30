# VirtualCamX — Features and Capabilities

This document lists everything VirtualCamX can do, with a short note on each feature, and says
plainly where its limits are. Read it to judge whether VirtualCamX covers your NVR test case.

> **In one line:** VirtualCamX turns one PC into a farm of software IP cameras. To an NVR each one looks like a
> real ONVIF camera (Profile S, T and M): the NVR can discover it, log in, stream from it, receive its events
> (including AI analytics), control its PTZ and imaging, and get its metadata. You also get tools to make cameras
> misbehave on purpose.

Status legend: ✅ works · 🟡 partial / simulated · 🔜 planned (not available yet)

---

## Contents

1. [Camera farm](#1-camera-farm)
2. [Camera identity and templates](#2-camera-identity-and-templates)
3. [Network and discovery](#3-network-and-discovery)
4. [Security and users](#4-security-and-users)
5. [ONVIF services](#5-onvif-services)
6. [Video and streaming](#6-video-and-streaming)
7. [Imaging, OSD and PTZ](#7-imaging-osd-and-ptz)
8. [Events and I/O](#8-events-and-io)
9. [AI analytics (Profile M)](#9-ai-analytics-profile-m)
10. [Fault injection](#10-fault-injection)
11. [ONVIF Inspector](#11-onvif-inspector)
12. [Manager web UI](#12-manager-web-ui)
13. [APIs](#13-apis)
14. [Deployment and operations](#14-deployment-and-operations)
15. [Test tools](#15-test-tools)
16. [Limits: what it does NOT do](#16-limits-what-it-does-not-do)
17. [Capacity and performance](#17-capacity-and-performance)
18. [Typical NVR test cases it covers](#18-typical-nvr-test-cases-it-covers)

---

## 1. Camera farm

| Feature | Status | Description |
|---|---|---|
| Many cameras on one PC | ✅ | Each camera gets its own port (default range 8001–8999, so up to ~999 cameras) on the PC's IP address. |
| Create one camera | ✅ | Pick a template, give it a name, and it starts at once. |
| Bulk create | ✅ | Create dozens of cameras at once with a name pattern such as `Lab-{n:03d}`. |
| Start / stop / restart | ✅ | Per camera or in bulk. A stopped camera disappears from the network like a powered-off camera. |
| Enable, disable, delete | ✅ | A disabled camera stays configured but does not start. Templates can be cloned to make new camera models. |
| Persistence | ✅ | All cameras are saved in SQLite and come back automatically after a server restart. |
| Export / import camera config | ✅ | Download a camera's full configuration as JSON and load it into another camera. |
| Bulk actions | ✅ | Select many cameras and start, stop, restart, reboot, enable, disable or delete them, fire events, inject faults or enable analytics on all of them. |

## 2. Camera identity and templates

| Feature | Status | Description |
|---|---|---|
| Built-in templates | ✅ | `bullet_2mp`, `bullet_4mp` (H.265 main), `dome_5mp` (with a MJPEG third stream), `ptz_2mp`, `lowend_720p`, plus the AI models `ai_bullet_4mp`, `ai_face_2mp`, `ai_lpr_2mp` and `ai_ptz_4mp`. |
| Custom templates | ✅ | Save any camera as a new template and reuse it. |
| Editable identity | ✅ | Manufacturer, model, firmware version, serial number, hardware ID, MAC address, hostname. The NVR sees whatever "vendor" you set. |
| ONVIF scopes | ✅ | Name, location, hardware and profile scopes; editable over ONVIF and in the UI. |
| Unique per camera | ✅ | Serial, MAC and endpoint UUID are generated for each camera, so an NVR never sees duplicates. |
| Firmware "upgrade" | 🟡 | Simulated: the firmware version changes and the camera reboots. No real file is flashed. |

## 3. Network and discovery

| Feature | Status | Description |
|---|---|---|
| WS-Discovery | ✅ | Answers NVR "Search devices" probes on UDP 3702, and sends Hello/Bye when a camera starts or stops. |
| Discoverable / NonDiscoverable | ✅ | Per camera, set from ONVIF or the UI. A non-discoverable camera must be added manually. |
| Network settings | 🟡 | Hostname, DNS, NTP, gateway, interfaces and protocols are stored and returned over ONVIF. They do not change the PC's real network. |
| Advertised IP | ✅ | Set `HOST_IP` to choose which network card's IP goes to NVRs; it is auto-detected otherwise. |
| One IP per camera ("IP mode") | 🔜 | Today all cameras share the PC's IP and differ by port. |

## 4. Security and users

| Feature | Status | Description |
|---|---|---|
| WS-Security UsernameToken | ✅ | Both PasswordDigest and PasswordText, with a configurable clock tolerance (`WSSEC_TIME_TOLERANCE_S`). |
| HTTP Digest auth | ✅ | Like real cameras. Per camera you can allow both methods or only one (`both`, `wsse`, `digest`). |
| Per-camera users | ✅ | Each camera has its own users with ONVIF levels Administrator, Operator and User. Manage them from ONVIF (`CreateUsers`, `SetUser`, `DeleteUsers`) or the UI. |
| Access levels enforced | ✅ | For example, a "User" account can watch but cannot reboot the camera or change settings. |
| Per-camera RTSP credentials | ✅ | RTSP uses the same users as ONVIF, separately for each camera. |
| Manager UI login | ✅ | JWT login. The default `admin`/`admin` must be changed on first login. |
| HTTPS / TLS | 🔜 | All traffic is plain HTTP/RTSP today. |

## 5. ONVIF services

ONVIF Profiles **S** (streaming), **T** (advanced streaming) and **M** (metadata and analytics).
Both SOAP 1.1 and SOAP 1.2 are supported.

| Service | Status | Main operations |
|---|---|---|
| **Device** | ✅ | GetDeviceInformation, GetCapabilities, GetServices, GetServiceCapabilities, Get/SetSystemDateAndTime, Get/SetHostname, network (interfaces, DNS, NTP, gateway, protocols, zero-config), Get/SetDiscoveryMode, Get/Set/Add/RemoveScopes, Get/Create/Set/DeleteUsers, SystemReboot, SetSystemFactoryDefault, GetSystemLog, GetSystemUris, relay outputs |
| **Media (Profile S)** | ✅ | Get/Create/DeleteProfile(s), video sources, video source and encoder configurations (+Options, Compatible), GetStreamUri, GetSnapshotUri, SetSynchronizationPoint, GetOSDs, Add/Remove configurations, metadata and video-analytics configurations |
| **Media2 (Profile T)** | ✅ | GetProfiles, Create/DeleteProfile, Add/RemoveConfiguration, video source and encoder configurations and options, GetVideoEncoderInstances, GetStreamUri, GetSnapshotUri, OSD (Get/Create/Set/Delete + options), metadata and analytics configurations |
| **Events** | ✅ | GetEventProperties, CreatePullPointSubscription, PullMessages, Renew, Unsubscribe, SetSynchronizationPoint, Seek, Subscribe (push / basic notification), topic filters (`tns1:RuleEngine//.` and so on) |
| **Imaging** | ✅ | Get/SetImagingSettings, GetOptions, focus Move/Stop/GetStatus |
| **PTZ** | ✅ | Nodes, configurations (+options), Continuous/Absolute/RelativeMove, Stop, GetStatus, Get/Set/Remove/GotoPreset, GotoHomePosition, SetHomePosition |
| **DeviceIO** | ✅ | Relay outputs (options, settings, state), digital inputs |
| **Analytics (Profile M)** | ✅ | GetSupportedRules, Get/Create/Modify/DeleteRules, GetRuleOptions, GetSupportedAnalyticsModules, Get/Create/Modify/DeleteAnalyticsModules, GetAnalyticsModuleOptions, GetSupportedMetadata |
| Recording / Replay (Profile G) | 🔜 | Not available. |
| Access control / Door (Profile A/C) | ❌ | Out of scope. |

Unsupported operations return a proper SOAP fault, as a real camera does.

## 6. Video and streaming

| Feature | Status | Description |
|---|---|---|
| Test pattern source | ✅ | `testsrc2`, SMPTE HD bars or Mandelbrot, generated live. |
| Your own footage | ✅ | Point a camera at a video file on disk by its path; nothing is uploaded. The file loops forever. |
| Still image source | ✅ | A JPEG/PNG shown as a continuous video. |
| RTSP relay source | ✅ | Re-stream another (real) camera through a virtual one. |
| Live source switching | ✅ | Change the footage while the NVR keeps recording. |
| Media library | ✅ | Register footage folders and pick files from them; shows duration, resolution and codec. |
| Main / sub / third streams | ✅ | Up to 3 streams per camera, each with its own resolution, fps, bitrate and codec. |
| Enable / disable a stream | ✅ | A toggle per stream (Streams tab). A disabled stream is not encoded (no CPU), has no RTSP path, and its profile disappears from ONVIF. With every stream off, FFmpeg does not run at all. |
| Codecs | ✅ | H.264 (Baseline/Main/High), H.265, MJPEG (third stream). CBR or VBR, GOP setting. |
| Change stream settings from the NVR | ✅ | `SetVideoEncoderConfiguration` really changes the video (resolution, fps, bitrate, codec). |
| Encode mode | ✅ | Full control: OSD, imaging, digital PTZ and analytics boxes are drawn into the video. CPU-heavy. |
| Passthrough mode | ✅ | Re-streams a pre-converted copy of the file without re-encoding. Very light, for large farms. No OSD/imaging/PTZ effects. |
| RTSP | ✅ | All cameras on one RTSP port (8554) via MediaMTX, over UDP, TCP or multicast (configurable with `RTSP_TRANSPORTS`). |
| JPEG snapshots | ✅ | HTTP snapshot URI per camera, with the same auth as ONVIF. |
| Live view in the browser | ✅ | WebRTC through a proxy in the server; the browser never sees RTSP passwords. |
| Audio | 🔜 | Streams are video-only. |

## 7. Imaging, OSD and PTZ

| Feature | Status | Description |
|---|---|---|
| Brightness, contrast, saturation | ✅ | Changed from the NVR or the UI and applied **live** to the video, without restarting the stream. |
| Day/night (IR cut) | ✅ | Night mode turns the picture grayscale. |
| Mirror / flip | ✅ | Applied to the video. |
| Sharpness, WDR, backlight, exposure, white balance, focus | 🟡 | Stored and reported over ONVIF; no visible effect on the picture. |
| OSD clock and camera name | ✅ | Burned into the video; position and format are configurable. Can be managed from ONVIF Media2 OSD calls. |
| OSD event alerts | ✅ | A short banner on the video when motion, an alarm or an AI event fires. |
| Digital PTZ | ✅ | Pan, tilt and zoom really move and zoom the picture (crop + scale), in encode mode. |
| PTZ presets and home | ✅ | Save, go to and delete presets; set and go to home. |
| PTZ status | ✅ | Position and moving/idle state are reported to the NVR. |
| Mechanical PTZ timing | 🟡 | Movement speed is simulated; it is not a real motor. |

## 8. Events and I/O

| Feature | Status | Description |
|---|---|---|
| Motion | ✅ | `VideoSource/MotionAlarm` and `RuleEngine/CellMotionDetector/Motion`. |
| Tamper | ✅ | `VideoSource/GlobalSceneChange/ImagingService`. |
| Video loss | ✅ | `VideoSource/SignalLoss`. |
| Digital inputs | ✅ | `Device/Trigger/DigitalInput`, with configurable idle state. |
| Relay outputs | ✅ | `Device/Trigger/Relay`. The NVR can switch them (bistable or monostable). |
| PullPoint | ✅ | The most common NVR method: the NVR pulls events. |
| Push (basic notification) | ✅ | The camera POSTs events to the NVR's address. |
| Initial state | ✅ | New subscriptions first receive the current state of every property. |
| Manual trigger | ✅ | Fire any event from the UI for one camera or many. |
| Schedules | ✅ | Repeat an event on a fixed interval or at random intervals. |
| Event log | ✅ | Every event is stored and can be searched in the Events page. |

## 9. AI analytics (Profile M)

Full wire-level detail (every event, XML samples, metadata stream): [`AI_EVENTS_REFERENCE.md`](AI_EVENTS_REFERENCE.md).

All of this is **simulated**: no real detection runs on the video. Virtual objects move through
the picture following a script. The NVR receives exactly what a real AI camera would send.

| Feature | Status | Description |
|---|---|---|
| AI camera templates | ✅ | Human/vehicle bullet, face dome, LPR bullet, AI PTZ. Any camera can also become an AI camera from its **Analytics** tab, or many at once from the bulk menu. |
| Object classes | ✅ | Human, Vehicle (car/truck/bus with color), Bike, Animal, Face, License plate. |
| Scenarios | ✅ | Quiet entrance, busy street, parking gate, perimeter at night, shop-door counting, loitering at an ATM, crowd stress test (60+ objects), or idle. |
| Reproducible scenes | ✅ | The same seed gives the same scene every run. |
| Scene tuning | ✅ | Density, speed, confidence range and false-positive (ghost) rate. |
| Spawn now | ✅ | Buttons such as "person crosses line", "person enters zone", "person loiters", "car drives by", "car with plate X at the gate" and "known face". |
| Rule: intrusion zone | ✅ | Polygon drawn on the live video. Event `RuleEngine/FieldDetector/ObjectsInside`. |
| Rule: line crossing | ✅ | Line with direction (any, left, right). Event `RuleEngine/LineDetector/Crossed`. |
| Rule: counting | ✅ | In/out counters with periodic reports and reset. Event `RuleEngine/CountAggregation/Counter`. |
| Rule: loitering | ✅ | Zone plus a time threshold. Event `RuleEngine/LoiteringDetector/ObjectIsLoitering`. |
| Rule: region motion | ✅ | Motion inside a zone. Event `RuleEngine/MotionRegionDetector/Motion`. |
| Face recognition | ✅ | Watch list of known faces (allow/block). Event `RuleEngine/Recognition/Face`. |
| License plate recognition | ✅ | Plate list with owner and allow/block. Event `RuleEngine/Recognition/LicensePlate`. |
| Object class filter, minimum confidence | ✅ | Per rule. |
| Metadata stream | ✅ | A `vnd.onvif.metadata` RTP track next to the video (stream path ends in `_ai`), carrying ONVIF `tt:MetadataStream` XML at up to 25 fps: object IDs, bounding boxes, center of gravity, class and confidence, vehicle info, plate text, object deletion, optional PTZ position and events. |
| ONVIF configuration | ✅ | Metadata and video-analytics configurations in Media and Media2 profiles; the Analytics service reads and writes rules and modules. |
| Boxes on the video | ✅ | Optional colored boxes burned into the picture (encode mode), plus AI alerts in the OSD. |
| Live view in the UI | ✅ | Boxes over the live video, rule drawing, counters, event list, metadata XML viewer. |
| AI faults | ✅ | Event storm, malformed metadata, metadata clock skew, metadata gap (see §10). |
| Vendor dialects | 🔜 | Topics are standard ONVIF. Hikvision/Dahua/Axis-style topics are planned. |
| Face/plate crop images | 🔜 | Metadata has no image references yet. |
| Detections replayed from real footage | 🔜 | Objects do not follow the real people/cars in your footage; they are synthetic. |

## 10. Fault injection

Make a camera fail on purpose and watch how the NVR copes. Faults can be timed (auto-clear after N
seconds) or stay on until cleared, and can be applied to many cameras at once.

| Fault | What happens |
|---|---|
| Camera offline | ONVIF/HTTP port closed and RTSP stopped. |
| Stream drop | All RTSP clients are kicked (optionally every N seconds). |
| Reboot | Offline for N seconds, then back with a new boot time. |
| Video freeze | Stream continues but the picture stops changing. |
| Video loss | Black frames plus a SignalLoss event. |
| Clock drift | Camera time is off by N seconds (tests WS-Security time checks and timestamps). |
| Slow ONVIF | Every SOAP response is delayed by N ms. |
| Password changed | All logins fail with NotAuthorized. |
| Flapping | Goes offline and online on a schedule. |
| ONVIF error | Chosen operations (e.g. `GetStreamUri`) return a SOAP fault. |
| AI event storm | Floods line-crossing events (N per second) to test NVR queues. |
| Bad metadata | N% of metadata frames are broken XML. |
| Metadata clock skew | Metadata timestamps are N seconds off from the video. |
| Metadata gap | Metadata stops while the video continues. |

## 11. ONVIF Inspector

| Feature | Status | Description |
|---|---|---|
| Request log | ✅ | Every SOAP request any NVR sent: time, client IP, camera, operation, user, result, duration. |
| Full XML | ✅ | Request and response bodies, pretty-printed. |
| Filters | ✅ | By camera, operation or client IP. |
| Use | — | Shows exactly which calls your NVR makes, in which order, and where it fails. |

## 12. Manager web UI

Open `http://<pc-ip>:9000`. Updates arrive in real time over WebSocket, so no page refreshes are needed.

| Page | What you get |
|---|---|
| **Dashboard** | Camera counts, bandwidth and CPU charts, live event feed, system health. |
| **Cameras** | Table or snapshot grid, search, multi-select bulk actions, `Ctrl+K` quick jump. |
| **Camera detail** | Live WebRTC video, copy-ready ONVIF/RTSP URLs, PTZ pad, and tabs: Overview, Identity, Network, Streams, Source, Image, OSD, Users, I/O & Events, Analytics, Faults, ONVIF, Log. |
| **Live Wall** | 1/4/9/16 layouts, page cycling, full-screen tile, red border on active alarms. |
| **Media** | Footage library and passthrough cache. |
| **Templates** | Built-in and custom templates. |
| **Events** | Event history and schedules. |
| **Faults** | Active faults across all cameras. |
| **Inspector** | ONVIF traffic (see §11). |
| **Settings** | Server health (FFmpeg/MediaMTX features found), runtime settings, Manager password, theme. |
| Themes | Dusk, Midnight, Daylight. All colors live in one file (`vcam_client/src/theme.css`). |
| Per-camera web page | 🔜 The "real camera" page at `http://<pc-ip>:<camera-port>/`. Its API is ready (§13); the page itself is being built. |

## 13. APIs

| API | Status | Description |
|---|---|---|
| Manager REST API | ✅ | `http://<pc-ip>:9000/api/v1/...` covers everything the UI does, so you can script test runs (create cameras, fire events, inject faults, read the inspector). Swagger docs at `/docs`. |
| WebSocket | ✅ | Live status, stats, events and analytics frames. |
| Per-camera web API | ✅ | On each camera port: login, device info, config sections, streams, image, OSD, relay, PTZ, users, reboot, factory reset, firmware, config export/import, log, live view. Like a real camera's web API. |

## 14. Deployment and operations

| Feature | Status | Description |
|---|---|---|
| Windows | ✅ | Main platform (developed and tested on Windows 10/11). |
| Linux | ✅ | Supported, mainly through Docker. |
| Docker | ✅ | One image containing the web UI, backend, MediaMTX and FFmpeg (`deploy/`). Host network on Linux (full features); bridge mode on Docker Desktop (no WS-Discovery, RTSP over TCP only). |
| One config file | ✅ | `vcam_server/.env`, used by both local runs and Docker. |
| Relative paths | ✅ | `bin/` and `data/` are relative to `vcam_server/`, so the folder can be copied to another PC. |
| Port conflicts | ✅ | Every port (manager, cameras, RTSP, RTP, WebRTC, API) is configurable, so it can run next to another MediaMTX (for example an NVR's). |
| Clean shutdown | ✅ | All FFmpeg/MediaMTX child processes stop with the server, even after a crash (Windows Job Object). |
| Health check | ✅ | `/api/v1/system/health` reports FFmpeg features, MediaMTX and discovery status. |

## 15. Test tools

| Tool | What it does |
|---|---|
| `tools/onvif_smoke.py` | Acts like an NVR and runs the whole ONVIF flow against a camera (31–35 checks). |
| `tools/onvif_analytics_smoke.py` | Profile M checks: analytics service, rules, events, metadata track (15 checks). |
| `tools/metadata_probe.py` | Reads a camera's metadata RTSP track and prints the XML, as an NVR would. |
| `tools/wsd_probe.py` | "Search devices" from the command line. |
| `pytest` | Unit tests, plus integration tests against a running camera. |

## 16. Limits: what it does NOT do

Know these before you rely on VirtualCamX for a test:

- **No real AI.** Analytics objects are synthetic and do not match what is in the footage. It tests the NVR's
  handling of AI events and metadata, not detection accuracy.
- **Not verified against every NVR.** The ONVIF services pass standard client tests and work with the NVRs
  tried so far. AI metadata rendering on third-party NVRs has not been confirmed yet, and some vendors expect
  their own topic names (vendor dialects are planned).
- **One IP for all cameras.** Cameras differ by port, not by IP address. An NVR that insists on port 80 or on
  one IP per device will not work until IP mode exists.
- **No audio, no HTTPS, no Profile G** (recording/replay on the camera), no edge storage / SD card.
- **Some imaging settings are cosmetic.** Sharpness, WDR, exposure, white balance and focus are only stored and
  reported.
- **Network settings are not applied.** Changing IP, DNS or NTP over ONVIF only updates what the camera reports.
- **Passthrough mode has no effects.** OSD, imaging, PTZ and on-video AI boxes need encode mode.
- **Docker Desktop (Windows/macOS):** no WS-Discovery (add cameras manually) and RTSP over TCP only.
- **Codecs:** H.264, H.265 and MJPEG only. Quality, bitrate and fps depend on FFmpeg and your CPU.
- **Per-camera web page** is still in progress.

## 17. Capacity and performance

| Mode | CPU per camera (approx.) | Good for |
|---|---|---|
| Encode (1080p main + sub) | ~1.2 cores | A few to ~10 cameras on a normal PC; full features. |
| Passthrough | ~0.04 cores | Large farms (50–200+ cameras) for load and recording tests. |
| Analytics | small per camera | Scene simulation is light; drawing boxes on the video needs encode mode. |

Tips: use passthrough for scale, lower resolutions/fps for encode cameras, and the `X264_PRESET`
setting to trade quality for CPU.

## 18. Typical NVR test cases it covers

- **Discovery and onboarding:** WS-Discovery, manual ONVIF add, wrong password, digest-only or WS-Security-only cameras, clock-skewed cameras.
- **Multi-vendor behavior:** different manufacturers, models, firmware, stream layouts and codecs (H.264/H.265).
- **Streaming:** main/sub/third streams, UDP/TCP, stream setting changes from the NVR, source switching while recording.
- **Robustness:** offline, reboot, flapping, stream drops, frozen or black video, slow or failing ONVIF calls, password changes.
- **Events:** motion, tamper, video loss, digital inputs, relays; PullPoint and push; event bursts and schedules.
- **PTZ:** moves, presets, home position, with the picture really moving.
- **AI / Profile M:** intrusion, line crossing, counting, loitering, face and plate events; bounding-box metadata; confidence filters; false positives; event storms and broken metadata.
- **Scale:** many cameras at once for load, bandwidth and recording-capacity tests.

---

See also: [`README.md`](../README.md) (setup and architecture), [`VCAMX_FEATURE_SPEC.md`](VCAMX_FEATURE_SPEC.md)
(detailed spec), [`deploy/README.md`](../deploy/README.md) (Docker).
