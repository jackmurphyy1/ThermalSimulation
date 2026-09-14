"""Tests for the CalculiX results parser.

Small synthetic ``.dat`` and ``.frd`` fragments exercise the parsing state
machines; an integration test parses the real coarse benchmark output when it is
present and checks the known physics (cold-plate reaction = -10 W, finite temps).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from thermal_sim import results

PROJECT_ROOT = Path(__file__).resolve().parents[1]

_DAT = """\
 temperatures for set NALL and time  0.1000000E+01

         1  2.500000E+01
         2  2.600000E+01
         3  2.700000E+01

 total heat generation for set N_BASEPLATE_BOTTOM and time  0.1000000E+01

       -1.000000E+01
"""

# Minimal FRD: coordinate block (2C ... -3) then an NDTEMP result block.
_FRD = (
    "    1C\n"
    "    2C                             3                                     1\n"
    " -1         1 0.00000E+00 0.00000E+00 0.00000E+00\n"
    " -1         2 1.00000E+01 0.00000E+00 0.00000E+00\n"
    " -1         3 0.00000E+00 1.00000E+01 5.00000E+00\n"
    " -3\n"
    "  100CL  101 1.000000000           3                     0    1           1\n"
    " -4  NDTEMP      1    1\n"
    " -5  T           1    1    0    0\n"
    " -1         1 2.50000E+01\n"
    " -1         2 2.60000E+01\n"
    " -1         3 2.70000E+01\n"
    " -3\n"
)


def test_parse_dat_temperatures_and_totals(tmp_path):
    dat = tmp_path / "job.dat"
    dat.write_text(_DAT)
    temps, totals, time = results.parse_dat(dat)
    assert temps == {1: 25.0, 2: 26.0, 3: 27.0}
    assert totals == {"N_BASEPLATE_BOTTOM": pytest.approx(-10.0)}
    assert time == pytest.approx(1.0)


def test_parse_frd_coordinates_and_temperatures(tmp_path):
    frd = tmp_path / "job.frd"
    frd.write_text(_FRD)
    coords = results.parse_frd_node_coordinates(frd)
    assert coords[2] == pytest.approx((10.0, 0.0, 0.0))
    assert coords[3] == pytest.approx((0.0, 10.0, 5.0))
    temps = results.parse_frd_temperatures(frd)
    assert temps == {1: 25.0, 2: 26.0, 3: 27.0}


def test_temperature_stats_locates_extrema(tmp_path):
    frd = tmp_path / "job.frd"
    frd.write_text(_FRD)
    dat = tmp_path / "job.dat"
    dat.write_text(_DAT)
    data = results.load_results(dat, frd)
    stats = data.stats()
    assert stats.min_c == pytest.approx(25.0)
    assert stats.min_node == 1
    assert stats.max_c == pytest.approx(27.0)
    assert stats.max_node == 3
    assert stats.max_location_mm == pytest.approx((0.0, 10.0, 5.0))
    assert data.all_finite()


def test_average_temperature_subset(tmp_path):
    dat = tmp_path / "job.dat"
    dat.write_text(_DAT)
    temps, _, _ = results.parse_dat(dat)
    assert results.average_temperature(temps, [1, 3]) == pytest.approx(26.0)
    with pytest.raises(ValueError):
        results.average_temperature(temps, [99])


def test_load_results_requires_a_source():
    with pytest.raises(ValueError):
        results.load_results(None, None)


@pytest.mark.integration
def test_parse_real_coarse_results():
    d = PROJECT_ROOT / "runs/benchmark_two_block/solve_coarse"
    dat, frd = d / "thermal_coarse.dat", d / "thermal_coarse.frd"
    if not dat.is_file() or not frd.is_file():
        pytest.skip("coarse benchmark results not generated")
    data = results.load_results(dat, frd)
    assert len(data.temperatures_c) == len(data.coordinates_mm) > 1000
    assert data.total_heat_flow_w["N_BASEPLATE_BOTTOM"] == pytest.approx(-10.0, abs=1e-3)
    assert data.all_finite()
    stats = data.stats()
    assert stats.min_c == pytest.approx(25.0, abs=1e-3)
    assert 27.0 < stats.max_c < 27.6
