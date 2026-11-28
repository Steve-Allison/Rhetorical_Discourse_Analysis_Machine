"""Framework identities resolve against Central_Configs v6.0.0 and never drift."""

from collections.abc import MutableMapping
from copy import deepcopy
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, cast

import pytest
import yaml

from rdam import (
    ACCEPTS_STRUCTURED_INPUT_TECHNIQUES,
    BOUNDARY_TECHNIQUES,
    FRAMEWORK_SCHEME,
    STRUCTURED_INPUT_TECHNIQUES,
    Technique,
    framework_identities,
    technique_curie,
)
from rdam.frameworks import FrameworkIdentity, FrameworkResolutionError
from tools.ontology.project_framework_identities import (
    CENTRAL_ROOT,
    PROJECTION,
    PROVIDERS_PATH,
    project,
    render,
)

ROOT = Path(__file__).resolve().parents[2]
CENTRAL = (ROOT / CENTRAL_ROOT).resolve()
PROVIDERS = ROOT / PROVIDERS_PATH
CENTRAL_ID_RE = re.compile(r"^(?:ent|clm|fwk|rub)_[0-9a-hjkmnp-tv-z]{8}$")

EXPECTED_CENTRAL_TECHNIQUES = {
    Technique.RST: "fwk_vz54s4b8",
    Technique.ERST: "fwk_r7thy00d",
    Technique.CENTERING: "fwk_wryfdvs2",
    Technique.PDTB: "fwk_pj89fh13",
    Technique.SDRT: "fwk_b7ds9f9r",
    Technique.SPEECH_ACTS: "fwk_kq6tjevr",
    Technique.CLASSICAL_RHETORIC: "fwk_8dpes96s",
    Technique.ARGUMENT_MINING: "fwk_5gh7zdf0",
    Technique.TOULMIN: "fwk_t57pzfgj",
    Technique.WALTON: "fwk_20bxnxv5",
    Technique.PRAGMA_DIALECTICS: "fwk_8mde1jyq",
    Technique.IBIS: "fwk_m2z05128",
    Technique.ASPIC: "fwk_fbn18an6",
    Technique.DUNG: "fwk_gkz86bn8",
}


def test_callers_cannot_replace_cached_canonical_identities() -> None:
    identities = framework_identities()
    original = identities[Technique.RST]
    mutable = cast(MutableMapping[Technique, FrameworkIdentity], identities)
    with pytest.raises(TypeError):
        mutable[Technique.RST] = identities[Technique.PDTB]
    assert technique_curie(Technique.RST) == original.curie


def test_all_fourteen_identities_resolve_to_the_v6_scheme() -> None:
    identities = framework_identities()
    assert FRAMEWORK_SCHEME == "https://steve-allison.github.io/Central_Configs/v6"
    assert set(identities) == set(Technique)
    for technique, identity in identities.items():
        assert identity.scheme == FRAMEWORK_SCHEME
        assert technique_curie(technique) == identity.curie
        assert identity.authority == "central_configs"
        assert identity.curie == EXPECTED_CENTRAL_TECHNIQUES[technique]
        assert CENTRAL_ID_RE.match(identity.curie)
        assert identity.broader.startswith(f"{FRAMEWORK_SCHEME}#")
        assert identity.curie in identity.central_concepts
        assert all(CENTRAL_ID_RE.match(cid) for cid in identity.central_concepts)


def test_boundaries_are_the_thirteen_production_techniques_and_erst_is_a_formalism() -> None:
    assert BOUNDARY_TECHNIQUES == (
        Technique.RST,
        Technique.CENTERING,
        Technique.PDTB,
        Technique.SDRT,
        Technique.SPEECH_ACTS,
        Technique.CLASSICAL_RHETORIC,
        Technique.ARGUMENT_MINING,
        Technique.TOULMIN,
        Technique.WALTON,
        Technique.PRAGMA_DIALECTICS,
        Technique.IBIS,
        Technique.ASPIC,
        Technique.DUNG,
    )
    assert Technique.ERST not in BOUNDARY_TECHNIQUES
    assert STRUCTURED_INPUT_TECHNIQUES == {Technique.DUNG}
    assert ACCEPTS_STRUCTURED_INPUT_TECHNIQUES == {Technique.DUNG, Technique.IBIS, Technique.ASPIC}


def test_packaged_projection_equals_a_fresh_projection_against_central_sqlite() -> None:
    committed = (ROOT / PROJECTION).read_text(encoding="utf-8")
    assert committed == render(project(PROVIDERS, CENTRAL))


def test_central_curies_resolve_to_active_resources_in_central_sqlite() -> None:
    sqlite_path = CENTRAL / "dist" / "central.sqlite"
    uri = f"file:{sqlite_path.as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        active = {
            str(row[0]): str(row[1])
            for row in conn.execute(
                """
                SELECT id, pref_label FROM frameworks WHERE status = 'active'
                UNION ALL
                SELECT id, pref_label FROM framework_elements WHERE status = 'active'
                UNION ALL
                SELECT id, pref_label FROM entities WHERE status = 'active'
                """
            ).fetchall()
        }
    for technique, expected_curie in EXPECTED_CENTRAL_TECHNIQUES.items():
        identity = framework_identities()[technique]
        assert identity.curie == expected_curie
        assert identity.curie in active
        assert identity.label == active[identity.curie]
        for concept_curie in identity.central_concepts:
            assert concept_curie in active


@pytest.mark.parametrize(
    "mutation",
    (
        "duplicate_boundary",
        "unresolved_curie",
        "invalid_curie_format",
        "foreign_scheme",
        "rdam_with_central_concepts",
        "primary_missing_from_central_concepts",
    ),
)
def test_projection_rejects_inconsistent_provider_bindings(tmp_path: Path, mutation: str) -> None:
    document = cast(dict[str, Any], yaml.safe_load(PROVIDERS.read_text(encoding="utf-8")))
    bindings = cast(list[dict[str, Any]], document["bindings"])
    toulmin = next(item for item in bindings if item["boundary"] == "toulmin")
    centering = next(item for item in bindings if item["boundary"] == "centering")
    match mutation:
        case "duplicate_boundary":
            bindings.append(deepcopy(toulmin))
        case "unresolved_curie":
            toulmin["framework"] = "fwk_99999999"
            toulmin["central_concepts"] = ["fwk_99999999"]
        case "invalid_curie_format":
            toulmin["framework"] = "fwk_invalid!"
        case "foreign_scheme":
            document["scheme"] = "https://example.invalid/foreign"
        case "rdam_with_central_concepts":
            centering["authority"] = "rdam"
            centering["framework"] = "rdmachine:framework/centering"
            centering["central_concepts"] = ["fwk_02y25q31"]
        case "primary_missing_from_central_concepts":
            toulmin["central_concepts"] = ["fwk_7et9qfsf"]
        case _:
            raise ValueError(f"Unknown mutation: {mutation}")
    mutated_path = tmp_path / "rdam-providers.yaml"
    mutated_path.write_text(yaml.safe_dump(document), encoding="utf-8")
    with pytest.raises(ValueError):
        project(mutated_path, CENTRAL)


@pytest.mark.parametrize(
    "mutation",
    ("null_label", "invalid_central_curie", "unknown_technique", "mismatched_lookup_table"),
)
def test_runtime_rejects_malformed_packaged_projection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mutation: str,
) -> None:
    payload = cast(dict[str, Any], json.loads((ROOT / PROJECTION).read_bytes()))
    match mutation:
        case "null_label":
            payload["concepts"]["rst"]["label"] = None
        case "invalid_central_curie":
            payload["concepts"]["rst"]["id"] = "fwk_invalid!"
            payload["native_to_curie"]["rst"] = "fwk_invalid!"
        case "unknown_technique":
            payload["concepts"]["unknown"] = payload["concepts"]["rst"]
        case "mismatched_lookup_table":
            payload["native_to_curie"]["rst"] = "fwk_t57pzfgj"
        case _:
            raise ValueError(f"Unknown mutation: {mutation}")
    resource = tmp_path / "resources" / "framework-identities.json"
    resource.parent.mkdir()
    resource.write_text(json.dumps(payload), encoding="utf-8")

    def packaged_files(anchor: str) -> Path:
        assert anchor == "rdam"
        return tmp_path

    monkeypatch.setattr("rdam.frameworks.resources.files", packaged_files)
    framework_identities.cache_clear()
    try:
        with pytest.raises(FrameworkResolutionError):
            framework_identities()
    finally:
        framework_identities.cache_clear()
