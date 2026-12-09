import hashlib
import json
import sys
from dataclasses import replace

import pytest
from helpers import make_model, replace_version, run, write_checkout

from odezoo.maintain.check import check

BR = "models/beeler_reuter_1977"
GOOD_ODE = b"states(x=1)\nparameters(a=1)\ndx_dt = -a*x\n"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ode_model(body: bytes, **changes):
    """A model whose only version is our own .ode file, kept in the checkout"""
    model = replace_version(
        make_model(default_version=None),
        id="v1",
        format="ode",
        file="v1.ode",
        source=None,
        sha256=sha(body),
        **changes,
    )
    return model, {"v1.ode": body}


def test_clean_checkout_is_ok(checkout):
    r = check(checkout)
    assert r.ok and r.checked == 1 and r.errors == []


def test_hash_mismatch(checkout):
    (checkout / BR / "pmr-cb090c9.cellml").write_bytes(b"<x/>")
    assert any("sha256" in e and "pmr-cb090c9.cellml" in e for e in check(checkout).errors)


def test_missing_file(checkout):
    (checkout / BR / "pmr-cb090c9.cellml").unlink()
    assert any("pmr-cb090c9.cellml" in e and "missing" in e for e in check(checkout).errors)


def test_stray_file(checkout):
    (checkout / BR / "extra.txt").write_text("x")
    assert any("extra.txt" in e and "not referenced" in e for e in check(checkout).errors)


def test_licence_file_next_to_the_model_is_allowed(checkout):
    (checkout / BR / "LICENSE").write_text("Copyright (c) 2025 Someone\n")
    assert check(checkout).ok


def mit_checkout(tmp_path, *, notice: bool):
    """A checkout whose one model keeps a copy under MIT, with or without its LICENSE file"""
    model, files = ode_model(GOOD_ODE, license="MIT")
    root = write_checkout(tmp_path / "reg", [(model, files)])
    (root / "LICENSES/MIT.txt").write_text("MIT License\n")
    if notice:
        (root / BR / "LICENSE").write_text("Copyright (c) 2025 Someone\n")
    return root


def test_mit_copy_needs_its_licence_file(tmp_path):
    errors = check(mit_checkout(tmp_path, notice=False)).errors
    assert any(f"{BR}/LICENSE" in e and "copyright notice" in e for e in errors)


def test_mit_copy_with_its_licence_file_is_ok(tmp_path):
    assert check(mit_checkout(tmp_path, notice=True)).errors == []


def test_missing_licence_text(checkout):
    (checkout / "LICENSES/CC-BY-3.0.txt").unlink()
    assert any("LICENSES/CC-BY-3.0.txt" in e for e in check(checkout).errors)


@pytest.mark.parametrize(
    "body, word",
    [
        (b"<model", "XML"),
        (b'<model xmlns="http://example.org/"/>', "namespace"),
        (
            b'<model xmlns="http://www.cellml.org/cellml/1.1#"><import xlink:href="x.cellml" '
            b'xmlns:xlink="http://www.w3.org/1999/xlink"/></model>',
            "import",
        ),
    ],
)
def test_cellml_content(tmp_path, body, word):
    m = replace_version(make_model(), sha256=sha(body))
    root = write_checkout(tmp_path, [(m, {"pmr-cb090c9.cellml": body})])
    assert any(word in e for e in check(root).errors)


def test_one_broken_model_does_not_hide_others(checkout):
    bad = checkout / "models/broken"
    bad.mkdir()
    (bad / "model.toml").write_text("id = 'broken'\n")
    r = check(checkout)
    assert r.checked == 2 and len(r.errors) >= 1
    assert all(e.startswith("models/broken/") for e in r.errors)


def test_ode_without_gotranx_warns(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "gotranx", None)
    root = write_checkout(tmp_path, [ode_model(b"anything")])
    r = check(root)
    assert r.ok and [w for w in r.warnings if "gotranx not installed" in w]


def test_ode_loaded_with_gotranx(tmp_path):
    pytest.importorskip("gotranx")
    assert check(write_checkout(tmp_path / "good", [ode_model(GOOD_ODE)])).ok
    bad = check(write_checkout(tmp_path / "bad", [ode_model(b"dx_dt = ")]))
    assert any("v1.ode" in e and "gotranx" in e for e in bad.errors)


def test_derived_licence_differs_warns(tmp_path):
    base = make_model()
    own = replace(
        base.versions[0],
        id="v1",
        format="ode",
        file="v1.ode",
        source=None,
        sha256=sha(GOOD_ODE),
        license="MIT",
        derived_from="pmr-cb090c9",
    )
    model = replace(base, versions=(base.versions[0], own))
    from helpers import CELLML_BYTES

    root = write_checkout(
        tmp_path, [(model, {"pmr-cb090c9.cellml": CELLML_BYTES, "v1.ode": GOOD_ODE})]
    )
    (root / "LICENSES/MIT.txt").write_text("MIT")
    r = check(root)
    assert any("v1" in w and "MIT" in w and "CC-BY-3.0" in w for w in r.warnings)


def test_unknown_id(checkout):
    assert any("nope" in e for e in check(checkout, ["nope"]).errors)


def test_only_the_named_models_are_checked(checkout):
    bad = checkout / "models/broken"
    bad.mkdir()
    (bad / "model.toml").write_text("id = 'broken'\n")
    r = check(checkout, ["beeler_reuter_1977"])
    assert r.ok and r.checked == 1


def test_cli_check_and_build(capsys, checkout, tmp_path, monkeypatch):
    code, out, _ = run(capsys, "--registry", str(checkout), "registry", "check")
    assert code == 0 and "1 models checked, 0 errors, 0 warnings" in out
    monkeypatch.setenv("ODEZOO_REGISTRY_COMMIT", "b" * 40)
    run(capsys, "--registry", str(checkout), "registry", "build", "-o", str(tmp_path / "r.json"))
    data = json.loads((tmp_path / "r.json").read_text())
    assert data["commit"] == "b" * 40 and data["models"][0]["id"] == "beeler_reuter_1977"


def test_cli_check_fails_on_errors(capsys, checkout):
    (checkout / BR / "extra.txt").write_text("x")
    code, out, _ = run(capsys, "--registry", str(checkout), "registry", "check")
    assert code == 1 and "not referenced" in out


def test_cli_registry_commands_need_a_checkout(capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    code, _, err = run(capsys, "registry", "check")
    assert code == 1 and "models/" in err


# --- Compositions, without gotranx --------------------------------------------------------------

COMPOSED = b"states(x=1)\nparameters(a=1)\ndx_dt = -a*x\n"
CID = "ep_1_con_1"
GLUE = b"glue\n"
NOTICE = b"Notice of con_1 (MIT):\nMIT notice of con_1\n"


def composed_checkout(tmp_path, monkeypatch, *, glue=True, notice=NOTICE, licence="CC-BY-3.0"):
    """`compose_checkout` plus a hand-written composed model, as `add composition` leaves it"""
    from datetime import date

    from helpers import compose_checkout

    from odezoo.maintain.toml import dump_model
    from odezoo.schema import parse_model

    monkeypatch.setitem(sys.modules, "gotranx", None)
    root = compose_checkout(tmp_path / "reg")
    data = {
        "id": CID,
        "name": "EP + con",
        "description": "A test composition.",
        "categories": ["excitation_contraction_coupling"],
        "keywords": [],
        "species": "human",
        "reviewed": False,
        "versions": [
            {
                "id": "v1",
                "format": "ode",
                "sha256": sha(COMPOSED),
                "license": licence,
                "file": "v1.ode",
                "added": date(2026, 12, 1),
                "composition": {
                    "time_unit": "ms",
                    "glue": "v1.glue.ode",
                    "glue_sha256": sha(GLUE),
                    "gotranx": "2.11.0",
                    "parts": [
                        {"name": "ep", "model": "ep_1", "version": "v1", "time_unit": "ms"},
                        {"name": "con", "model": "con_1", "version": "v1", "time_unit": "s"},
                    ],
                },
                "splits": {"cai": {"inputs": ["cai"], "outputs": ["Ta"]}},
            }
        ],
    }
    folder = root / "models" / CID
    folder.mkdir()
    (folder / "model.toml").write_text(dump_model(parse_model(data, where="test")))
    (folder / "v1.ode").write_bytes(COMPOSED)
    if glue:
        (folder / "v1.glue.ode").write_bytes(GLUE)
    if notice is not None:
        (folder / "LICENSE").write_bytes(notice)
    return root


def errors_of(root):
    return check(root, [CID]).errors


def test_composition_glue_missing(tmp_path, monkeypatch):
    root = composed_checkout(tmp_path, monkeypatch, glue=False)
    assert errors_of(root) == [f"models/{CID}/v1.glue.ode: missing"]


def test_composition_part_not_in_registry(tmp_path, monkeypatch):
    root = composed_checkout(tmp_path, monkeypatch)
    import shutil

    shutil.rmtree(root / "models/ep_1")
    assert (
        f"models/{CID}/model.toml: version v1's part ep is ep_1 v1, "
        "which the registry does not have"
    ) in errors_of(root)


def test_composition_part_not_kept(tmp_path, monkeypatch):
    root = composed_checkout(tmp_path, monkeypatch)
    from odezoo.maintain.toml import dump_model
    from odezoo.registry import read_model
    from odezoo.schema import Source

    folder = root / "models/ep_1"
    model = read_model(folder)
    version = replace(model.versions[0], file=None, source=Source(type="url", url="https://x.y/z"))
    (folder / "model.toml").write_text(dump_model(replace(model, versions=(version,))))
    (folder / "v1.ode").unlink()
    assert (
        f"models/{CID}/model.toml: version v1's part ep is ep_1 v1, which has no copy in the "
        "checkout, so it cannot be composed again"
    ) in errors_of(root)


def _record_time_unit(root, model_id, time_unit):
    """Record `time_unit` on the version `v1` of `model_id` in the checkout at `root`"""
    from odezoo.maintain.toml import dump_model
    from odezoo.registry import read_model

    folder = root / "models" / model_id
    model = read_model(folder)
    version = replace(model.versions[0], time_unit=time_unit)
    (folder / "model.toml").write_text(dump_model(replace(model, versions=(version,))))


def test_composition_part_in_another_time_unit(tmp_path, monkeypatch):
    root = composed_checkout(tmp_path, monkeypatch)
    _record_time_unit(root, "con_1", "ms")
    assert errors_of(root) == [
        f"models/{CID}/model.toml: version v1's part con is in s, but con_1 v1 is in ms"
    ]


def test_composition_part_in_its_recorded_time_unit(tmp_path, monkeypatch):
    root = composed_checkout(tmp_path, monkeypatch)
    _record_time_unit(root, "con_1", "s")
    _record_time_unit(root, "ep_1", "ms")
    assert errors_of(root) == []


def test_composition_licence_is_none_of_its_parts(tmp_path, monkeypatch):
    root = composed_checkout(tmp_path, monkeypatch, licence="GPL-3.0-only")
    (root / "LICENSES/GPL-3.0-only.txt").write_text("gpl")
    assert (
        f"models/{CID}/model.toml: version v1 is GPL-3.0-only, none of its parts' licences "
        "(CC-BY-3.0, MIT)"
    ) in errors_of(root)


@pytest.mark.parametrize("notice", [None, b"something else\n"])
def test_composition_lacks_a_notice(tmp_path, monkeypatch, notice):
    root = composed_checkout(tmp_path, monkeypatch, notice=notice)
    assert (
        f"models/{CID}/LICENSE: lacks the notice of con_1 (MIT), which every copy of it must carry"
    ) in errors_of(root)


def test_valid_composition_has_no_errors(tmp_path, monkeypatch):
    root = composed_checkout(tmp_path, monkeypatch)
    r = check(root, [CID])
    assert r.errors == []
    assert r.warnings == ["gotranx not installed, so .ode files were not loaded"]


def test_composition_glue_edited(tmp_path, monkeypatch):
    root = composed_checkout(tmp_path, monkeypatch)
    edited = b"edited glue\n"
    (root / "models" / CID / "v1.glue.ode").write_bytes(edited)
    assert errors_of(root) == [
        f"models/{CID}/v1.glue.ode: sha256 is {sha(edited)}, model.toml says {sha(GLUE)}"
    ]


def test_composition_part_without_its_licence_file(tmp_path, monkeypatch):
    """A part whose licence needs its notice kept, but whose model lost its `LICENSE`"""
    root = composed_checkout(tmp_path, monkeypatch)
    (root / "models/con_1/LICENSE").unlink()
    assert (
        "models/con_1/LICENSE: missing; part con is MIT, so every copy of it carries this notice"
    ) in errors_of(root)
