"""The model simulator for the site, `tools/simulate_models.py`"""

import importlib.util
import json
import math
import sys
import time
from dataclasses import replace
from datetime import date

import helpers
import pytest
from helpers import REPO

pytest.importorskip("gotranx", reason="the simulator loads models with gotranx")
pytest.importorskip("scipy", reason="the simulator integrates with scipy")
pytest.importorskip("matplotlib", reason="the simulator plots with matplotlib")
pytest.importorskip("crossbridge", reason="the calcium transients come from crossbridge")

import numpy as np  # noqa: E402

from odezoo.maintain.compose import add_composition, read_recipe  # noqa: E402
from odezoo.maintain.toml import dump_model  # noqa: E402
from odezoo.registry import build, load_checkout, read_model  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "simulate_models", REPO / "tools" / "simulate_models.py"
)
assert _spec is not None and _spec.loader is not None
sim = importlib.util.module_from_spec(_spec)
# Registered by name, so that the processes it starts can unpickle its jobs and workers.
sys.modules["simulate_models"] = sim
_spec.loader.exec_module(sim)

DATA = REPO / "tests" / "data" / "simulate"


def test_load_ode_file():
    ode, seconds_per_unit = sim.load(DATA / "decay.ode")
    assert seconds_per_unit == 1.0
    assert [s.name for s in ode.states] == ["x"]


def test_load_broken_file_is_a_load_failure():
    with pytest.raises(sim.SimulationError) as info:
        sim.load(DATA / "broken.ode")
    assert info.value.stage == "load"


def test_load_cellml_reads_the_time_unit():
    folder = REPO / "models" / "beeler_reuter_1977"
    (cellml,) = folder.glob("*.cellml")
    _, seconds_per_unit = sim.load(cellml)
    assert seconds_per_unit == 1e-3


def test_cellml_model_fires():
    (cellml,) = (REPO / "models" / "beeler_reuter_1977").glob("*.cellml")
    ode, seconds_per_unit = sim.load(cellml)
    trace = sim.simulate(ode, seconds_per_unit, duration=0.5)
    assert max(trace.values["V"]) > 0 > trace.values["V"][0]


def test_simulate_decay():
    ode, _ = sim.load(DATA / "decay.ode")
    trace = sim.simulate(ode, 1.0, duration=1.0)
    assert trace.t[-1] == pytest.approx(1.0)
    assert trace.values["x"][-1] == pytest.approx(math.exp(-1), rel=1e-4)


def test_stimulated_model_fires():
    # A 1 ms pulse at 100 ms: a solver free to take long steps would step over it.
    ode, _ = sim.load(DATA / "stimulated.ode")
    trace = sim.simulate(ode, 1e-3, duration=0.3)
    assert trace.t[-1] == pytest.approx(0.3)
    assert max(trace.values["v"]) > 10


def test_unnamed_short_pulse_fires():
    # O'Hara-Rudy 2011 names its 0.5 ms stimulus `amp` and `duration`.
    ode, _ = sim.load(DATA / "unnamed_pulse.ode")
    trace = sim.simulate(ode, 1e-3, duration=3.0)
    assert max(trace.values["v"]) > 5


def test_nan_is_a_failure():
    ode, _ = sim.load(DATA / "divides_by_zero.ode")
    with pytest.raises(sim.SimulationError) as info:
        sim.simulate(ode, 1.0, duration=1.0)
    assert info.value.stage == "simulate"


def test_calcium_drives_the_input():
    rice = sim.calcium("rice_2008")
    assert rice(np.array([0.0, 0.0417, 1.0417])) == pytest.approx([0.09, 1.45, 1.45], abs=1e-3)
    assert sim.calcium("beeler_reuter_1977") is None
    musgrave = sim.calcium("musgrave_2025")
    assert musgrave(np.array([0.2])) == pytest.approx(musgrave(np.array([1.2])))
    for model_id in sim.CALCIUM:
        ca = sim.calcium(model_id)(np.linspace(0, 3, 301))
        assert np.all(np.isfinite(ca)) and ca.min() > 0 and ca.max() > ca.min()


def test_calcium_sets_the_input_parameter():
    ode, _ = sim.load(REPO / "models" / "land_2017" / "github-6e5a5aa.ode")
    trace = sim.simulate(ode, 1.0, duration=1.0, calcium=sim.calcium("land_2017"))
    assert max(trace.values["Ta"]) > 10 * max(abs(trace.values["Ta"][0]), 1e-3)


def test_panels_pick_named_variables():
    t = np.linspace(0, 1, 5)
    trace = sim.Trace(t=t, values={"V": t, "Ca_i": t, "m": t})
    assert sim.panels(trace, "electrophysiology") == [
        ("Membrane voltage", ["V"]),
        ("Cytosolic Ca", ["Ca_i"]),
    ]


def test_panels_add_the_states_when_the_main_variable_is_missing():
    # A voltage under a name not looked for: the page must not show the calcium alone.
    t = np.linspace(0, 1, 5)
    trace = sim.Trace(t=t, values={"U": t, "Ca_i": t})
    assert sim.panels(trace, "electrophysiology") == [
        ("Cytosolic Ca", ["Ca_i"]),
        ("States", ["U", "Ca_i"]),
    ]


def test_panels_find_dokos_voltage():
    t = np.linspace(0, 1, 5)
    trace = sim.Trace(t=t, values={"Cai": t, "E": t})
    assert sim.panels(trace, "electrophysiology")[0] == ("Membrane voltage", ["E"])


def test_panels_fall_back_to_states():
    t = np.linspace(0, 1, 5)
    trace = sim.Trace(t=t, values={name: t for name in ("a", "b", "c", "d", "f")})
    assert sim.panels(trace, "electrophysiology") == [("States", ["a", "b", "c", "d"])]


def test_plot_writes_a_png(tmp_path):
    t = np.linspace(0, 1, 5)
    trace = sim.Trace(t=t, values={"V": t, "Ca_i": t})
    path = tmp_path / "model.png"
    sim.plot(trace, sim.panels(trace, "electrophysiology"), "A model", path)
    assert path.read_bytes().startswith(b"\x89PNG")


def job(tmp_path, name, category="electrophysiology"):
    return sim.Job(id=name, version="v1", path=DATA / f"{name}.ode", category=category, title=name)


def test_run_one_reports_a_load_failure(tmp_path):
    outcome = sim.run_one(job(tmp_path, "broken"), tmp_path)
    assert (outcome.status, outcome.stage, outcome.figure) == ("failed", "load", None)
    assert outcome.error


def test_run_one_reports_a_missing_file(tmp_path):
    missing = sim.Job(id="gone", version="v1", path=None, category="x", title="Gone")
    outcome = sim.run_one(missing, tmp_path)
    assert (outcome.status, outcome.stage) == ("failed", "load")


def test_run_one_ok_writes_a_figure(tmp_path):
    outcome = sim.run_one(job(tmp_path, "decay"), tmp_path)
    assert (outcome.status, outcome.figure) == ("ok", "decay.png")
    assert (tmp_path / "decay.png").exists()


def test_run_all_runs_every_job(tmp_path):
    outcomes = sim.run_all(
        [job(tmp_path, "decay"), job(tmp_path, "broken")], tmp_path, timeout=60, workers=2
    )
    assert {k: o.status for k, o in outcomes.items()} == {"decay": "ok", "broken": "failed"}


def test_run_all_times_out(tmp_path):
    started = time.monotonic()
    outcomes = sim.run_all(
        [job(tmp_path, "decay")], tmp_path, timeout=1, workers=1, worker=helpers.sleep_forever
    )
    assert outcomes["decay"].status == "timeout"
    assert time.monotonic() - started < 10


def test_run_all_reports_a_dead_process(tmp_path):
    outcomes = sim.run_all(
        [job(tmp_path, "decay")], tmp_path, timeout=30, workers=1, worker=helpers.exit_hard
    )
    assert outcomes["decay"].status == "failed"
    assert "3" in outcomes["decay"].error


def test_main_exits_0_when_models_fail(tmp_path):
    root = helpers.write_checkout(tmp_path / "checkout", [(helpers.make_model(), {
        "pmr-cb090c9.cellml": helpers.CELLML_BYTES})])  # fmt: skip
    registry_json = tmp_path / "registry.json"
    data = build(root, commit=None, built=date(2026, 11, 27))
    registry_json.write_text(json.dumps(data), encoding="utf-8")
    out = tmp_path / "out"
    code = sim.main([str(registry_json), str(root / "models"), str(out), "--workers", "1"])
    assert code == 0
    status = json.loads((out / "status.json").read_text(encoding="utf-8"))
    assert status["models"]["beeler_reuter_1977"]["status"] == "failed"
    assert status["models"]["beeler_reuter_1977"]["version"] == "pmr-cb090c9"


def test_main_usage_error(capsys):
    assert sim.main([]) == 2


def test_run_one_keeps_gotranx_quiet(tmp_path, capfd):
    # In a fresh process, where importing gotranx sets up its own logging.
    sim.run_all([job(tmp_path, "decay")], tmp_path, timeout=60, workers=1)
    out, err = capfd.readouterr()
    assert "Load ode" not in out + err


def test_run_all_stops_at_its_deadline(tmp_path):
    jobs = [job(tmp_path, "decay"), job(tmp_path, "broken"), job(tmp_path, "stimulated")]
    started = time.monotonic()
    outcomes = sim.run_all(
        jobs, tmp_path, timeout=60, workers=1, worker=helpers.sleep_forever, deadline=2
    )
    assert {o.status for o in outcomes.values()} == {"timeout"}
    assert sorted(outcomes) == ["broken", "decay", "stimulated"]
    assert time.monotonic() - started < 15


def test_run_all_writes_the_status_as_it_goes(tmp_path):
    status = tmp_path / "status.json"
    sim.run_all([job(tmp_path, "decay")], tmp_path, timeout=60, workers=1, status=status)
    data = json.loads(status.read_text(encoding="utf-8"))
    assert data["models"]["decay"]["status"] == "ok"


def test_load_reads_the_time_unit_of_a_composition():
    assert sim.load(DATA / "decay.ode", "ms")[1] == 1e-3
    assert sim.load(DATA / "decay.ode")[1] == 1.0


def test_panels_of_a_composition():
    t = np.linspace(0, 1, 5)
    trace = sim.Trace(t=t, values={"v": t, "cai": t, "Ta": t})
    chosen = sim.panels(trace, "excitation_contraction_coupling")
    assert [title for title, _ in chosen] == ["Membrane voltage", "Cytosolic Ca", "Active tension"]


def test_panels_prefer_the_exact_name():
    # O'Hara-Rudy and ToR-ORd have `ta`, the time constant of Ito's gate a, beside Land's `Ta`.
    t = np.linspace(0, 1, 5)
    trace = sim.Trace(t=t, values={"v": t, "cai": t, "Ta": t, "ta": t})
    chosen = sim.panels(trace, "excitation_contraction_coupling")
    assert chosen[-1] == ("Active tension", ["Ta"])
    assert chosen[0] == ("Membrane voltage", ["v"])  # no exact `V`, so `v` still matches


def _composed_checkout(tmp_path):
    """A composed checkout; skips the test under a gotranx too old to compose (before 2.11)"""
    pytest.importorskip("gotranx", minversion="2.11", reason="composing needs gotranx 2.11")
    root = helpers.compose_checkout(tmp_path / "checkout")
    add_composition(
        root,
        "ep_1_con_1",
        read_recipe(root / "recipe.toml"),
        license="CC-BY-3.0",
        name="EP + con",
        description="A test composition.",
    )
    return root


def test_jobs_take_the_time_unit_of_a_composition(tmp_path):
    root = _composed_checkout(tmp_path)
    found = {j.id: j for j in sim.jobs(load_checkout(root), root / "models")}
    assert found["ep_1_con_1"].time_unit == "ms"
    assert found["ep_1"].time_unit is None and found["con_1"].time_unit is None


def test_jobs_take_the_time_unit_a_version_records(tmp_path):
    # tworld_no_contraction is a plain .ode file in ms; read as seconds, it never repolarised.
    root = _composed_checkout(tmp_path)
    folder = root / "models" / "ep_1"
    model = read_model(folder)
    version = replace(model.versions[0], time_unit="ms")
    (folder / "model.toml").write_text(dump_model(replace(model, versions=(version,))))
    found = {j.id: j for j in sim.jobs(load_checkout(root), root / "models")}
    assert found["ep_1"].time_unit == "ms"
    assert found["con_1"].time_unit is None


def test_composition_simulates(tmp_path):
    root = _composed_checkout(tmp_path)
    found = {j.id: j for j in sim.jobs(load_checkout(root), root / "models")}
    out = tmp_path / "out"
    out.mkdir()
    outcome = sim.run_one(found["ep_1_con_1"], out)
    assert outcome.status == "ok", outcome.error
    assert (out / "ep_1_con_1.png").exists()


def _main_checkout(tmp_path):
    """A checkout of one model whose file fails to load, and its registry.json"""
    root = helpers.write_checkout(tmp_path / "checkout", [(helpers.make_model(), {
        "pmr-cb090c9.cellml": helpers.CELLML_BYTES})])  # fmt: skip
    registry_json = tmp_path / "registry.json"
    data = build(root, commit=None, built=date(2026, 11, 27))
    registry_json.write_text(json.dumps(data), encoding="utf-8")
    return root, registry_json


def test_main_reuses_a_cached_outcome(tmp_path, monkeypatch):
    root, registry_json = _main_checkout(tmp_path)
    cache = tmp_path / "cache"
    argv = [str(registry_json), str(root / "models"), str(tmp_path / "out"), "--workers", "1",
            "--cache-dir", str(cache)]  # fmt: skip
    assert sim.main(argv) == 0
    first = json.loads((tmp_path / "out" / "status.json").read_text(encoding="utf-8"))

    ran = []
    real_run_all = sim.run_all

    def run_all(jobs, *args, **kwargs):
        ran.extend(j.id for j in jobs)
        return real_run_all(jobs, *args, **kwargs)

    monkeypatch.setattr(sim, "run_all", run_all)
    argv[2] = str(tmp_path / "again")
    assert sim.main(argv) == 0
    assert ran == []
    again = json.loads((tmp_path / "again" / "status.json").read_text(encoding="utf-8"))
    assert again == first

    # A changed file is a new key, so the model runs again
    (root / "models" / "beeler_reuter_1977" / "pmr-cb090c9.cellml").write_bytes(b"<other/>")
    argv[2] = str(tmp_path / "changed")
    assert sim.main(argv) == 0
    assert ran == ["beeler_reuter_1977"]


def _outcome(model_id, status="ok", error=None, figure=None):
    return sim.Outcome(model_id, "v1", status, None, error, 1.5, figure)


def test_the_cache_keeps_the_outcome_and_its_figure(tmp_path):
    cache, out, again = tmp_path / "cache", tmp_path / "out", tmp_path / "again"
    out.mkdir()
    again.mkdir()
    (out / "decay.png").write_bytes(b"png")
    key = sim.cache_key(job(tmp_path, "decay"), timeout=300)
    sim.store(cache, key, _outcome("decay", figure="decay.png"), out)
    assert sim.cached(cache, key, again) == _outcome("decay", figure="decay.png")
    assert (again / "decay.png").read_bytes() == b"png"
    assert sim.cached(cache, "0" * 64, again) is None


def test_cache_key_follows_the_file_the_job_and_the_timeout(tmp_path):
    decay = job(tmp_path, "decay")
    key = sim.cache_key(decay, timeout=300)
    assert key == sim.cache_key(decay, timeout=300)
    assert key != sim.cache_key(decay, timeout=60)
    assert key != sim.cache_key(replace(decay, time_unit="ms"), timeout=300)
    assert key != sim.cache_key(replace(decay, path=DATA / "broken.ode"), timeout=300)
    assert sim.cache_key(replace(decay, path=None), timeout=300)


def test_a_stop_at_the_deadline_is_not_cached(tmp_path):
    cache = tmp_path / "cache"
    error = "the run stopped at its deadline of 2 s"
    sim.store(cache, "a" * 64, _outcome("decay", "timeout", error), tmp_path)
    assert sim.cached(cache, "a" * 64, tmp_path) is None
    sim.store(cache, "b" * 64, _outcome("decay", "timeout", "stopped after 300 s"), tmp_path)
    assert sim.cached(cache, "b" * 64, tmp_path).status == "timeout"


def test_prune_keeps_only_the_keys_in_use(tmp_path):
    cache = tmp_path / "cache"
    (tmp_path / "decay.png").write_bytes(b"png")
    sim.store(cache, "a" * 64, _outcome("decay", figure="decay.png"), tmp_path)
    sim.store(cache, "b" * 64, _outcome("decay"), tmp_path)
    sim.prune(cache, {"b" * 64})
    assert sorted(p.name for p in cache.iterdir()) == ["b" * 64 + ".json"]
