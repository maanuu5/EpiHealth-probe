"""Pure-Python GeoJSON polygon loader and ray-casting point-in-polygon checker."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from epihealth_probe.models import MatchedHazardZone, SafetyStatus


@dataclass(frozen=True)
class GeoZone:
    zone_id: str
    name: str
    hazard_type: str
    severity: SafetyStatus
    is_synthetic_demo: bool
    description: str
    # List of polygons; each polygon is [outer_ring, *hole_rings] in (lon, lat) tuples.
    polygons: list[list[list[tuple[float, float]]]]


_EPSILON = 1e-12


def _point_on_segment(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
) -> bool:
    """Return True if point (px, py) lies on closed segment (ax, ay)-(bx, by)."""
    cross = (px - ax) * (by - ay) - (py - ay) * (bx - ax)
    if abs(cross) > _EPSILON:
        return False
    min_x, max_x = min(ax, bx) - _EPSILON, max(ax, bx) + _EPSILON
    min_y, max_y = min(ay, by) - _EPSILON, max(ay, by) + _EPSILON
    return min_x <= px <= max_x and min_y <= py <= max_y


def point_in_ring(lat: float, lon: float, ring: list[tuple[float, float]]) -> bool:
    """Ray-casting point-in-polygon check for a single ring of (lon, lat) vertices.

    Boundary edges and vertices are treated as inside.
    """
    if len(ring) < 3:
        return False

    inside = False
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]

        if _point_on_segment(lon, lat, x1, y1, x2, y2):
            return True

        intersects = (y1 > lat) != (y2 > lat)
        if intersects:
            x_intersect = (x2 - x1) * (lat - y1) / (y2 - y1) + x1
            if lon < x_intersect:
                inside = not inside

    return inside


def point_in_polygon(
    lat: float,
    lon: float,
    rings: list[list[tuple[float, float]]],
) -> bool:
    """Check whether (lat, lon) lies inside outer ring and outside any interior holes."""
    if not rings:
        return False
    if not point_in_ring(lat, lon, rings[0]):
        return False
    for hole in rings[1:]:
        if point_in_ring(lat, lon, hole):
            return False
    return True


def _normalize_rings(raw_rings: list[list[list[float]]]) -> list[list[tuple[float, float]]]:
    return [[(float(pt[0]), float(pt[1])) for pt in ring] for ring in raw_rings]


def load_geojson_zones(geojson_path: str | Path) -> list[GeoZone]:
    """Load Polygon/MultiPolygon features from a GeoJSON FeatureCollection."""
    path = Path(geojson_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    zones: list[GeoZone] = []

    for idx, feature in enumerate(data.get("features", [])):
        props = feature.get("properties") or {}
        geom = feature.get("geometry") or {}
        geom_type = geom.get("type")
        coords = geom.get("coordinates") or []

        if geom_type == "Polygon":
            polygons = [_normalize_rings(coords)]
        elif geom_type == "MultiPolygon":
            polygons = [_normalize_rings(poly) for poly in coords]
        else:
            continue

        raw_sev = str(props.get("severity", "CAUTION")).upper()
        severity = SafetyStatus(raw_sev) if raw_sev in SafetyStatus.__members__ else SafetyStatus.CAUTION

        zones.append(
            GeoZone(
                zone_id=str(props.get("zone_id") or f"zone_{idx}"),
                name=str(props.get("name") or f"Unnamed Zone {idx}"),
                hazard_type=str(props.get("hazard_type") or "generic"),
                severity=severity,
                is_synthetic_demo=bool(props.get("is_synthetic_demo", False)),
                description=str(props.get("description") or ""),
                polygons=polygons,
            )
        )

    return zones


def check_point(lat: float, lon: float, zones: list[GeoZone]) -> list[MatchedHazardZone]:
    """Return all hazard zones containing (lat, lon)."""
    matched: list[MatchedHazardZone] = []
    for zone in zones:
        if any(point_in_polygon(lat, lon, poly) for poly in zone.polygons):
            matched.append(
                MatchedHazardZone(
                    zone_id=zone.zone_id,
                    name=zone.name,
                    hazard_type=zone.hazard_type,
                    severity=zone.severity,
                    is_synthetic_demo=zone.is_synthetic_demo,
                    description=zone.description,
                )
            )
    return matched
