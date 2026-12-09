"""`odezoo registry add composition`, with gotranx composing for real

CI runs this file in the docs job, where gotranx is installed and a skip fails the step.
"""

import hashlib
import importlib.metadata
from datetime import date

import pytest

pytest.importorskip("gotranx", minversion="2.11")

from helpers import compose_checkout, run  # noqa: E402

from odezoo.errors import RegistryError  # noqa: E402
from odezoo.maintain.compose import (  # noqa: E402
    add_composition,
    compose_bytes,
    read_recipe,
    split_problems,
)
from odezoo.registry import read_model  # noqa: E402
from odezoo.schema import Split  # noqa: E402

ID = "ep_1_con_1"
TODAY = date(2026, 12, 1)
NEW = {"license": "CC-BY-3.0", "name": "EP + con", "description": "A test composition."}


def add(root, **changes):
    kwargs = {**NEW, "today": TODAY, **changes}
    return add_composition(root, ID, read_recipe(root / "recipe.toml"), **kwargs)


def snapshot(root):
    """Every folder and file under `root`, with each file's bytes"""
    return {str(p.relative_to(root)): p.read_bytes() if p.is_file() else None
            for p in sorted(root.rglob("*"))}  # fmt: skip


def edit(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def test_add_composition_writes_the_model(tmp_path):
    root = compose_checkout(tmp_path)
    o = add(root)
    folder = root / "models" / ID
    assert sorted(p.name for p in folder.iterdir()) == [
        "LICENSE",
        "model.toml",
        "v1.glue.ode",
        "v1.ode",
    ]
    assert (folder / "v1.glue.ode").read_bytes() == (root / "glue.ode").read_bytes()
    licence = (folder / "LICENSE").read_text(encoding="utf-8")
    assert "Notice of con_1 (MIT):" in licence and "MIT notice of con_1" in licence
    assert "ep_1" not in licence  # CC-BY-3.0 needs no notice here

    model = read_model(folder)
    assert (model.name, model.description) == ("EP + con", "A test composition.")
    assert model.categories == ("excitation_contraction_coupling",)
    assert model.species == "human" and model.paper is None and not model.reviewed
    (version,) = model.versions
    assert (version.id, version.file, version.license, version.added) == (
        "v1",
        "v1.ode",
        "CC-BY-3.0",
        TODAY,
    )
    assert version.sha256 == hashlib.sha256((folder / "v1.ode").read_bytes()).hexdigest()
    composition = version.composition
    assert composition.gotranx == importlib.metadata.version("gotranx")
    assert composition.myokit is None
    assert composition.glue == "v1.glue.ode"
    assert composition.glue_sha256 == hashlib.sha256((root / "glue.ode").read_bytes()).hexdigest()
    assert composition.parts == read_recipe(root / "recipe.toml").parts
    assert version.splits == {"cai": Split(inputs=("cai",), outputs=("Ta",))}
    assert (o.id, o.version) == (ID, "v1")
    assert (o.action, o.detail) == ("added model", "add [paper] if the coupling follows one")


def test_composed_file_names_the_checkout_paths(tmp_path):
    root = compose_checkout(tmp_path)
    add(root)
    text = (root / "models" / ID / "v1.ode").read_text(encoding="utf-8")
    assert text.startswith("# Composed by gotranx ")
    assert f"# sha256 {ID}/v1.glue.ode: " in text
    assert "# sha256 ep_1/v1.ode: " in text and "# sha256 con_1/v1.ode: " in text


def test_composed_bytes_are_the_same_wherever_the_checkout_is(tmp_path):
    shas = []
    for root in (compose_checkout(tmp_path / "a"), compose_checkout(tmp_path / "b/elsewhere")):
        add(root)
        data = (root / "models" / ID / "v1.ode").read_bytes()
        assert b"\r\n" not in data
        assert str(tmp_path).encode() not in data
        shas.append(hashlib.sha256(data).hexdigest())
    assert shas[0] == shas[1]


def test_compose_bytes_gives_the_kept_file(tmp_path):
    root = compose_checkout(tmp_path)
    add(root)
    folder = root / "models" / ID
    version = read_model(folder).versions[0]
    data = compose_bytes(root, ID, version.composition, (folder / "v1.glue.ode").read_bytes())
    assert data == (folder / "v1.ode").read_bytes()


def test_split_problems(tmp_path):
    root = compose_checkout(tmp_path)
    add(root)
    ode = root / "models" / ID / "v1.ode"
    splits = {
        "cai": Split(inputs=("cai",), outputs=("Ta",)),
        "broken": Split(inputs=("cai",), outputs=("nope",)),
    }
    assert split_problems(ode, splits) == ["split broken fails (nope is not a name of the model)"]


def test_same_composition_with_other_splits_says_so(tmp_path):
    root = compose_checkout(tmp_path)
    add(root)
    recipe = root / "recipe.toml"
    recipe.write_text(recipe.read_text() + '\n[splits.extra]\ninputs = ["cai"]\noutputs = ["Ta"]\n')
    o = add(root, name=None, description=None)
    assert o.action == "unchanged"
    assert o.detail == "the same composition as version v1; its splits are edited in model.toml"


def test_same_composition_under_another_licence_says_so(tmp_path):
    root = compose_checkout(tmp_path)
    add(root)
    o = add(root, name=None, description=None, license="MIT")
    assert o.action == "unchanged"
    assert o.detail == (
        "the same composition as version v1; its licence, CC-BY-3.0, is corrected in model.toml"
    )


def test_same_recipe_again_is_unchanged(tmp_path):
    root = compose_checkout(tmp_path)
    add(root)
    before = snapshot(root)
    o = add(root, name=None, description=None)
    assert (o.id, o.version) == (ID, "v1")
    assert (o.action, o.detail) == ("unchanged", "the same composition as version v1")
    assert snapshot(root) == before  # no v2.ode or v2.glue.ode; LICENSE and model.toml as before

    edit(root / "glue.ode", "1000.0*ep.cai", "1001.0*ep.cai")
    o = add(root, name=None, description=None)
    assert (o.id, o.version, o.action, o.detail) == (ID, "v2", "added version", "")
    folder = root / "models" / ID
    assert (folder / "v2.glue.ode").read_bytes() == (root / "glue.ode").read_bytes()
    assert (folder / "v1.glue.ode").read_bytes() == before[f"models/{ID}/v1.glue.ode"]
    assert (folder / "LICENSE").read_bytes() == before[f"models/{ID}/LICENSE"]
    model = read_model(folder)
    assert [v.id for v in model.versions] == ["v1", "v2"]
    assert model.versions[1].composition.glue == "v2.glue.ode"


def _split_fails(root):
    edit(root / "recipe.toml", 'outputs = ["Ta"]', 'outputs = ["nope"]')


def _no_such_version(root):
    edit(root / "recipe.toml", 'version = "v1"', 'version = "v9"')


def _glue_syntax_error(root):
    edit(root / "glue.ode", "replace Ca = 1000.0*ep.cai", "replace Ca = = 1000.0*ep.cai")


def _add_first(root):
    add(root)


def _con_recorded_in_ms(root):
    edit(root / "models/con_1/model.toml", 'format = "ode"', 'format = "ode"\ntime_unit = "ms"')


@pytest.mark.parametrize(
    "prepare, changes, match",
    [
        (_split_fails, {}, "split cai fails (nope is not a name of the model)"),
        (_no_such_version, {}, "ep_1 has no version 'v9'"),
        (None, {"license": "GPL-3.0-only"}, "CC-BY-3.0, MIT"),
        (_glue_syntax_error, {}, "syntax error"),
        (None, {"description": None}, "needs a name and a description"),
        (_add_first, {"description": None}, "is already a model"),
        (_con_recorded_in_ms, {}, "part con is in s, but con_1 v1 is in ms"),
    ],
    ids=[
        "split fails",
        "no such part version",
        "licence of no part",
        "glue syntax error",
        "new model without description",
        "existing model given name",
        "part in another time unit",
    ],
)
def test_add_composition_refuses_and_writes_nothing(tmp_path, prepare, changes, match):
    root = compose_checkout(tmp_path)
    if prepare is not None:
        prepare(root)
    before = snapshot(root)
    with pytest.raises(RegistryError) as e:
        add(root, **changes)
    assert match in str(e.value)
    assert snapshot(root) == before


def test_glue_file_in_the_way_is_refused(tmp_path):
    root = compose_checkout(tmp_path)
    add(root)
    edit(root / "glue.ode", "1000.0*ep.cai", "1001.0*ep.cai")
    (root / "models" / ID / "v2.glue.ode").write_bytes(b"in the way\n")
    before = snapshot(root)
    with pytest.raises(RegistryError, match="v2.glue.ode already exists"):
        add(root, name=None, description=None)
    assert snapshot(root) == before


def test_a_version_that_fails_to_write_puts_the_glue_and_licence_back(tmp_path, monkeypatch):
    import odezoo.maintain.add as add_module

    root = compose_checkout(tmp_path)
    add(root)
    edit(root / "glue.ode", "1000.0*ep.cai", "1001.0*ep.cai")
    (root / "models" / ID / "LICENSE").write_bytes(b"lost its notice\n")
    before = snapshot(root)
    calls = []
    check = add_module._check

    def fail_after_writing(data, where):
        calls.append(where)
        if len(calls) == 2:  # the check of model.toml as written
            raise RegistryError("broken on the way", where=where)
        check(data, where)

    monkeypatch.setattr(add_module, "_check", fail_after_writing)
    with pytest.raises(RegistryError, match="broken on the way"):
        add(root, name=None, description=None)
    assert len(calls) == 2
    assert snapshot(root) == before


def test_command_line_adds_a_composition(capsys, tmp_path):
    root = compose_checkout(tmp_path)
    args = [
        "--registry",
        str(root),
        "registry",
        "add",
        "composition",
        ID,
        str(root / "recipe.toml"),
    ]
    code, out, err = run(capsys, *args, "--license", "CC-BY-3.0", "--name", "EP + con",
                         "--description", "A test composition.")  # fmt: skip
    assert (code, out) == (
        0,
        "Added model ep_1_con_1 (v1); add [paper] if the coupling follows one\n",
    )
    assert (root / "models" / ID / "v1.ode").is_file()

    code, out, err = run(capsys, *args, "--license", "CC-BY-3.0")
    assert (code, out) == (0, "Unchanged ep_1_con_1: the same composition as version v1\n")


# --- registry check ---------------------------------------------------------------------------


def added(tmp_path):
    from odezoo.maintain.check import check

    root = compose_checkout(tmp_path / "reg")
    add(root)
    return root, check


def test_check_passes_on_an_added_composition(tmp_path):
    root, check = added(tmp_path)
    r = check(root, [ID])
    assert r.ok and r.warnings == []


def test_check_finds_a_glue_that_composes_otherwise(tmp_path):
    """A glue edited along with its recorded sha256 composes another file, under the same tools"""
    root, check = added(tmp_path)
    folder = root / "models" / ID
    glue = folder / "v1.glue.ode"
    old = hashlib.sha256(glue.read_bytes()).hexdigest()
    edit(glue, "1000.0*ep.cai", "1001.0*ep.cai")
    set_sha(folder / "model.toml", old, glue.read_bytes())
    assert any("composing again gives sha256" in e for e in check(root, [ID]).errors)


def test_check_finds_an_edited_glue(tmp_path):
    root, check = added(tmp_path)
    edit(root / "models" / ID / "v1.glue.ode", "1000.0*ep.cai", "1001.0*ep.cai")
    errors = check(root, [ID]).errors
    assert any(e.startswith(f"models/{ID}/v1.glue.ode: sha256 is ") for e in errors)


def record_tools(root, gotranx, myokit=None):
    """Record other tool versions in the added composition's model.toml"""
    toml = root / "models" / ID / "model.toml"
    installed = importlib.metadata.version("gotranx")
    text = toml.read_text().replace(f'gotranx = "{installed}"', f'gotranx = "{gotranx}"')
    if myokit is not None:
        text = text.replace(f'gotranx = "{gotranx}"', f'gotranx = "{gotranx}"\nmyokit = "{myokit}"')
    toml.write_text(text)


def test_check_composes_again_under_newer_tools(tmp_path, monkeypatch):
    """The recorded versions are lower bounds: newer tools compose again, and the header line
    naming gotranx's version is not a difference"""
    import odezoo.maintain.compose as compose

    root, check = added(tmp_path)
    installed = importlib.metadata.version("gotranx")
    record_tools(root, "2.10.0", myokit="0.0.1")
    real = compose.compose_bytes
    calls = []

    def newer(*args):
        calls.append(args)
        data = real(*args)
        header = f"# Composed by gotranx {installed} ".encode()
        assert data.startswith(header)
        return data.replace(header, b"# Composed by gotranx 99.0.0 ", 1)

    monkeypatch.setattr(compose, "compose_bytes", newer)
    r = check(root, [ID])
    assert r.ok and r.warnings == [] and len(calls) == 1


def test_check_warns_if_newer_tools_compose_another_file(tmp_path, monkeypatch):
    import odezoo.maintain.compose as compose

    root, check = added(tmp_path)
    record_tools(root, "2.10.0")
    real = compose.compose_bytes
    monkeypatch.setattr(compose, "compose_bytes", lambda *a: real(*a) + b"# newer\n")
    r = check(root, [ID])
    assert r.ok
    installed = importlib.metadata.version("gotranx")
    (warning,) = r.warnings
    assert warning.startswith(
        f"models/{ID}/v1.ode: composing again with gotranx {installed} gives another file "
        "than gotranx 2.10.0 did (sha256 "
    )


def test_check_skips_composing_under_older_tools(tmp_path):
    root, check = added(tmp_path)
    record_tools(root, "99.0.0")
    r = check(root, [ID])
    assert r.ok
    installed = importlib.metadata.version("gotranx")
    assert r.warnings == [
        f"models/{ID}/v1.ode: not composed again: it needs gotranx 99.0.0 or later, as "
        f"recorded, and gotranx {installed} is installed"
    ]


def test_check_skips_composing_under_an_older_myokit(tmp_path):
    root, check = added(tmp_path)
    installed = importlib.metadata.version("gotranx")
    record_tools(root, installed, myokit="99.0.0")
    r = check(root, [ID])
    assert r.ok
    assert len(r.warnings) == 1 and "not composed again" in r.warnings[0]
    assert "myokit 99.0.0 or later" in r.warnings[0]


def test_check_does_not_try_splits_under_old_gotranx(tmp_path, monkeypatch):
    root, check = added(tmp_path)
    real = importlib.metadata.version

    def version(name):
        return "2.10.0" if name == "gotranx" else real(name)

    monkeypatch.setattr(importlib.metadata, "version", version)

    class Old:  # an ODE with no split method, as in gotranx 2.10
        pass

    import gotranx

    real_load = gotranx.load_ode
    monkeypatch.setattr(gotranx, "load_ode", lambda path: Old())
    r = check(root, [ID])
    monkeypatch.setattr(gotranx, "load_ode", real_load)
    assert not any("split" in e for e in r.errors)
    warnings = [w for w in r.warnings if "splits not tried" in w]
    assert len(warnings) == 1
    assert "gotranx 2.10.0 is installed, and splitting needs 2.11 or later" in warnings[0]


def test_check_finds_a_broken_split(tmp_path):
    root, check = added(tmp_path)
    toml = root / "models" / ID / "model.toml"
    toml.write_text(
        toml.read_text() + '\n[versions.splits.broken]\ninputs = ["cai"]\noutputs = ["nope"]\n'
    )
    assert any("split broken fails" in e for e in check(root, [ID]).errors)


def set_sha(path, old, data):
    """Replace `old` in a model.toml by the sha256 of `data`"""
    path.write_text(path.read_text().replace(old, hashlib.sha256(data).hexdigest()))


def test_check_reports_an_unreadable_composed_file_once(tmp_path):
    root, check = added(tmp_path)
    folder = root / "models" / ID
    old = read_model(folder).versions[0].sha256
    broken = b"this is ( not an ode file\n"
    (folder / "v1.ode").write_bytes(broken)
    set_sha(folder / "model.toml", old, broken)
    errors = [e for e in check(root).errors if "v1.ode" in e and ID in e]
    assert len([e for e in errors if "cannot be loaded" in e or "cannot load it" in e]) == 1
    assert not any("split" in e for e in errors)
    # the other models are still checked
    assert check(root).checked == 3


def test_split_problems_returns_a_line_for_an_unreadable_file(tmp_path):
    bad = tmp_path / "bad.ode"
    bad.write_bytes(b"this is ( not an ode file\n")
    (line,) = split_problems(bad, {"s": Split(inputs=("a",), outputs=("b",))})
    assert line.startswith("cannot be loaded (")


def test_compose_failures_that_are_not_composition_errors_are_findings(tmp_path):
    root, check = added(tmp_path)
    part = root / "models/ep_1"
    old = read_model(part).versions[0].sha256
    broken = b"this is ( not an ode file\n"
    (part / "v1.ode").write_bytes(broken)
    set_sha(part / "model.toml", old, broken)
    errors = check(root, [ID]).errors
    assert any("composing again fails (gotranx cannot compose it" in e for e in errors)
    with pytest.raises(RegistryError, match="gotranx cannot compose it"):
        add_composition(
            root,
            "ep_1_con_1_b",
            read_recipe(root / "recipe.toml"),
            **{**NEW, "today": TODAY},
        )
