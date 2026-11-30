import { BrainCircuit, Car, Eye, EyeOff, Plus, ScanFace, Trash2, Waypoints } from "lucide-react"
import { useState } from "react"
import { managerWhepUrl, snapshotUrl } from "@/api/client"
import {
  useAnalytics,
  useAnalyticsCatalog,
  useAnalyticsEvents,
  useAnalyticsLive,
  useDisableAnalytics,
  useEnableAnalytics,
  useMetadataDocs,
  usePutAnalytics,
  useResetCounter,
} from "@/api/queries"
import type { AnalyticsRule, AnalyticsState, AnalyticsStateIn, Camera } from "@/api/types"
import { EmptyState, ErrorState, Field, KV, Loading, Section } from "@/components/common"
import { LivePlayer } from "@/components/LivePlayer"
import { SaveBar } from "@/components/SaveBar"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { XmlBlock } from "@/features/inspector/InspectorView"
import { getToken } from "@/lib/auth/session"
import { activeStreams, fmtBytes, topicLabel } from "@/lib/format"
import { useDraft } from "@/lib/useDraft"
import { cn } from "@/lib/utils"
import { newRule, rulePatch, RulesPanel } from "./RulesPanel"
import { ScenarioPanel, SpawnPanel } from "./ScenarioPanel"
import { CLASS_COLOR, SceneOverlay } from "./SceneOverlay"

export function AnalyticsTab({ camera: c }: { camera: Camera }) {
  if (!c.has_analytics) return <EnableCard camera={c} />
  return <AnalyticsEditor camera={c} />
}

function EnableCard({ camera: c }: { camera: Camera }) {
  const enable = useEnableAnalytics(c.id)
  const kinds = [
    { kind: "ai" as const, icon: <BrainCircuit />, title: "Human & vehicle detection", desc: "Intrusion zones, line crossing, counting, loitering" },
    { kind: "face" as const, icon: <ScanFace />, title: "Face recognition", desc: "Known / unknown / blocked faces at an entrance" },
    { kind: "lpr" as const, icon: <Car />, title: "License plate recognition", desc: "Plates read at a gate, allow / block lists" },
  ]
  return (
    <EmptyState icon={<BrainCircuit className="size-8" />} title="This camera has no analytics">
      Turn it into an AI camera (ONVIF Profile M): it will send analytics events, a metadata stream with bounding boxes, and expose the ONVIF Analytics service.
      <div className="mt-4 grid gap-2 text-left sm:grid-cols-3">
        {kinds.map((k) => (
          <button key={k.kind} type="button" disabled={enable.isPending} onClick={() => enable.mutate(k.kind)}
            className="rounded-lg border bg-card p-3 text-foreground transition hover:border-primary">
            <div className="mb-1 flex items-center gap-2 text-sm font-medium [&_svg]:size-4">{k.icon}{k.title}</div>
            <div className="text-xs text-muted-foreground">{k.desc}</div>
          </button>
        ))}
      </div>
    </EmptyState>
  )
}

function AnalyticsEditor({ camera: c }: { camera: Camera }) {
  const server = useAnalytics(c.id)
  const catalog = useAnalyticsCatalog()
  const running = c.status === "running"
  const { draft, setDraft, dirty, reset, saved } = useDraft<AnalyticsState>(server.data)
  const live = useAnalyticsLive(c.id, running && !!draft?.enabled)
  const put = usePutAnalytics(c.id)
  const disable = useDisableAnalytics(c.id)
  const enable = useEnableAnalytics(c.id)
  const resetCounter = useResetCounter(c.id)
  const [selected, setSelected] = useState<string | null>(null)
  const [editing, setEditing] = useState<string | null>(null)
  const [showRules, setShowRules] = useState(true)
  const [showObjects, setShowObjects] = useState(true)
  const active = activeStreams(c)
  const main = active.find((s) => s.key === "sub" && s.encoding === "H264") ?? active.find((s) => s.encoding === "H264") ?? active[0]

  if (server.isLoading || catalog.isLoading || !draft) return <Loading />
  if (server.isError) return <ErrorState error={server.error} onRetry={() => server.refetch()} />
  const cat = catalog.data!

  const set = (patch: Partial<AnalyticsState>) => setDraft((d) => ({ ...d, ...patch }))
  const setRule = (token: string, patch: Partial<AnalyticsRule>) => {
    setDraft((d) => ({ ...d, rules: d.rules.map((r) => (r.token === token ? { ...r, ...patch } : r)) }))
    if (patch.token && patch.token !== token) {
      setSelected(patch.token)
      if (editing === token) setEditing(patch.token)
    }
  }
  const editRule = draft.rules.find((r) => r.token === editing) ?? null
  const ratio = main ? `${main.width} / ${main.height}` : "16 / 9"

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
      <div className="space-y-4">
        <Section
          title="Scene"
          description={editRule ? `Drawing ${editRule.token}: click to add points, drag to move` : "Live video with what the camera detects (the same boxes go to the NVR in the metadata stream)"}
          actions={
            <div className="flex gap-1">
              <Button size="xs" variant="ghost" onClick={() => setShowRules((v) => !v)}>{showRules ? <Eye /> : <EyeOff />} Rules</Button>
              <Button size="xs" variant="ghost" onClick={() => setShowObjects((v) => !v)}>{showObjects ? <Eye /> : <EyeOff />} Objects</Button>
            </div>
          }
        >
          <div className="relative w-full overflow-hidden rounded-lg bg-video" style={{ aspectRatio: ratio }}>
            {running && main ? (
              <LivePlayer key={`${c.id}-${main.key}`} whepUrl={managerWhepUrl(c.id, main.key)} headers={{ Authorization: `Bearer ${getToken() ?? ""}` }}
                snapshotUrl={(b) => snapshotUrl(c.id, b)} className="absolute inset-0 size-full rounded-none" />
            ) : (
              <div className="absolute inset-0 grid place-items-center text-sm text-muted-foreground">Camera is {c.status}</div>
            )}
            <SceneOverlay
              rules={draft.rules}
              objects={draft.enabled ? live.data?.objects ?? [] : []}
              selected={selected}
              editing={editRule}
              onPointsChange={(pts) => editRule && setRule(editRule.token, rulePatch(editRule, pts))}
              showRules={showRules || !!editRule}
              showObjects={showObjects}
            />
          </div>
          <Legend live={live.data} />
        </Section>

        <RulesPanel
          rules={draft.rules}
          catalog={cat}
          live={live.data}
          selected={selected}
          editing={editing}
          onSelect={(t) => { setSelected(t); if (t !== editing) setEditing(null) }}
          onEdit={(t) => { setEditing(t); if (t) setSelected(t) }}
          onChange={setRule}
          onAdd={(type) => {
            const r = newRule(type, cat, draft.rules)
            set({ rules: [...draft.rules, r] })
            setSelected(r.token)
            setEditing(r.token)
          }}
          onDelete={(t) => { set({ rules: draft.rules.filter((r) => r.token !== t) }); setSelected(null); setEditing(null) }}
          onResetCounter={(t) => resetCounter.mutate(t)}
        />

        <RecentEvents cameraId={c.id} enabled={running && draft.enabled} />
        <MetadataViewer cameraId={c.id} enabled={running && draft.enabled} />
      </div>

      <div className="space-y-4">
        <StatusPanel camera={c} analytics={draft} live={live.data}
          onToggle={(v) => (v ? enable.mutate("ai") : disable.mutate())} />
        <ScenarioPanel value={draft.scenario} catalog={cat} onChange={(scenario) => set({ scenario })} />
        <SpawnPanel cameraId={c.id} analytics={server.data!} running={running && draft.enabled} />
        <MetadataSettings value={draft} onChange={set} />
        <ModulesPanel value={draft} onChange={set} />
        <ListsPanel value={draft} onChange={set} />
      </div>

      <div className="xl:col-span-2">
        <SaveBar dirty={dirty} saving={put.isPending} onReset={() => { reset(); setEditing(null) }}
          onSave={() => put.mutate(draft as unknown as AnalyticsStateIn, { onSuccess: () => { saved(); setEditing(null) } })}
          note="Unsaved analytics changes (rules apply to the NVR after Save)" />
      </div>
    </div>
  )
}

function Legend({ live }: { live?: { objects: { cls: string; visible: boolean }[] } }) {
  const counts: Record<string, number> = {}
  for (const o of live?.objects ?? []) if (o.visible) counts[o.cls] = (counts[o.cls] ?? 0) + 1
  return (
    <div className="mt-2 flex flex-wrap gap-3 text-xs text-muted-foreground">
      {Object.keys(CLASS_COLOR).map((k) => (
        <span key={k} className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: CLASS_COLOR[k] }} />{k} {counts[k] ?? 0}</span>
      ))}
    </div>
  )
}

function StatusPanel({ camera: c, analytics, live, onToggle }: {
  camera: Camera
  analytics: AnalyticsState
  live?: { running: boolean; objects: unknown[]; readers: number; frames: number; bytes: number; muxers: Record<string, Record<string, unknown>> }
  onToggle: (v: boolean) => void
}) {
  return (
    <Section title="Analytics" actions={<Switch checked={analytics.enabled} onCheckedChange={onToggle} />}>
      <KV k="Engine">{analytics.enabled ? (live?.running ? "running" : c.status === "running" ? "starting…" : "camera stopped") : "off"}</KV>
      <KV k="Objects in scene">{live?.objects.length ?? 0}</KV>
      <KV k="Metadata readers">{live?.readers ?? 0}</KV>
      <KV k="Metadata sent">{live ? `${live.frames} frames · ${fmtBytes(live.bytes)}` : "-"}</KV>
      {Object.entries(live?.muxers ?? {}).map(([k, m]) => (
        <KV key={k} k={`RTSP ${k} + metadata`} mono>
          <span className={cn(m.status === "streaming" ? "text-success" : "text-warning")}>{String(m.status)}</span> {String(m.path ?? "")}
        </KV>
      ))}
      <div className="mt-2 text-xs text-muted-foreground">
        NVRs get the metadata track on profiles that have a Metadata configuration: their ONVIF stream URI ends in <span className="font-mono">_ai</span>.
      </div>
    </Section>
  )
}

function MetadataSettings({ value, onChange }: { value: AnalyticsState; onChange: (p: Partial<AnalyticsState>) => void }) {
  const md = value.metadata
  const setMd = (p: Partial<AnalyticsState["metadata"]>) => onChange({ metadata: { ...md, ...p } })
  const toggle = (label: string, checked: boolean, on: (v: boolean) => void, hint?: string) => (
    <label className="flex items-start justify-between gap-3 py-1 text-sm">
      <span>{label}{hint && <span className="block text-xs text-muted-foreground">{hint}</span>}</span>
      <Switch checked={checked} onCheckedChange={on} />
    </label>
  )
  return (
    <Section title="Metadata stream & video">
      <Field label="Frames per second">
        <Select value={String(md.fps)} onValueChange={(v) => setMd({ fps: Number(v) })}>
          <SelectTrigger><SelectValue /></SelectTrigger>
          <SelectContent>{[1, 2, 5, 10, 15, 25].map((f) => <SelectItem key={f} value={String(f)}>{f} fps</SelectItem>)}</SelectContent>
        </Select>
      </Field>
      <div className="mt-2">
        {toggle("Objects (bounding boxes)", md.analytics, (v) => setMd({ analytics: v }))}
        {toggle("Events in the stream", md.events, (v) => setMd({ events: v }))}
        {toggle("PTZ position", md.ptz_status, (v) => setMd({ ptz_status: v }), "PTZ cameras only")}
        {toggle("Legacy class schema", md.class_schema === "candidate", (v) => setMd({ class_schema: v ? "candidate" : "type" }), "tt:ClassCandidate instead of tt:Class/tt:Type")}
        {toggle("Draw objects on the video", value.draw_objects, (v) => onChange({ draw_objects: v }), "Encode mode; restarts the stream")}
        {toggle("Objects also trigger motion", value.motion_from_objects, (v) => onChange({ motion_from_objects: v }), "Classic MotionAlarm / CellMotion events")}
      </div>
    </Section>
  )
}

function ModulesPanel({ value, onChange }: { value: AnalyticsState; onChange: (p: Partial<AnalyticsState>) => void }) {
  return (
    <Section title="Analytics modules" description="What the camera says it can detect (ONVIF GetAnalyticsModules)">
      {value.modules.map((m) => (
        <div key={m.token} className="flex items-center gap-2 py-1 text-sm">
          <Switch checked={m.enabled} onCheckedChange={(v) => onChange({ modules: value.modules.map((x) => (x.token === m.token ? { ...x, enabled: v } : x)) })} />
          <span className="font-mono text-xs">{m.token}</span>
          <span className="ml-auto text-xs text-muted-foreground">{m.type.replace("_", " ")}</span>
        </div>
      ))}
    </Section>
  )
}

function ListsPanel({ value, onChange }: { value: AnalyticsState; onChange: (p: Partial<AnalyticsState>) => void }) {
  const [face, setFace] = useState("")
  const [plate, setPlate] = useState("")
  const listChip = (l: string) => <span className={cn("rounded px-1.5 py-0.5 text-[10px]", l === "block" ? "bg-destructive/15 text-destructive" : "bg-success/15 text-success")}>{l}</span>
  return (
    <Section title="Watch lists" description="Known faces and plates the camera 'recognizes' (List = allow / block)">
      <div className="space-y-1">
        {value.faces.map((f) => (
          <div key={f.id} className="flex items-center gap-2 text-sm">
            <ScanFace className="size-3.5 text-muted-foreground" /><span className="font-mono text-xs">{f.id}</span>{f.name}{listChip(f.list)}
            <Button className="ml-auto" size="icon-xs" variant="ghost" aria-label="Toggle list" onClick={() => onChange({ faces: value.faces.map((x) => (x.id === f.id ? { ...x, list: x.list === "allow" ? "block" : "allow" } : x)) })}><Waypoints /></Button>
            <Button size="icon-xs" variant="ghost" aria-label="Remove" onClick={() => onChange({ faces: value.faces.filter((x) => x.id !== f.id) })}><Trash2 /></Button>
          </div>
        ))}
        <div className="flex gap-1.5 pt-1">
          <Input placeholder="Person name" value={face} onChange={(e) => setFace(e.target.value)} />
          <Button size="sm" variant="outline" disabled={!face.trim()} onClick={() => {
            const id = `P${String(value.faces.length + 1).padStart(3, "0")}${Math.floor(Math.random() * 90 + 10)}`
            onChange({ faces: [...value.faces, { id, name: face.trim(), list: "allow" }] })
            setFace("")
          }}><Plus /> Face</Button>
        </div>
      </div>
      <div className="mt-4 space-y-1">
        {value.plates.map((p) => (
          <div key={p.plate} className="flex items-center gap-2 text-sm">
            <Car className="size-3.5 text-muted-foreground" /><span className="font-mono text-xs">{p.plate}</span><span className="truncate text-xs text-muted-foreground">{p.owner}</span>{listChip(p.list)}
            <Button className="ml-auto" size="icon-xs" variant="ghost" aria-label="Toggle list" onClick={() => onChange({ plates: value.plates.map((x) => (x.plate === p.plate ? { ...x, list: x.list === "allow" ? "block" : "allow" } : x)) })}><Waypoints /></Button>
            <Button size="icon-xs" variant="ghost" aria-label="Remove" onClick={() => onChange({ plates: value.plates.filter((x) => x.plate !== p.plate) })}><Trash2 /></Button>
          </div>
        ))}
        <div className="flex gap-1.5 pt-1">
          <Input placeholder="Plate, e.g. MH12AB1234" value={plate} onChange={(e) => setPlate(e.target.value.toUpperCase().replace(/\s/g, ""))} />
          <Button size="sm" variant="outline" disabled={!plate || value.plates.some((p) => p.plate === plate)} onClick={() => {
            onChange({ plates: [...value.plates, { plate, country: "IN", owner: "", list: "allow" }] })
            setPlate("")
          }}><Plus /> Plate</Button>
        </div>
      </div>
    </Section>
  )
}

function RecentEvents({ cameraId, enabled }: { cameraId: number; enabled: boolean }) {
  const events = useAnalyticsEvents(cameraId, enabled)
  const list = events.data ?? []
  return (
    <Section title="Analytics events" description="Last events sent to subscribed NVRs (PullPoint / push / metadata stream)">
      {list.length === 0 ? <div className="text-sm text-muted-foreground">No analytics events yet.</div> : (
        <div className="max-h-72 divide-y overflow-y-auto text-sm">
          {list.map((e, i) => (
            <div key={`${e.utc_time}-${i}`} className="flex flex-wrap items-center gap-2 py-1.5">
              <span className="w-20 font-mono text-[11px] text-muted-foreground">{e.utc_time.slice(11, 19)}</span>
              <span className="font-medium">{topicLabel(e.topic)}</span>
              <span className="text-xs text-muted-foreground">{e.source.Rule}</span>
              <span className="ml-auto truncate font-mono text-[11px]">
                {Object.entries({ ...e.data, ...(e.source.ObjectId ? { ObjectId: e.source.ObjectId } : {}) }).map(([k, v]) => `${k}=${v}`).join(" ")}
              </span>
              {e.data.List === "block" && <span className="rounded bg-destructive/15 px-1.5 text-[10px] text-destructive">BLOCKED</span>}
            </div>
          ))}
        </div>
      )}
    </Section>
  )
}

function MetadataViewer({ cameraId, enabled }: { cameraId: number; enabled: boolean }) {
  const [open, setOpen] = useState(false)
  const docs = useMetadataDocs(cameraId, enabled && open)
  const doc = docs.data?.[0]
  return (
    <Section title="Metadata viewer" description="One tt:MetadataStream document per second, exactly as streamed to NVRs"
      actions={<Button size="xs" variant="outline" onClick={() => setOpen((o) => !o)}>{open ? "Hide" : "Show"}</Button>}>
      {open && (doc ? <XmlBlock xml={doc.xml} name={`metadata-${doc.utc_time}.xml`} /> : <div className="text-sm text-muted-foreground">Waiting for metadata…</div>)}
    </Section>
  )
}
