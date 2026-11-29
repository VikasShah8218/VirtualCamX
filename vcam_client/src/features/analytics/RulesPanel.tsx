import { Check, PenLine, Plus, RotateCcw, Trash2, Undo2 } from "lucide-react"
import type { AnalyticsCatalog, AnalyticsLive, AnalyticsRule } from "@/api/types"
import { Field, Section } from "@/components/common"
import { Button } from "@/components/ui/button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"
import { cn } from "@/lib/utils"
import { CLASS_COLOR, rulePoints, type Pt } from "./SceneOverlay"

const DEFAULT_ZONE: Pt[] = [[-0.4, -0.7], [0.4, -0.7], [0.4, 0.1], [-0.4, 0.1]]
const DEFAULT_LINE: Pt[] = [[-0.8, -0.3], [0.8, -0.3]]

export function newRule(type: string, catalog: AnalyticsCatalog, existing: AnalyticsRule[]): AnalyticsRule {
  const def = catalog.rule_types.find((t) => t.key === type)!
  const base = def.label.split(" ")[0].replace(/\W/g, "")
  let n = 1
  while (existing.some((r) => r.token === `${base}-${n}`)) n++
  const line = def.geometry === "line"
  return {
    token: `${base}-${n}`,
    type: type as AnalyticsRule["type"],
    enabled: true,
    classes: [],
    polygon: line ? [] : (DEFAULT_ZONE as AnalyticsRule["polygon"]),
    line: line ? (DEFAULT_LINE as AnalyticsRule["line"]) : [],
    direction: "Any",
    time_threshold_s: 10,
    report_interval_s: 0,
    min_likelihood: 0,
  }
}

function ruleStatus(r: AnalyticsRule, live?: AnalyticsLive): string {
  const c = live?.counters?.[r.token]
  if (!c) return ""
  if (r.type === "counting") return `in ${c.in} · out ${c.out}`
  if (r.type === "field") return `${c.inside} inside`
  if (r.type === "loitering") return `${c.loitering} loitering`
  return ""
}

export function RulesPanel({
  rules,
  catalog,
  live,
  selected,
  editing,
  onSelect,
  onEdit,
  onChange,
  onAdd,
  onDelete,
  onResetCounter,
}: {
  rules: AnalyticsRule[]
  catalog: AnalyticsCatalog
  live?: AnalyticsLive
  selected: string | null
  editing: string | null
  onSelect: (token: string | null) => void
  onEdit: (token: string | null) => void
  onChange: (token: string, patch: Partial<AnalyticsRule>) => void
  onAdd: (type: string) => void
  onDelete: (token: string) => void
  onResetCounter: (token: string) => void
}) {
  const sel = rules.find((r) => r.token === selected) ?? null
  const typeLabel = (t: string) => catalog.rule_types.find((x) => x.key === t)?.label ?? t
  return (
    <Section
      title="Rules"
      description="What the camera reports to the NVR. The same rules are visible (and editable) over ONVIF Analytics."
      actions={
        <DropdownMenu>
          <DropdownMenuTrigger asChild><Button size="sm"><Plus /> Add rule</Button></DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {catalog.rule_types.map((t) => <DropdownMenuItem key={t.key} onSelect={() => onAdd(t.key)}>{t.label}</DropdownMenuItem>)}
          </DropdownMenuContent>
        </DropdownMenu>
      }
    >
      <div className="divide-y rounded-lg border">
        {rules.length === 0 && <div className="p-3 text-sm text-muted-foreground">No rules: the camera still sends object metadata, but no rule events.</div>}
        {rules.map((r) => (
          <div key={r.token} onClick={() => onSelect(r.token === selected ? null : r.token)}
            className={cn("flex cursor-pointer flex-wrap items-center gap-2 px-3 py-2 text-sm hover:bg-muted/40", r.token === selected && "bg-muted/60")}>
            <Switch checked={r.enabled} onClick={(e) => e.stopPropagation()} onCheckedChange={(v) => onChange(r.token, { enabled: v })} />
            <span className="font-medium">{r.token}</span>
            <span className="rounded bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground">{typeLabel(r.type)}</span>
            {(r.classes.length ? r.classes : []).map((c) => (
              <span key={c} className="rounded px-1.5 py-0.5 text-[10px] text-black" style={{ background: CLASS_COLOR[c] }}>{c}</span>
            ))}
            <span className="ml-auto font-mono text-xs text-muted-foreground">{ruleStatus(r, live)}</span>
            {live?.last_event?.[r.token] && <span className="max-w-56 truncate font-mono text-[11px] text-warning" title={live.last_event[r.token]}>{live.last_event[r.token]}</span>}
          </div>
        ))}
      </div>

      {sel && (
        <div className="mt-3 space-y-3 rounded-lg border p-3">
          <div className="flex flex-wrap items-end gap-2">
            <Field label="Name (ONVIF rule name)"><Input value={sel.token} onChange={(e) => onChange(sel.token, { token: e.target.value.replace(/\s+/g, "-") })} className="w-48" /></Field>
            <div className="ml-auto flex flex-wrap gap-1.5">
              {editing === sel.token ? (
                <>
                  <Button size="sm" variant="outline" onClick={() => onChange(sel.token, rulePatch(sel, rulePoints(sel).slice(0, -1)))}><Undo2 /> Undo point</Button>
                  <Button size="sm" variant="outline" onClick={() => onChange(sel.token, rulePatch(sel, []))}><RotateCcw /> Clear</Button>
                  <Button size="sm" onClick={() => onEdit(null)}><Check /> Done</Button>
                </>
              ) : (
                <Button size="sm" variant="outline" onClick={() => onEdit(sel.token)} disabled={!["polygon", "line"].includes(geometry(sel))}>
                  <PenLine /> Draw {geometry(sel) === "line" ? "line" : "zone"}
                </Button>
              )}
              {sel.type === "counting" && <Button size="sm" variant="outline" onClick={() => onResetCounter(sel.token)}><RotateCcw /> Reset counter</Button>}
              <Button size="sm" variant="ghost" className="text-destructive" onClick={() => onDelete(sel.token)}><Trash2 /> Delete</Button>
            </div>
          </div>
          {editing === sel.token && (
            <div className="rounded-md bg-muted px-2 py-1.5 text-xs text-muted-foreground">
              Click on the video to add points, drag a point to move it. {geometry(sel) === "line" ? "Direction arrows show the side objects must cross to." : "A zone needs at least 3 points."}
            </div>
          )}

          <Field label="Object classes" hint="None selected = every class this rule type supports">
            <div className="flex flex-wrap gap-1.5">
              {catalog.classes.map((c) => {
                const on = sel.classes.includes(c as never)
                return (
                  <button key={c} type="button" onClick={() => onChange(sel.token, { classes: (on ? sel.classes.filter((x) => x !== c) : [...sel.classes, c]) as AnalyticsRule["classes"] })}
                    className={cn("rounded-full border px-2.5 py-0.5 text-xs", on ? "border-transparent text-black" : "text-muted-foreground")}
                    style={on ? { background: CLASS_COLOR[c] } : undefined}>{c}</button>
                )
              })}
            </div>
          </Field>

          <div className="grid gap-3 sm:grid-cols-2">
            {(sel.type === "line" || sel.type === "counting") && (
              <Field label="Direction" hint={sel.type === "counting" ? "Left side = In, right side = Out" : "Walking along the line from its first point"}>
                <Select value={sel.direction} onValueChange={(v) => onChange(sel.token, { direction: v as AnalyticsRule["direction"] })}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>{["Any", "Left", "Right"].map((d) => <SelectItem key={d} value={d}>{d === "Any" ? "Both directions" : `Crossing to the ${d.toLowerCase()}`}</SelectItem>)}</SelectContent>
                </Select>
              </Field>
            )}
            {sel.type === "loitering" && (
              <Field label="Time threshold (s)">
                <Input type="number" min={1} value={sel.time_threshold_s} onChange={(e) => onChange(sel.token, { time_threshold_s: Math.max(1, Number(e.target.value) || 1) })} />
              </Field>
            )}
            {sel.type === "counting" && (
              <Field label="Report interval (s)" hint="0 = report on every count change">
                <Input type="number" min={0} value={sel.report_interval_s} onChange={(e) => onChange(sel.token, { report_interval_s: Math.max(0, Number(e.target.value) || 0) })} />
              </Field>
            )}
            <Field label={`Minimum confidence: ${Math.round(sel.min_likelihood * 100)}%`} hint="Detections below this are ignored by this rule">
              <Slider min={0} max={100} step={5} value={[Math.round(sel.min_likelihood * 100)]} onValueChange={([v]) => onChange(sel.token, { min_likelihood: v / 100 })} />
            </Field>
          </div>
        </div>
      )}
    </Section>
  )
}

function geometry(r: AnalyticsRule) {
  return r.type === "line" || r.type === "counting" ? "line" : "polygon"
}

export function rulePatch(r: AnalyticsRule, pts: Pt[]): Partial<AnalyticsRule> {
  return geometry(r) === "line" ? { line: pts as AnalyticsRule["line"] } : { polygon: pts as AnalyticsRule["polygon"] }
}
