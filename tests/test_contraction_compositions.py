"""The physics of the compositions of ToR-ORd-dynCl and T-World with contraction models

Three checks that `odezoo registry check` cannot make, since it only composes and splits:

- the troponin flux a glue feeds back to the EP model is the rate of the crossbridge model's bound
  troponin, also while the muscle is stretched;
- a beat of each composed model is sane;
- `tworld_no_contraction`, coupled to `land_2017` as T-World couples its own contraction, is
  `tworld` `v1`.

CI runs this file in the docs job, where gotranx, scipy and myokit are installed and a skip fails
the step.
"""

from functools import cache
from typing import Any

import pytest
from helpers import REPO

pytest.importorskip("gotranx", minversion="2.11")
pytest.importorskip("scipy")
pytest.importorskip("myokit")

import gotranx  # noqa: E402
import numpy as np  # noqa: E402
from gotranx.cli.gotran2py import get_code  # noqa: E402
from scipy.integrate import solve_ivp  # noqa: E402

MODELS = REPO / "models"
DATA = REPO / "tests" / "data" / "tworld_land"

COMPOSED = [
    "torord_dyn_cl_rice_2008",
    "torord_dyn_cl_tewari_2016",
    "torord_dyn_cl_musgrave_2025",
    "tworld_rice_2008",
    "tworld_tewari_2016",
    "tworld_musgrave_2025",
]

# T-World v1's contraction states, and the states of land_2017 they are
LAND_STATES = {
    "contraction_Ca_TRPN": "CaTRPN",
    "contraction_TmBlocked": "B",
    "contraction_XS": "S",
    "contraction_XW": "W",
    "contraction_ZETAS": "Zs",
    "contraction_ZETAW": "Zw",
}


class Model:
    """A gotranx ODE's generated Python code, with its names

    Parameters
    ----------
    ode : Any
        A gotranx ODE, in ms
    """

    def __init__(self, ode: Any) -> None:
        self.ode = ode
        namespace: dict[str, Any] = {}
        exec(compile(get_code(ode), f"<{ode.name}>", "exec"), namespace)
        self.ns = namespace
        self.y0 = np.asarray(namespace["init_state_values"](), dtype=float)
        self.p0 = np.asarray(namespace["init_parameter_values"](), dtype=float)
        # Read-only, since the tests share one Model: none may change another's values
        self.y0.flags.writeable = False
        self.p0.flags.writeable = False
        # In the order of the state vector, which is not that of `ode.states`
        self.states = sorted((s.name for s in ode.states), key=namespace["state_index"])

    def parameters(self, **values: float) -> np.ndarray:
        """Return the default parameters, with `values` set

        Parameters
        ----------
        **values : float
            Parameters to set, by name

        Returns
        -------
        np.ndarray
            The parameter vector
        """
        p = self.p0.copy()
        for name, value in values.items():
            p[self.ns["parameter_index"](name)] = value
        return p

    def rhs(self, t: float, y: np.ndarray, p: np.ndarray) -> np.ndarray:
        """Return the state derivatives

        Parameters
        ----------
        t : float
            Time, in ms
        y : np.ndarray
            The states
        p : np.ndarray
            The parameters

        Returns
        -------
        np.ndarray
            The derivatives
        """
        return np.asarray(self.ns["rhs"](t, y, p), dtype=float)

    def monitor(self, name: str, t: float, y: np.ndarray, p: np.ndarray) -> float:
        """Return one intermediate

        Parameters
        ----------
        name : str
            The intermediate's name
        t : float
            Time, in ms
        y : np.ndarray
            The states
        p : np.ndarray
            The parameters

        Returns
        -------
        float
            Its value
        """
        return float(self.ns["monitor_values"](t, y, p)[self.ns["monitor_index"](name)])

    def run(self, y0: np.ndarray, p: np.ndarray, end: float, rtol: float = 1e-6) -> Any:
        """Integrate from `y0`, sampling every ms

        Parameters
        ----------
        y0 : np.ndarray
            The initial states
        p : np.ndarray
            The parameters
        end : float
            The end time, in ms
        rtol : float, optional
            The relative tolerance, by default 1e-6

        Returns
        -------
        Any
            scipy's solution
        """
        solution = solve_ivp(
            lambda t, y: self.rhs(t, y, p),
            (0.0, end),
            y0,
            method="BDF",
            t_eval=np.arange(0.0, end + 0.5, 1.0),
            rtol=rtol,
            atol=rtol * 1e-2,
            max_step=1.0,
        )
        assert solution.success, solution.message
        return solution

    def trace(self, solution: Any, p: np.ndarray, name: str) -> np.ndarray:
        """Return a state or an intermediate along a solution

        Parameters
        ----------
        solution : Any
            scipy's solution
        p : np.ndarray
            The parameters
        name : str
            The state's or intermediate's name

        Returns
        -------
        np.ndarray
            Its values
        """
        if name in self.states:
            return np.asarray(solution.y[self.ns["state_index"](name)])
        return np.array(
            [self.monitor(name, t, y, p) for t, y in zip(solution.t, solution.y.T, strict=True)]
        )


@cache
def kept(model_id: str, version: str) -> Model:
    """Return a kept `.ode` file of a composed model, as code, loaded once per test run

    Loading a composed model and generating its code takes most of each test's time; the tests
    only read a `Model`, so they share one.

    Parameters
    ----------
    model_id : str
        The model's id
    version : str
        The version's id, `v1` or `v2`, both in ms

    Returns
    -------
    Model
        The version, as code
    """
    return Model(gotranx.load_ode(MODELS / model_id / f"{version}.ode"))


def composed(model_id: str) -> Model:
    """Return the composed file of a composed model, as code

    Parameters
    ----------
    model_id : str
        The model's id

    Returns
    -------
    Model
        Its `v1`, which is in ms
    """
    return kept(model_id, "v1")


def mid_twitch(model: Model, p: np.ndarray) -> np.ndarray:
    """Return the states 50 ms into the first beat

    Parameters
    ----------
    model : Model
        A composed model
    p : np.ndarray
        Its parameters

    Returns
    -------
    np.ndarray
        The states at 50 ms
    """
    return np.asarray(model.run(model.y0, p, 50.0).y[:, -1])


# Both sides of the kinks of the filament overlap: SL0*lmbda below and above the thick filament's
# length (Rice and Tewari, 1.65 µm) and the thin filament's bare-zone limit (2.3 µm).
@pytest.mark.parametrize("lmbda", [0.85, 0.9, 1.05, 1.25])
@pytest.mark.parametrize("model_id", COMPOSED)
def test_troponin_flux_is_the_rate_of_bound_troponin(model_id: str, lmbda: float) -> None:
    model = composed(model_id)
    d_lambda = 1e-3  # 1/ms, a physiological rate of stretch
    p = model.parameters(lmbda=lmbda, dLambda=d_lambda)
    y = mid_twitch(model, p)
    h = 1e-6
    f = model.rhs(50.0, y, p)

    def bound_ca(step: float) -> float:
        q = model.parameters(lmbda=lmbda + step * d_lambda, dLambda=d_lambda)
        return model.monitor("bound_ca", 50.0 + step, y + step * f, q)

    fd = (bound_ca(h) - bound_ca(-h)) / (2 * h)  # central: its own error is O(h**2)
    assert model.monitor("bound_ca_rate", 50.0, y, p) == pytest.approx(fd, rel=1e-6, abs=1e-12)


@pytest.mark.parametrize("model_id", [m for m in COMPOSED if m.startswith("torord_dyn_cl_")])
def test_torord_calcium_receives_the_troponin_flux(model_id: str) -> None:
    model = composed(model_id)
    p = model.p0
    y = mid_twitch(model, p)
    cai = model.ns["state_index"]("cai")
    trpnmax = p[model.ns["parameter_index"]("trpnmax")]
    without = model.rhs(50.0, y, model.parameters(trpnmax=0.0))[cai]
    with_flux = model.rhs(50.0, y, p)[cai]
    bcai = model.monitor("Bcai", 50.0, y, p)
    rate = model.monitor("bound_ca_rate", 50.0, y, p)
    # Only the calmodulin buffer is left in Bcai: troponin is the contraction model's
    cmdnmax = model.monitor("cmdnmax", 50.0, y, p)
    kmcmdn = p[model.ns["parameter_index"]("kmcmdn")]
    assert bcai == pytest.approx(1.0 / (1.0 + cmdnmax * kmcmdn / (y[cai] + kmcmdn) ** 2))
    assert rate != 0.0
    assert with_flux - without == pytest.approx(-bcai * trpnmax * rate, rel=1e-9)


@pytest.mark.parametrize("model_id", [m for m in COMPOSED if m.startswith("tworld_")])
def test_tworld_troponin_buffer_follows_the_contraction_model(model_id: str) -> None:
    model = composed(model_id)
    p = model.p0
    y = mid_twitch(model, p)
    rate = model.monitor("bound_ca_rate", 50.0, y, p)
    bmax = p[model.ns["parameter_index"]("Bmax_TnClow")]
    assert rate != 0.0
    assert model.monitor("d_buffers_TnClow", 50.0, y, p) == pytest.approx(bmax * rate, rel=1e-12)


@pytest.mark.parametrize("model_id", COMPOSED)
def test_one_beat_is_sane(model_id: str) -> None:
    model = composed(model_id)
    p = model.p0
    solution = model.run(model.y0, p, 1000.0)
    assert np.all(np.isfinite(solution.y))
    assert model.trace(solution, p, "v").max() > 0.0
    cai = model.trace(solution, p, "cai")
    assert 2e-4 < cai.max() < 5e-3  # mM
    ta = model.trace(solution, p, "Ta")
    assert np.all(np.isfinite(ta)) and ta.max() > ta.min()


def tworld_v1() -> Model:
    """Return T-World `v1`, converted from CellML as the site's simulator converts it

    Returns
    -------
    Model
        T-World `v1`, in ms
    """
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location(
        "simulate_models", REPO / "tools" / "simulate_models.py"
    )
    assert spec is not None and spec.loader is not None
    sim = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("simulate_models", sim)
    spec.loader.exec_module(sim)
    ode, seconds = sim.load(MODELS / "tworld" / "v1.cellml")
    assert seconds == 1e-3
    return Model(ode)


def test_tworld_no_contraction_with_land_matches_tworld() -> None:
    assert (MODELS / "tworld_no_contraction" / "v1.ode").is_file()
    v1 = tworld_v1()
    rebuilt = Model(gotranx.compose(DATA / "recipe.toml"))
    by_name = dict(zip(v1.states, v1.y0, strict=True))
    y0 = rebuilt.y0.copy()
    for name in rebuilt.states:
        old = next((k for k, v in LAND_STATES.items() if v == name), name)
        if old in by_name:
            y0[rebuilt.ns["state_index"](name)] = by_name[old]
    end = 2000.0  # two beats
    s1 = v1.run(v1.y0, v1.p0, end, rtol=1e-8)
    s2 = rebuilt.run(y0, rebuilt.p0, end, rtol=1e-8)
    for name, tolerance in (("v", 1e-3), ("cai", None), ("Ta", None)):
        a, b = v1.trace(s1, v1.p0, name), rebuilt.trace(s2, rebuilt.p0, name)
        limit = tolerance if tolerance is not None else 1e-3 * np.abs(a).max()
        assert np.abs(a - b).max() < limit, name


def _steady_state_tool() -> Any:
    """Return `tools/steady_state.py` as a module

    Returns
    -------
    Any
        The module
    """
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location(
        "steady_state", REPO / "tools" / "steady_state.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("steady_state", module)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("model_id", COMPOSED)
def test_v2_is_v1_with_other_initial_values(model_id: str) -> None:
    v1 = (MODELS / model_id / "v1.ode").read_bytes().decode("utf-8")
    v2 = (MODELS / model_id / "v2.ode").read_bytes().decode("utf-8")
    header, body = v2.split("\n\n", 1)
    assert header.startswith("# Initial values: the state at the start of a beat after ")
    values = {s.name: float(s.value) for s in kept(model_id, "v2").ode.states}
    assert _steady_state_tool().with_initial_values(v1, values) == body


@pytest.mark.parametrize("model_id", COMPOSED)
def test_v2_starts_at_steady_state(model_id: str) -> None:
    # v1 starts from its parts' initial values, and takes tens of beats to settle
    model = kept(model_id, "v2")
    end = model.run(model.y0, model.p0, 1000.0, rtol=1e-9).y[:, -1]
    assert np.max(np.abs(end - model.y0) / (np.abs(model.y0) + 1e-4)) < 1e-5
