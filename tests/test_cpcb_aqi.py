"""Unit tests for India CPCB National AQI calculator."""

import pytest

from epihealth_probe.cpcb_aqi import (
    calculate_cpcb_aqi,
    co_ug_m3_to_mg_m3,
    compute_sub_index,
)
from epihealth_probe.models import PollutantInputs


def test_pm25_continuous_decimal_boundary_30_6():
    """30.6 ug/m3 must interpolate in Band 2 (30..60 -> 51..100) without any gap."""
    sub = compute_sub_index("pm25", 30.6)
    # ((100 - 51) / (60 - 30)) * (30.6 - 30) + 51 = 51.98 -> 52
    assert sub.sub_index == 52
    assert sub.category == "Satisfactory"
    assert sub.exceeds_scale is False


def test_pm25_exact_band_boundaries():
    assert compute_sub_index("pm25", 0.0).sub_index == 0
    assert compute_sub_index("pm25", 30.0).sub_index == 50
    assert compute_sub_index("pm25", 60.0).sub_index == 100
    assert compute_sub_index("pm25", 90.0).sub_index == 200
    assert compute_sub_index("pm25", 120.0).sub_index == 300
    assert compute_sub_index("pm25", 250.0).sub_index == 400
    assert compute_sub_index("pm25", 380.0).sub_index == 500
    assert compute_sub_index("pm25", 380.0).exceeds_scale is False


def test_exceeds_scale_caps_at_500():
    sub_pm = compute_sub_index("pm25", 450.0)
    assert sub_pm.sub_index == 500
    assert sub_pm.category == "Severe"
    assert sub_pm.exceeds_scale is True

    sub_co = compute_sub_index("co", 65.0)
    assert sub_co.sub_index == 500
    assert sub_co.exceeds_scale is True


def test_co_ug_to_mg_conversion():
    assert co_ug_m3_to_mg_m3(1500.0) == pytest.approx(1.5)
    sub = compute_sub_index("co", co_ug_m3_to_mg_m3(1500.0))
    # Band 2: (1.0, 2.0, 51, 100) -> 75.5 -> 76
    assert sub.sub_index == 76
    assert sub.unit == "mg/m3"


def test_other_pollutant_bands():
    assert compute_sub_index("pm10", 175.0).category == "Moderately Polluted"
    assert compute_sub_index("no2", 230.0).category == "Poor"
    assert compute_sub_index("so2", 1200.0).category == "Very Poor"
    assert compute_sub_index("o3", 80.0).category == "Satisfactory"


def test_minimum_data_criterion_three_pollutants_including_pm():
    # Valid: 3 pollutants including pm25
    res_valid = calculate_cpcb_aqi(
        PollutantInputs(pm25=75.0, no2=45.0, so2=20.0)
    )
    assert res_valid.meets_cpcb_min_criteria is True
    assert res_valid.prominent_pollutant == "pm25"
    assert res_valid.overall_aqi == res_valid.sub_indices["pm25"].sub_index

    # Invalid: 3 gases, no pm25/pm10 -> individual sub-indices returned, overall AQI withheld
    res_no_pm = calculate_cpcb_aqi(
        PollutantInputs(no2=45.0, so2=20.0, o3=60.0)
    )
    assert res_no_pm.meets_cpcb_min_criteria is False
    assert res_no_pm.overall_aqi is None
    assert res_no_pm.category is None
    assert res_no_pm.prominent_pollutant is None
    assert set(res_no_pm.sub_indices.keys()) == {"no2", "so2", "o3"}
    assert "cannot be calculated" in (res_no_pm.status_note or "").lower()

    # Invalid: only 2 pollutants even with both PMs -> overall AQI withheld
    res_two_only = calculate_cpcb_aqi(PollutantInputs(pm25=65.0, pm10=120.0))
    assert res_two_only.meets_cpcb_min_criteria is False
    assert res_two_only.overall_aqi is None
    assert res_two_only.category is None
    assert set(res_two_only.sub_indices.keys()) == {"pm25", "pm10"}
    assert res_two_only.sub_indices["pm25"].sub_index == 118
    assert res_two_only.sub_indices["pm10"].sub_index == 114


def test_negative_concentration_raises():
    with pytest.raises(ValueError):
        compute_sub_index("pm25", -1.0)
