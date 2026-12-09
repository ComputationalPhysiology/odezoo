import pytest
from helpers import CELLML_SHA, make_composition, run

from odezoo.maintain.append_only import append_only_problems
from odezoo.schema import model_to_dict

V0 = {
    "id": "pmr-cb090c9",
    "format": "cellml",
    "sha256": "a" * 64,
    "license": "CC-BY-3.0",
    "file": "pmr-cb090c9.cellml",
    "added": "2026-11-01",
}
V1 = {
    "id": "v1",
    "format": "ode",
    "sha256": "b" * 64,
    "license": "CC-BY-3.0",
    "file": "v1.ode",
    "added": "2027-01-15",
}


def doc(*versions, models=("beeler_reuter_1977",)):
    """A registry.json document whose models each hold `versions`"""
    return {"schema": 1, "models": [{"id": m, "versions": list(versions)} for m in models]}


def test_adding_a_version_is_fine():
    assert append_only_problems(doc(V0), doc(V0, V1)) == []


def test_adding_a_model_is_fine():
    assert append_only_problems(doc(V0), doc(V0, models=("beeler_reuter_1977", "noble"))) == []


def test_correcting_licence_and_notes_is_fine():
    corrected = {**V1, "license": "MIT", "notes": "Units in ms"}
    assert append_only_problems(doc(V0, V1), doc(V0, corrected)) == []


def test_removing_a_version():
    assert append_only_problems(doc(V0, V1), doc(V0)) == ["beeler_reuter_1977 v1: removed"]


def test_removing_a_model():
    assert append_only_problems(doc(V0, V1), doc(V0, models=())) == [
        "beeler_reuter_1977 pmr-cb090c9: removed",
        "beeler_reuter_1977 v1: removed",
    ]


def test_a_time_unit_is_frozen():
    # It says how to read the file, as the format does; a version without one keeps none.
    assert append_only_problems(doc(V0, V1), doc(V0, {**V1, "time_unit": "ms"})) == [
        "beeler_reuter_1977 v1: time_unit changed"
    ]
    timed = {**V1, "time_unit": "ms"}
    assert append_only_problems(doc(V0, timed), doc(V0, {**V1, "time_unit": "s"})) == [
        "beeler_reuter_1977 v1: time_unit changed"
    ]


@pytest.mark.parametrize("field", ["format", "sha256", "file"])
def test_changing_a_frozen_field(field):
    changed = {**V1, field: "c" * 64 if field == "sha256" else "cellml"}
    assert append_only_problems(doc(V0, V1), doc(V0, changed)) == [
        f"beeler_reuter_1977 v1: {field} changed"
    ]


def test_dropping_the_copy_is_a_change():
    without_file = {key: value for key, value in V1.items() if key != "file"}
    assert append_only_problems(doc(V1), doc(without_file)) == [
        "beeler_reuter_1977 v1: file changed"
    ]


def test_cli_check_against(capsys, checkout, tmp_path):
    old = str(tmp_path / "old.json")
    assert run(capsys, "--registry", str(checkout), "registry", "build", "-o", old)[0] == 0
    assert run(capsys, "--registry", str(checkout), "registry", "check", "--against", old)[0] == 0
    toml = checkout / "models/beeler_reuter_1977/model.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace(CELLML_SHA, "0" * 64), "utf-8")
    code, out, _ = run(capsys, "--registry", str(checkout), "registry", "check", "--against", old)
    assert code == 1 and "beeler_reuter_1977 pmr-cb090c9: sha256 changed" in out


@pytest.mark.parametrize("content", ["not json", '{"schema": 4, "models": []}'])
def test_cli_check_against_a_bad_file(capsys, checkout, tmp_path, content):
    old = tmp_path / "old.json"
    old.write_text(content, encoding="utf-8")
    code, _, err = run(capsys, "--registry", str(checkout), "registry", "check", "--against",
                       str(old))  # fmt: skip
    assert code == 1 and "old.json" in err and len(err.strip().splitlines()) == 1


@pytest.mark.parametrize(
    "field, value",
    [
        ("source", {"type": "url", "url": "https://example.org/other.ode"}),
        ("added", "2027-02-01"),
        ("derived_from", "pmr-cb090c9"),
    ],
)
def test_only_licence_and_notes_may_change(field, value):
    # Spec §5: once on main, only a version's license, notes and splits may change.
    changed = {**V1, field: value}
    assert append_only_problems(doc(V0, V1), doc(V0, changed)) == [
        f"beeler_reuter_1977 v1: {field} changed"
    ]


def test_splits_may_change_but_the_composition_may_not():
    old = {"models": [model_to_dict(make_composition())]}
    changed = model_to_dict(make_composition())
    changed["versions"][0]["splits"]["zeta"]["description"] = "another"
    del changed["versions"][0]["splits"]["catrpn"]
    assert append_only_problems(old, {"models": [changed]}) == []
    changed["versions"][0]["composition"]["parts"][1]["rename"]["a"] = "a2"
    assert append_only_problems(old, {"models": [changed]}) == [
        "torord_dyn_cl_land_2017 v1: composition changed"
    ]
