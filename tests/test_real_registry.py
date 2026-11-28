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
    assert len(models) == 50
    for family in ("tentusscher_2004", "tentusscher_2006", "sakmann_2000"):
        assert sorted(m.id for m in models.values() if m.family == family) == [
            f"{family}_endo",
            f"{family}_epi",
            f"{family}_m",
        ]
    assert [m.id for m in models.values() if not m.reviewed] == ["puglisi_bers_2001"]
    # jtmff/TWorld said GPL v3 at the pinned commit, and relicensed the unchanged file under MIT
    # in aefb012; v1 is our fix of it, so it is MIT too.
    assert [v.license for v in models["tworld"].versions] == ["MIT", "MIT"]
    assert models["torord_dyn_cl"].versions[0].license == "GPL-3.0-only"
    assert "Marbán E" in models["winslow_1999"].paper.authors
    assert models["noble_1998"].paper.pubmed == 9487284
    assert models["mcallister_1975"].species == "unknown"  # the survey records a note instead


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
