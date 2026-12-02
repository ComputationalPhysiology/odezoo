"""The recipe of `odezoo registry add composition`, and what gotranx is given; no gotranx needed"""

import sys
import types

import pytest
from helpers import COMPOSE_RECIPE, compose_checkout

from odezoo.errors import RegistryError
from odezoo.maintain.compose import TOOLS_MISSING, gotranx_recipe, read_recipe, tool_versions
from odezoo.schema import Composition, Part, Split

RENAMING_RECIPE = COMPOSE_RECIPE.replace(
    'time_unit = "s"\n', 'time_unit = "s"\nrename = { kon = "kon_con", SL0 = "SL0_con" }\n'
)


def write_recipe(folder, text):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "recipe.toml").write_text(text, encoding="utf-8")
    (folder / "glue.ode").write_text('expressions("con")\n', encoding="utf-8")
    return folder / "recipe.toml"


def composition(**changes):
    con = Part("con", "con_1", "v1", "s", rename={"kon": "kon_con"})
    values = {
        "time_unit": "ms",
        "glue": "v1.glue.ode",
        "glue_sha256": "ab" * 32,
        "gotranx": "2.11.0",
        "parts": (Part("ep", "ep_1", "v1", "ms"), con),
    }
    return Composition(**{**values, **changes})


def test_read_recipe(tmp_path):
    recipe = read_recipe(write_recipe(tmp_path, RENAMING_RECIPE))
    assert recipe.time_unit == "ms"
    assert recipe.parts == (
        Part("ep", "ep_1", "v1", "ms"),
        Part("con", "con_1", "v1", "s", rename={"kon": "kon_con", "SL0": "SL0_con"}),
    )
    assert recipe.splits == {"cai": Split(inputs=("cai",), outputs=("Ta",))}


def test_read_recipe_of_compose_checkout(tmp_path):
    root = compose_checkout(tmp_path / "reg")
    recipe = read_recipe(root / "recipe.toml")
    assert [(p.name, p.model, p.version, p.time_unit) for p in recipe.parts] == [
        ("ep", "ep_1", "v1", "ms"),
        ("con", "con_1", "v1", "s"),
    ]
    assert recipe.glue.read_bytes() == (root / "glue.ode").read_bytes()


def test_glue_path_is_relative_to_the_recipe(tmp_path, monkeypatch):
    path = write_recipe(tmp_path / "recipes", COMPOSE_RECIPE)
    (tmp_path / "other").mkdir()
    (tmp_path / "other/glue.ode").write_text("not this one\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path / "other")
    recipe = read_recipe(path)
    assert recipe.glue == tmp_path / "recipes/glue.ode"
    assert recipe.glue.read_text(encoding="utf-8") == 'expressions("con")\n'


@pytest.mark.parametrize("key", ["glue_sha256", "gotranx", "myokit"])
def test_recipe_may_not_record_what_the_command_records(tmp_path, key):
    path = write_recipe(tmp_path, f'{key} = "2.11.0"\n{COMPOSE_RECIPE}')
    with pytest.raises(RegistryError, match=key):
        read_recipe(path)


@pytest.mark.parametrize(
    "text, match",
    [
        (COMPOSE_RECIPE.replace('time_unit = "ms"\nglue', 'time_unit = "h"\nglue'), "time_unit"),
        (COMPOSE_RECIPE.replace('glue = "glue.ode"\n', ""), "glue"),
        (COMPOSE_RECIPE.replace('time_unit = "ms"\nglue', "glue"), "time_unit: is required"),
        (COMPOSE_RECIPE.replace('version = "v1"', 'version = "V 1"', 1), r"parts\[0\].version"),
        ("allow_missing = true\n" + COMPOSE_RECIPE, "allow_missing: unknown field"),
        (COMPOSE_RECIPE.replace("[splits.cai]", "[splits.ep]"), "the name of a part"),
        (COMPOSE_RECIPE.replace('outputs = ["Ta"]', "outputs = []"), "at least one name"),
        (
            COMPOSE_RECIPE.replace(
                'time_unit = "s"\n', 'time_unit = "s"\nrename = { a = "x", b = "x" }\n'
            ),
            "two names to 'x'",
        ),
        ("time_unit = \n", "not valid TOML"),
    ],
    ids=[
        "time unit",
        "no glue",
        "no time unit",
        "version id",
        "unknown key",
        "split named as a part",
        "no outputs",
        "a rename onto one name",
        "not TOML",
    ],  # fmt: skip
)
def test_recipe_rules(tmp_path, text, match):
    with pytest.raises(RegistryError, match=match):
        read_recipe(write_recipe(tmp_path, text))


def test_gotranx_recipe_uses_forward_slashes():
    r = gotranx_recipe("ep_1_con_1", composition(), {"ep": "v1.ode", "con": "v1.ode"})
    assert r["glue"] == "ep_1_con_1/v1.glue.ode"
    assert [p["file"] for p in r["parts"]] == ["ep_1/v1.ode", "con_1/v1.ode"]


def test_gotranx_recipe_leaves_out_an_empty_rename():
    r = gotranx_recipe("ep_1_con_1", composition(), {"ep": "v1.ode", "con": "v1.cellml"})
    assert r == {
        "time_unit": "ms",
        "glue": "ep_1_con_1/v1.glue.ode",
        "parts": [
            {"name": "ep", "file": "ep_1/v1.ode", "time_unit": "ms"},
            {
                "name": "con",
                "file": "con_1/v1.cellml",
                "time_unit": "s",
                "rename": {"kon": "kon_con"},
            },
        ],
    }


def test_tools_missing_names_the_extra(monkeypatch):
    monkeypatch.setitem(sys.modules, "gotranx", None)
    with pytest.raises(RegistryError) as e:
        tool_versions(["ode"])
    assert str(e.value) == TOOLS_MISSING
    assert TOOLS_MISSING == ("composing needs gotranx 2.11 or later: pip install 'odezoo[compose]'")


def stub_tools(monkeypatch, versions):
    """Make `import gotranx` and `import myokit` work, with these versions installed"""
    for name in versions:
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setattr("importlib.metadata.version", lambda name: versions[name])


def test_tools_missing_for_an_old_gotranx(monkeypatch):
    stub_tools(monkeypatch, {"gotranx": "2.10.3"})
    with pytest.raises(RegistryError) as e:
        tool_versions(["ode"])
    assert str(e.value) == TOOLS_MISSING


def test_tool_versions(monkeypatch):
    stub_tools(monkeypatch, {"gotranx": "2.11.0", "myokit": "1.39.2"})
    assert tool_versions(["ode", "ode"]) == ("2.11.0", None)
    assert tool_versions(["ode", "cellml"]) == ("2.11.0", "1.39.2")
    stub_tools(monkeypatch, {"gotranx": "3.0.0.dev1+g1234567"})
    assert tool_versions(["ode"]) == ("3.0.0.dev1+g1234567", None)


def test_tools_missing_without_myokit_for_cellml(monkeypatch):
    stub_tools(monkeypatch, {"gotranx": "2.11.0"})
    monkeypatch.setitem(sys.modules, "myokit", None)
    with pytest.raises(RegistryError) as e:
        tool_versions(["cellml"])
    assert str(e.value) == TOOLS_MISSING
