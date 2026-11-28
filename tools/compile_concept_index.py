"""Build-only compiler: project Central_Configs v6.0.0 linkable proper-noun surface rules from central.sqlite."""

import argparse
import json
from pathlib import Path
import sqlite3
from typing import Any, Final, cast

from rdam.concepts.index import IndexProjection, LexicalEntry, SemanticResource

EXPECTED_SCHEME: Final = "https://steve-allison.github.io/Central_Configs/v6"
EXPECTED_VERSION: Final = "6.0.0"

ALLOWED_PROPER_NOUN_DOMAINS: Final[frozenset[str]] = frozenset(
    {
        "add_on",
        "ai_agent",
        "ai_model",
        "capability",
        "edition",
        "offering",
        "organisation",
        "suite",
        "surface",
        "technical_standard",
    }
)


def _mapping(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("expected a string-keyed mapping")
    if any(not isinstance(key, str) for key in cast(dict[object, object], value)):
        raise ValueError("expected a string-keyed mapping")
    return cast(dict[str, Any], value)


def _string_tuple(raw_json: object, field_name: str) -> tuple[str, ...]:
    if not isinstance(raw_json, str):
        raise ValueError(f"{field_name} must be a JSON string array")
    parsed: object = json.loads(raw_json)
    if not isinstance(parsed, list) or any(not isinstance(item, str) for item in cast(list[object], parsed)):
        raise ValueError(f"{field_name} must decode to a list of strings")
    return tuple(cast(list[str], parsed))


def _verify_domain_schema(root: Path) -> frozenset[str]:
    schema_path = (root / "schemas/domain_module.schema.json").resolve()
    if not schema_path.is_file():
        raise FileNotFoundError(f"Central_Configs v6 domain schema not found: {schema_path}")
    schema_doc = _mapping(json.loads(schema_path.read_text(encoding="utf-8")))
    defs = _mapping(schema_doc.get("$defs", {}))
    linkable_defs = {
        cls_name
        for cls_name, cls_schema in defs.items()
        if "surface_rules" in _mapping(_mapping(cls_schema).get("properties", {}))
    }
    expected_defs = {"Organisation", "CatalogItem", "Capability", "TechnicalStandard"}
    if linkable_defs != expected_defs:
        raise ValueError(
            f"Rule 6 firewall mismatch in domain_module.schema.json: expected {sorted(expected_defs)}, got {sorted(linkable_defs)}"
        )
    return ALLOWED_PROPER_NOUN_DOMAINS


def compile_distribution(root: Path) -> IndexProjection:
    """Compile linkable proper-noun entities and SurfaceMatchRules from Central_Configs v6.0.0."""
    root = root.resolve()
    allowed_collections = _verify_domain_schema(root)
    db_path = (root / "dist/central.sqlite").resolve()
    if not db_path.is_file():
        raise FileNotFoundError(f"Central_Configs SQLite store not found: {db_path}")

    placeholders = ", ".join("?" for _ in sorted(allowed_collections))
    sorted_allowed = tuple(sorted(allowed_collections))

    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
        conn.row_factory = sqlite3.Row
        meta = {
            str(row["key"]): str(row["value"])
            for row in conn.execute("SELECT key, value FROM authority_meta").fetchall()
        }
        distribution_id = meta.get("authority_scheme", "")
        version = meta.get("authority_version", "")
        if distribution_id != EXPECTED_SCHEME:
            raise ValueError(f"Expected authority_scheme {EXPECTED_SCHEME!r}, got {distribution_id!r}")
        if version != EXPECTED_VERSION:
            raise ValueError(f"Expected authority_version {EXPECTED_VERSION!r}, got {version!r}")

        disallowed = conn.execute(
            f"SELECT DISTINCT COALESCE(catalog_kind, node_kind) AS collection_name "
            f"FROM surface_rules WHERE COALESCE(catalog_kind, node_kind) NOT IN ({placeholders})",
            sorted_allowed,
        ).fetchall()
        if disallowed:
            names = [str(row["collection_name"]) for row in disallowed]
            raise ValueError(f"Rule 6 firewall violation: non-linkable domain in surface_rules: {names}")

        resource_rows = conn.execute(
            f"SELECT id, COALESCE(catalog_kind, node_kind) AS collection_name, "
            f"pref_label, definition, status, replaced_by "
            f"FROM entities WHERE COALESCE(catalog_kind, node_kind) IN ({placeholders}) ORDER BY id",
            sorted_allowed,
        ).fetchall()
        lexicon_rows = conn.execute(
            "SELECT entity_id AS curie, pref_label, COALESCE(catalog_kind, node_kind) AS collection_name, "
            "surface, match_policy, case_sensitive, anchor_window_tokens, requires_llm_disambiguation, "
            "json(context_anchors_jsonb) AS context_anchors_json, "
            "json(negative_phrases_jsonb) AS negative_phrases_json "
            "FROM surface_rules ORDER BY entity_id, surface, match_policy"
        ).fetchall()

    resources = tuple(
        SemanticResource.model_validate(
            {
                "curie": row["id"],
                "pref_label": row["pref_label"],
                "definition": row["definition"],
                "collection_name": row["collection_name"],
                "status": row["status"],
                "replaced_by": row["replaced_by"],
            }
        )
        for row in resource_rows
    )
    entries = tuple(
        LexicalEntry.model_validate(
            {
                "curie": row["curie"],
                "pref_label": row["pref_label"],
                "collection_name": row["collection_name"],
                "surface": row["surface"],
                "match_policy": row["match_policy"],
                "case_sensitive": bool(row["case_sensitive"]),
                "anchor_window_tokens": int(row["anchor_window_tokens"]),
                "context_anchors": _string_tuple(row["context_anchors_json"], "context_anchors_json"),
                "negative_phrases": _string_tuple(row["negative_phrases_json"], "negative_phrases_json"),
                "requires_llm_disambiguation": bool(row["requires_llm_disambiguation"]),
            }
        )
        for row in lexicon_rows
    )
    domains = tuple(sorted({item.collection_name for item in resources}))
    return IndexProjection(
        distribution_id=distribution_id,
        version=version,
        domains=domains,
        resources=resources,
        entries=entries,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "distribution",
        nargs="?",
        type=Path,
        default=Path("../Central_Configs"),
    )
    parser.add_argument(
        "output",
        nargs="?",
        type=Path,
        default=Path("rdam/resources/concept-index.json"),
    )
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    projection = compile_distribution(args.distribution)
    payload = projection.model_dump_json(indent=2) + "\n"
    if args.check:
        if args.output.read_text(encoding="utf-8") != payload:
            raise ValueError("generated concept projection is stale")
    else:
        args.output.write_text(payload, encoding="utf-8")
    print(
        f"{len(projection.domains)} collections; {len(projection.resources)} resources; "
        f"{len(projection.entries)} surface rules; {projection.content_digest}"
    )


if __name__ == "__main__":
    main()
