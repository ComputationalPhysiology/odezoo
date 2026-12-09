import importlib.metadata
import io
import json
import sys

import pytest
from helpers import CELLML_BYTES, composition_dict, make_model, run, write_checkout

from odezoo.cli import main
from odezoo.schema import parse_model


def test_help_exits_0():
    with pytest.raises(SystemExit) as e:
        main(["--help"])
    assert e.value.code == 0


def test_version(capsys):
    with pytest.raises(SystemExit):
        main(["--version"])
    assert capsys.readouterr().out.strip() == f"odezoo {importlib.metadata.version('odezoo')}"


def test_no_command_prints_help_and_returns_2(capsys):
    assert run(capsys)[0] == 2


def test_bad_choice_is_usage_error():
    with pytest.raises(SystemExit) as e:
        main(["search", "--format", "mmt"])
    assert e.value.code == 2


def test_search_table(capsys, checkout):
    code, out, _ = run(capsys, "--registry", str(checkout), "search")
    assert code == 0 and "beeler_reuter_1977" in out
    assert "1977" in out and "electrophysiology" in out
    assert "\x1b[" not in out


def test_global_option_after_command(capsys, checkout):
    assert run(capsys, "search", "--registry", str(checkout), "--ids")[1] == "beeler_reuter_1977\n"


def test_search_json(capsys, checkout):
    out = run(capsys, "--registry", str(checkout), "search", "--json")[1]
    assert json.loads(out)[0]["id"] == "beeler_reuter_1977"


def test_search_filters(capsys, checkout):
    found = run(capsys, "--registry", str(checkout), "search", "--category", "electrophysiology",
                "--format", "cellml", "--reviewed", "--ids")[1]  # fmt: skip
    assert found == "beeler_reuter_1977\n"
    assert run(capsys, "--registry", str(checkout), "search", "--unreviewed", "--ids")[1] == ""


def test_search_no_match(capsys, checkout):
    code, out, err = run(capsys, "--registry", str(checkout), "search", "zzz")
    assert code == 0 and out == "" and "No models match" in err


def test_info(capsys, checkout):
    code, out, _ = run(capsys, "--registry", str(checkout), "info", "beeler_reuter_1977")
    assert code == 0 and "https://doi.org/10.1113/jphysiol.1977.sp011853" in out
    assert "pmr-cb090c9" in out and "CC-BY-3.0" in out
    assert "\x1b[" not in out


def test_info_shows_the_description(capsys, tmp_path):
    model = make_model(description="The `celltype` parameter selects the cell type.")
    root = write_checkout(tmp_path, [(model, {"pmr-cb090c9.cellml": CELLML_BYTES})])
    out = run(capsys, "--registry", str(root), "info", "beeler_reuter_1977")[1]
    assert "Description" in out and "parameter selects the cell type" in out


def test_info_json(capsys, checkout):
    out = run(capsys, "--registry", str(checkout), "info", "beeler_reuter_1977", "--json")[1]
    assert json.loads(out)["paper"]["pubmed"] == 874889


def test_info_unknown_suggests(capsys, checkout):
    code, _, err = run(capsys, "--registry", str(checkout), "info", "beeler_reuter_1978")
    assert code == 1 and "did you mean" in err and "beeler_reuter_1977" in err


@pytest.mark.parametrize("command", [["search"], ["info", "beeler_reuter_1977"]])
def test_text_a_windows_console_cannot_encode_is_replaced(monkeypatch, tmp_path, command):
    # A piped Windows console is often cp1252, which has no Greek letters.
    model = make_model(name="Beeler–Reuter 1977 (α-gate)")
    root = write_checkout(tmp_path, [(model, {"pmr-cb090c9.cellml": CELLML_BYTES})])
    buffer = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(buffer, encoding="cp1252"))
    assert main(["--registry", str(root), *command]) == 0
    sys.stdout.flush()
    assert b"(?-gate)" in buffer.getvalue()


def test_info_shows_how_a_model_was_composed(tmp_path, capsys):
    data = composition_dict()
    del data["paper"]
    root = write_checkout(tmp_path, [(parse_model(data, where="t"), {})])
    code, out, _ = run(capsys, "--registry", str(root), "info", "torord_dyn_cl_land_2017")
    assert code == 0
    for words in [
        "Composition of v1",
        "torord_dyn_cl",
        "github-11e463d",
        "a → a_land",
        "v1.glue.ode",
        "gotranx 2.11.0",
        "Splits of v1",
        "zeta",
        "S, W",
        "Zs, Zw, Ta",
    ]:
        assert words in out
    assert "Paper" not in out


def test_info_shows_a_versions_time_unit(tmp_path, capsys):
    data = composition_dict()
    del data["paper"]
    root = write_checkout(tmp_path, [(parse_model(data, where="t"), {})])
    out = run(capsys, "--registry", str(root), "info", "torord_dyn_cl_land_2017")[1]
    assert "ode (ms)" in out


def test_list_and_search_take_a_model_without_a_paper(tmp_path, capsys):
    data = composition_dict()
    del data["paper"]
    root = write_checkout(tmp_path, [(parse_model(data, where="t"), {})])
    assert run(capsys, "--registry", str(root), "list")[0] == 0
    code, out, _ = run(capsys, "--registry", str(root), "search", "land", "--ids")
    assert code == 0 and out.split() == ["torord_dyn_cl_land_2017"]
