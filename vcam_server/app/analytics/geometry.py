"""Pure geometry in ONVIF normalized coordinates (x -1..1 left->right, y -1..1 bottom->top)."""
from collections.abc import Sequence

Point = tuple[float, float]


def clamp(v: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return lo if v < lo else hi if v > hi else v


def point_in_polygon(p: Point, poly: Sequence[Point]) -> bool:
    """Ray casting. A polygon with < 3 points contains nothing."""
    if len(poly) < 3:
        return False
    x, y = p
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y):
            x_cross = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < x_cross:
                inside = not inside
        j = i
    return inside


def _cross(o: Point, a: Point, b: Point) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def segments_intersect(p1: Point, p2: Point, q1: Point, q2: Point) -> bool:
    d1, d2 = _cross(q1, q2, p1), _cross(q1, q2, p2)
    d3, d4 = _cross(p1, p2, q1), _cross(p1, p2, q2)
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 != 0 and d2 != 0


def side_of(seg_a: Point, seg_b: Point, p: Point) -> int:
    """+1 = left of the directed segment a->b, -1 = right, 0 = on it."""
    c = _cross(seg_a, seg_b, p)
    return 1 if c > 0 else -1 if c < 0 else 0


def crossing(prev: Point, cur: Point, polyline: Sequence[Point]) -> int:
    """0 = no crossing; +1 = crossed to the left side; -1 = crossed to the right side."""
    for a, b in zip(polyline, polyline[1:]):
        if segments_intersect(prev, cur, a, b):
            return side_of(a, b, cur)
    return 0


def bbox(center: Point, w: float, h: float) -> tuple[float, float, float, float]:
    """(left, top, right, bottom) clamped to the frame. y up, so top > bottom."""
    cx, cy = center
    return clamp(cx - w / 2), clamp(cy + h / 2), clamp(cx + w / 2), clamp(cy - h / 2)


def to_pixels(x: float, y: float, width: int, height: int) -> tuple[int, int]:
    return int(round((x + 1) / 2 * width)), int(round((1 - y) / 2 * height))


def lerp(a: Point, b: Point, f: float) -> Point:
    return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f


def path_length(points: Sequence[Point]) -> float:
    return sum(((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 for a, b in zip(points, points[1:]))


def point_along(points: Sequence[Point], dist: float) -> Point:
    """Point at distance `dist` along a polyline (clamped to its ends)."""
    if not points:
        return (0.0, 0.0)
    if dist <= 0 or len(points) == 1:
        return points[0]
    for a, b in zip(points, points[1:]):
        seg = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5
        if dist <= seg and seg > 0:
            return lerp(a, b, dist / seg)
        dist -= seg
    return points[-1]
