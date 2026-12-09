"""`odezoo registry add composition`: compose models of the checkout with gotranx, as a version

The file is composed from the checkout's own copies of the parts, with paths relative to
`models/`, so its header names `ep_1/v1.ode` rather than the maintainer's machine, and anyone
with the same tools composes the same bytes. gotranx, and myokit for a CellML part, are imported
only inside the functions that use them, so that `import odezoo` needs neither.
"""

from __future__ import annotations

import importlib.metadata
import logging
import re
import shutil
import tempfile
import tomllib
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

from ..errors import RegistryError
from ..fetch import sha256_hex
from ..registry import read_model
from ..schema import (
    MODEL_ID,
    TIME_UNITS,
    Composition,
    Model,
    Part,
    Split,
    Version,
    parse_parts,
    parse_splits,
)
from .add import Outcome, write_version
from .check import LICENSE_FILE, NOTICE_LICENSES
from .version import next_version_id

TOOLS_MISSING = "composing needs gotranx 2.11 or later: pip install 'odezoo[compose]'"
# The oldest gotranx with `compose` and `ODE.split`, as (major, minor).
GOTRANX_MIN = (2, 11)
RECIPE_FIELDS = ("time_unit", "glue", "parts", "splits")
# The composition's fields the command records, from the glue file and the installed tools, never
# from a recipe.
RECORDED_FIELDS = ("glue_sha256", "gotranx", "myokit")
CATEGORY = "excitation_contraction_coupling"
# A new composed model has no paper of its own; one is added only if the coupling follows one.
NEW_MODEL_DETAIL = "add [paper] if the coupling follows one"


@dataclass(frozen=True)
class Recipe:
    """What to compose: the maintainer's recipe file, read

    Attributes
    ----------
    time_unit : str
        The unit of time of the composed model, `ms` or `s`
    glue : Path
        The glue file, resolved against the recipe's folder
    parts : tuple[Part, ...]
        The models to compose, each a kept version in the checkout
    splits : Mapping[str, Split]
        Ways to split the composed file, by name
    """

    time_unit: str
    glue: Path
    parts: tuple[Part, ...]
    splits: Mapping[str, Split]


def read_recipe(path: Path) -> Recipe:
    """Read a recipe: the composition and splits tables of a version, without the tools

    Parameters
    ----------
    path : Path
        The recipe, a TOML file with `time_unit`, `glue`, `[[parts]]` and, optionally,
        `[splits.<name>]`

    Returns
    -------
    Recipe
        The recipe, with `glue` resolved against the recipe's folder

    Raises
    ------
    RegistryError
        If the file cannot be read or is not TOML, has a field in `RECORDED_FIELDS`, an unknown
        field, or breaks a rule of the `composition` or `splits` tables
    """
    path = Path(path)
    where = str(path)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        raise RegistryError(f"cannot be read ({e})", where=where) from None
    except tomllib.TOMLDecodeError as e:
        raise RegistryError(f"not valid TOML: {e}", where=where) from None
    recorded = [key for key in RECORDED_FIELDS if key in data]
    if recorded:
        raise RegistryError(
            f"leave out {' and '.join(recorded)}: the command records "
            "the glue file's sha256 and the installed tools' versions",
            where=where,
        )
    for key in data:
        if key not in RECIPE_FIELDS:
            known = ", ".join(RECIPE_FIELDS)
            raise RegistryError(f"unknown field; a recipe has {known}", where=where, field=key)
    time_unit = data.get("time_unit")
    if time_unit is None:
        raise RegistryError(
            f"is required, {' or '.join(TIME_UNITS)}", where=where, field="time_unit"
        )
    if not isinstance(time_unit, str) or time_unit not in TIME_UNITS:
        raise RegistryError(
            f"must be {' or '.join(TIME_UNITS)}, not {time_unit!r}", where=where, field="time_unit"
        )
    glue = data.get("glue")
    if not isinstance(glue, str) or not glue:
        raise RegistryError("is required: the path of the glue file", where=where, field="glue")
    parts = parse_parts(data.get("parts"), where=where, prefix="parts")
    splits = parse_splits(data.get("splits"), where=where, prefix="splits")
    names = {part.name for part in parts}
    for name in splits:
        if name in names:
            raise RegistryError(
                f"{name!r} is the name of a part", where=where, field=f"splits.{name}"
            )
    return Recipe(
        time_unit=time_unit,
        glue=path.absolute().parent / glue,
        parts=parts,
        splits=splits,
    )


def release(version: str) -> tuple[int, ...]:
    """Read the numbers a version string starts with, such as (2, 11, 0) for `2.11.0.dev1`

    Parameters
    ----------
    version : str
        The version

    Returns
    -------
    tuple[int, ...]
        The leading numbers separated by dots, or () if the string does not start with a number
    """
    match = re.match(r"\d+(?:\.\d+)*", version)
    return tuple(int(n) for n in match[0].split(".")) if match else ()


def tool_versions(formats: Iterable[str]) -> tuple[str, str | None]:
    """Find the versions of the tools that compose parts of these formats

    Parameters
    ----------
    formats : Iterable[str]
        The parts' formats, `ode` or `cellml`

    Returns
    -------
    tuple[str, str | None]
        The installed gotranx's version, and myokit's if a part is CellML, otherwise None

    Raises
    ------
    RegistryError
        With `TOOLS_MISSING`, if gotranx 2.11 or later is not installed, or myokit is not and a
        part is CellML
    """
    try:
        import gotranx  # noqa: F401

        gotranx_version = importlib.metadata.version("gotranx")
    except ImportError:  # importlib.metadata.PackageNotFoundError is one too
        raise RegistryError(TOOLS_MISSING) from None
    if release(gotranx_version) < GOTRANX_MIN:
        raise RegistryError(TOOLS_MISSING)
    if "cellml" not in set(formats):
        return gotranx_version, None
    try:
        import myokit  # noqa: F401

        return gotranx_version, importlib.metadata.version("myokit")
    except ImportError:
        raise RegistryError(TOOLS_MISSING) from None


def gotranx_recipe(
    model_id: str, composition: Composition, files: Mapping[str, str]
) -> dict[str, Any]:
    """Write a composition as the recipe gotranx composes, with paths relative to `models/`

    Parameters
    ----------
    model_id : str
        The composed model, whose folder holds the glue file
    composition : Composition
        The composition
    files : Mapping[str, str]
        The name of each part's kept file in its model's folder, by part name

    Returns
    -------
    dict[str, Any]
        The recipe, whose paths are written with `/` whatever the platform, such as
        `ep_1/v1.ode`, so that the composed file's header is the same everywhere
    """
    parts = []
    for part in composition.parts:
        entry: dict[str, Any] = {
            "name": part.name,
            "file": f"{part.model}/{files[part.name]}",
            "time_unit": part.time_unit,
        }
        if part.rename:
            entry["rename"] = dict(part.rename)
        parts.append(entry)
    return {
        "time_unit": composition.time_unit,
        "glue": f"{model_id}/{composition.glue}",
        "parts": parts,
    }


@contextmanager
def _quiet_gotranx() -> Iterator[None]:
    """Keep gotranx's progress messages, which it prints to stdout, out of the output

    gotranx sets up its logging when it is imported, so this is entered after the import, and
    puts that set-up back when it leaves.

    Yields
    ------
    None
        While gotranx logs only errors
    """
    import structlog

    saved = structlog.get_config()
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.ERROR))
    try:
        yield
    finally:
        structlog.configure(**saved)


def _part_versions(root: Path, parts: Iterable[Part]) -> list[tuple[Part, Model, Version]]:
    """Find each part's model and version in the checkout, and check the version is kept there

    Parameters
    ----------
    root : Path
        The registry checkout
    parts : Iterable[Part]
        The parts

    Returns
    -------
    list[tuple[Part, Model, Version]]
        Each part with its model and version, in order

    Raises
    ------
    RegistryError
        If a part's model or version is not in the checkout, the version has no copy there, or
        it records a unit of time other than the part's
    """
    found = []
    for part in parts:
        folder = root / "models" / part.model
        if not (folder / "model.toml").is_file():
            raise RegistryError(
                f"part {part.name} is {part.model}, which the checkout does not have"
            )
        model = read_model(folder)
        versions = {v.id: v for v in model.versions}
        version = versions.get(part.version)
        if version is None:
            raise RegistryError(
                f"part {part.name}: {model.id} has no version {part.version!r}; "
                f"it has {', '.join(versions)}"
            )
        if version.file is None:
            raise RegistryError(
                f"part {part.name}: {model.id} {version.id} has no copy in the checkout "
                f"({version.license}), so it cannot be composed"
            )
        recorded = version.known_time_unit
        if recorded is not None and recorded != part.time_unit:
            raise RegistryError(
                f"part {part.name} is in {part.time_unit}, but {model.id} {version.id} is in "
                f"{recorded}; correct the part's time_unit in the recipe"
            )
        found.append((part, model, version))
    return found


def compose_bytes(root: Path, model_id: str, composition: Composition, glue: bytes) -> bytes:
    """Compose a composition from the checkout's copies of its parts, as gotranx's command does

    The parts' files and the glue are copied into a temporary tree laid out as `models/`, so
    that nothing is written to the checkout and the file names only paths relative to it.

    Parameters
    ----------
    root : Path
        The registry checkout, which keeps a copy of each part
    model_id : str
        The composed model, the glue file's folder
    composition : Composition
        The composition; its `gotranx` and `myokit` are not read
    glue : bytes
        The glue file's bytes, written as `<model_id>/<composition.glue>`

    Returns
    -------
    bytes
        The composed `.ode` file, with LF line endings on every platform

    Raises
    ------
    RegistryError
        If a part is not kept in the checkout, or gotranx cannot compose it, with every message
        gotranx gives (the first line of any other error)
    """
    import gotranx
    from gotranx.exceptions import CompositionError

    root = Path(root)
    files = {
        part.name: version.file or ""
        for part, _, version in _part_versions(root, composition.parts)
    }
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "models"
        for part in composition.parts:
            target = tree / part.model / files[part.name]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / "models" / part.model / files[part.name], target)
        (tree / model_id).mkdir(parents=True, exist_ok=True)
        (tree / model_id / composition.glue).write_bytes(glue)
        out = Path(tmp) / f"{model_id}.ode"
        recipe = gotranx_recipe(model_id, composition, files)
        with _quiet_gotranx():
            try:
                ode = gotranx.compose(recipe, base_dir=tree, remove_singularities=False)
                ode.save(out)
            except CompositionError as e:
                raise RegistryError(f"gotranx cannot compose it: {'; '.join(e.messages)}") from None
            except Exception as e:  # whatever gotranx raises is a finding, not a crash
                lines = str(e).splitlines() or [type(e).__name__]
                raise RegistryError(f"gotranx cannot compose it: {lines[0]}") from None
        return out.read_bytes().replace(b"\r\n", b"\n")


def split_problems(ode_file: Path, splits: Mapping[str, Split]) -> list[str]:
    """Try each split on an `.ode` file with gotranx's `ODE.split`

    Parameters
    ----------
    ode_file : Path
        The `.ode` file, which gotranx must be able to load
    splits : Mapping[str, Split]
        The splits, by name

    Returns
    -------
    list[str]
        One line per split that fails, `split <name> fails (<the error's first line>)`, or the
        single line `cannot be loaded (<the error's first line>)` if the file does not load
    """
    import gotranx

    problems = []
    with _quiet_gotranx():
        try:
            ode = gotranx.load_ode(ode_file)
        except Exception as e:  # any failure to load is the finding
            lines = str(e).splitlines() or [type(e).__name__]
            return [f"cannot be loaded ({lines[0]})"]
        for name, split in splits.items():
            try:
                ode.split(name, inputs=split.inputs, outputs=split.outputs)
            except Exception as e:  # any failure to split is the finding
                lines = str(e).splitlines() or [type(e).__name__]
                problems.append(f"split {name} fails ({lines[0]})")
    return problems


def _with_notices(
    root: Path, folder: Path, parts: Iterable[tuple[Part, Model, Version]]
) -> bytes | None:
    """Make the composed model's `LICENSE`: what it holds, and each part's notice it lacks

    Parameters
    ----------
    root : Path
        The registry checkout
    folder : Path
        The composed model's folder, which may not exist yet
    parts : Iterable[tuple[Part, Model, Version]]
        Each part with its model and version

    Returns
    -------
    bytes | None
        The file's bytes, with, for each part under a licence in `NOTICE_LICENSES`, its
        model's `LICENSE` under a line `Notice of <model> (<licence>):`, unless that text is
        there already; None if the file needs no change

    Raises
    ------
    RegistryError
        If a part needs its notice kept and its model has no `LICENSE`
    """
    path = folder / LICENSE_FILE
    original = path.read_bytes() if path.is_file() else b""
    text = original
    for part, model, version in parts:
        if version.license not in NOTICE_LICENSES:
            continue
        notice_path = root / "models" / model.id / LICENSE_FILE
        if not notice_path.is_file():
            raise RegistryError(
                f"models/{model.id}/{LICENSE_FILE}: missing; part {part.name} is "
                f"{version.license}, so every copy of it carries this notice"
            )
        notice = notice_path.read_bytes()
        if notice in text:
            continue
        if text:
            text += b"\n" if text.endswith(b"\n") else b"\n\n"
        text += f"Notice of {model.id} ({version.license}):\n".encode() + notice
        if not text.endswith(b"\n"):
            text += b"\n"
    return None if text == original else text


def add_composition(
    root: Path,
    model_id: str,
    recipe: Recipe,
    *,
    license: str,
    name: str | None = None,
    description: str | None = None,
    today: date | None = None,
) -> Outcome:
    """Compose `recipe` with gotranx and add the file as the model's next own version

    Every check comes before the first write. The same composition as an existing version
    (time unit, parts and glue) adds nothing, and is found before composing; the outcome says
    if its splits or licence differ, which are corrected in `model.toml`. Otherwise the
    version's glue file, the model's `LICENSE` with the parts' notices, and the version are
    written, in that order, and the glue file and `LICENSE` are put back as they were if the
    version cannot be added.

    Parameters
    ----------
    root : Path
        The registry checkout, which keeps a copy of every part
    model_id : str
        The model to add the version to, or to make
    recipe : Recipe
        What to compose
    license : str
        The SPDX id of the composed file's licence, which must be one of the parts'
    name : str, optional
        A new model's name; an existing model's is edited in its `model.toml` instead
    description : str, optional
        A new model's description; likewise
    today : date, optional
        The day to record as `added`, by default today

    Returns
    -------
    Outcome
        What was done; for a new model, `detail` says to add its paper if the coupling follows
        one

    Raises
    ------
    RegistryError
        If a part is not kept in the checkout, the licence is none of the parts', a new model
        lacks a name or description or an existing one is given either, gotranx is missing or
        cannot compose it, a split fails, or the version cannot be added (see `write_version`);
        nothing is written then
    """
    root = Path(root)
    if not MODEL_ID.fullmatch(model_id):
        raise RegistryError(f"{model_id!r} is not a model id; it must match {MODEL_ID.pattern}")
    folder = root / "models" / model_id

    # 1. The parts, kept in the checkout
    parts = _part_versions(root, recipe.parts)

    # 2. The licence, and the model's own fields
    licences = sorted({version.license for _, _, version in parts})
    if license not in licences:
        raise RegistryError(
            f"the licence must be one of the parts' licences ({', '.join(licences)}), not {license}"
        )
    existing = read_model(folder) if (folder / "model.toml").is_file() else None
    if existing is None:
        if folder.exists():
            raise RegistryError(f"models/{model_id} exists but has no model.toml")
        if not name or not description:
            raise RegistryError(f"{model_id} is a new model, so it needs a name and a description")
    elif name is not None or description is not None:
        raise RegistryError(
            f"{model_id} is already a model, so give no name or description; "
            f"edit models/{model_id}/model.toml instead"
        )
    try:
        glue = recipe.glue.read_bytes()
    except OSError as e:
        raise RegistryError(f"the glue file cannot be read ({e})") from None
    licence_text = _with_notices(root, folder, parts)

    # 3. The same composition again, found before composing
    glue_sha256 = sha256_hex(glue)
    for other in existing.versions if existing else ():
        c = other.composition
        if c is not None and (c.time_unit, c.parts, c.glue_sha256) == (
            recipe.time_unit,
            recipe.parts,
            glue_sha256,
        ):
            detail = f"the same composition as version {other.id}"
            if dict(other.splits) != dict(recipe.splits):
                detail += "; its splits are edited in model.toml"
            if other.license != license:
                detail += f"; its licence, {other.license}, is corrected in model.toml"
            return Outcome(model_id, other.id, "unchanged", detail)

    # 4. Compose
    vid = next_version_id(existing) if existing else "v1"
    composition_file, glue_file = f"{vid}.ode", f"{vid}.glue.ode"
    for file in (composition_file, glue_file):
        if (folder / file).exists():
            raise RegistryError(f"{file} already exists in models/{model_id}; move it away first")
    gotranx_version, myokit_version = tool_versions(v.format for _, _, v in parts)
    composition = Composition(
        time_unit=recipe.time_unit,
        glue=glue_file,
        glue_sha256=glue_sha256,
        gotranx=gotranx_version,
        parts=recipe.parts,
        myokit=myokit_version,
    )
    data = compose_bytes(root, model_id, composition, glue)

    # 5. The splits
    with tempfile.TemporaryDirectory() as tmp:
        composed = Path(tmp) / composition_file
        composed.write_bytes(data)
        problems = split_problems(composed, recipe.splits)
    if problems:
        raise RegistryError("; ".join(problems))

    # 6. Write: the glue file, LICENSE, then the version
    version = Version(
        id=vid,
        format="ode",
        sha256=sha256_hex(data),
        license=license,
        added=today or date.today(),
        file=composition_file,
        composition=composition,
        splits=dict(recipe.splits),
    )
    files = {glue_file: glue}
    if licence_text is not None:
        files[LICENSE_FILE] = licence_text
    species = {model.species for _, model, _ in parts}
    new_model: dict[str, Any] = {"id": model_id, "name": name, "description": description}
    new_model["categories"] = [CATEGORY]
    if len(species) == 1 and None not in species:
        new_model["species"] = species.pop()
    new_model["reviewed"] = False
    outcome = write_version(root, model_id, version, data, new_model=new_model, files=files)
    if outcome.action == "added model":
        outcome = replace(outcome, detail=NEW_MODEL_DETAIL)
    return outcome
