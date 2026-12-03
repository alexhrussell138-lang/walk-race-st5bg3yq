"""The walking route: distances along it, positions, and milestones."""
import json
import math
from bisect import bisect_right
from pathlib import Path

EARTH_R = 6371008.8
SA_VIC_BORDER_LON = 140.9653  # the SA/VIC border runs along this meridian where the highway crosses it
MAX_TOWN_OFFSET_M = 12000      # towns further than this from the road are not used as milestones


def haversine(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(h))


def bearing(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    y = math.sin(lon2 - lon1) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(lon2 - lon1)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


class Route:
    def __init__(self, points):
        self.points = [tuple(p) for p in points]
        self.cum = [0.0]
        for a, b in zip(self.points, self.points[1:]):
            self.cum.append(self.cum[-1] + haversine(a, b))
        self.total = self.cum[-1]

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(data["points_latlon"])

    def position(self, dist_m):
        """(lat, lon, heading) at a distance along the route."""
        d = max(0.0, min(dist_m, self.total))
        i = min(bisect_right(self.cum, d) - 1, len(self.points) - 2)
        seg = self.cum[i + 1] - self.cum[i]
        t = 0.0 if seg == 0 else (d - self.cum[i]) / seg
        a, b = self.points[i], self.points[i + 1]
        lat = a[0] + (b[0] - a[0]) * t
        lon = a[1] + (b[1] - a[1]) * t
        return lat, lon, bearing(a, b)

    def project(self, lat, lon):
        """Closest point on the route to (lat, lon): (distance along route, distance off route)."""
        kx = math.cos(math.radians(lat)) * EARTH_R * math.pi / 180
        ky = EARTH_R * math.pi / 180
        best = (float("inf"), 0.0)
        for i, (a, b) in enumerate(zip(self.points, self.points[1:])):
            ax, ay = (a[1] - lon) * kx, (a[0] - lat) * ky
            bx, by = (b[1] - lon) * kx, (b[0] - lat) * ky
            dx, dy = bx - ax, by - ay
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L2))
            px, py = ax + t * dx, ay + t * dy
            off = math.hypot(px, py)
            if off < best[0]:
                best = (off, self.cum[i] + t * (self.cum[i + 1] - self.cum[i]))
        return best[1], best[0]

    def border_crossing(self):
        for i, (a, b) in enumerate(zip(self.points, self.points[1:])):
            if a[1] < SA_VIC_BORDER_LON <= b[1]:
                t = (SA_VIC_BORDER_LON - a[1]) / (b[1] - a[1])
                return self.cum[i] + t * (self.cum[i + 1] - self.cum[i])
        return None

    def sample(self, step_m=250):
        """Thinned points (for drawing the route in emails), always keeping both ends."""
        out, next_d = [], 0.0
        for p, d in zip(self.points, self.cum):
            if d >= next_d:
                out.append(p)
                next_d = d + step_m
        if out[-1] != self.points[-1]:
            out.append(self.points[-1])
        return out


def build_milestones(route, towns):
    """Towns (and the state border / halfway point) ordered by distance along the route."""
    ms = []
    for t in towns:
        kind = t.get("kind", "town")
        if kind == "start":
            continue
        if kind == "finish":
            d = route.total
        else:
            d, off = route.project(t["lat"], t["lon"])
            if off > MAX_TOWN_OFFSET_M:
                print(f"  note: {t['name']} is {off/1000:.1f} km off the route, skipped as a milestone")
                continue
        lat, lon, _ = route.position(d)
        ms.append({"name": t["name"], "dist_m": round(d, 1), "lat": round(lat, 5), "lon": round(lon, 5), "kind": kind})
    border = route.border_crossing()
    if border is not None:
        lat, lon, _ = route.position(border)
        ms.append({"name": "SA / VIC border", "dist_m": round(border, 1), "lat": round(lat, 5), "lon": round(lon, 5), "kind": "border"})
    half = route.total / 2
    lat, lon, _ = route.position(half)
    ms.append({"name": "Halfway", "dist_m": round(half, 1), "lat": round(lat, 5), "lon": round(lon, 5), "kind": "halfway"})
    ms.sort(key=lambda m: m["dist_m"])
    return ms
