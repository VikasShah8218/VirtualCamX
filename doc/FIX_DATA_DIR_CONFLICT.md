# Fix: VirtualCamX and Shah-NVR share one data folder under USM (MediaMTX conflict)

Status: **code applied 2026-11-30** (section 3, edits 1–10 + test `tests/test_settings.py`); **server steps (section 4) still to do on shah-ho-1** · Found 2026-11-30 on `shah-ho-1` (Head Office PC) · Scope: `vcam_server` only

This is a hand-off for the agent that applies the fix. Section 1 explains the problem, section 2 the
solution, section 3 the exact edits, section 4 the steps on the server, section 5 how to check it.

---

## 1. The problem

### What the user saw
On `shah-ho-1` the VirtualCamX MediaMTX server does not run, and the Shah-NVR media node has no live
video and no recording.

### What is really happening
1. Both projects run under **USM** (Universal Service Manager), a Windows service.
2. USM's service definition (`E:\Drive-1\Universal-Service-Manager\service_manager\usm-service.xml`)
   sets an environment variable **for USM itself**:
   `DATA_DIR=E:\Drive-1\USM-Data`.
3. USM starts every managed service with a copy of its own environment
   (`service_manager\app\processes\launch.py`, `base = dict(os.environ)`), so **every child process
   inherits `DATA_DIR=E:\Drive-1\USM-Data`**.
4. `vcam_server/settings/settings.py` reads `data_dir` with pydantic-settings. pydantic-settings
   matches environment names **case-insensitively** and an **OS environment variable beats `.env`**.
   So the inherited `DATA_DIR` overrides `DATA_DIR=data` in `vcam_server/.env`.
   The Shah-NVR media node has the same behaviour, so it also uses `E:\Drive-1\USM-Data`.
5. Both programs write their MediaMTX config to `<data_dir>/mediamtx.yml`
   (VirtualCamX: `app/streams/mediamtx.py:106`). **Both write the same file:
   `E:\Drive-1\USM-Data\mediamtx.yml`.**

### Timeline seen on the server
| Time | Event |
|---|---|
| 29 Nov 17:02 | Shah-NVR media node starts its MediaMTX with the NVR config (RTSP 8554, HLS 8888, API 9997). |
| 29 Nov 18:53 | vcam_server starts and **overwrites** `USM-Data\mediamtx.yml` with the VirtualCamX config. |
| right after | MediaMTX reloads its config file when it changes, so the **NVR's MediaMTX switches to the VirtualCamX config** (user `vcam_pub`, WebRTC 8890, API 9897). NVR ports 8554 / 8888 / 9997 close: NVR live and recording stop. |
| then | VirtualCamX's own MediaMTX cannot start: its ports (8890, 9897) are already held by the NVR's MediaMTX. |

So the root cause is **one shared config file** (from the shared data folder). The port conflict is a
**result** of it: the two projects' own `.env` ports do not clash.

### Other files that ended up shared in `E:\Drive-1\USM-Data`
`vcam.db` (current VirtualCamX database, newer than `vcam_server\data\vcam.db`), `osd\`, `snapshots\`,
`cache\`, `fonts\`, `logs\mediamtx.log`, and the NVR's `node_state.sqlite3`.

---

## 2. The solution

Give VirtualCamX **its own environment name** for the data folder: **`VCAMX_DATA_DIR`**.
USM (and any other parent process) only sets `DATA_DIR`, so it can no longer redirect VirtualCamX.

- The settings field keeps its Python name `data_dir`, so **no other code changes**
  (`get_settings()` and `app/streams/mediamtx.py` stay as they are).
- The field gets `validation_alias="VCAMX_DATA_DIR"`. With an alias set, pydantic-settings reads only
  the alias, so an inherited `DATA_DIR` is ignored.
- Docker keeps forcing the container path, now under the new name.

Not in scope (separate tasks): the same fix for the Shah-NVR media node; stopping USM from passing its
own `DATA_DIR` to children (USM code).

---

## 3. Exact edits (repo `VirtualCamX`)

| # | File | Line | Change |
|---|---|---|---|
| 1 | `vcam_server/settings/settings.py` | 9 | Also import `Field` from `pydantic`. |
| 2 | `vcam_server/settings/settings.py` | 22 | `data_dir: Path = Path("data")` → keep the name `data_dir`, make it `Field(Path("data"), validation_alias="VCAMX_DATA_DIR")`. Add a short comment: own name so a parent process's `DATA_DIR` (USM) cannot override it. |
| 3 | `vcam_server/.env` | 20 | `DATA_DIR=data` → `VCAMX_DATA_DIR=data` (git-ignored file: edit it on every PC that runs VirtualCamX, including `E:\Drive-1\VirtualCamX\vcam_server\.env` on shah-ho-1). |
| 4 | `vcam_server/.env.example` | 20 | `DATA_DIR=data` → `VCAMX_DATA_DIR=data`. |
| 5 | `deploy/docker-compose.yml` | 32 | `DATA_DIR: /data` → `VCAMX_DATA_DIR: /data`. |
| 6 | `deploy/docker-compose.bridge.yml` | 29 | `DATA_DIR: /data` → `VCAMX_DATA_DIR: /data`. |
| 7 | `deploy/Dockerfile` | 55 | `DATA_DIR=/data \` → `VCAMX_DATA_DIR=/data \`. |
| 8 | `deploy/README.md` | 31 | `DATA_DIR=/data` → `VCAMX_DATA_DIR=/data`. |
| 9 | `README.md` | 365 | Settings table: `DATA_DIR` → `VCAMX_DATA_DIR`. |
| 10 | `plan/BACKEND_IMPLEMENTATION_PLAN.md` | 679 | Optional: `DATA_DIR=./data` → `VCAMX_DATA_DIR=./data`. |

Leave `BIN_DIR` as it is (USM does not set it). Nothing else in the code reads `DATA_DIR`
(checked with grep on 2026-11-30).

Optional extras (not needed for the fix):
- Change the settings defaults for MediaMTX ports (`mediamtx_rtsp_port=8554`, `mediamtx_rtp_port=8000`,
  `mediamtx_webrtc_port=8889`, `mediamtx_api_port=9997`) to the `.env` values (8550, 8100, 8890, 9897).
  The current defaults are the same as Shah-NVR's ports, so a run without `.env` would clash.
- Add a test: with `DATA_DIR=X` in the environment and `VCAMX_DATA_DIR` unset, `get_settings().data_dir`
  is `vcam_server/data`.

The working tree already has uncommitted changes (`README.md`, `app/events/broker.py`, new docs). Do not
revert them. Commit only if the user asks.

---

## 4. Apply on `shah-ho-1` (after the code change is there)

Repo on the server: `E:\Drive-1\VirtualCamX`. Services are run by USM: use the USM UI to stop and start.

1. In USM stop **virtualcam-x / vcam_server**.
2. Back up the old folder: copy `E:\Drive-1\VirtualCamX\vcam_server\data\vcam.db` to `vcam.db.bak-20261130`.
3. Copy the current VirtualCamX data from `E:\Drive-1\USM-Data\` into
   `E:\Drive-1\VirtualCamX\vcam_server\data\`: `vcam.db` (with `-wal` / `-shm` if present), `osd\`,
   `snapshots\`, `cache\`, `fonts\`.
   Do **not** move `node_state.sqlite3`, `token`, `manager.log`, `wrapper-logs\` or the USM folders in
   `logs\`: they belong to USM and Shah-NVR.
4. Edit `E:\Drive-1\VirtualCamX\vcam_server\.env`: `DATA_DIR=data` → `VCAMX_DATA_DIR=data`.
5. In USM start **vcam_server**.
6. In USM restart **vyom / media-node** so the NVR's MediaMTX loads the NVR config again
   (the node rewrites `USM-Data\mediamtx.yml` with its own config on start).

---

## 5. Check

| Check | Expected |
|---|---|
| `E:\Drive-1\VirtualCamX\vcam_server\data\mediamtx.yml` | exists, new time, contains `vcam_pub` and `9897` |
| `E:\Drive-1\USM-Data\mediamtx.yml` | NVR config: API port `9997`, no `vcam_pub` |
| `netstat -ano \| findstr LISTENING` | 8550 / 8890 / 9897 owned by the VirtualCamX `mediamtx.exe`; 8554 / 8888 / 9997 owned by the NVR's `mediamtx.exe` (`E:\Drive-1\Shah-NVR\media_node\bin\mediamtx.exe`) |
| `Get-CimInstance Win32_Process -Filter "Name='mediamtx.exe'"` | two processes, each with its own config path in the command line |
| VirtualCamX UI | cameras and settings as before (from the copied `vcam.db`); camera streams play |
| Shah-NVR web | live view plays, recordings continue |
