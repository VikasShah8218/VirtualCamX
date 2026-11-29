import { useRef, useState, type PointerEvent as ReactPointerEvent } from "react"
import type { AnalyticsObject, AnalyticsRule } from "@/api/types"
import { cn } from "@/lib/utils"

/**
 * Overlay on top of the live video, in ONVIF normalized coordinates (x -1..1 left->right,
 * y -1..1 bottom->top). Shows rule zones / lines and the simulated objects; in edit mode the user
 * clicks to add points and drags points to move them.
 */
export type Pt = [number, number]

export const CLASS_COLOR: Record<string, string> = {
  Human: "var(--color-ai-human)",
  Vehicle: "var(--color-ai-vehicle)",
  Face: "var(--color-ai-face)",
  Bike: "var(--color-ai-bike)",
  Animal: "var(--color-ai-animal)",
}

const toSvg = ([x, y]: Pt) => `${x},${-y}`
const pct = (x: number) => `${((x + 1) / 2) * 100}%`
const pctY = (y: number) => `${((1 - y) / 2) * 100}%`

function geometryOf(r: AnalyticsRule): "polygon" | "line" {
  return r.type === "line" || r.type === "counting" ? "line" : "polygon"
}

export function rulePoints(r: AnalyticsRule): Pt[] {
  return (geometryOf(r) === "line" ? r.line : r.polygon) as Pt[]
}

function DirectionArrow({ a, b, dir }: { a: Pt; b: Pt; dir: string }) {
  // Arrow from the line midpoint to the side an object must cross to (Left = left of a->b)
  const mx = (a[0] + b[0]) / 2
  const my = (a[1] + b[1]) / 2
  const dx = b[0] - a[0]
  const dy = b[1] - a[1]
  const n = Math.hypot(dx, dy) || 1
  const sides = dir === "Any" ? [1, -1] : [dir === "Left" ? 1 : -1]
  return (
    <>
      {sides.map((s) => {
        const ex = mx + (-dy / n) * 0.12 * s
        const ey = my + (dx / n) * 0.12 * s
        return <line key={s} x1={mx} y1={-my} x2={ex} y2={-ey} stroke="var(--color-ai-rule-line)" strokeWidth={2} vectorEffect="non-scaling-stroke" markerEnd="url(#ai-arrow)" />
      })}
    </>
  )
}

export function SceneOverlay({
  rules,
  objects,
  selected,
  editing,
  onPointsChange,
  showRules = true,
  showObjects = true,
}: {
  rules: AnalyticsRule[]
  objects: AnalyticsObject[]
  selected?: string | null
  editing?: AnalyticsRule | null
  onPointsChange?: (pts: Pt[]) => void
  showRules?: boolean
  showObjects?: boolean
}) {
  const svg = useRef<SVGSVGElement>(null)
  const [drag, setDrag] = useState<number | null>(null)
  const editPts = editing ? rulePoints(editing) : []

  const toNorm = (e: { clientX: number; clientY: number }): Pt => {
    const r = svg.current!.getBoundingClientRect()
    const x = ((e.clientX - r.left) / r.width) * 2 - 1
    const y = 1 - ((e.clientY - r.top) / r.height) * 2
    return [Math.round(Math.max(-1, Math.min(1, x)) * 1000) / 1000, Math.round(Math.max(-1, Math.min(1, y)) * 1000) / 1000]
  }

  const onDown = (e: ReactPointerEvent<SVGSVGElement>) => {
    if (!editing || !onPointsChange || drag !== null) return
    const max = geometryOf(editing) === "line" ? 8 : 10
    if (editPts.length >= max) return
    onPointsChange([...editPts, toNorm(e)])
  }
  const onMove = (e: ReactPointerEvent<SVGSVGElement>) => {
    if (drag === null || !onPointsChange) return
    const next = editPts.slice()
    next[drag] = toNorm(e)
    onPointsChange(next)
  }

  return (
    <div className={cn("absolute inset-0", editing ? "cursor-crosshair" : "pointer-events-none")}>
      <svg
        ref={svg}
        viewBox="-1 -1 2 2"
        preserveAspectRatio="none"
        className="absolute inset-0 size-full"
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={() => setDrag(null)}
        onPointerLeave={() => setDrag(null)}
      >
        <defs>
          <marker id="ai-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
            <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--color-ai-rule-line)" />
          </marker>
        </defs>
        {showRules &&
          rules.map((r) => {
            const pts = editing?.token === r.token ? editPts : rulePoints(r)
            const active = r.token === selected || editing?.token === r.token
            if (geometryOf(r) === "line") {
              if (pts.length < 2) return null
              return (
                <g key={r.token} opacity={r.enabled ? 1 : 0.35}>
                  <polyline points={pts.map(toSvg).join(" ")} fill="none" stroke="var(--color-ai-rule-line)" strokeWidth={active ? 3.5 : 2}
                    strokeDasharray={r.type === "counting" ? "6 4" : undefined} vectorEffect="non-scaling-stroke" />
                  <DirectionArrow a={pts[0]} b={pts[1]} dir={r.direction} />
                </g>
              )
            }
            if (pts.length < 2) return null
            return (
              <polygon key={r.token} points={pts.map(toSvg).join(" ")} fill="var(--color-ai-rule)" fillOpacity={active ? 0.18 : 0.08}
                stroke="var(--color-ai-rule)" strokeWidth={active ? 3 : 1.5} strokeDasharray={r.type === "loitering" ? "4 3" : undefined}
                vectorEffect="non-scaling-stroke" opacity={r.enabled ? 1 : 0.35} />
            )
          })}
        {editing &&
          editPts.map((p, i) => (
            <circle key={i} cx={p[0]} cy={-p[1]} r={0.022} fill="var(--color-background)" stroke="var(--color-ai-rule-line)" strokeWidth={2}
              vectorEffect="non-scaling-stroke" className="cursor-move"
              onPointerDown={(e) => { e.stopPropagation(); (e.target as Element).setPointerCapture?.(e.pointerId); setDrag(i) }} />
          ))}
      </svg>

      {showObjects &&
        objects.filter((o) => o.visible).map((o) => {
          const [l, t, r, b] = o.box
          const color = o.ghost ? "var(--color-muted-foreground)" : CLASS_COLOR[o.cls] ?? "white"
          const tag = o.cls === "Vehicle" && o.attrs.plate ? String(o.attrs.plate) : o.cls === "Face" ? String(o.attrs.name ?? "") : ""
          return (
            <div key={o.id} className="pointer-events-none absolute border-2 transition-all duration-200 ease-linear"
              style={{ left: pct(l), top: pctY(t), width: `${((r - l) / 2) * 100}%`, height: `${((t - b) / 2) * 100}%`, borderColor: color }}>
              <span className="absolute -top-4 left-[-2px] rounded-sm px-1 font-mono text-[9px] leading-4 whitespace-nowrap text-black" style={{ background: color }}>
                {o.cls} #{o.id} {Math.round(o.likelihood * 100)}%{tag ? ` · ${tag}` : ""}
              </span>
            </div>
          )
        })}
    </div>
  )
}
