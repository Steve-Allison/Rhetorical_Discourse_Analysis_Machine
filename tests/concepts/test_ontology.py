"""Authoritative v7 DuckDB compiler checks and SurfaceMatchRule invariants."""

import json
from pathlib import Path
import shutil

from jsonschema import ValidationError, validate
import pytest

from rdam.concepts import ConceptIndex, ConceptLinkRequest, MatchingOptions, link_source
from rdam.concepts.index import IndexProjection, LexicalEntry, SemanticResource
from rdam.concepts.serialization import load_request, schema
from rdam.ingest.contracts.source import SourceArtifact
from tools.compile_concept_index import compile_distribution


def test_policies_retired_status_and_domain_restriction() -> None:
    active_one = SemanticResource(
        curie="cc:c_90000001",
        pref_label="Alpha Suite",
        definition="test suite",
        collection_name="product",
        status="active",
    )
    deprecated_one = SemanticResource(
        curie="cc:c_90000002",
        pref_label="Legacy Alpha",
        definition="deprecated suite",
        collection_name="product",
        status="deprecated",
        replaced_by="cc:c_90000001",
    )
    retired_two = SemanticResource(
        curie="cc:c_90000003",
        pref_label="Retired Product",
        definition="discontinued",
        collection_name="edition",
        status="retired",
    )
    entries = (
        LexicalEntry(
            curie="cc:c_90000001",
            pref_label="Alpha Suite",
            collection_name="product",
            surface="ALS",
            match_policy="case_exact",
            case_sensitive=True,
        ),
        LexicalEntry(
            curie="cc:c_90000001",
            pref_label="Alpha Suite",
            collection_name="product",
            surface="Alpha",
            match_policy="context_anchored",
            context_anchors=("Suite", "Enterprise"),
        ),
        LexicalEntry(
            curie="cc:c_90000001",
            pref_label="Alpha Suite",
            collection_name="product",
            surface="IgnoredAlias",
            match_policy="never_link",
        ),
        LexicalEntry(
            curie="cc:c_90000002",
            pref_label="Legacy Alpha",
            collection_name="product",
            surface="Legacy Alpha",
            match_policy="unambiguous",
        ),
        LexicalEntry(
            curie="cc:c_90000003",
            pref_label="Retired Product",
            collection_name="edition",
            surface="Retired Product",
            match_policy="unambiguous",
        ),
    )
    projection = IndexProjection(
        distribution_id="https://steve-allison.github.io/Central_Configs/v7/",
        version="7.0.0",
        domains=("edition", "product"),
        resources=(active_one, deprecated_one, retired_two),
        entries=entries,
    )
    index = ConceptIndex(projection=projection, domains=projection.domains)
    source = SourceArtifact.from_text(
        "als ALS Alpha Enterprise IgnoredAlias Legacy Alpha Retired Product",
        source_name="test",
    )
    result = link_source(source, index)
    assert [(m.quote, m.curie, m.resolution) for m in result.mentions] == [
        ("ALS", "cc:c_90000001", "unique"),
        ("Alpha", "cc:c_90000001", "unique"),
        ("Legacy Alpha", "cc:c_90000002", "unique"),
    ]
    insensitive = link_source(source, index, options=MatchingOptions(acronym_case_sensitive=False))
    assert [m.quote for m in insensitive.mentions] == ["als", "ALS", "Alpha", "Legacy Alpha"]
    assert not link_source(source, ConceptIndex(projection=projection, domains=("edition",))).mentions


def test_surface_rule_validation_rejects_wildcards_and_missing_anchors() -> None:
    with pytest.raises(ValueError, match="regex metacharacters"):
        LexicalEntry(
            curie="cc:c_90000001",
            pref_label="Alpha",
            collection_name="product",
            surface="Alpha.*",
            match_policy="unambiguous",
        )
    with pytest.raises(ValueError, match="context_anchor"):
        LexicalEntry(
            curie="cc:c_90000001",
            pref_label="Alpha",
            collection_name="product",
            surface="Alpha",
            match_policy="context_anchored",
            context_anchors=(),
        )


@pytest.fixture
def distribution(tmp_path: Path) -> Path:
    root = Path(__file__).parents[3] / "Central_Configs"
    db_dest = tmp_path / "dist/central.duckdb"
    db_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(root / "dist/central.duckdb", db_dest)
    return tmp_path


def test_real_duckdb_projection_is_reproducible(distribution: Path) -> None:
    assert compile_distribution(distribution) == ConceptIndex.load().projection


def test_missing_duckdb_fails(distribution: Path) -> None:
    (distribution / "dist/central.duckdb").unlink()
    with pytest.raises(FileNotFoundError):
        compile_distribution(distribution)


def test_concept_schemas_and_duplicate_json_rejection() -> None:
    request = ConceptLinkRequest(source=SourceArtifact.from_text("Adobe Analytics", source_name="test"))
    validate(json.loads(request.model_dump_json()), schema("concept-link-request"))
    validate(json.loads(ConceptIndex.load().projection.model_dump_json()), schema("concept-index"))
    with pytest.raises(ValidationError):
        validate({"source": None, "inventory": None}, schema("concept-link-request"))
    with pytest.raises(ValueError, match="duplicate"):
        load_request('{"source":null,"source":null}')
