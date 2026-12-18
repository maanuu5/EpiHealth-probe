"""Unit tests for pure-Python GeoJSON ray-casting geofence engine."""

from pathlib import Path

from epihealth_probe.geofence import GeoZone, check_point, load_geojson_zones, point_in_polygon
from epihealth_probe.models import SafetyStatus

GEOJSON_PATH = Path(__file__).resolve().parents[1] / "data" / "ahmedabad_sample_zones.geojson"


def test_ahmedabad_sample_zones_inside_and_outside():
    zones = load_geojson_zones(GEOJSON_PATH)
    assert len(zones) == 3
    assert all(z.is_synthetic_demo for z in zones)

    # ahmedabad_navrangpura falls inside synthetic PM corridor
    matched_nav = check_point(23.0369, 72.5542, zones)
    assert [z.zone_id for z in matched_nav] == ["ahd_demo_pm_corridor_01"]

    # ahmedabad_center falls inside synthetic urban heat island
    matched_center = check_point(23.0225, 72.5714, zones)
    assert [z.zone_id for z in matched_center] == ["ahd_demo_heat_island_02"]

    # delhi_central is outside all Ahmedabad zones
    assert check_point(28.6139, 77.2090, zones) == []


def test_boundary_edge_and_vertex_treated_as_inside():
    zones = load_geojson_zones(GEOJSON_PATH)
    # Exact vertex of ahd_demo_pm_corridor_01: (lon=72.5480, lat=23.0300)
    assert [z.zone_id for z in check_point(23.0300, 72.5480, zones)] == [
        "ahd_demo_pm_corridor_01"
    ]
    # Exact midpoint on southern horizontal edge: (lon=72.5550, lat=23.0300)
    assert [z.zone_id for z in check_point(23.0300, 72.5550, zones)] == [
        "ahd_demo_pm_corridor_01"
    ]


def test_polygon_with_interior_hole():
    outer = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0), (0.0, 0.0)]
    hole = [(3.0, 3.0), (7.0, 3.0), (7.0, 7.0), (3.0, 7.0), (3.0, 3.0)]
    # Point in outer ring outside hole
    assert point_in_polygon(1.5, 1.5, [outer, hole]) is True
    # Point inside hole -> outside polygon
    assert point_in_polygon(5.0, 5.0, [outer, hole]) is False

    zone = GeoZone(
        zone_id="donut",
        name="Donut Zone",
        hazard_type="pm_corridor",
        severity=SafetyStatus.CAUTION,
        is_synthetic_demo=True,
        description="Test",
        polygons=[[outer, hole]],
    )
    assert len(check_point(1.5, 1.5, [zone])) == 1
    assert check_point(5.0, 5.0, [zone]) == []
