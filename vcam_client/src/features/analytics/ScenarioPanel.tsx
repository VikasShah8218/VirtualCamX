import { Bike, Car, Dog, Eraser, Footprints, ScanFace, Shuffle, User } from "lucide-react"
import { useState } from "react"
import { useClearScene, useSpawn } from "@/api/queries"
import type { AnalyticsCatalog, AnalyticsState, SpawnIn } from "@/api/types"
import { Field, Section } from "@/components/common"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Slider } from "@/components/ui/slider"

type Scenario = AnalyticsState["scenario"]

export function ScenarioPanel({ value, catalog, onChange }: { value: Scenario; catalog: AnalyticsCatalog; onChange: (s: Scenario) => void }) {
  const set = (patch: Partial<Scenario>) => onChange({ ...value, ...patch })
  const current = catalog.scenarios.find((s) => s.key === value.key)
  return (
    <Section title="Scenario" description="What happens in front of the camera, continuously. Same seed = same scene every run.">
      <div className="space-y-3">
        <Field label="Scene">
          <Select value={value.key ?? "idle"} onValueChange={(v) => set({ key: v === "idle" ? null : v })}>
            <SelectTrigger><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="idle">Idle (only manual spawns)</SelectItem>
              {catalog.scenarios.map((s) => <SelectItem key={s.key} value={s.key}>{s.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </Field>
        {current && <div className="text-xs text-muted-foreground">{current.desc}</div>}
        <Field label={`Density ×${value.density.toFixed(1)}`}>
          <Slider min={1} max={50} step={1} value={[Math.round(value.density * 10)]} onValueChange={([v]) => set({ density: v / 10 })} />
        </Field>
        <Field label={`Speed ×${value.speed.toFixed(1)}`}>
          <Slider min={2} max={50} step={1} value={[Math.round(value.speed * 10)]} onValueChange={([v]) => set({ speed: v / 10 })} />
        </Field>
        <Field label={`Confidence ${Math.round(value.likelihood_min * 100)}–${Math.round(value.likelihood_max * 100)}%`} hint="Test the NVR's confidence filter">
          <Slider min={5} max={99} step={1} value={[Math.round(value.likelihood_min * 100), Math.round(value.likelihood_max * 100)]}
            onValueChange={([a, b]) => set({ likelihood_min: a / 100, likelihood_max: b / 100 })} />
        </Field>
        <Field label={`False positives ${Math.round(value.false_positive_rate * 100)}%`} hint="Short low-confidence ghost detections">
          <Slider min={0} max={100} step={5} value={[Math.round(value.false_positive_rate * 100)]} onValueChange={([v]) => set({ false_positive_rate: v / 100 })} />
        </Field>
        <Field label="Seed" hint="Empty = different every run">
          <div className="flex gap-1.5">
            <Input type="number" value={value.seed ?? ""} placeholder="random" onChange={(e) => set({ seed: e.target.value === "" ? null : Number(e.target.value) })} />
            <Button variant="outline" size="icon" aria-label="New seed" onClick={() => set({ seed: Math.floor(Math.random() * 100000) })}><Shuffle /></Button>
          </div>
        </Field>
      </div>
    </Section>
  )
}

export function SpawnPanel({ cameraId, analytics, running }: { cameraId: number; analytics: AnalyticsState; running: boolean }) {
  const spawn = useSpawn(cameraId)
  const clear = useClearScene(cameraId)
  const [count, setCount] = useState(1)
  const [plate, setPlate] = useState("")
  const [face, setFace] = useState("random")
  const firstRule = (types: string[]) => analytics.rules.find((r) => types.includes(r.type) && r.enabled)?.token ?? null
  const go = (body: Omit<SpawnIn, "count">) => spawn.mutate({ count, ...body } as SpawnIn)
  const disabled = !running || spawn.isPending

  const actions: { label: string; icon: React.ReactNode; body: Omit<SpawnIn, "count">; show?: boolean }[] = [
    { label: "Person crosses line", icon: <Footprints />, body: { cls: "Human", path: "cross_line", rule: firstRule(["line", "counting"]), attrs: null, waypoints: null }, show: !!firstRule(["line", "counting"]) },
    { label: "Person enters zone", icon: <User />, body: { cls: "Human", path: "enter_zone", rule: firstRule(["field", "region_motion"]), attrs: null, waypoints: null }, show: !!firstRule(["field", "region_motion", "loitering"]) },
    { label: "Person loiters", icon: <User />, body: { cls: "Human", path: "loiter", rule: firstRule(["loitering"]), attrs: null, waypoints: null }, show: !!firstRule(["loitering"]) },
    { label: "Person walks by", icon: <Footprints />, body: { cls: "Human", path: "walk", rule: null, attrs: null, waypoints: null } },
    { label: "Car drives by", icon: <Car />, body: { cls: "Vehicle", path: "drive", rule: null, attrs: null, waypoints: null } },
    { label: "Bike", icon: <Bike />, body: { cls: "Bike", path: "walk", rule: null, attrs: null, waypoints: null } },
    { label: "Animal", icon: <Dog />, body: { cls: "Animal", path: "walk", rule: null, attrs: null, waypoints: null } },
  ]

  return (
    <Section title="Spawn now" description="One-off objects on top of the scenario"
      actions={<Button size="xs" variant="ghost" disabled={!running} onClick={() => clear.mutate()}><Eraser /> Clear scene</Button>}>
      <div className="mb-3 flex items-center gap-2 text-sm">
        Count <Input type="number" min={1} max={50} className="w-20" value={count} onChange={(e) => setCount(Math.min(50, Math.max(1, Number(e.target.value) || 1)))} />
      </div>
      <div className="grid grid-cols-2 gap-1.5">
        {actions.filter((a) => a.show !== false).map((a) => (
          <Button key={a.label} size="sm" variant="outline" className="justify-start" disabled={disabled} onClick={() => go(a.body)}>{a.icon} {a.label}</Button>
        ))}
      </div>

      <div className="mt-4 space-y-2">
        <div className="text-xs font-medium text-muted-foreground">Vehicle with plate (at the gate)</div>
        <div className="flex gap-1.5">
          <Input placeholder="random plate, or e.g. KA05XY9999" value={plate} onChange={(e) => setPlate(e.target.value.toUpperCase())} list="vcamx-plates" />
          <datalist id="vcamx-plates">{analytics.plates.map((p) => <option key={p.plate} value={p.plate}>{p.owner} ({p.list})</option>)}</datalist>
          <Button size="sm" disabled={disabled} onClick={() => {
            const known = analytics.plates.find((p) => p.plate === plate)
            go({ cls: "Vehicle", path: "gate", rule: null, waypoints: null, attrs: plate ? { plate, country: known?.country ?? "IN", list: known?.list ?? "unknown", owner: known?.owner ?? "" } : null })
          }}><Car /> Send</Button>
        </div>
      </div>
      <div className="mt-3 space-y-2">
        <div className="text-xs font-medium text-muted-foreground">Person showing their face</div>
        <div className="flex gap-1.5">
          <Select value={face} onValueChange={setFace}>
            <SelectTrigger><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="random">Random (known or unknown)</SelectItem>
              <SelectItem value="unknown">Unknown person</SelectItem>
              {analytics.faces.map((f) => <SelectItem key={f.id} value={f.id}>{f.name} ({f.list})</SelectItem>)}
            </SelectContent>
          </Select>
          <Button size="sm" disabled={disabled} onClick={() => go({ cls: "Human", path: "approach", rule: null, waypoints: null, attrs: { face: face === "random" ? "" : face } })}><ScanFace /> Send</Button>
        </div>
      </div>
    </Section>
  )
}
