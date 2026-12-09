"""Pace a model to steady state, and write its `.ode` file with those initial values

    python tools/steady_state.py models/<id>/v1.ode NEW.ode --period 1000

The model is integrated one beat at a time, from its own initial values and with its parameters
at their defaults, until no state changes over a beat by more than `--rtol` of its value (plus
`--atol`). Time restarts at 0 every beat, so each beat is the same map of the state, and the
model's stimulus must start at time 0 and repeat every period, as T-World's and ToR-ORd's do. The
new file is the old one with only the numbers in its `states(...)` blocks replaced, and a header
that says how they were found; `odezoo registry add version` records it as a new version.
"""

from __future__ import annotations

import argparse
import re
import sys
import textwrap
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

# A number as gotranx writes one, such as `-1.5`, `2`, `.5` or `9.97e-1`
NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


@dataclass
class Paced:
    """The outcome of pacing a model

    Parameters
    ----------
    values : dict[str, float]
        Each state at the start of the last beat, by name
    beats : int
        The beats paced
    change : float
        The largest change of a state over the last beat, relative to its value plus
        `atol/rtol`: at most `rtol` once converged
    converged : bool
        Whether the change is within the tolerance
    jumps : int, optional
        How often the state was extrapolated along its slowest mode, by default 0
    """

    values: dict[str, float]
    beats: int
    change: float
    converged: bool
    jumps: int = 0


def extrapolated(
    anchors: Sequence[np.ndarray], scale: np.ndarray, atol: float, *, why: list[str] | None = None
) -> np.ndarray | None:
    """Estimate where the state converges to, from three states the same number of beats apart

    Near steady state each state approaches its limit geometrically. When one slow mode
    dominates, the differences between the anchors are in a constant ratio `q`, and the limit
    is the last anchor plus its difference times `q/(1 - q)` (Aitken's extrapolation).

    Parameters
    ----------
    anchors : Sequence[np.ndarray]
        The state at three beats the same number of beats apart, oldest first
    scale : np.ndarray
        The size of each state, by which its differences are weighed
    atol : float
        The size below which a state counts as 0, and may change sign
    why : list[str] | None, optional
        A list to append the reason to, when there is no estimate, by default `None`

    Returns
    -------
    np.ndarray | None
        The estimated limit, or `None` when no single mode dominates (the second difference is
        not within 10% of `q` times the first), `q` is not between 0 and 0.99, or a state larger
        than `atol` would change sign
    """
    first = (anchors[1] - anchors[0]) / scale
    second = (anchors[2] - anchors[1]) / scale
    q = float(np.dot(second, first) / np.dot(first, first))
    residual = float(np.linalg.norm(second - q * first) / np.linalg.norm(second))
    reason = None
    limit = anchors[2] + (anchors[2] - anchors[1]) * q / (1.0 - q)
    if not 0.0 < q < 0.99:
        reason = f"q = {q:.3g}, not between 0 and 0.99"
    elif residual > 0.1:
        reason = f"q = {q:.3g}, but no single mode: residual {residual:.2g}"
    elif np.any((np.sign(limit) * np.sign(anchors[2]) < 0) & (np.abs(anchors[2]) > atol)):
        reason = f"q = {q:.3g}, but a state would change sign"
    if reason is not None:
        if why is not None:
            why.append(reason)
        return None
    return limit


def pace(
    ode: Any,
    *,
    period: float,
    rtol: float = 1e-6,
    atol: float = 1e-10,
    max_beats: int = 5000,
    progress: bool = False,
    extrapolate: int = 0,
) -> Paced:
    """Integrate a model beat by beat until its state at the start of a beat stops changing

    Parameters
    ----------
    ode : Any
        A gotranx ODE
    period : float
        The length of a beat, in the model's unit of time
    rtol : float, optional
        The largest change of a state over a beat, relative to its value, by default 1e-6
    atol : float, optional
        The change below which a state near 0 counts as steady, by default 1e-10
    max_beats : int, optional
        The most beats to pace, by default 5000
    progress : bool, optional
        Whether to print the change, and the state that changed most, every 50 beats, by
        default `False`
    extrapolate : int, optional
        Every this many beats, try to jump to the limit of the slowest mode (`extrapolated`),
        by default 0: never. Pacing goes on after a jump until the state converges, so a jump
        saves beats but does not change what counts as steady.

    Returns
    -------
    Paced
        The state at the start of the last beat, and whether it converged

    Raises
    ------
    RuntimeError
        If the integration of a beat fails
    """
    from gotranx.cli.gotran2py import get_code
    from scipy.integrate import solve_ivp

    namespace: dict[str, Any] = {}
    exec(compile(get_code(ode), f"<{ode.name}>", "exec"), namespace)
    y = np.asarray(namespace["init_state_values"](), dtype=float)
    p = np.asarray(namespace["init_parameter_values"](), dtype=float)
    names = sorted((s.name for s in ode.states), key=namespace["state_index"])
    rhs = namespace["rhs"]

    def f(t: float, x: np.ndarray) -> np.ndarray:
        return np.asarray(rhs(t, x, p), dtype=float)

    change = float("inf")
    beats = jumps = 0
    anchors = [y]
    while beats < max_beats:
        solution = solve_ivp(
            f,
            (0.0, period),
            y,
            method="BDF",
            rtol=min(1e-8, rtol * 1e-2),
            atol=atol,
            max_step=period / 2000,
            first_step=period * 1e-6,
        )
        if not solution.success:
            raise RuntimeError(f"beat {beats + 1}: the solver stopped: {solution.message}")
        new = solution.y[:, -1]
        beats += 1
        relative = np.abs(new - y) / (np.abs(y) + atol / rtol)
        change = float(np.max(relative))
        if progress and beats % 50 == 0:
            i = int(np.argmax(relative))
            name = next(n for n in names if namespace["state_index"](n) == i)
            print(f"{beats} beats: change {change:.2e} ({name} = {new[i]:.6g})", flush=True)
        y = new
        if change <= rtol:
            break
        if extrapolate and beats % extrapolate == 0:
            anchors = [*anchors[-2:], y]
            if len(anchors) == 3:
                why: list[str] = []
                limit = extrapolated(anchors, np.abs(y) + atol / rtol, atol, why=why)
                if limit is not None:
                    y, anchors, jumps = limit, [limit], jumps + 1
                if progress:
                    outcome = "extrapolated" if limit is not None else f"no jump ({why[0]})"
                    print(f"{beats} beats: {outcome}", flush=True)
    values = {name: float(y[namespace["state_index"](name)]) for name in names}
    converged = change <= rtol
    return Paced(values=values, beats=beats, change=change, converged=converged, jumps=jumps)


def _states_blocks(text: str) -> list[tuple[int, int]]:
    """Find the `states(...)` blocks of an `.ode` file

    Parameters
    ----------
    text : str
        The file's text

    Returns
    -------
    list[tuple[int, int]]
        The start and end of each block's contents, between its parentheses
    """
    blocks = []
    for match in re.finditer(r"(?m)^states\(", text):
        depth, i = 1, match.end()
        while depth:
            if text[i] == "(":
                depth += 1
            elif text[i] == ")":
                depth -= 1
            i += 1
        blocks.append((match.end(), i - 1))
    return blocks


def with_initial_values(text: str, values: Mapping[str, float]) -> str:
    """Replace the initial values of states in the text of an `.ode` file

    Parameters
    ----------
    text : str
        The file's text
    values : Mapping[str, float]
        The new initial values, by state name

    Returns
    -------
    str
        The text with only those numbers replaced, each with 17 significant digits: gotranx reads
        numbers through sympy, which reads Python's shortest form back one bit off at times

    Raises
    ------
    ValueError
        If a name is not exactly one state's
    """
    pattern = re.compile(
        r"(?<![\w.])(?P<name>[A-Za-z_]\w*)\s*=\s*"
        rf"(?P<call>ScalarParam\(\s*)?(?P<n>{NUMBER})"
    )
    found: dict[str, list[tuple[int, int]]] = {}
    for start, end in _states_blocks(text):
        for match in pattern.finditer(text, start, end):
            found.setdefault(match.group("name"), []).append(match.span("n"))
            if match.group("call"):
                found[match.group("name")][-1] = (match.start("call"), match.end("n"))
    edits = []
    for name, value in values.items():
        spans = found.get(name, [])
        if len(spans) != 1:
            raise ValueError(f"{name}: no state of that name, or more than one")
        start, end = spans[0]
        prefix = "ScalarParam(" if text[start:end].startswith("ScalarParam(") else ""
        edits.append((start, end, prefix + format(float(value), ".17g")))
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def header(paced: Paced, *, period: float, source: str, rtol: float, atol: float) -> str:
    """Write the comment that says how the initial values were found

    Parameters
    ----------
    paced : Paced
        The outcome of pacing
    period : float
        The length of a beat, in the model's unit of time
    source : str
        The name of the file paced
    rtol : float
        The relative tolerance
    atol : float
        The absolute tolerance

    Returns
    -------
    str
        Comment lines, at most 100 characters, ending in a blank line
    """
    times = "once" if paced.jumps == 1 else f"{paced.jumps} times"
    jumps = f", jumping {times} to the limit of the slowest mode by extrapolation"
    jumps = jumps if paced.jumps else ""
    text = (
        f"Initial values: the state at the start of a beat after {paced.beats} beats with "
        f"period {period:g} (in the file's unit of time), paced from the initial values of "
        f"{source} with every parameter at its default, by odezoo's tools/steady_state.py{jumps}. "
        f"Over the last beat no state changed by more than {rtol:g} of its value plus {atol:g} "
        f"(largest change {paced.change:.1e}). Nothing else in the file was changed."
    )
    return "".join(f"# {line}\n" for line in textwrap.wrap(text, 98)) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """Pace a model and write it with its steady-state initial values

    Parameters
    ----------
    argv : Sequence[str] | None, optional
        The arguments, by default `None`: the command line's

    Returns
    -------
    int
        The exit code: 0, or 1 if the model did not converge (and nothing was written)
    """
    import gotranx

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ode", type=Path, help="the .ode file to pace")
    parser.add_argument("output", type=Path, help="where to write the paced .ode file")
    parser.add_argument("--period", type=float, required=True, help="a beat, in the file's unit")
    parser.add_argument("--rtol", type=float, default=1e-6)
    parser.add_argument("--atol", type=float, default=1e-10)
    parser.add_argument("--max-beats", type=int, default=5000)
    parser.add_argument(
        "--progress", action="store_true", help="print the largest change every 50 beats"
    )
    parser.add_argument(
        "--extrapolate",
        type=int,
        default=0,
        metavar="BEATS",
        help="every BEATS beats, jump to the limit of the slowest mode (default: never)",
    )
    args = parser.parse_args(argv)

    paced = pace(
        gotranx.load_ode(args.ode),
        period=args.period,
        rtol=args.rtol,
        atol=args.atol,
        max_beats=args.max_beats,
        progress=args.progress,
        extrapolate=args.extrapolate,
    )
    if not paced.converged:
        print(
            f"{args.ode}: did not converge in {paced.beats} beats (change {paced.change:.2e})",
            file=sys.stderr,
        )
        return 1
    text = args.ode.read_bytes().decode("utf-8")
    new = header(paced, period=args.period, source=args.ode.name, rtol=args.rtol, atol=args.atol)
    args.output.write_bytes((new + with_initial_values(text, paced.values)).encode("utf-8"))
    print(f"{args.ode}: converged in {paced.beats} beats (change {paced.change:.2e})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
