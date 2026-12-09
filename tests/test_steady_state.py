"""Pacing a model to steady state, `tools/steady_state.py`"""

import importlib.util
import math
import sys

import pytest
from helpers import REPO

pytest.importorskip("gotranx", reason="the tool loads models with gotranx")
pytest.importorskip("scipy", reason="the tool integrates with scipy")

_spec = importlib.util.spec_from_file_location("steady_state", REPO / "tools" / "steady_state.py")
assert _spec is not None and _spec.loader is not None
steady = importlib.util.module_from_spec(_spec)
sys.modules["steady_state"] = steady
_spec.loader.exec_module(steady)

PACED = REPO / "tests" / "data" / "steady_state" / "paced.ode"


def paced_steady_x(period=10.0, duration=1.0, amplitude=5.0, k=0.1):
    """The state `x` of `paced.ode` at the start of a beat, at steady state"""
    after_pulse = amplitude / k * (1 - math.exp(-k * duration)) * math.exp(-k * (period - duration))
    return after_pulse / (1 - math.exp(-k * period))


def test_pace_finds_the_periodic_state():
    import gotranx

    result = steady.pace(gotranx.load_ode(PACED), period=10.0, rtol=1e-9, max_beats=500)
    assert result.converged
    assert result.values["x"] == pytest.approx(paced_steady_x(), rel=1e-6)
    assert abs(result.values["y"]) < 1e-9
    # x approaches its steady state by e**-1 a beat, so it takes some tens of beats
    assert 10 < result.beats < 100


def test_extrapolating_takes_fewer_beats_to_the_same_state():
    import gotranx

    ode = gotranx.load_ode(PACED)
    plain = steady.pace(ode, period=10.0, rtol=1e-10, atol=1e-12, max_beats=500)
    jumped = steady.pace(ode, period=10.0, rtol=1e-10, atol=1e-12, max_beats=500, extrapolate=6)
    assert jumped.jumps >= 1
    assert plain.converged and jumped.converged
    assert jumped.beats < plain.beats
    assert jumped.values["x"] == pytest.approx(plain.values["x"], rel=1e-9)


def test_pace_stops_at_max_beats():
    import gotranx

    result = steady.pace(gotranx.load_ode(PACED), period=10.0, rtol=1e-9, max_beats=3)
    assert not result.converged and result.beats == 3


def test_with_initial_values_changes_only_the_values():
    text = PACED.read_text(encoding="utf-8")
    new = steady.with_initial_values(text, {"x": 1.25, "y": -0.5})
    assert 'x=ScalarParam(1.25, unit="1", description="paced"),' in new
    assert "y = -0.5\n" in new
    # Everything else is as it was: a parameter's ScalarParam, the expressions
    assert new.replace("1.25", " 0.0").replace("-0.5", "2.0") == text


def test_with_initial_values_reads_back_exactly(tmp_path):
    import gotranx

    # 1.041477569541433 is read back one bit off from Python's shortest form of it
    values = {"x": 0.1 + 0.2, "y": 1.041477569541433}
    out = tmp_path / "paced.ode"
    out.write_text(steady.with_initial_values(PACED.read_text(encoding="utf-8"), values))
    ode = gotranx.load_ode(out)
    assert {s.name: float(s.value) for s in ode.states} == values


@pytest.mark.parametrize("values", [{"k": 1.0}, {"z": 1.0}])
def test_with_initial_values_only_sets_states(values):
    with pytest.raises(ValueError, match="no state"):
        steady.with_initial_values(PACED.read_text(encoding="utf-8"), values)


def test_main_writes_the_paced_file(tmp_path, capsys):
    out = tmp_path / "v2.ode"
    code = steady.main([str(PACED), str(out), "--period", "10", "--rtol", "1e-9"])
    assert code == 0
    text = out.read_text(encoding="utf-8")
    first = text.splitlines()[0]
    assert first.startswith("# Initial values: the state at the start of a beat after ")
    assert "period 10" in text.split("\n\n")[0]
    import gotranx

    x = {s.name: float(s.value) for s in gotranx.load_ode(out).states}["x"]
    assert x == pytest.approx(paced_steady_x(), rel=1e-6)
    assert "converged" in capsys.readouterr().out


def test_main_writes_nothing_if_it_does_not_converge(tmp_path, capsys):
    out = tmp_path / "v2.ode"
    code = steady.main([str(PACED), str(out), "--period", "10", "--max-beats", "2"])
    assert code == 1 and not out.exists()
    assert "did not converge" in capsys.readouterr().err
