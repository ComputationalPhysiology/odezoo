"""The registry in this repository: it must pass its own check, and match its sources"""

import hashlib
from datetime import date

import pytest
from helpers import REPO

from odezoo.fetch import fetch_bytes
from odezoo.http import Http
from odezoo.maintain.check import check
from odezoo.registry import build, from_json, load_checkout


def test_real_registry_passes_check():
    report = check(REPO)
    assert report.ok, report.errors


def test_beeler_reuter_matches_the_survey():
    m = load_checkout(REPO).get("beeler_reuter_1977")
    assert (
        m.versions[0].sha256 == "f9bcc643f7a9e85f56176521cc08b86c00a14b66bd0c14be1a8f05a956818274"
    )


@pytest.mark.network
def test_upstream_pmr_serves_the_same_bytes():
    reg = from_json(build(REPO, commit=None, built=date.today()))  # no commit → upstream only
    m = reg.get("beeler_reuter_1977")
    data, _ = fetch_bytes(reg, m, m.versions[0], cache=None, http=Http())
    assert hashlib.sha256(data).hexdigest() == m.versions[0].sha256


def test_seed_models():
    models = load_checkout(REPO).models
    assert len(models) == 59
    for family in ("tentusscher_2004", "tentusscher_2006", "sakmann_2000"):
        assert sorted(m.id for m in models.values() if m.family == family) == [
            f"{family}_endo",
            f"{family}_epi",
            f"{family}_m",
        ]
    # The compositions are reviewed once the maintainer has compared their figures with the paper.
    assert sorted(m.id for m in models.values() if not m.reviewed) == [
        "ohara_rudy_2011_land_2017",
        "puglisi_bers_2001",
        "torord_dyn_cl_land_2017",
        "torord_dyn_cl_musgrave_2025",
        "torord_dyn_cl_rice_2008",
        "torord_dyn_cl_tewari_2016",
        "tworld_musgrave_2025",
        "tworld_no_contraction",
        "tworld_rice_2008",
        "tworld_tewari_2016",
    ]
    # jtmff/TWorld said GPL v3 at the pinned commit, and relicensed the unchanged file under MIT
    # in aefb012; v1 is our fix of it, so it is MIT too.
    assert [v.license for v in models["tworld"].versions] == ["MIT", "MIT"]
    assert models["torord_dyn_cl"].versions[0].license == "GPL-3.0-only"
    assert "Marbán E" in models["winslow_1999"].paper.authors
    assert models["noble_1998"].paper.pubmed == 9487284
    assert models["mcallister_1975"].species == "unknown"  # the survey records a note instead


def test_compositions_name_their_parts_and_splits():
    models = load_checkout(REPO).models
    land = ("land", "land_2017", "github-6e5a5aa", "s")
    eps = {
        "torord_dyn_cl_land_2017": ("ep", "torord_dyn_cl", "github-11e463d", "ms"),
        "ohara_rudy_2011_land_2017": ("ep", "ohara_rudy_2011", "pmr-e65b98c", "ms"),
    }
    licences = {
        "torord_dyn_cl_land_2017": "GPL-3.0-only",
        "ohara_rudy_2011_land_2017": "CC-BY-3.0",
    }
    for model_id, ep in eps.items():
        (version,) = models[model_id].versions
        composition = version.composition
        assert composition is not None
        parts = [(p.name, p.model, p.version, p.time_unit) for p in composition.parts]
        assert parts == [ep, land]
        assert composition.parts[1].rename == {
            "a": "a_land",
            "h": "h_land",
            "dLambda": "dLambda_land",
        }
        assert list(version.splits) == ["zeta", "cai", "catrpn"]
        zeta = version.splits["zeta"]
        assert (zeta.inputs, zeta.outputs) == (("S", "W"), ("Zs", "Zw", "Ta"))
        assert version.license == licences[model_id]


def test_contraction_compositions_name_their_parts_and_splits():
    models = load_checkout(REPO).models
    eps = {
        "torord_dyn_cl": (("ep", "torord_dyn_cl", "github-11e463d", "ms"), "GPL-3.0-only"),
        "tworld": (("ep", "tworld_no_contraction", "v1", "ms"), "MIT"),
    }
    contraction = {
        "rice_2008": (("rice", "rice_2008", "github-6e5a5aa", "s"), ["cai", "trpn"]),
        "tewari_2016": (("tewari", "tewari_2016", "github-6e5a5aa", "s"), ["cai", "trpn"]),
        "musgrave_2025": (("musgrave", "musgrave_2025", "github-6e5a5aa", "s"), ["cai", "catn"]),
    }
    for ep_id, (ep, licence) in eps.items():
        for con_id, (con, splits) in contraction.items():
            version, paced = models[f"{ep_id}_{con_id}"].versions
            composition = version.composition
            assert composition is not None
            parts = [(p.name, p.model, p.version, p.time_unit) for p in composition.parts]
            assert parts == [ep, con]
            assert list(version.splits) == splits
            assert version.splits["cai"].inputs == ("cai",)
            assert version.license == licence
            # v2 is v1 with its initial values at steady state (tools/steady_state.py)
            assert (paced.id, paced.derived_from, paced.composition) == ("v2", "v1", None)
            assert (paced.time_unit, paced.license) == ("ms", licence)
            assert paced.splits == version.splits
            assert models[f"{ep_id}_{con_id}"].default_version in (None, "v2")


def test_species_are_plain_names():
    # A note in the species ("mouse (neonatal, day 1)") hides the model from --species mouse.
    models = load_checkout(REPO).models
    assert {m.species for m in models.values()} <= {
        None,
        "human",
        "guinea pig",
        "rabbit",
        "canine",
        "rat",
        "mouse",
        "mammalian",
        "unknown",
    }
    assert models["fitzhugh_nagumo_1961"].species is None  # an abstract model, of no species


def test_cell_types_are_plain_names():
    # Notes, such as which parameter value selects the cell, belong in the description.
    models = load_checkout(REPO).models
    assert {m.cell_type for m in models.values()} == {
        None,  # models of no one cell type, such as the circulation or a myofilament
        "ventricular myocyte",
        "ventricular myocyte, apex",
        "ventricular myocyte, endocardial",
        "ventricular myocyte, epicardial",
        "ventricular myocyte, midmyocardial",
        "atrial myocyte",
        "sinoatrial node cell",
        "sinoatrial node cell, peripheral",
        "Purkinje fibre",
        "nerve membrane",
    }
    assert not any("S&D" in (m.description or "") for m in models.values())
