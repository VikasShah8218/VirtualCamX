# VirtualCamX — AI / ML Detection Events Reference (ONVIF Profile M)

This document explains exactly what a VirtualCamX **AI camera** does and what it sends to an NVR:
every analytics event, every field, when it fires, the metadata (bounding box) stream, the
configuration calls, and how to make each case happen. All XML samples below were **generated
by the VirtualCamX code itself**, so they match what goes on the wire (only namespaces are trimmed
and values are example values).

Use it to build and test an NVR's AI event handling: parsers, rule mapping, box drawing,
alarm logic, search and counters.

---

## Contents

1. [The big picture: three channels](#1-the-big-picture-three-channels)
2. [What the camera "sees": the simulated scene](#2-what-the-camera-sees-the-simulated-scene)
3. [Coordinates](#3-coordinates)
4. [How an NVR connects: step by step](#4-how-an-nvr-connects-step-by-step)
5. [Event message format](#5-event-message-format)
6. [Event catalog: every AI event with sample data](#6-event-catalog-every-ai-event-with-sample-data)
7. [PullPoint: full request / response](#7-pullpoint-full-request--response)
8. [Initial state when an NVR subscribes](#8-initial-state-when-an-nvr-subscribes)
9. [Push notifications (Notify)](#9-push-notifications-notify)
10. [Topic set (GetEventProperties)](#10-topic-set-geteventproperties)
11. [Metadata stream (bounding boxes over RTSP)](#11-metadata-stream-bounding-boxes-over-rtsp)
12. [Analytics service: rules and modules over ONVIF](#12-analytics-service-rules-and-modules-over-onvif)
13. [Media profiles: analytics + metadata configurations](#13-media-profiles-analytics--metadata-configurations)
14. [Worked timeline: one person, one car](#14-worked-timeline-one-person-one-car)
15. [Classic motion, OSD alerts and boxes on the video](#15-classic-motion-osd-alerts-and-boxes-on-the-video)
16. [AI faults (making the camera misbehave)](#16-ai-faults-making-the-camera-misbehave)
17. [Triggering every case (UI and REST)](#17-triggering-every-case-ui-and-rest)
18. [Default dummy data](#18-default-dummy-data)
19. [Timings and limits](#19-timings-and-limits)
20. [Not supported / to verify](#20-not-supported--to-verify)

---

## 1. The big picture: three channels

A real AI camera talks to an NVR over three separate channels. VirtualCamX implements all three:

| # | Channel | Transport | What travels | Who starts it |
|---|---|---|---|---|
| 1 | **Events** | ONVIF Events service (SOAP over HTTP, camera port) | "Something happened" messages: intrusion, line crossed, count changed, face/plate recognized | NVR pulls (**PullPoint**) or camera pushes (**Notify**) |
| 2 | **Metadata stream** | RTSP, an extra RTP track (`vnd.onvif.metadata`) next to the video | Every detected object in every analysed frame: ID, bounding box, class, confidence, vehicle type, plate. Optionally events too | NVR opens the RTSP URL (path ends in `_ai`) |
| 3 | **Configuration** | ONVIF Analytics + Media/Media2 services (SOAP) | Which rules exist (zones, lines, thresholds), which analytics modules run | NVR reads/writes when the user edits rules |

```
                 ┌────────────── VirtualCamX AI camera ──────────────┐
  scene sim ──▶  │ objects ─▶ rule engine ─▶ event broker ─┬─▶ PullPoint queue ◀── PullMessages (NVR)
 (people, cars)  │    │                                    ├─▶ Notify POST ───────▶ NVR consumer URL
                 │    │                                    └─▶ (also into metadata tt:Event)
                 │    └──────▶ metadata XML (N fps) ─▶ RTP track ─▶ RTSP camNNN/main_ai ─▶ NVR
                 │ Analytics service ◀──▶ rules / modules (GetRules, CreateRules, ...)        ◀─▶ NVR
                 └────────────────────────────────────────────────────────────────────┘
```

**Pull vs push in one line:** the camera does *not* call an API on the NVR unless the NVR asked
for push (`Subscribe`). Normally the NVR creates a PullPoint and keeps calling `PullMessages`;
the camera holds the request open until an event arrives (long poll) and returns it as XML.

---

## 2. What the camera "sees": the simulated scene

No neural network runs. A **scene simulator** moves virtual objects through the picture, and a
**rule engine** checks them against the rules, exactly as a camera's analytics would.

### Object classes

| Class | Extra data | Notes |
|---|---|---|
| `Human` | upper/lower clothing color (UI only, not sent) | Can carry a `Face` child object |
| `Face` | person ID, name, list (allow/block/unknown) | Always a child of a Human (`Parent` attribute); only detected when the person is close to the camera (lower part of the frame) |
| `Vehicle` | type (`Car`, `Truck`, `Bus`, `Motorcycle`, `Van`), color, plate number, country, list | 50% of cars use a plate from the plate list, the rest a random Indian-format plate (e.g. `MH12AB1234`) |
| `Bike` | — | |
| `Animal` | — | |

### Object behavior (what makes it realistic)

| Behavior | What happens |
|---|---|
| **Object IDs** | Integer, unique per camera run, increasing (1, 2, 3…). Same object = same ID in every frame and event. |
| **Paths** | `walk` (across the frame), `drive` (fast, across), `cross_line` (straight over a line rule), `enter_zone` (into a zone, waits 2–4 s, leaves), `loiter` (stays in a zone longer than its threshold), `gate` (car drives up, stops 2–4 s, drives on), `park` (car parks 20–60 s), `approach` (walks towards the camera; face visible), `ghost` (false positive). |
| **Perspective** | Boxes are bigger at the bottom of the frame and up to 50% smaller at the top. |
| **Occlusion** | Moving objects sometimes disappear for 0.2–0.6 s and come back with the **same ID** (like a real tracker). |
| **Box jitter** | In the metadata stream boxes move ±1% and confidence ±0.03 each frame (detector noise). |
| **Confidence** | Random per object inside the configured range (default 0.75–0.98). |
| **False positives** | `ghost` Humans: confidence 0.20–0.45, stand still 1–3 s, then vanish. Rate is configurable. |
| **Object ends** | When an object leaves the frame its ID goes into `ObjectTree/Delete` in the next metadata frame, and open per-object events close (`IsInside=false`, `IsLoitering=false`). |
| **Max objects** | 80 at the same time. |
| **Seed** | The same seed gives the same scene every run (reproducible tests). |

### Scenarios (continuous traffic)

| Scenario | What it generates (per minute, at density ×1) |
|---|---|
| Idle | Nothing: only manual spawns |
| Quiet entrance | 4 people approaching (90% show face) + 2 walking by |
| Busy street | 14 people, 8 cars, 3 bikes, 0.5 animals |
| Parking gate | 3 cars at the gate (plates read), 1 parking car, 3 people |
| Perimeter (night) | 0.6 intruders crossing the line, 0.5 animals |
| Shop door counting | 10 people crossing the counting line both ways |
| Loitering at ATM | 0.7 loiterers + 3 passers-by |
| Stress: crowd | 60 people, 20 cars, 10 bikes (throughput test) |

Arrivals are random (Poisson), scaled by **density** (×0.1–×5); movement scaled by **speed** (×0.2–×5).

---

## 3. Coordinates

Everything (rules, boxes, points) uses the **ONVIF normalized coordinate system**:

```
 (-1, 1) ┌──────────────────────┐ (1, 1)        x: -1 = left edge,   +1 = right edge
         │                      │               y: -1 = bottom edge, +1 = top edge
         │        (0, 0)        │               (y goes UP, unlike pixels)
         │                      │
 (-1,-1) └──────────────────────┘ (1,-1)
```

- **BoundingBox:** `left`, `top`, `right`, `bottom`. Because y goes up, `top` > `bottom`.
- To pixels: `px = (x + 1) / 2 × width`, `py = (1 − y) / 2 × height`.
- An object's **position** for zone and line checks is its **foot point** (bottom-center of the box), as real detectors use.
  For faces and plates (recognition zones) the box **center** is used.

---

## 4. How an NVR connects: step by step

What a typical NVR does with a VirtualCamX AI camera, and what it gets back:

| Step | NVR call | Camera answer (AI-relevant part) |
|---|---|---|
| 1 | WS-Discovery Probe | Scopes include `onvif://www.onvif.org/Profile/M` and `onvif://www.onvif.org/type/video_analytics` |
| 2 | `GetCapabilities` / `GetServices` | Lists the **Analytics** service (`/onvif/analytics_service`, ns `http://www.onvif.org/ver20/analytics/wsdl`) with `RuleSupport`, `AnalyticsModuleSupport`, `SupportedMetadata` = true |
| 3 | `GetProfiles` (Media or Media2) | Main and sub profiles contain a **VideoAnalyticsConfiguration** (`VideoAnalyticsConfig_1`) and a **MetadataConfiguration** (`MetadataConfig_1`) — see §13 |
| 4 | `GetEventProperties` | Topic tree with the `RuleEngine/...` topics for the rule types in use — see §10 |
| 5 | `CreatePullPointSubscription` (filter e.g. `tns1:RuleEngine//.`) | A subscription address; then immediately queued **Initialized** messages — see §8 |
| 6 | `PullMessages` loop (e.g. Timeout `PT10S`, MessageLimit 100) | Returns as soon as events exist, otherwise after the timeout with no messages — see §7 |
| 7 | `GetStreamUri` on the AI profile | `rtsp://<host>:8554/camNNN/main_ai` (`_ai` = video + metadata track) |
| 8 | RTSP DESCRIBE / SETUP / PLAY | Video track(s) + `m=application … vnd.onvif.metadata/90000` track — see §11 |
| 9 | (optional) `GetRules`, `GetSupportedRules`, `CreateRules`, `ModifyRules`… | Rule list / descriptions; changes apply live — see §12 |

---

## 5. Event message format

Every AI event is a standard ONVIF `wsnt:NotificationMessage`:

```xml
<wsnt:NotificationMessage>
  <wsnt:Topic Dialect="http://www.onvif.org/ver10/tev/topicExpression/ConcreteSet">tns1:RuleEngine/FieldDetector/ObjectsInside</wsnt:Topic>
  <wsnt:Message>
    <tt:Message UtcTime="2026-11-29T10:15:30Z" PropertyOperation="Changed">
      <tt:Source>   <!-- WHICH rule fired -->
        <tt:SimpleItem Name="VideoSourceConfigurationToken" Value="VideoSourceConfig_1"/>
        <tt:SimpleItem Name="VideoAnalyticsConfigurationToken" Value="VideoAnalyticsConfig_1"/>
        <tt:SimpleItem Name="Rule" Value="Intrusion-1"/>
      </tt:Source>
      <tt:Key>      <!-- WHICH object (only for per-object properties) -->
        <tt:SimpleItem Name="ObjectId" Value="17"/>
      </tt:Key>
      <tt:Data>     <!-- WHAT the new state is -->
        <tt:SimpleItem Name="IsInside" Value="true"/>
      </tt:Data>
    </tt:Message>
  </wsnt:Message>
</wsnt:NotificationMessage>
```

| Part | Meaning |
|---|---|
| `Topic` | Event type. Always `tns1:` (`http://www.onvif.org/ver10/topics`). |
| `UtcTime` | Camera clock time (affected by the *Clock drift* fault). |
| `PropertyOperation` | `Initialized` (current state sent when you subscribe), `Changed` (state changed / event happened). VirtualCamX does not send `Deleted`. |
| `Source` | Always the same three items for AI events. `Rule` = the rule's name, as returned by `GetRules`. |
| `Key` | `ObjectId` for per-object properties (intrusion, loitering). One property per object. |
| `Data` | The state or event details. |

**Property vs one-shot events:**
- **Property** events (`IsProperty=true`) describe a **state** that turns on and later off (inside → not inside).
  The camera only sends them when the value **changes**; repeating the same value is suppressed.
- **One-shot** events (`IsProperty=false`) are **moments**: a line was crossed, a plate was read. Every one is sent.

---

## 6. Event catalog: every AI event with sample data

Summary:

| Rule type (UI) | ONVIF rule type | Topic | Property? | Key | Data |
|---|---|---|---|---|---|
| Intrusion / field | `tt:FieldDetector` | `RuleEngine/FieldDetector/ObjectsInside` | yes, per object | `ObjectId` | `IsInside` |
| Line crossing | `tt:LineDetector` | `RuleEngine/LineDetector/Crossed` | no | — | `ObjectId`, `ClassTypes` |
| Counting | `tt:CountAggregation` | `RuleEngine/CountAggregation/Counter` | yes, per rule | — | `Count`, `In`, `Out` |
| Loitering | `tt:LoiteringDetector` | `RuleEngine/LoiteringDetector/ObjectIsLoitering` | yes, per object | `ObjectId` | `IsLoitering` |
| Region motion | `tt:MotionRegionDetector` | `RuleEngine/MotionRegionDetector/Motion` | yes, per rule | — | `State` |
| Face recognition | `tt:FaceRecognition` | `RuleEngine/Recognition/Face` | no | — | `ObjectId`, `PersonId`, `Name`, `Likelihood`, `List` |
| License plate | `tt:LicensePlateRecognition` | `RuleEngine/Recognition/LicensePlate` | no | — | `ObjectId`, `PlateNumber`, `Country`, `Likelihood`, `List` |
| (classic) cell motion | `tt:CellMotionDetector` | `RuleEngine/CellMotionDetector/Motion` | yes | — | `IsMotion` |

All rules also have **class filter** (which object classes count) and **minimum confidence**
(objects below it are ignored). Hidden (occluded) objects are ignored while hidden.

### 6.1 Intrusion / field detector — `ObjectsInside`

**Fires when** an object of an allowed class has its foot point enter the rule's polygon
→ `IsInside=true` for that `ObjectId`. When it leaves the polygon, leaves the frame or is
occluded → `IsInside=false`. Several objects inside = several independent properties.

```xml
<!-- object 17 enters -->
<tt:Message UtcTime="2026-11-29T10:15:30Z" PropertyOperation="Changed">
  <tt:Source>
    <tt:SimpleItem Name="VideoSourceConfigurationToken" Value="VideoSourceConfig_1"/>
    <tt:SimpleItem Name="VideoAnalyticsConfigurationToken" Value="VideoAnalyticsConfig_1"/>
    <tt:SimpleItem Name="Rule" Value="Intrusion-1"/>
  </tt:Source>
  <tt:Key><tt:SimpleItem Name="ObjectId" Value="17"/></tt:Key>
  <tt:Data><tt:SimpleItem Name="IsInside" Value="true"/></tt:Data>
</tt:Message>

<!-- object 17 leaves (a few seconds later): same Source + Key, IsInside="false" -->
<tt:Data><tt:SimpleItem Name="IsInside" Value="false"/></tt:Data>
```

### 6.2 Line crossing — `LineDetector/Crossed`

**Fires once** each time an allowed object's foot point crosses the rule's polyline in the
allowed direction.

Direction (rule parameter `Direction`): stand on the line's **first point** and look towards the
**second point**. `Left` = the object ends up on your left, `Right` = on your right, `Any` = both.

```xml
<tt:Message UtcTime="2026-11-29T10:15:30Z" PropertyOperation="Changed">
  <tt:Source>
    <tt:SimpleItem Name="VideoSourceConfigurationToken" Value="VideoSourceConfig_1"/>
    <tt:SimpleItem Name="VideoAnalyticsConfigurationToken" Value="VideoAnalyticsConfig_1"/>
    <tt:SimpleItem Name="Rule" Value="LineCrossing-1"/>
  </tt:Source>
  <tt:Data>
    <tt:SimpleItem Name="ObjectId" Value="17"/>
    <tt:SimpleItem Name="ClassTypes" Value="Human"/>   <!-- Human | Vehicle | Bike | Animal -->
  </tt:Data>
</tt:Message>
```

### 6.3 Counting — `CountAggregation/Counter`

A counting line. Crossing to the **left** side (see 6.2) adds to `In`, to the **right** side adds to `Out`;
`Count` = In + Out. Sent when the totals change: immediately (`ReportTimeInterval` = `PT0S`, default),
or at most once per interval (e.g. `PT60S` = a minute report). Counters can be reset from the UI/API;
the next report then starts from 0.

```xml
<tt:Message UtcTime="2026-11-29T10:15:30Z" PropertyOperation="Changed">
  <tt:Source>
    <tt:SimpleItem Name="VideoSourceConfigurationToken" Value="VideoSourceConfig_1"/>
    <tt:SimpleItem Name="VideoAnalyticsConfigurationToken" Value="VideoAnalyticsConfig_1"/>
    <tt:SimpleItem Name="Rule" Value="Counter-1"/>
  </tt:Source>
  <tt:Data>
    <tt:SimpleItem Name="Count" Value="12"/>
    <tt:SimpleItem Name="In" Value="8"/>
    <tt:SimpleItem Name="Out" Value="4"/>
  </tt:Data>
</tt:Message>
```

### 6.4 Loitering — `LoiteringDetector/ObjectIsLoitering`

Each allowed object inside the polygon has a timer. When it has been inside for
`TimeThreshold` (default `PT10S`) → `IsLoitering=true`. When it leaves / disappears → `IsLoitering=false`.
Leaving the zone resets that object's timer.

```xml
<tt:Message UtcTime="2026-11-29T10:15:40Z" PropertyOperation="Changed">
  <tt:Source>
    <tt:SimpleItem Name="VideoSourceConfigurationToken" Value="VideoSourceConfig_1"/>
    <tt:SimpleItem Name="VideoAnalyticsConfigurationToken" Value="VideoAnalyticsConfig_1"/>
    <tt:SimpleItem Name="Rule" Value="Loitering-1"/>
  </tt:Source>
  <tt:Key><tt:SimpleItem Name="ObjectId" Value="33"/></tt:Key>
  <tt:Data><tt:SimpleItem Name="IsLoitering" Value="true"/></tt:Data>
</tt:Message>
```

### 6.5 Region motion — `MotionRegionDetector/Motion`

One state per rule: `State=true` as soon as any allowed **moving** object is in the polygon;
`State=false` after 1 s with no motion there.

```xml
<tt:Message UtcTime="2026-11-29T10:15:30Z" PropertyOperation="Changed">
  <tt:Source>
    <tt:SimpleItem Name="VideoSourceConfigurationToken" Value="VideoSourceConfig_1"/>
    <tt:SimpleItem Name="VideoAnalyticsConfigurationToken" Value="VideoAnalyticsConfig_1"/>
    <tt:SimpleItem Name="Rule" Value="RegionMotion-1"/>
  </tt:Source>
  <tt:Data><tt:SimpleItem Name="State" Value="true"/></tt:Data>
</tt:Message>
```

### 6.6 Face recognition — `Recognition/Face`

A `Face` object (child of a Human) that stays inside the rule zone (or anywhere, if the rule
has no polygon) for **0.5 s** is "recognized" **once**. The face is matched against the face list:
known → its `PersonId`, `Name` and `List` (`allow` / `block`); otherwise `PersonId=""`,
`Name="Unknown"`, `List="unknown"`. About 60% of random faces are known people.

```xml
<tt:Message UtcTime="2026-11-29T10:15:31Z" PropertyOperation="Changed">
  <tt:Source>
    <tt:SimpleItem Name="VideoSourceConfigurationToken" Value="VideoSourceConfig_1"/>
    <tt:SimpleItem Name="VideoAnalyticsConfigurationToken" Value="VideoAnalyticsConfig_1"/>
    <tt:SimpleItem Name="Rule" Value="Face-1"/>
  </tt:Source>
  <tt:Data>
    <tt:SimpleItem Name="ObjectId" Value="18"/>          <!-- the Face object; its Parent is the Human -->
    <tt:SimpleItem Name="PersonId" Value="B001"/>
    <tt:SimpleItem Name="Name" Value="Unknown suspect"/>
    <tt:SimpleItem Name="Likelihood" Value="0.93"/>
    <tt:SimpleItem Name="List" Value="block"/>           <!-- allow | block | unknown -->
  </tt:Data>
</tt:Message>
```

### 6.7 License plate recognition — `Recognition/LicensePlate`

A `Vehicle` with a plate that stays inside the rule zone for **0.5 s** is read **once**.
`List` comes from the plate list (`allow` / `block`), or `unknown` for plates not in it.

```xml
<tt:Message UtcTime="2026-11-29T10:15:33Z" PropertyOperation="Changed">
  <tt:Source>
    <tt:SimpleItem Name="VideoSourceConfigurationToken" Value="VideoSourceConfig_1"/>
    <tt:SimpleItem Name="VideoAnalyticsConfigurationToken" Value="VideoAnalyticsConfig_1"/>
    <tt:SimpleItem Name="Rule" Value="LPR-1"/>
  </tt:Source>
  <tt:Data>
    <tt:SimpleItem Name="ObjectId" Value="21"/>
    <tt:SimpleItem Name="PlateNumber" Value="KA05XY9999"/>
    <tt:SimpleItem Name="Country" Value="IN"/>
    <tt:SimpleItem Name="Likelihood" Value="0.88"/>
    <tt:SimpleItem Name="List" Value="block"/>
  </tt:Data>
</tt:Message>
```

### 6.8 Classic motion driven by objects

With **"Motion from objects"** on (default), any moving, non-ghost object also raises the
classic motion events, so NVRs without Profile M support still react:
`tns1:VideoSource/MotionAlarm` (`State`) and `tns1:RuleEngine/CellMotionDetector/Motion`
(`IsMotion`, Rule `MyMotionDetectorRule`). They turn off 2 s after the last movement.

```xml
<tt:Message UtcTime="2026-11-29T10:15:30Z" PropertyOperation="Changed">
  <tt:Source>
    <tt:SimpleItem Name="VideoSourceConfigurationToken" Value="VideoSourceConfig_1"/>
    <tt:SimpleItem Name="VideoAnalyticsConfigurationToken" Value="VideoAnalyticsConfig_1"/>
    <tt:SimpleItem Name="Rule" Value="MyMotionDetectorRule"/>
  </tt:Source>
  <tt:Data><tt:SimpleItem Name="IsMotion" Value="true"/></tt:Data>
</tt:Message>
```

---

## 7. PullPoint: full request / response

### 7.1 Create the subscription

```xml
<!-- NVR → camera  POST http://192.168.1.17:8005/onvif/events_service -->
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
            xmlns:tev="http://www.onvif.org/ver10/events/wsdl"
            xmlns:wsnt="http://docs.oasis-open.org/wsn/b-2">
  <s:Header><!-- WS-Security UsernameToken --></s:Header>
  <s:Body>
    <tev:CreatePullPointSubscription>
      <tev:Filter>
        <wsnt:TopicExpression Dialect="http://www.onvif.org/ver10/tev/topicExpression/ConcreteSet">tns1:RuleEngine//.</wsnt:TopicExpression>
      </tev:Filter>
      <tev:InitialTerminationTime>PT60S</tev:InitialTerminationTime>
    </tev:CreatePullPointSubscription>
  </s:Body>
</s:Envelope>
```

```xml
<!-- camera → NVR -->
<tev:CreatePullPointSubscriptionResponse>
  <tev:SubscriptionReference>
    <wsa:Address>http://192.168.1.17:8005/onvif/subscription/5f3c2a9e</wsa:Address>
  </tev:SubscriptionReference>
  <wsnt:CurrentTime>2026-11-29T10:15:00Z</wsnt:CurrentTime>
  <wsnt:TerminationTime>2026-11-29T10:16:00Z</wsnt:TerminationTime>
</tev:CreatePullPointSubscriptionResponse>
```

**Topic filters** supported: exact topics (`tns1:RuleEngine/LineDetector/Crossed`), a whole subtree
(`tns1:RuleEngine//.`), `*` wildcards per level, and several joined with `|`
(`tns1:RuleEngine//.|tns1:VideoSource//.`). No filter = all topics.

### 7.2 Pull messages

```xml
<!-- NVR → camera  POST http://192.168.1.17:8005/onvif/subscription/5f3c2a9e -->
<tev:PullMessages>
  <tev:Timeout>PT10S</tev:Timeout>
  <tev:MessageLimit>100</tev:MessageLimit>
</tev:PullMessages>
```

The camera **waits up to `Timeout`** for events. As soon as one or more exist it answers with up
to `MessageLimit` of them (oldest first). If nothing happens, it answers after the timeout with no
messages, and the NVR simply pulls again.

```xml
<!-- camera → NVR: a person entered the zone and crossed the line -->
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
            xmlns:tev="http://www.onvif.org/ver10/events/wsdl"
            xmlns:wsnt="http://docs.oasis-open.org/wsn/b-2"
            xmlns:tt="http://www.onvif.org/ver10/schema"
            xmlns:tns1="http://www.onvif.org/ver10/topics">
  <s:Body>
    <tev:PullMessagesResponse>
      <tev:CurrentTime>2026-11-29T10:15:31Z</tev:CurrentTime>
      <tev:TerminationTime>2026-11-29T10:16:31Z</tev:TerminationTime>

      <wsnt:NotificationMessage>
        <wsnt:Topic Dialect="http://www.onvif.org/ver10/tev/topicExpression/ConcreteSet">tns1:RuleEngine/FieldDetector/ObjectsInside</wsnt:Topic>
        <wsnt:Message>
          <tt:Message UtcTime="2026-11-29T10:15:30Z" PropertyOperation="Changed">
            <tt:Source>
              <tt:SimpleItem Name="VideoSourceConfigurationToken" Value="VideoSourceConfig_1"/>
              <tt:SimpleItem Name="VideoAnalyticsConfigurationToken" Value="VideoAnalyticsConfig_1"/>
              <tt:SimpleItem Name="Rule" Value="Intrusion-1"/>
            </tt:Source>
            <tt:Key><tt:SimpleItem Name="ObjectId" Value="17"/></tt:Key>
            <tt:Data><tt:SimpleItem Name="IsInside" Value="true"/></tt:Data>
          </tt:Message>
        </wsnt:Message>
      </wsnt:NotificationMessage>

      <wsnt:NotificationMessage>
        <wsnt:Topic Dialect="http://www.onvif.org/ver10/tev/topicExpression/ConcreteSet">tns1:RuleEngine/LineDetector/Crossed</wsnt:Topic>
        <wsnt:Message>
          <tt:Message UtcTime="2026-11-29T10:15:31Z" PropertyOperation="Changed">
            <tt:Source>
              <tt:SimpleItem Name="VideoSourceConfigurationToken" Value="VideoSourceConfig_1"/>
              <tt:SimpleItem Name="VideoAnalyticsConfigurationToken" Value="VideoAnalyticsConfig_1"/>
              <tt:SimpleItem Name="Rule" Value="LineCrossing-1"/>
            </tt:Source>
            <tt:Data>
              <tt:SimpleItem Name="ObjectId" Value="17"/>
              <tt:SimpleItem Name="ClassTypes" Value="Human"/>
            </tt:Data>
          </tt:Message>
        </wsnt:Message>
      </wsnt:NotificationMessage>
    </tev:PullMessagesResponse>
  </s:Body>
</s:Envelope>
```

**Keep-alive:** every `PullMessages` extends the subscription so an NVR that keeps pulling never
loses it. `Renew` and `Unsubscribe` also work. An expired or unknown subscription returns a SOAP
fault `ter:ResourceUnknown`; the NVR should create a new one.

---

## 8. Initial state when an NVR subscribes

Right after `CreatePullPointSubscription` / `Subscribe` (and after `SetSynchronizationPoint`), the
first pull returns the **current value of every property** that matches the filter, with
`PropertyOperation="Initialized"`:

| Property | Initial message |
|---|---|
| Each **counting** rule | `Count=0 In=0 Out=0` (or the current totals) |
| Each **region motion** rule | `State=false` (or current) |
| Objects **currently inside** an intrusion zone | `IsInside=true` with their `ObjectId` key |
| Objects **currently loitering** | `IsLoitering=true` with their `ObjectId` key |
| Classic topics | MotionAlarm, CellMotion, tamper, signal loss, digital inputs, relays |

```xml
<tt:Message UtcTime="2026-11-29T10:15:00Z" PropertyOperation="Initialized">
  <tt:Source>
    <tt:SimpleItem Name="VideoSourceConfigurationToken" Value="VideoSourceConfig_1"/>
    <tt:SimpleItem Name="VideoAnalyticsConfigurationToken" Value="VideoAnalyticsConfig_1"/>
    <tt:SimpleItem Name="Rule" Value="Counter-1"/>
  </tt:Source>
  <tt:Data>
    <tt:SimpleItem Name="Count" Value="0"/>
    <tt:SimpleItem Name="In" Value="0"/>
    <tt:SimpleItem Name="Out" Value="0"/>
  </tt:Data>
</tt:Message>
```

One-shot events (line crossing, face, plate) have no state, so they are never sent as `Initialized`.

---

## 9. Push notifications (Notify)

If the NVR uses `wsnt:Subscribe` with a `ConsumerReference` URL instead of PullPoint, the camera
**POSTs** events to that URL as they happen (up to 20 messages per request):

```xml
<!-- camera → NVR  POST <ConsumerReference/Address> -->
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" ...>
  <s:Header>
    <wsa:Action>http://docs.oasis-open.org/wsn/bw-2/NotificationConsumer/Notify</wsa:Action>
  </s:Header>
  <s:Body>
    <wsnt:Notify>
      <wsnt:NotificationMessage>
        <wsnt:SubscriptionReference>
          <wsa:Address>http://192.168.1.17:8005/onvif/subscription/9b1d07c4</wsa:Address>
        </wsnt:SubscriptionReference>
        <wsnt:Topic Dialect="http://www.onvif.org/ver10/tev/topicExpression/ConcreteSet">tns1:RuleEngine/Recognition/LicensePlate</wsnt:Topic>
        <wsnt:Message>
          <tt:Message UtcTime="2026-11-29T10:15:33Z" PropertyOperation="Changed">
            <!-- same Source / Data as §6.7 -->
          </tt:Message>
        </wsnt:Message>
      </wsnt:NotificationMessage>
    </wsnt:Notify>
  </s:Body>
</s:Envelope>
```

The message content is identical to PullPoint; only the delivery differs. The NVR must `Renew`
before the termination time.

---

## 10. Topic set (GetEventProperties)

The camera announces **only the analytics topics for rule types it actually has** (plus the
classic topics). Example (part) for the default AI camera:

```xml
<wstop:TopicSet>
  <tns1:RuleEngine>
    <FieldDetector>
      <ObjectsInside wstop:topic="true">
        <tt:MessageDescription IsProperty="true">
          <tt:Source>
            <tt:SimpleItemDescription Name="VideoSourceConfigurationToken" Type="tt:ReferenceToken"/>
            <tt:SimpleItemDescription Name="VideoAnalyticsConfigurationToken" Type="tt:ReferenceToken"/>
            <tt:SimpleItemDescription Name="Rule" Type="xs:string"/>
          </tt:Source>
          <tt:Key>
            <tt:SimpleItemDescription Name="ObjectId" Type="xs:integer"/>
          </tt:Key>
          <tt:Data>
            <tt:SimpleItemDescription Name="IsInside" Type="xs:boolean"/>
          </tt:Data>
        </tt:MessageDescription>
      </ObjectsInside>
    </FieldDetector>
    <LineDetector>
      <Crossed wstop:topic="true">
        <tt:MessageDescription IsProperty="false">
          <tt:Source> <!-- same 3 items --> </tt:Source>
          <tt:Data>
            <tt:SimpleItemDescription Name="ObjectId" Type="xs:integer"/>
            <tt:SimpleItemDescription Name="ClassTypes" Type="tt:ClassType"/>
          </tt:Data>
        </tt:MessageDescription>
      </Crossed>
    </LineDetector>
    <CountAggregation>
      <Counter wstop:topic="true">
        <tt:MessageDescription IsProperty="true">
          <tt:Source> <!-- same 3 items --> </tt:Source>
          <tt:Data>
            <tt:SimpleItemDescription Name="Count" Type="xs:nonNegativeInteger"/>
            <tt:SimpleItemDescription Name="In" Type="xs:nonNegativeInteger"/>
            <tt:SimpleItemDescription Name="Out" Type="xs:nonNegativeInteger"/>
          </tt:Data>
        </tt:MessageDescription>
      </Counter>
    </CountAggregation>
    <LoiteringDetector>
      <ObjectIsLoitering wstop:topic="true"> <!-- IsProperty=true, Key ObjectId, Data IsLoitering --> </ObjectIsLoitering>
    </LoiteringDetector>
    <!-- MotionRegionDetector/Motion, Recognition/Face, Recognition/LicensePlate when such rules exist -->
    <CellMotionDetector><Motion wstop:topic="true"> ... </Motion></CellMotionDetector>
  </tns1:RuleEngine>
  <tns1:VideoSource> ... MotionAlarm, GlobalSceneChange, SignalLoss ... </tns1:VideoSource>
  <tns1:Device> ... DigitalInput, Relay ... </tns1:Device>
</wstop:TopicSet>
```

Adding a rule of a new type (from the UI or `CreateRules`) adds its topic to the set immediately.

---

## 11. Metadata stream (bounding boxes over RTSP)

### 11.1 Where it is

Profiles that carry a MetadataConfiguration (main and sub on AI cameras) return a stream URI
ending in **`_ai`**:

```
rtsp://admin:admin123@192.168.1.17:8554/cam005/main_ai   ← video + metadata
rtsp://admin:admin123@192.168.1.17:8554/cam005/main      ← plain video (still available)
```

### 11.2 SDP (RTSP DESCRIBE)

```
v=0
o=- 0 0 IN IP4 127.0.0.1
s=cam005/main_ai
c=IN IP4 0.0.0.0
t=0 0
m=video 0 RTP/AVP 96
a=rtpmap:96 H264/90000
a=fmtp:96 packetization-mode=1; sprop-parameter-sets=...
a=control:trackID=0
m=application 0 RTP/AVP 107
a=rtpmap:107 vnd.onvif.metadata/90000
a=control:trackID=1
```

(MediaMTX serves it, so exact control URLs can differ slightly. Look for `vnd.onvif.metadata`.)

### 11.3 RTP packets

| Item | Value |
|---|---|
| Payload type | 107, clock 90 kHz |
| Content | One complete `tt:MetadataStream` XML document per analysed frame, UTF-8, uncompressed |
| Fragmentation | Split into ≤1200-byte packets, same RTP timestamp; **marker bit on the last packet** of each document |
| RTCP | Sender Reports every 2 s map RTP time to wall clock (to line boxes up with video) |
| Rate | `fps` of the metadata configuration: 1–25 documents/s (default 10) |
| Transport | Whatever the NVR picks: RTSP over TCP (interleaved) or UDP |

### 11.4 A full metadata document

Example frame with a person (17), their face (18), a car with a plate (21), object 12 that just
left, and the line-crossing event embedded:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<tt:MetadataStream xmlns:tt="http://www.onvif.org/ver10/schema"
                   xmlns:wsnt="http://docs.oasis-open.org/wsn/b-2"
                   xmlns:tns1="http://www.onvif.org/ver10/topics"
                   xmlns:wsa="http://www.w3.org/2005/08/addressing">
  <tt:VideoAnalytics>
    <tt:Frame UtcTime="2026-11-29T10:15:30.240Z" Source="VideoAnalyticsConfig_1">
      <tt:Object ObjectId="17">
        <tt:Appearance>
          <tt:Shape>
            <tt:BoundingBox left="-0.2495" top="-0.24" right="-0.1505" bottom="-0.6"/>
            <tt:CenterOfGravity x="-0.2" y="-0.42"/>
          </tt:Shape>
          <tt:Class>
            <tt:Type Likelihood="0.91">Human</tt:Type>
          </tt:Class>
        </tt:Appearance>
      </tt:Object>
      <tt:Object ObjectId="18" Parent="17">
        <tt:Appearance>
          <tt:Shape>
            <tt:BoundingBox left="-0.2188" top="0.03" right="-0.1813" bottom="-0.03"/>
            <tt:CenterOfGravity x="-0.2" y="0"/>
          </tt:Shape>
          <tt:Class>
            <tt:Type Likelihood="0.93">Face</tt:Type>
          </tt:Class>
        </tt:Appearance>
      </tt:Object>
      <tt:Object ObjectId="21">
        <tt:Appearance>
          <tt:Shape>
            <tt:BoundingBox left="0.215" top="-0.4225" right="0.585" bottom="-0.7"/>
            <tt:CenterOfGravity x="0.4" y="-0.5612"/>
          </tt:Shape>
          <tt:Class>
            <tt:Type Likelihood="0.88">Vehicle</tt:Type>
          </tt:Class>
          <tt:VehicleInfo>
            <tt:Type Likelihood="0.88">Car</tt:Type>
          </tt:VehicleInfo>
          <tt:LicensePlateInfo>
            <tt:PlateNumber Likelihood="0.88">KA05XY9999</tt:PlateNumber>
            <tt:CountryCode>IN</tt:CountryCode>
          </tt:LicensePlateInfo>
        </tt:Appearance>
      </tt:Object>
      <tt:ObjectTree>
        <tt:Delete ObjectId="12"/>
      </tt:ObjectTree>
    </tt:Frame>
  </tt:VideoAnalytics>
  <tt:Event>
    <wsnt:NotificationMessage>
      <wsnt:Topic Dialect="http://www.onvif.org/ver10/tev/topicExpression/ConcreteSet">tns1:RuleEngine/LineDetector/Crossed</wsnt:Topic>
      <wsnt:Message>
        <tt:Message UtcTime="2026-11-29T10:15:30Z" PropertyOperation="Changed">
          <tt:Source>
            <tt:SimpleItem Name="VideoSourceConfigurationToken" Value="VideoSourceConfig_1"/>
            <tt:SimpleItem Name="VideoAnalyticsConfigurationToken" Value="VideoAnalyticsConfig_1"/>
            <tt:SimpleItem Name="Rule" Value="LineCrossing-1"/>
          </tt:Source>
          <tt:Data>
            <tt:SimpleItem Name="ObjectId" Value="17"/>
            <tt:SimpleItem Name="ClassTypes" Value="Human"/>
          </tt:Data>
        </tt:Message>
      </wsnt:Message>
    </wsnt:NotificationMessage>
  </tt:Event>
</tt:MetadataStream>
```

### 11.5 Field reference

| Element | Meaning |
|---|---|
| `Frame/@UtcTime` | Analysis time **with milliseconds**; NVRs match it to the video frame |
| `Frame/@Source` | Video analytics configuration name |
| `Object/@ObjectId` | Tracker ID (stable across frames and events) |
| `Object/@Parent` | For `Face`: the ID of the Human it belongs to |
| `BoundingBox` | Normalized box (§3); `top` > `bottom` |
| `CenterOfGravity` | Box center |
| `Class/Type` + `@Likelihood` | Class and confidence (0–1) |
| `VehicleInfo/Type` | `Car`, `Truck`, `Bus`, `Motorcycle`, `Van` |
| `LicensePlateInfo` | `PlateNumber` (+ confidence) and `CountryCode` |
| `ObjectTree/Delete` | Objects that ended since the previous frame |
| `tt:Event` | Events that happened since the previous document (if "events in metadata" is on) |
| `tt:PTZ` | Pan/tilt/zoom position (if PTZ status is on, PTZ cameras only) |

Every visible object is in **every** frame (not only changes). An empty scene gives an empty `Frame`.

### 11.6 Variants (settings in the Analytics tab → Metadata)

**Class schema = "candidate"** (older Analytics 1.x style, some NVRs expect it):

```xml
<tt:Class>
  <tt:ClassCandidate>
    <tt:Type>Human</tt:Type>
    <tt:Likelihood>0.91</tt:Likelihood>
  </tt:ClassCandidate>
</tt:Class>
```

**PTZ status on** (PTZ cameras), added after `tt:VideoAnalytics`:

```xml
<tt:PTZ>
  <tt:PTZStatus>
    <tt:Position>
      <tt:PanTilt x="0.25" y="-0.1"/>
      <tt:Zoom x="0.4"/>
    </tt:Position>
    <tt:UtcTime>2026-11-29T10:15:30.240Z</tt:UtcTime>
  </tt:PTZStatus>
</tt:PTZ>
```

| Setting | Effect |
|---|---|
| `fps` 1–25 | Documents per second |
| Analytics on/off | Include `tt:VideoAnalytics` (objects) or not |
| Events on/off | Include `tt:Event` or not |
| PTZ status | Include `tt:PTZ` |
| Class schema | `type` (default) or `candidate` |

---

## 12. Analytics service: rules and modules over ONVIF

Endpoint: `http://<host>:<camera-port>/onvif/analytics_service`. The `ConfigurationToken` in
every call is `VideoAnalyticsConfig_1`. Changes made here appear in the Manager UI immediately,
and vice versa.

### 12.1 Operations

| Operation | What the camera does |
|---|---|
| `GetServiceCapabilities` | RuleSupport, AnalyticsModuleSupport, RuleOptionsSupported, AnalyticsModuleOptionsSupported, SupportedMetadata = true |
| `GetSupportedRules` | 7 rule types with their parameters and the event (topic, source, key, data) each one raises |
| `GetRules` | Current rules |
| `GetRuleOptions` | Polygon 3–10 points, polyline 2–8 points |
| `CreateRules` | Add rules. Errors: `ter:RuleAlreadyExistent`, `ter:TooManyRules` (max 8 per type, 2 for face/LPR), `ter:InvalidRule` (unknown type) |
| `ModifyRules` | Change rules. Error: `ter:RuleNotExistent` |
| `DeleteRules` | Remove rules by name. Error: `ter:RuleNotExistent` |
| `GetSupportedAnalyticsModules` | Cell motion, object detection, face recognition, LPR engines |
| `GetAnalyticsModules` | Current modules |
| `GetAnalyticsModuleOptions` | Sensitivity 0–100 |
| `Create/Modify/DeleteAnalyticsModules` | Manage modules (errors `ter:NameAlreadyExistent`, `ter:NameNotExistent`) |
| `GetSupportedMetadata` | Object classes the camera can classify |

On a camera without analytics every call returns `ter:ActionNotSupported / ter:AnalyticsNotSupported`.

### 12.2 GetRules response (default AI camera)

```xml
<tan:GetRulesResponse>
  <tan:Rule Name="Intrusion-1" Type="tt:FieldDetector">
    <tt:Parameters>
      <tt:SimpleItem Name="ClassFilter" Value="Human Vehicle"/>
      <tt:ElementItem Name="Field">
        <tt:Polygon>
          <tt:Point x="-0.9" y="-0.95"/>
          <tt:Point x="0.9" y="-0.95"/>
          <tt:Point x="0.9" y="0.2"/>
          <tt:Point x="-0.9" y="0.2"/>
        </tt:Polygon>
      </tt:ElementItem>
    </tt:Parameters>
  </tan:Rule>
  <tan:Rule Name="LineCrossing-1" Type="tt:LineDetector">
    <tt:Parameters>
      <tt:SimpleItem Name="ClassFilter" Value="Human"/>
      <tt:SimpleItem Name="Direction" Value="Any"/>
      <tt:ElementItem Name="Segments">
        <tt:Polyline>
          <tt:Point x="-0.95" y="-0.3"/>
          <tt:Point x="0.95" y="-0.3"/>
        </tt:Polyline>
      </tt:ElementItem>
    </tt:Parameters>
  </tan:Rule>
  <tan:Rule Name="Counter-1" Type="tt:CountAggregation">
    <tt:Parameters>
      <tt:SimpleItem Name="ClassFilter" Value="Human"/>
      <tt:SimpleItem Name="Direction" Value="Any"/>
      <tt:SimpleItem Name="ReportTimeInterval" Value="PT0S"/>
      <tt:ElementItem Name="Segments">
        <tt:Polyline>
          <tt:Point x="0" y="-0.95"/>
          <tt:Point x="0" y="0.6"/>
        </tt:Polyline>
      </tt:ElementItem>
    </tt:Parameters>
  </tan:Rule>
  <tan:Rule Name="Loitering-1" Type="tt:LoiteringDetector">
    <tt:Parameters>
      <tt:SimpleItem Name="ClassFilter" Value="Human"/>
      <tt:SimpleItem Name="TimeThreshold" Value="PT10S"/>
      <tt:ElementItem Name="Field">
        <tt:Polygon>
          <tt:Point x="0.3" y="-0.9"/>
          <tt:Point x="0.9" y="-0.9"/>
          <tt:Point x="0.9" y="0"/>
          <tt:Point x="0.3" y="0"/>
        </tt:Polygon>
      </tt:ElementItem>
    </tt:Parameters>
  </tan:Rule>
</tan:GetRulesResponse>
```

### 12.3 Rule parameters accepted

| Parameter | Kind | Rules | Example |
|---|---|---|---|
| `ClassFilter` | SimpleItem | all | `Human Vehicle` (space separated: Human, Face, Vehicle, Bike, Animal) |
| `Field` | ElementItem `tt:Polygon` | field, loitering, region motion, face, LPR | 3–10 points |
| `Segments` | ElementItem `tt:Polyline` | line, counting | 2–8 points |
| `Direction` | SimpleItem | line, counting | `Any`, `Left`, `Right` |
| `TimeThreshold` | SimpleItem (duration) | loitering | `PT10S` |
| `ReportTimeInterval` | SimpleItem (duration) | counting | `PT0S`, `PT60S` |
| `MinLikelihood` | SimpleItem | all | `0.6` |

### 12.4 CreateRules request (NVR draws a new zone)

```xml
<tan:CreateRules>
  <tan:ConfigurationToken>VideoAnalyticsConfig_1</tan:ConfigurationToken>
  <tan:Rule Name="BackDoor" Type="tt:FieldDetector">
    <tt:Parameters>
      <tt:SimpleItem Name="ClassFilter" Value="Human"/>
      <tt:SimpleItem Name="MinLikelihood" Value="0.6"/>
      <tt:ElementItem Name="Field">
        <tt:Polygon>
          <tt:Point x="-0.5" y="-0.9"/>
          <tt:Point x="0.0" y="-0.9"/>
          <tt:Point x="0.0" y="0.0"/>
          <tt:Point x="-0.5" y="0.0"/>
        </tt:Polygon>
      </tt:ElementItem>
    </tt:Parameters>
  </tan:Rule>
</tan:CreateRules>
```

From the next tick the rule is live: objects entering that polygon raise
`ObjectsInside` events with `Rule="BackDoor"`.

### 12.5 Analytics modules (GetAnalyticsModules)

```xml
<tan:AnalyticsModule Name="MyCellMotionModule" Type="tt:CellMotionEngine">
  <tt:Parameters>
    <tt:SimpleItem Name="Sensitivity" Value="50"/>
    <tt:ElementItem Name="Layout">
      <tt:CellLayout Columns="22" Rows="18">
        <tt:Transformation>
          <tt:Translate x="-1" y="-1"/>
          <tt:Scale x="0.090909" y="0.111111"/>
        </tt:Transformation>
      </tt:CellLayout>
    </tt:ElementItem>
  </tt:Parameters>
</tan:AnalyticsModule>
<tan:AnalyticsModule Name="MyObjectDetector" Type="tt:ObjectDetection">
  <tt:Parameters>
    <tt:SimpleItem Name="Sensitivity" Value="50"/>
    <tt:SimpleItem Name="ClassFilter" Value="Human Vehicle Bike Animal"/>
  </tt:Parameters>
</tan:AnalyticsModule>
<!-- face camera adds: <tan:AnalyticsModule Name="MyFaceRecognizer" Type="tt:FaceRecognitionEngine"> -->
<!-- LPR camera adds:  <tan:AnalyticsModule Name="MyPlateReader" Type="tt:LicensePlateRecognitionEngine"> -->
```

---

## 13. Media profiles: analytics + metadata configurations

On AI cameras the **main** and **sub** profiles (`Profile_1`, `Profile_2`) contain both
configurations. Both are available in Media (Profile S) and Media2 (Profile T):

| Call | Media | Media2 |
|---|---|---|
| List metadata configs | `GetMetadataConfigurations` | `GetMetadataConfigurations` |
| Options | `GetMetadataConfigurationOptions` | `GetMetadataConfigurationOptions` |
| Change | `SetMetadataConfiguration` | `SetMetadataConfiguration` |
| Analytics configs | `GetVideoAnalyticsConfigurations`, `SetVideoAnalyticsConfiguration` | `GetAnalyticsConfigurations` |
| Attach / detach | `AddMetadataConfiguration`, `AddVideoAnalyticsConfiguration`, `Remove…` | `AddConfiguration` / `RemoveConfiguration` (Type `Metadata`, `Analytics`) |

**VideoAnalyticsConfiguration** (in the profile): token `VideoAnalyticsConfig_1`, with
`AnalyticsEngineConfiguration` (the modules, §12.5) and `RuleEngineConfiguration` (the
classic `MyMotionDetectorRule` cell motion rule + all rules from §12.2).

**MetadataConfiguration** (in the profile):

```xml
<tt:MetadataConfiguration token="MetadataConfig_1">     <!-- Media2 adds CompressionType="None" -->
  <tt:Name>MetadataConfig_1</tt:Name>
  <tt:UseCount>2</tt:UseCount>
  <!-- PTZ cameras only: -->
  <tt:PTZStatus><tt:Status>false</tt:Status><tt:Position>false</tt:Position></tt:PTZStatus>
  <tt:Events>
    <tt:Filter>
      <wsnt:TopicExpression Dialect="http://www.onvif.org/ver10/tev/topicExpression/ConcreteSet">tns1:RuleEngine//.|tns1:VideoSource//.|tns1:Device//.</wsnt:TopicExpression>
    </tt:Filter>
  </tt:Events>
  <tt:Analytics>true</tt:Analytics>
  <tt:Multicast>
    <tt:Address><tt:Type>IPv4</tt:Type><tt:IPv4Address>0.0.0.0</tt:IPv4Address></tt:Address>
    <tt:Port>0</tt:Port><tt:TTL>1</tt:TTL><tt:AutoStart>false</tt:AutoStart>
  </tt:Multicast>
  <tt:SessionTimeout>PT60S</tt:SessionTimeout>
</tt:MetadataConfiguration>
```

`SetMetadataConfiguration` from the NVR changes `Analytics`, `Events` and `PTZStatus` live in the
metadata stream (events are on when the request contains an `Events` element, off when it doesn't). Removing the metadata configuration from a profile makes its stream URI go back
to the plain path (no `_ai`).

---

## 14. Worked timeline: one person, one car

AI camera with the default rules (Intrusion-1, LineCrossing-1, Counter-1, Loitering-1),
metadata at 10 fps, NVR pulling events and playing `main_ai`.

| Time | Scene | Events (PullPoint) | Metadata stream |
|---|---|---|---|
| 0.0 s | Person enters from the left | `CellMotionDetector IsMotion=true`, `MotionAlarm State=true` | Object 17 `Human 0.91` appears in every frame from now on |
| 1.2 s | Feet enter the intrusion zone | `ObjectsInside` Key 17 `IsInside=true` | (box keeps moving) |
| 2.5 s | Crosses the horizontal line | `LineDetector/Crossed` `ObjectId=17 ClassTypes=Human` | Same event also inside `tt:Event` of the next document |
| 3.1 s | Hidden behind something for 0.4 s | `ObjectsInside` Key 17 `IsInside=false` | Object 17 missing for ~4 frames |
| 3.5 s | Visible again, still in the zone | `ObjectsInside` Key 17 `IsInside=true` | Object 17 back with the **same ID** |
| 4.0 s | Crosses the vertical counting line to its left | `Counter Count=1 In=1 Out=0` | |
| 6.0 s | Leaves the frame | `ObjectsInside` Key 17 `IsInside=false` | `ObjectTree/Delete ObjectId=17` once, then gone |
| 8.0 s | No movement for 2 s | `IsMotion=false`, `MotionAlarm State=false` | Empty frames |
| 10 s | Car `KA05XY9999` drives to the gate (LPR camera) | | Object 21 `Vehicle` + `VehicleInfo Car` + `LicensePlateInfo KA05XY9999` |
| 10.5 s | 0.5 s in the LPR zone | `Recognition/LicensePlate PlateNumber=KA05XY9999 List=block` | OSD shows `PLATE KA05XY9999` |

The occlusion step (3.1–3.5 s) is deliberate: a good NVR should not raise two separate intrusion
alarms for the same object ID.

---

## 15. Classic motion, OSD alerts and boxes on the video

| Feature | Description |
|---|---|
| Motion from objects | Moving objects also raise classic motion events (§6.8). Can be turned off. |
| OSD alerts | On the video (encode mode): `INTRUSION`, `LINE CROSSING`, `LOITERING`, `FACE <name>`, `PLATE <number>` flash briefly when the event fires. |
| Boxes on the video | Optional (Analytics tab → "Draw boxes"): colored boxes burned into the picture, up to 8 at a time, encode mode only. Useful to check that the NVR's own drawn boxes line up with the picture. |
| Manager UI | Analytics tab: live boxes over the video, draw rules, counters, recent AI events, last metadata documents (XML viewer). |

---

## 16. AI faults (making the camera misbehave)

From the camera's **Faults** tab or the Faults page:

| Fault | Parameters | What the NVR receives |
|---|---|---|
| **AI event storm** | `events_per_s` (default 50) | Flood of `LineDetector/Crossed` events with random ObjectIds (on the first line rule, or `Rule="StormRule"`). Tests queues and rate limiting. |
| **Bad metadata** | `percent` (default 20) | That share of metadata documents is cut in half → invalid XML. Tests parser robustness. |
| **Metadata clock skew** | `offset_s` (default 5) | Metadata `UtcTime` is N seconds off from the video. Tests box/video alignment. |
| **Metadata gap** | — | Metadata track stops sending while video continues. Tests timeouts / "no analytics" state. |

The general faults also affect AI behavior: *Clock drift* shifts all event times, *Offline* /
*Reboot* end subscriptions (the NVR must resubscribe), *Slow ONVIF* delays PullMessages answers.

---

## 17. Triggering every case (UI and REST)

### From the Manager UI (camera → Analytics tab)

| Want | Do |
|---|---|
| Continuous traffic | Pick a **Scenario**, set density/speed |
| One intrusion | **Person enters zone** |
| One line crossing / count | **Person crosses line** |
| Loitering | **Person loiters** (stays past the threshold) |
| Known / blocked face | **Person showing their face** → pick a person from the list → Send |
| Blocked plate | **Vehicle with plate** → `KA05XY9999` → Send |
| False positives | **False positives** slider |
| Low confidence | **Confidence** range slider (test the NVR's confidence filter) |
| New rule | **Add rule** → draw on the video → Save |
| Reset counter | Counter's reset button |

### From the REST API (`http://<host>:9000`, JWT login required)

```http
POST /api/v1/cameras/5/analytics/spawn
{ "cls": "Human", "path": "cross_line", "rule": "LineCrossing-1", "count": 1 }

POST /api/v1/cameras/5/analytics/spawn
{ "cls": "Vehicle", "path": "gate", "attrs": { "plate": "KA05XY9999", "country": "IN", "list": "block" } }

POST /api/v1/cameras/5/analytics/spawn
{ "cls": "Human", "path": "approach", "attrs": { "face": "B001" } }      // "" = random, "unknown" = stranger

POST /api/v1/cameras/5/analytics/spawn
{ "cls": "Human", "path": "walk", "waypoints": [[-1.1, -0.5], [0, -0.6], [1.1, -0.4]] }   // your own path

POST /api/v1/cameras/5/analytics/clear                        // remove all objects
POST /api/v1/cameras/5/analytics/counters/Counter-1/reset
GET  /api/v1/cameras/5/analytics/metadata?limit=5             // last metadata documents
GET  /api/v1/cameras/5/analytics/events?limit=50              // last AI events
GET  /api/v1/cameras/5/analytics                              // full analytics config
PUT  /api/v1/cameras/5/analytics                              // replace config (rules, scenario, lists...)
POST /api/v1/cameras/5/analytics/enable   { "kind": "ai" }    // ai | face | lpr
POST /api/v1/analytics/bulk   { "ids": [5,6,7], "enable": "ai", "scenario": "busy_street", "density": 2 }
```

`path` values: `walk`, `drive`, `cross_line`, `enter_zone`, `loiter`, `gate`, `park`, `approach`.
`count` up to 50 per call.

### From the command line (acts like an NVR)

```bat
py tools\onvif_analytics_smoke.py 192.168.1.17 8005
py tools\metadata_probe.py rtsp://admin:admin123@192.168.1.17:8554/cam005/main_ai 5
```

---

## 18. Default dummy data

### Default rules per template

| Template | Modules | Rules | Scenario |
|---|---|---|---|
| `ai_bullet_4mp`, `ai_ptz_4mp` | MyCellMotionModule, MyObjectDetector | `Intrusion-1` (field, Human+Vehicle), `LineCrossing-1` (line, Human), `Counter-1` (counting, Human), `Loitering-1` (10 s, Human) | Busy street |
| `ai_face_2mp` | + MyFaceRecognizer | `Face-1` (whole frame), `Entrance-1` (field, Human) | Quiet entrance |
| `ai_lpr_2mp` | + MyPlateReader | `LPR-1` (plate zone), `GateLine-1` (line, Vehicle) | Parking gate |

### Face list

| PersonId | Name | List |
|---|---|---|
| `P001` | Aarav Mehta | allow |
| `P002` | Priya Nair | allow |
| `B001` | Unknown suspect | **block** |

### Plate list

| Plate | Owner | Country | List |
|---|---|---|---|
| `MH12AB1234` | Staff car | IN | allow |
| `DL3CAF0001` | Visitor | IN | allow |
| `KA05XY9999` | Blocked vehicle | IN | **block** |

Random plates look like `<state code><2 digits><2 letters><4 digits>`, e.g. `TN07QK4821`
(state codes MH, DL, KA, TN, GJ, UP, RJ, HR, WB, TS). Both lists are editable per camera.

### Fixed tokens

| Item | Value |
|---|---|
| Video source | `VideoSource_1` |
| Video source configuration | `VideoSourceConfig_1` |
| Video analytics configuration | `VideoAnalyticsConfig_1` |
| Metadata configuration | `MetadataConfig_1` |
| Profiles | `Profile_1` (main), `Profile_2` (sub); a third-stream profile, if the template has one, gets no metadata |
| Classic motion rule | `MyMotionDetectorRule` |

---

## 19. Timings and limits

| Item | Value |
|---|---|
| Analysis / metadata rate | 1–25 per second (default 10); rules are checked at the same rate |
| Face / plate recognition delay | 0.5 s in the zone |
| Region motion off delay | 1 s |
| Classic motion off delay | 2 s |
| Loitering threshold | configurable (default 10 s) |
| Counting report interval | configurable (default: every change) |
| Max objects in the scene | 80 |
| Rules per type | 8 (face, LPR: 2) |
| Event queue per subscription | 1000 (oldest dropped when full) |
| Push batch | up to 20 messages per Notify |
| Subscription default lifetime | 60 s (extended by every PullMessages) |
| PullMessages defaults | Timeout `PT10S`, MessageLimit 100 |
| Max subscriptions per camera | `MAX_SUBSCRIPTIONS_PER_CAMERA` setting |
| Metadata RTP packet size | ≤1200 bytes; RTCP SR every 2 s |

---

## 20. Not supported / to verify

| Item | Status |
|---|---|
| Real detection on your footage | ❌ Objects are synthetic; they don't follow the people/cars in the video file |
| Face / plate **crop images** (`tt:ImageRef`, embedded JPEG) | 🔜 planned |
| Human attributes in metadata (clothing color, gender, age) | ❌ shown in the UI only (schemas differ between vendors) |
| Vendor-specific topics (Hikvision, Dahua, Axis…) | 🔜 planned; today all topics are standard ONVIF |
| `Seek`, `GetCurrentMessage` | ❌ return a SOAP fault |
| Message content filters (`ItemFilter`) | ❌ ignored; only topic filters apply |
| `PropertyOperation="Deleted"` | ❌ not sent; ended objects send `false` instead |
| Metadata over multicast, compressed metadata (EXI/GZIP) | ❌ |
| Topic names marked "VERIFY" | 🟡 Loitering, Face and LicensePlate topic/rule names follow the ONVIF Analytics spec as best known; they still need checking against a real Profile M camera capture |

---

See also: [`FEATURES.md`](FEATURES.md) (all features), [`../README.md`](../README.md).
