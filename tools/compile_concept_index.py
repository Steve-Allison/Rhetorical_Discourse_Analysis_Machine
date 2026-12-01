"""Build-only compiler: project Central_Configs v7.0.0 linkable proper-noun entries from central.duckdb."""

import argparse
from pathlib import Path
import re
from typing import Final

import duckdb

from rdam.concepts.index import IndexProjection, LexicalEntry, SemanticResource

EXPECTED_SCHEME: Final = "https://steve-allison.github.io/Central_Configs/v7/"
EXPECTED_VERSION: Final = "7.0.0"
_WILDCARD_META_RE: Final = re.compile(r"[*+?^$\\|()\[\]{}]")

ALLOWED_PROPER_NOUN_KINDS: Final[frozenset[str]] = frozenset(
    {
        "add_on",
        "component",
        "edition",
        "feature",
        "organisation",
        "product",
        "product_family",
        "standard",
    }
)


def compile_distribution(root: Path) -> IndexProjection:
    """Compile linkable proper-noun entities and lexical surfaces from Central_Configs v7.0.0."""
    root = root.resolve()
    db_path = (root / "dist/central.duckdb").resolve()
    if not db_path.is_file():
        raise FileNotFoundError(f"Central_Configs v7 DuckDB store not found: {db_path}")

    sorted_allowed = sorted(ALLOWED_PROPER_NOUN_KINDS)
    placeholders = ", ".join("?" for _ in sorted_allowed)

    con = duckdb.connect(":memory:")
    try:
        escaped = db_path.as_posix().replace("'", "''")
        con.execute(f"ATTACH '{escaped}' AS central (READ_ONLY)")
        meta = {
            str(k): str(v)
            for k, v in con.execute("SELECT key, value FROM central.meta").fetchall()
        }
        distribution_id = meta.get("authority_iri", "")
        version = meta.get("authority_version", "")
        if distribution_id != EXPECTED_SCHEME:
            raise ValueError(f"Expected authority_iri {EXPECTED_SCHEME!r}, got {distribution_id!r}")
        if version != EXPECTED_VERSION:
            raise ValueError(f"Expected authority_version {EXPECTED_VERSION!r}, got {version!r}")

        resource_rows = con.execute(
            f"SELECT id, kind, preferred_name, definition, status, succeeded_by "
            f"FROM central.entries WHERE kind IN ({placeholders}) ORDER BY id",
            sorted_allowed,
        ).fetchall()
        term_rows = con.execute(
            f"SELECT t.entry_id, e.preferred_name, e.kind, t.raw_term, t.term_type "
            f"FROM central.terms t JOIN central.entries e ON e.id = t.entry_id "
            f"WHERE e.kind IN ({placeholders}) AND t.term_type IN ('preferred', 'acronym', 'alias', 'former_name') "
            f"ORDER BY t.entry_id, t.type_rank, t.raw_term",
            sorted_allowed,
        ).fetchall()
    finally:
        con.close()

    valid_ids = {str(r[0]) for r in resource_rows}
    resources = tuple(
        SemanticResource.model_validate(
            {
                "curie": str(row[0]),
                "collection_name": str(row[1]),
                "pref_label": str(row[2]),
                "definition": str(row[3]),
                "status": str(row[4]),
                "replaced_by": (
                    str(row[5][0])
                    if row[5] and str(row[5][0]) in valid_ids and str(row[5][0]) != str(row[0])
                    else None
                ),
            }
        )
        for row in resource_rows
    )

    entries_list: list[LexicalEntry] = []
    for curie, pref_label, kind, raw_term, term_type in term_rows:
        surface = str(raw_term).strip()
        if not surface or _WILDCARD_META_RE.search(surface):
            continue
        if len(surface) <= 2 and term_type != "acronym":
            continue
        match_policy = "case_exact" if term_type == "acronym" else "unambiguous"
        entries_list.append(
            LexicalEntry.model_validate(
                {
                    "curie": str(curie),
                    "pref_label": str(pref_label),
                    "collection_name": str(kind),
                    "surface": surface,
                    "match_policy": match_policy,
                    "case_sensitive": term_type == "acronym",
                    "anchor_window_tokens": 25,
                    "context_anchors": (),
                    "negative_phrases": (),
                    "requires_llm_disambiguation": False,
                }
            )
        )

    domains = tuple(sorted({item.collection_name for item in resources}))
    return IndexProjection(
        distribution_id=distribution_id,
        version=version,
        domains=domains,
        resources=resources,
        entries=tuple(entries_list),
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
