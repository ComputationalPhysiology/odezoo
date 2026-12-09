import json
from datetime import date
from pathlib import Path

import pytest
from helpers import COMMIT, GLUE_SHA, composition_dict, make_composition, make_model, model_dict

from odezoo.errors import RegistryError
from odezoo.registry import load_checkout
from odezoo.schema import CATEGORIES, Source, model_to_dict, normalize_keyword, parse_model


def test_parse_valid_model():
    m = make_model()
    assert (m.id, m.paper.year, m.formats) == ("beeler_reuter_1977", 1977, ("cellml",))
    assert m.version("pmr-cb090c9").ext == ".cellml"


def test_source_urls():
    pmr = make_model().versions[0].source
    assert pmr is not None
    assert pmr.url_for_download() == (
        "https://models.physiomeproject.org/workspace/beeler_reuter_1977/rawfile/"
        f"{COMMIT}/beeler_reuter_1977.cellml"
    )
    assert pmr.page_url() == "https://models.physiomeproject.org/e/c1"
    gh = Source(
        type="github",
        repo="jtmff/TWorld",
        commit="581e711a300357e867319e7e67151ff7c834db12",
        path="CellML/TWorld.cellml",
    )
    assert gh.url_for_download() == (
        "https://raw.githubusercontent.com/jtmff/TWorld/"
        "581e711a300357e867319e7e67151ff7c834db12/CellML/TWorld.cellml"
    )
    assert gh.page_url().startswith("https://github.com/jtmff/TWorld/blob/581e711")
    zen = Source(type="zenodo", record=7277154, filename="m.cellml")
    assert zen.url_for_download() == "https://zenodo.org/records/7277154/files/m.cellml?download=1"


def without_copy(d, **changes):
    """Leave out the first version's copy, so that only `changes` can break a rule"""
    d["versions"][0].pop("file")
    d["versions"][0].update(changes)


@pytest.mark.parametrize(
    "mutate, field",
    [
        (lambda d: d.update(id="Beeler"), "id"),
        (lambda d: d.update(categories=["cardiac"]), "categories"),
        (lambda d: d.update(categories=[]), "categories"),
        (lambda d: d.update(keywords=["Cardiac"]), "keywords"),
        (lambda d: d.update(keywords=["a", "a"]), "keywords"),
        (lambda d: (d["paper"].pop("doi"), d["paper"].pop("pubmed")), "paper"),
        (lambda d: d.update(versions=[]), "versions"),
        (lambda d: d["versions"].append(dict(d["versions"][0])), "versions"),
        (lambda d: d["versions"][0].update(sha256="abc"), "sha256"),
        (lambda d: d["versions"][0].update(format="mmt"), "format"),
        (lambda d: d["versions"][0].update(file="other.cellml"), "file"),
        (lambda d: (d["versions"][0].pop("file"), d["versions"][0].pop("source")), "source"),
        (lambda d: d["versions"][0].update(license="unknown"), "license"),
        (lambda d: d.update(default_version="nope"), "default_version"),
        (lambda d: d["versions"][0].update(derived_from="nope"), "derived_from"),
        (lambda d: d.update(colour="red"), "colour"),
        (lambda d: d["versions"][0]["source"].update(commit="abc"), "commit"),
        (lambda d: d["versions"][0].update(added="yesterday"), "added"),
        # A trailing newline must not slip past a pattern.
        (lambda d: d.update(id="beeler_reuter_1977\n"), "id"),
        (lambda d: without_copy(d, id="pmr-cb090c9\n"), "id"),
        (lambda d: d["versions"][0].update(sha256=d["versions"][0]["sha256"] + "\n"), "sha256"),
        (lambda d: d["versions"][0]["source"].update(commit=COMMIT + "\n"), "commit"),
        # Licences are SPDX ids, written exactly.
        (lambda d: without_copy(d, license="CC BY 3.0"), "license"),
        (lambda d: without_copy(d, license="mit"), "license"),
        (lambda d: without_copy(d, license="Unknown"), "license"),
        # A DOI is the bare 10.x/... form; a date is YYYY-MM-DD, not another ISO form.
        (lambda d: d["paper"].update(doi="https://doi.org/10.1113/jphysiol.1977.sp011853"), "doi"),
        (lambda d: d["versions"][0].update(added="20261101"), "added"),
        (lambda d: d["versions"][0].update(added="2026-W44-1"), "added"),
        # Two versions with the same bytes are the same version.
        (
            lambda d: d["versions"].append({**d["versions"][0], "id": "v1", "file": "v1.cellml"}),
            "sha256",
        ),
    ],
)
def test_invalid_model_names_file_and_field(mutate, field):
    d = model_dict()
    mutate(d)
    with pytest.raises(RegistryError) as e:
        parse_model(d, where="models/x/model.toml")
    assert "models/x/model.toml" in str(e.value) and field in str(e.value)


def test_model_to_dict_round_trips():
    m = make_model()
    d = model_to_dict(m)
    json.dumps(d)
    assert d["versions"][0]["added"] == "2026-11-01"
    assert parse_model(d, where="x") == m


def test_normalize_keyword():
    assert normalize_keyword("  Ventricular   Myocyte ") == "ventricular myocyte"


def test_categories_are_pmrs_twenty():
    assert len(CATEGORIES) == 20 and "cardiovascular_circulation" in CATEGORIES


@pytest.mark.parametrize("license", ["unknown", "CC-BY-3.0", "LicenseRef-PMR", "GPL-2.0+"])
def test_licences_that_are_allowed(license):
    d = model_dict()
    d["versions"][0].pop("file")
    d["versions"][0]["license"] = license
    assert parse_model(d, where="x").versions[0].license == license


def test_composition_reads_back():
    m = make_composition()
    v = m.version("v1")
    assert v.composition is not None
    assert (v.composition.time_unit, v.composition.glue, v.composition.gotranx) == (
        "ms",
        "v1.glue.ode",
        "2.11.0",
    )
    assert v.composition.glue_sha256 == GLUE_SHA
    land = v.composition.parts[1]
    assert (land.name, land.model, land.version, land.time_unit) == (
        "land",
        "land_2017",
        "github-6e5a5aa",
        "s",
    )
    assert dict(land.rename) == {"a": "a_land", "h": "h_land", "dLambda": "dLambda_land"}
    assert v.splits["zeta"].inputs == ("S", "W")
    assert v.splits["zeta"].outputs == ("Zs", "Zw", "Ta")
    assert parse_model(model_to_dict(m), where="again") == m


def ode_model_dict(**version_fields):
    """`model_dict` with its version an `.ode` file, with `version_fields` set"""
    data = model_dict()
    data["versions"][0].update(format="ode", file="pmr-cb090c9.ode", **version_fields)
    return data


def test_an_ode_version_records_its_time_unit():
    m = parse_model(ode_model_dict(time_unit="ms"), where="x")
    assert m.versions[0].time_unit == "ms"
    assert list(model_to_dict(m)["versions"][0])[:3] == ["id", "format", "time_unit"]
    assert parse_model(model_to_dict(m), where="again") == m


def test_a_time_unit_is_optional():
    v = parse_model(ode_model_dict(), where="x").versions[0]
    assert v.time_unit is None
    assert "time_unit" not in model_to_dict(make_model())["versions"][0]


def test_known_time_unit_is_the_versions_or_its_compositions():
    assert parse_model(ode_model_dict(time_unit="s"), where="x").versions[0].known_time_unit == "s"
    assert parse_model(ode_model_dict(), where="x").versions[0].known_time_unit is None
    assert make_composition().versions[0].known_time_unit == "ms"


@pytest.mark.parametrize(
    ("data", "words"),
    [
        (lambda: ode_model_dict(time_unit="h"), "ms or s"),
        (lambda: _with(model_dict(), time_unit="ms"), ".ode"),
        (lambda: _with(composition_dict(), time_unit="ms"), "composition.time_unit"),
    ],
)
def test_time_unit_rules(data, words):
    with pytest.raises(RegistryError) as e:
        parse_model(data(), where="test")
    assert e.value.field == "versions[0].time_unit" and words in str(e.value)


def _with(data, **version_fields):
    """`data` with its first version's `version_fields` set"""
    data["versions"][0].update(version_fields)
    return data


def test_composition_dict_keys_follow_the_spec_order():
    v = model_to_dict(make_composition())["versions"][0]
    assert list(v)[-2:] == ["composition", "splits"]
    assert list(v["composition"]) == ["time_unit", "glue", "glue_sha256", "gotranx", "parts"]
    assert list(v["composition"]["parts"][1]) == ["name", "model", "version", "time_unit", "rename"]
    assert list(v["splits"]["zeta"]) == ["description", "inputs", "outputs"]


@pytest.mark.parametrize(
    ("change", "field", "words"),
    [
        (lambda c: c.update(glue="glue.ode"), "versions[0].composition.glue", "v1.glue.ode"),
        (lambda c: c.update(time_unit="h"), "versions[0].composition.time_unit", "ms or s"),
        (lambda c: c.update(parts=c["parts"][:1]), "versions[0].composition.parts", "two parts"),
        (
            lambda c: c["parts"][1].update(name="ep"),
            "versions[0].composition.parts[1].name",
            "twice",
        ),
        (
            lambda c: c["parts"][0].update(model="ToR"),
            "versions[0].composition.parts[0].model",
            "must match",
        ),
        (
            lambda c: c.update(allow_missing=True),
            "versions[0].composition.allow_missing",
            "unknown field",
        ),
        (lambda c: c.pop("gotranx"), "versions[0].composition.gotranx", "required"),
        (lambda c: c.pop("glue_sha256"), "versions[0].composition.glue_sha256", "required"),
        (
            lambda c: c.update(glue_sha256="ABC"),
            "versions[0].composition.glue_sha256",
            "64 lowercase hex",
        ),
        (
            lambda c: c["parts"][1]["rename"].update(h="a_land"),
            "versions[0].composition.parts[1].rename.h",
            "a_land",
        ),
    ],
)
def test_composition_rules(change, field, words):
    data = composition_dict()
    change(data["versions"][0]["composition"])
    with pytest.raises(RegistryError) as e:
        parse_model(data, where="test")
    assert e.value.field == field and words in str(e.value)


@pytest.mark.parametrize(
    ("change", "field", "words"),
    [
        (
            lambda v: v.update(format="cellml", file="v1.cellml"),
            "versions[0].composition",
            ".ode",
        ),
        (
            lambda v: v.update(source={"type": "url", "url": "https://x.org/m.ode"}),
            "versions[0].composition",
            "no source",
        ),
        (
            lambda v: v["splits"]["zeta"].update(outputs=[]),
            "versions[0].splits.zeta.outputs",
            "at least one",
        ),
        (
            lambda v: v["splits"].update(land=v["splits"]["zeta"]),
            "versions[0].splits.land",
            "part",
        ),
        (
            lambda v: v["splits"].update({"Bad-Name": v["splits"]["zeta"]}),
            "versions[0].splits",
            "must match",
        ),
        (
            lambda v: (v.pop("composition"), v.update(format="cellml", file="v1.cellml")),
            "versions[0].splits",
            ".ode",
        ),
    ],
)
def test_version_rules_for_compositions_and_splits(change, field, words):
    data = composition_dict()
    change(data["versions"][0])
    with pytest.raises(RegistryError) as e:
        parse_model(data, where="test")
    assert e.value.field == field and words in str(e.value)


def test_splits_are_allowed_on_any_kept_ode_version():
    data = composition_dict()
    del data["versions"][0]["composition"]
    v = parse_model(data, where="test").versions[0]
    assert v.composition is None and set(v.splits) == {"zeta", "cai", "catrpn"}


def test_splits_need_a_kept_file():
    """`registry check` tries splits only on a file in the checkout, so one without is refused"""
    data = composition_dict()
    del data["versions"][0]["composition"]
    del data["versions"][0]["file"]
    data["versions"][0]["source"] = {"type": "url", "url": "https://x.org/m.ode"}
    with pytest.raises(RegistryError) as e:
        parse_model(data, where="test")
    assert e.value.field == "versions[0].splits" and "file" in str(e.value)


def test_composition_may_leave_out_the_paper():
    data = composition_dict()
    del data["paper"]
    assert parse_model(data, where="test").paper is None


def test_paper_is_required_unless_every_version_is_a_composition():
    data = composition_dict()
    del data["paper"]
    plain = model_dict()["versions"][0]
    data["versions"].append({**plain, "id": "v2", "sha256": "b" * 64, "file": "v2.cellml"})
    with pytest.raises(RegistryError) as e:
        parse_model(data, where="test")
    assert e.value.field == "paper" and "a composition or derived from one" in str(e.value)


def test_a_version_derived_from_a_composition_needs_no_paper():
    # Such as the composition with its initial values at steady state
    data = composition_dict()
    del data["paper"]
    paced = {
        "id": "v2",
        "format": "ode",
        "time_unit": "ms",
        "sha256": "b" * 64,
        "license": "GPL-3.0-only",
        "file": "v2.ode",
        "derived_from": "v1",
        "added": date(2026, 12, 9),
    }
    edited = {**paced, "id": "v3", "sha256": "d" * 64, "file": "v3.ode", "derived_from": "v2"}
    data["versions"] += [paced, edited]
    assert [v.id for v in parse_model(data, where="test").versions] == ["v1", "v2", "v3"]


def test_composition_needs_a_description():
    data = composition_dict()
    del data["description"]
    with pytest.raises(RegistryError) as e:
        parse_model(data, where="test")
    assert e.value.field == "description" and "composed" in str(e.value)


def test_models_and_versions_are_hashable():
    for model in (make_model(), make_composition()):
        assert isinstance(hash(model), int)
        assert isinstance(hash(model.versions[0]), int)
    assert len({make_model(), make_model()}) == 1
    reg = load_checkout(Path(__file__).resolve().parent.parent)
    assert len(set(reg.models.values())) == len(reg.models)
