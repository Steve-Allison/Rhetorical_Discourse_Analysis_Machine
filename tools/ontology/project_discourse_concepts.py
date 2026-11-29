"""Project Central_Configs v6.0.0 rhetoric, discourse, rubric, and signal resources into RDAM.

Queries ``../Central_Configs/dist/central.sqlite`` (``file:...?mode=ro``), writing:
1. ``rdam/resources/discourse-concepts.json`` — projected ``frameworks``, ``framework_stages``,
   ``argument_components``, ``argument_schemes``, ``discourse_relations``, ``rhetorical_moves``,
   ``rubrics``, ``diagnostic_signals``, and ``ent_64atmdch`` (``ISO 24617-8 Core Discourse Relations``).
2. ``rdam/resources/technique-concepts.json`` — explicit ``native_value <-> concept_id`` lookup
   tables verified against both ``central.sqlite`` and RDAM's native runtime inventories.

Run: ``pixi run project-discourse-concepts`` (or ``--check`` to verify parity).
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Final, Literal, cast

from rdam.dung.semantics import DungInput
from rdam.ibis.grammar import NodeKind, Relation
from rdam.pdtb.relations import PdtbSense
from rdam.rst.ontology.loader import load_ontology_lock
from rdam.sdrt.graph import RelationStructure
from rdam.walton.schemes import SchemeId

SCHEME: Final = "https://steve-allison.github.io/Central_Configs/v6"
EXPECTED_CENTRAL_VERSION: Final = "6.0.0"
CENTRAL_ID_RE: Final = re.compile(r"^(?:(?:ent|clm|fwk|rub)_[0-9a-hjkmnp-tv-z]{8}|sig:[a-z][a-z0-9_]*)$")

CENTRAL_ROOT: Final = Path("../Central_Configs")
OUTPUT: Final = Path("rdam/resources/discourse-concepts.json")
VOCABULARY_OUTPUT: Final = Path("rdam/resources/technique-concepts.json")

PROJECTED_COLLECTIONS: Final[tuple[str, ...]] = (
    "argument_components",
    "argument_schemes",
    "diagnostic_signals",
    "discourse_referent_roles",
    "discourse_relations",
    "discourse_signals",
    "framework_dimensions",
    "framework_stages",
    "frameworks",
    "illocutionary_acts",
    "rhetorical_moves",
    "rubrics",
)
EXTRA_RESOURCE_IDS: Final[tuple[str, ...]] = ("ent_64atmdch",)

type RelationshipKind = Literal["exact", "broader"]

# Explicit native_value -> (v6_id, relationship) bindings verified against
# ../Central_Configs/dist/central.sqlite.
TOULMIN_ROLE_BINDINGS: Final[dict[str, tuple[str, RelationshipKind]]] = {
    "claim": ("fwk_02y25q31", "exact"),
    "grounds": ("fwk_7et9qfsf", "exact"),
    "warrant": ("fwk_c6w20smg", "exact"),
    "backing": ("fwk_fqemdz0y", "exact"),
    "qualifier": ("fwk_wpyhzr2t", "exact"),
    "rebuttal": ("fwk_h3anbxta", "exact"),
}

WALTON_SCHEME_BINDINGS: Final[dict[str, tuple[str, RelationshipKind]]] = {
    "expert_opinion": ("fwk_gzyfyhr4", "exact"),
    "position_to_know": ("fwk_1hat8xt8", "exact"),
    "popular_opinion": ("fwk_p90w1q9y", "exact"),
    "analogy": ("fwk_60kdx4ej", "exact"),
    "example": ("fwk_4c5za7jp", "exact"),
    "sign": ("fwk_wc1k2hg4", "exact"),
    "cause_to_effect": ("fwk_1tn6a34h", "exact"),
    "consequences": ("fwk_vn62htmx", "exact"),
    "practical_reasoning": ("fwk_kajr8ckb", "exact"),
    "verbal_classification": ("fwk_a1dj3v4g", "exact"),
    "slippery_slope": ("fwk_98nmptad", "exact"),
    "ad_hominem": ("fwk_nr4kr99a", "exact"),
}

PDTB3_SENSE_BINDINGS: Final[dict[str, tuple[str, RelationshipKind]]] = {
    "Temporal.Synchronous": ("fwk_dh6tqf41", "exact"),
    "Temporal.Asynchronous.Precedence": ("fwk_fdexzgen", "broader"),
    "Temporal.Asynchronous.Succession": ("fwk_fdexzgen", "broader"),
    "Contingency.Cause.Reason": ("fwk_s828wgsx", "broader"),
    "Contingency.Cause.Result": ("fwk_s828wgsx", "broader"),
    "Contingency.Cause.NegResult": ("fwk_s828wgsx", "broader"),
    "Contingency.Cause+Belief.Reason+Belief": ("fwk_4hv95ded", "broader"),
    "Contingency.Cause+Belief.Result+Belief": ("fwk_4hv95ded", "broader"),
    "Contingency.Cause+SpeechAct.Reason+SpeechAct": ("fwk_4hv95ded", "broader"),
    "Contingency.Cause+SpeechAct.Result+SpeechAct": ("fwk_4hv95ded", "broader"),
    "Contingency.Condition.Arg1-as-cond": ("fwk_amw77j6f", "broader"),
    "Contingency.Condition.Arg2-as-cond": ("fwk_amw77j6f", "broader"),
    "Contingency.Condition+SpeechAct": ("fwk_amw77j6f", "broader"),
    "Contingency.Negative-condition.Arg1-as-negCond": ("fwk_amw77j6f", "broader"),
    "Contingency.Negative-condition.Arg2-as-negCond": ("fwk_amw77j6f", "broader"),
    "Contingency.Negative-condition+SpeechAct": ("fwk_amw77j6f", "broader"),
    "Contingency.Purpose.Arg1-as-goal": ("fwk_fzj6ej96", "broader"),
    "Contingency.Purpose.Arg2-as-goal": ("fwk_fzj6ej96", "broader"),
    "Comparison.Concession.Arg1-as-denier": ("fwk_3t5attrc", "broader"),
    "Comparison.Concession.Arg2-as-denier": ("fwk_3t5attrc", "broader"),
    "Comparison.Concession+SpeechAct.Arg2-as-denier+SpeechAct": ("fwk_3t5attrc", "broader"),
    "Comparison.Contrast": ("fwk_qe15qh3r", "exact"),
    "Comparison.Similarity": ("fwk_1xnzzxdr", "exact"),
    "Expansion.Conjunction": ("fwk_9mr0nya9", "exact"),
    "Expansion.Instantiation.Arg1-as-instance": ("fwk_z0a4wk2v", "broader"),
    "Expansion.Instantiation.Arg2-as-instance": ("fwk_z0a4wk2v", "broader"),
    "Expansion.Level-of-detail.Arg1-as-detail": ("fwk_15w6vhaq", "broader"),
    "Expansion.Level-of-detail.Arg2-as-detail": ("fwk_15w6vhaq", "broader"),
    "Expansion.Manner.Arg1-as-manner": ("fwk_rxqc84x6", "broader"),
    "Expansion.Manner.Arg2-as-manner": ("fwk_rxqc84x6", "broader"),
    "Expansion.Substitution.Arg1-as-subst": ("fwk_nzpcjc86", "broader"),
    "Expansion.Substitution.Arg2-as-subst": ("fwk_nzpcjc86", "broader"),
}

IBIS_BINDINGS: Final[dict[str, tuple[str, RelationshipKind]]] = {
    "issue": ("fwk_xwcd255r", "exact"),
    "position": ("fwk_f7e50knb", "exact"),
    "argument": ("fwk_00t78bjj", "exact"),
    "responds_to": ("fwk_ws0z64ev", "exact"),
    "supports": ("fwk_5fdp90j3", "exact"),
    "objects_to": ("fwk_ba4tpzcp", "exact"),
    "generalizes": ("fwk_x3549hng", "exact"),
    "specializes": ("fwk_tbb7m77c", "exact"),
    "replaces": ("fwk_6vrmbyrf", "exact"),
    "questions": ("fwk_bxs46bzk", "exact"),
    "is_suggested_by": ("fwk_52xy5mmk", "exact"),
}

DUNG_BINDINGS: Final[dict[str, tuple[str, RelationshipKind]]] = {
    "arguments": ("fwk_jzj5925c", "exact"),
    "attacks": ("fwk_vyg79gfy", "exact"),
}

CLASSICAL_RHETORIC_BINDINGS: Final[dict[str, tuple[str, RelationshipKind]]] = {
    "ethos": ("fwk_mqba91f6", "exact"),
    "pathos": ("fwk_pejtvzef", "exact"),
    "logos": ("fwk_snmrbxr3", "exact"),
}

SDRT_STRUCTURAL_BINDINGS: Final[dict[str, tuple[str, RelationshipKind]]] = {
    "coordinating": ("fwk_s1b36g97", "exact"),
    "subordinating": ("fwk_jrrhwqes", "exact"),
}

SDRT_RELATION_BINDINGS: Final[dict[str, tuple[str, RelationshipKind]]] = {
    "narration": ("fwk_0t8z5nqa", "broader"),
    "result": ("fwk_1smby2jd", "exact"),
    "explanation": ("fwk_k9y9yyp5", "exact"),
    "consequence": ("fwk_semb0zhd", "exact"),
    "contrast": ("fwk_j1gctaht", "exact"),
    "elaboration": ("fwk_cc5nhjyb", "exact"),
}

RST_DT_COARSE_BINDINGS: Final[dict[str, tuple[str, RelationshipKind]]] = {
    "temporal": ("fwk_0t8z5nqa", "broader"),
    "cause": ("fwk_1smby2jd", "exact"),
    "explanation": ("fwk_k9y9yyp5", "exact"),
    "condition": ("fwk_semb0zhd", "exact"),
    "comparison": ("fwk_j1gctaht", "broader"),
    "contrast": ("fwk_j1gctaht", "exact"),
    "elaboration": ("fwk_cc5nhjyb", "exact"),
    "summary": ("fwk_gssj2nh9", "exact"),
}

RST_DT_FINE_BINDINGS: Final[dict[str, tuple[str, RelationshipKind]]] = {
    "sequence": ("fwk_0t8z5nqa", "exact"),
    "inverted-sequence": ("fwk_0t8z5nqa", "broader"),
    "temporal-after": ("fwk_0t8z5nqa", "broader"),
    "temporal-before": ("fwk_0t8z5nqa", "exact"),
    "temporal-same-time": ("fwk_r8psfwmh", "exact"),
    "cause": ("fwk_1smby2jd", "broader"),
    "cause-result": ("fwk_1smby2jd", "exact"),
    "consequence": ("fwk_1smby2jd", "broader"),
    "result": ("fwk_1smby2jd", "broader"),
    "evidence": ("fwk_k9y9yyp5", "exact"),
    "explanation-argumentative": ("fwk_k9y9yyp5", "broader"),
    "reason": ("fwk_k9y9yyp5", "broader"),
    "condition": ("fwk_semb0zhd", "exact"),
    "contingency": ("fwk_semb0zhd", "broader"),
    "hypothetical": ("fwk_semb0zhd", "broader"),
    "otherwise": ("fwk_semb0zhd", "broader"),
    "antithesis": ("fwk_j1gctaht", "exact"),
    "comparison": ("fwk_j1gctaht", "broader"),
    "contrast": ("fwk_j1gctaht", "exact"),
    "concession": ("fwk_kz4am3vg", "exact"),
    "example": ("fwk_cw314xew", "exact"),
    "definition": ("fwk_cc5nhjyb", "broader"),
    "elaboration-additional": ("fwk_cc5nhjyb", "broader"),
    "elaboration-general-specific": ("fwk_cc5nhjyb", "broader"),
    "elaboration-object-attribute": ("fwk_cc5nhjyb", "broader"),
    "elaboration-part-whole": ("fwk_cc5nhjyb", "broader"),
    "elaboration-process-step": ("fwk_cc5nhjyb", "broader"),
    "elaboration-set-member": ("fwk_cc5nhjyb", "broader"),
    "restatement": ("fwk_gssj2nh9", "exact"),
    "summary": ("fwk_gssj2nh9", "exact"),
}

GUM_ERST_COARSE_BINDINGS: Final[dict[str, tuple[str, RelationshipKind]]] = {
    "adversative": ("fwk_j1gctaht", "broader"),
    "causal": ("fwk_1smby2jd", "exact"),
    "contingency": ("fwk_semb0zhd", "exact"),
    "elaboration": ("fwk_cc5nhjyb", "exact"),
    "explanation": ("fwk_k9y9yyp5", "exact"),
    "restatement": ("fwk_gssj2nh9", "exact"),
}

GUM_ERST_FINE_BINDINGS: Final[dict[str, tuple[str, RelationshipKind]]] = {
    "joint-sequence": ("fwk_0t8z5nqa", "exact"),
    "causal-cause": ("fwk_1smby2jd", "broader"),
    "causal-result": ("fwk_1smby2jd", "broader"),
    "explanation-evidence": ("fwk_k9y9yyp5", "exact"),
    "explanation-justify": ("fwk_k9y9yyp5", "broader"),
    "contingency-condition": ("fwk_semb0zhd", "exact"),
    "adversative-antithesis": ("fwk_j1gctaht", "exact"),
    "adversative-contrast": ("fwk_j1gctaht", "exact"),
    "adversative-concession": ("fwk_kz4am3vg", "exact"),
    "elaboration-additional": ("fwk_cc5nhjyb", "broader"),
    "elaboration-attribute": ("fwk_cc5nhjyb", "broader"),
    "restatement-partial": ("fwk_gssj2nh9", "broader"),
    "restatement-repetition": ("fwk_gssj2nh9", "broader"),
}

_FRAMEWORK_KINDS: Final[tuple[str, ...]] = (
    "discourse_formalism",
    "argumentation_formalism",
    "story_structure",
    "sales_methodology",
)


def project(central_root: Path = CENTRAL_ROOT) -> dict[str, Any]:
    """Project rhetoric, discourse, rubric, and diagnostic signal resources from central.sqlite."""

    sqlite_path = central_root / "dist" / "central.sqlite"
    if not sqlite_path.is_file():
        raise FileNotFoundError(f"Central_Configs SQLite store not found: {sqlite_path}")

    fwk_kind_placeholders = ", ".join("?" for _ in _FRAMEWORK_KINDS)
    extra_placeholders = ", ".join("?" for _ in EXTRA_RESOURCE_IDS)
    uri = f"file:{sqlite_path.resolve().as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        meta = {
            str(k): str(v)
            for k, v in conn.execute("SELECT key, value FROM authority_meta").fetchall()
        }
        if meta.get("authority_scheme") != SCHEME:
            raise ValueError(
                f"Expected Central_Configs authority_scheme {SCHEME!r}, got {meta.get('authority_scheme')!r}"
            )
        if meta.get("authority_version") != EXPECTED_CENTRAL_VERSION:
            raise ValueError(
                f"Expected Central_Configs version {EXPECTED_CENTRAL_VERSION!r}, got {meta.get('authority_version')!r}"
            )

        all_active_ids = {
            str(row[0])
            for row in conn.execute(
                """
                SELECT id FROM entities WHERE status = 'active'
                UNION ALL
                SELECT id FROM claims WHERE status = 'active'
                UNION ALL
                SELECT id FROM frameworks WHERE status = 'active'
                UNION ALL
                SELECT id FROM framework_elements WHERE status = 'active'
                UNION ALL
                SELECT id FROM craft_constructs WHERE status = 'active'
                UNION ALL
                SELECT id FROM rubrics WHERE status = 'active'
                UNION ALL
                SELECT 'sig:' || slug FROM diagnostic_signals
                """
            ).fetchall()
        }

        rows = conn.execute(
            f"""
            SELECT id, 'frameworks' AS collection_name, pref_label, definition, status, wiki_slug, json(payload_jsonb)
            FROM frameworks
            WHERE framework_kind IN ({fwk_kind_placeholders})
            UNION ALL
            SELECT e.id, 'framework_stages' AS collection_name, e.pref_label, e.definition, e.status, e.wiki_slug, json(e.payload_jsonb)
            FROM framework_elements e
            JOIN frameworks f ON f.id = e.framework_id
            WHERE e.element_kind = 'stage' AND f.framework_kind IN ({fwk_kind_placeholders})
            UNION ALL
            SELECT e.id, 'framework_dimensions' AS collection_name, e.pref_label, e.definition, e.status, e.wiki_slug, json(e.payload_jsonb)
            FROM framework_elements e
            JOIN frameworks f ON f.id = e.framework_id
            WHERE e.element_kind = 'dimension_or_principle' AND f.framework_kind IN ({fwk_kind_placeholders})
            UNION ALL
            SELECT id, 'argument_components' AS collection_name, pref_label, definition, status, wiki_slug, json(payload_jsonb)
            FROM framework_elements WHERE element_kind = 'argument_component'
            UNION ALL
            SELECT id, 'argument_schemes' AS collection_name, pref_label, definition, status, wiki_slug, json(payload_jsonb)
            FROM framework_elements WHERE element_kind = 'argument_scheme'
            UNION ALL
            SELECT id, 'discourse_relations' AS collection_name, pref_label, definition, status, wiki_slug, json(payload_jsonb)
            FROM framework_elements WHERE element_kind = 'discourse_relation'
            UNION ALL
            SELECT id, 'discourse_signals' AS collection_name, pref_label, definition, status, wiki_slug, json(payload_jsonb)
            FROM framework_elements WHERE element_kind = 'discourse_signal'
            UNION ALL
            SELECT id, 'discourse_referent_roles' AS collection_name, pref_label, definition, status, wiki_slug, json(payload_jsonb)
            FROM framework_elements WHERE element_kind = 'discourse_referent_role'
            UNION ALL
            SELECT id, 'illocutionary_acts' AS collection_name, pref_label, definition, status, wiki_slug, json(payload_jsonb)
            FROM framework_elements WHERE element_kind = 'illocutionary_act'
            UNION ALL
            SELECT id, 'rhetorical_moves' AS collection_name, pref_label, definition, status, wiki_slug, json(payload_jsonb)
            FROM framework_elements WHERE element_kind = 'rhetorical_move'
            UNION ALL
            SELECT id, 'rubrics' AS collection_name, pref_label, definition, status, wiki_slug, json(payload_jsonb)
            FROM rubrics
            UNION ALL
            SELECT 'sig:' || slug AS id, 'diagnostic_signals' AS collection_name, pref_label, definition, 'active' AS status, wiki_slug, json(payload_jsonb)
            FROM diagnostic_signals
            UNION ALL
            SELECT id, COALESCE(catalog_kind, node_kind) AS collection_name, pref_label, definition, status, wiki_slug, json(payload_jsonb)
            FROM entities
            WHERE id IN ({extra_placeholders})
            ORDER BY 1
            """,
            (*_FRAMEWORK_KINDS, *_FRAMEWORK_KINDS, *_FRAMEWORK_KINDS, *EXTRA_RESOURCE_IDS),
        ).fetchall()

        raw_crosswalks = conn.execute(
            """
            SELECT src_element_id, src_framework_id, relation, dst_element_id, dst_framework_id, residual_difference
            FROM crosswalk_mappings
            ORDER BY src_element_id, relation, dst_element_id
            """
        ).fetchall()

    concepts: dict[str, dict[str, Any]] = {}
    collections_seen: set[str] = set()
    for raw_id, collection_name, pref_label, definition, status, wiki_slug, payload_json in rows:
        curie = str(raw_id)
        if not CENTRAL_ID_RE.match(curie):
            raise ValueError(f"Invalid Central_Configs v6 identifier: {curie!r}")
        if curie in concepts:
            raise ValueError(f"Duplicate discourse concept identity: {curie!r}")
        if str(status) != "active":
            raise ValueError(f"Projected Central_Configs concept {curie!r} is not active: {status!r}")
        payload = cast(dict[str, Any], json.loads(str(payload_json)))
        raw_facets: object = payload.get("facets")
        facets = [str(item) for item in cast(list[object], raw_facets)] if isinstance(raw_facets, list) else []
        collection = str(collection_name)
        collections_seen.add(collection)
        concepts[curie] = {
            "collection_name": collection,
            "definition": str(definition),
            "facets": facets,
            "id": curie,
            "in_scheme": SCHEME,
            "label": str(pref_label),
            "payload": payload,
            "wiki_slug": str(wiki_slug) if wiki_slug is not None else None,
        }

    if not set(PROJECTED_COLLECTIONS) <= collections_seen:
        missing = sorted(set(PROJECTED_COLLECTIONS) - collections_seen)
        raise ValueError(f"Missing required Central_Configs collections: {missing}")
    for extra_id in EXTRA_RESOURCE_IDS:
        if extra_id not in concepts:
            raise ValueError(f"Missing required Central_Configs resource: {extra_id}")

    crosswalk_mappings = [
        {
            "dst_element_id": str(dst_el),
            "dst_framework_id": str(dst_fwk),
            "relation": str(rel),
            "residual_difference": str(res_diff) if res_diff is not None else None,
            "src_element_id": str(src_el),
            "src_framework_id": str(src_fwk),
        }
        for src_el, src_fwk, rel, dst_el, dst_fwk, res_diff in raw_crosswalks
        if str(src_el) in concepts and str(dst_el) in concepts
    ]

    return validate_discourse_projection(
        {
            "authority": "Central_Configs",
            "central_version": EXPECTED_CENTRAL_VERSION,
            "collections": sorted(collections_seen),
            "concepts": concepts,
            "crosswalk_mappings": crosswalk_mappings,
            "description": (
                "Projected Central_Configs v6.0.0 frameworks, 11-kind framework elements, non-collapsing "
                "ISO 24617-8 DR-Core crosswalks, rubrics, and diagnostic signals."
            ),
            "scheme": SCHEME,
            "source": "../Central_Configs/dist/central.sqlite",
            "source_sha256": sha256(
                json.dumps(
                    {
                        "central_version": EXPECTED_CENTRAL_VERSION,
                        "concepts": concepts,
                        "crosswalk_mappings": crosswalk_mappings,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                ).encode("utf-8")
            ).hexdigest(),
        },
        all_active_ids=all_active_ids,
    )


def validate_discourse_projection(
    projection: dict[str, Any],
    *,
    all_active_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Enforce closed-world referential and acyclic parent checks on a discourse projection."""

    if projection.get("authority") != "Central_Configs":
        raise ValueError("Discourse concepts require Central_Configs authority")
    if projection.get("scheme") != SCHEME:
        raise ValueError(f"Expected scheme {SCHEME!r}, got {projection.get('scheme')!r}")

    raw_concepts = projection.get("concepts")
    if not isinstance(raw_concepts, dict) or not raw_concepts:
        raise ValueError("Discourse projection requires a non-empty concepts mapping")

    concepts = cast(dict[str, dict[str, Any]], raw_concepts)
    for key, concept in concepts.items():
        if concept.get("id") != key or not CENTRAL_ID_RE.match(key):
            raise ValueError(f"Invalid or mismatched discourse concept id: {key!r}")
        if concept.get("in_scheme") != SCHEME:
            raise ValueError(f"Discourse concept {key!r} belongs to a foreign scheme: {concept.get('in_scheme')!r}")

    element_collections = {
        "argument_components",
        "argument_schemes",
        "discourse_referent_roles",
        "discourse_relations",
        "discourse_signals",
        "framework_dimensions",
        "framework_stages",
        "illocutionary_acts",
        "rhetorical_moves",
    }
    for key, concept in concepts.items():
        payload = cast(dict[str, Any], concept.get("payload") or {})
        if concept.get("collection_name") in element_collections:
            parent = payload.get("framework")
            if not isinstance(parent, str) or parent == key or parent not in concepts:
                raise ValueError(f"Unresolved or self-referencing framework on {key!r}: {parent!r}")
            if concepts[parent].get("collection_name") != "frameworks":
                raise ValueError(f"framework on {key!r} must target frameworks, got {parent!r}")
        parent_ref = payload.get("framework")
        if isinstance(parent_ref, str):
            visited: set[str] = set()
            cursor: str | None = parent_ref
            while cursor is not None:
                if cursor == key or cursor in visited:
                    raise ValueError(f"Cyclic parent chain involving {key!r}")
                if cursor not in concepts:
                    raise ValueError(f"Unresolved parent {cursor!r} referenced from {key!r}")
                visited.add(cursor)
                next_payload = cast(dict[str, Any], concepts[cursor].get("payload") or {})
                next_parent = next_payload.get("framework")
                cursor = next_parent if isinstance(next_parent, str) else None

        if all_active_ids is not None:
            for linked in cast(list[object], payload.get("linked_nodes") or []):
                if not isinstance(linked, str) or not CENTRAL_ID_RE.match(linked) or linked not in all_active_ids:
                    raise ValueError(f"Unresolved linked_nodes reference {linked!r} on {key!r}")
            for criterion in cast(list[object], payload.get("criteria") or []):
                if isinstance(criterion, dict):
                    crit_map = cast(dict[str, Any], criterion)
                    for linked in cast(list[object], crit_map.get("linked_concepts") or []):
                        if not isinstance(linked, str) or not CENTRAL_ID_RE.match(linked) or linked not in all_active_ids:
                            raise ValueError(f"Unresolved rubric criterion linked_concepts {linked!r} on {key!r}")

    raw_cw = projection.get("crosswalk_mappings")
    if not isinstance(raw_cw, list):
        raise ValueError("Discourse projection requires a crosswalk_mappings list")
    valid_cw_rels = {"exact_match", "broad_match", "narrow_match", "close_match"}
    for entry in cast(list[object], raw_cw):
        if not isinstance(entry, dict):
            raise ValueError("Each crosswalk_mappings entry must be a mapping")
        cw = cast(dict[str, Any], entry)
        src_el = cw.get("src_element_id")
        dst_el = cw.get("dst_element_id")
        src_fwk = cw.get("src_framework_id")
        dst_fwk = cw.get("dst_framework_id")
        rel = cw.get("relation")
        if (
            not isinstance(src_el, str)
            or not isinstance(dst_el, str)
            or src_el == dst_el
            or src_el not in concepts
            or dst_el not in concepts
        ):
            raise ValueError(f"Invalid crosswalk element endpoints: {src_el!r} -> {dst_el!r}")
        if (
            not isinstance(src_fwk, str)
            or not isinstance(dst_fwk, str)
            or src_fwk == dst_fwk
            or src_fwk not in concepts
            or dst_fwk not in concepts
        ):
            raise ValueError(f"Crosswalk must bridge disjoint projected frameworks: {src_fwk!r} -> {dst_fwk!r}")
        if rel not in valid_cw_rels:
            raise ValueError(f"Unsupported crosswalk relation: {rel!r}")
        if rel == "close_match":
            residual = cw.get("residual_difference")
            if not isinstance(residual, str) or len(residual.strip()) < 15:
                raise ValueError(f"close_match {src_el!r} -> {dst_el!r} requires residual_difference")

    return projection


def _build_lookup_table(
    *,
    bindings: dict[str, tuple[str, RelationshipKind]],
    native_inventory: tuple[str, ...],
    concepts: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    if len(set(native_inventory)) != len(native_inventory):
        raise ValueError("Native inventory contains duplicate values")
    unknown_keys = set(bindings) - set(native_inventory)
    if unknown_keys:
        raise ValueError(f"Lookup bindings name values absent from native inventory: {sorted(unknown_keys)}")

    native_to_curie: dict[str, dict[str, str]] = {}
    curie_to_native: dict[str, list[str]] = {}
    unmapped: list[str] = []

    for value in native_inventory:
        target = bindings.get(value)
        if target is None:
            unmapped.append(value)
            continue
        curie, relationship = target
        if not CENTRAL_ID_RE.match(curie) or curie not in concepts:
            raise ValueError(f"Lookup binding {value!r} -> {curie!r} does not resolve to projected Central_Configs")
        native_to_curie[value] = {
            "curie": curie,
            "label": str(concepts[curie]["label"]),
            "relationship": relationship,
        }
        curie_to_native.setdefault(curie, []).append(value)

    return {
        "curie_to_native": {cid: sorted(vals) for cid, vals in sorted(curie_to_native.items())},
        "declared_inventory": list(native_inventory),
        "native_to_curie": native_to_curie,
        "unmapped_native_values": unmapped,
    }


def project_vocabularies(central_root: Path = CENTRAL_ROOT) -> dict[str, Any]:
    """Project explicit native_value <-> concept_id lookup tables for RDAM's runtime adapters."""

    discourse = project(central_root)
    concepts = cast(dict[str, dict[str, Any]], discourse["concepts"])
    lock = load_ontology_lock()

    toulmin_inventory = ("claim", "grounds", "warrant", "backing", "qualifier", "rebuttal")
    walton_inventory = tuple(item.value for item in SchemeId)
    pdtb_inventory = tuple(item.value for item in PdtbSense)
    ibis_inventory = (
        *(item.value for item in NodeKind),
        *(item.value for item in Relation),
    )
    dung_inventory = tuple(DungInput.model_fields)
    sdrt_structural_inventory = tuple(item.value for item in RelationStructure)
    classical_rhetoric_inventory = ("ethos", "pathos", "logos")

    gum_coarse_inventory = tuple(dict.fromkeys(entry.label.casefold() for entry in lock.dmrst_gum_model_27.values()))
    gum_fine_inventory = tuple(lock.gum_fine_to_coarse)
    rst_dt_coarse_inventory = tuple(item.casefold() for item in lock.coarse_concepts)
    rst_dt_fine_inventory = tuple(
        key for key in lock.rst_dt_fine_to_coarse if key != "textualorganization"
    )

    native_frameworks = {
        "classical_rhetoric": _build_lookup_table(
            bindings=CLASSICAL_RHETORIC_BINDINGS,
            native_inventory=classical_rhetoric_inventory,
            concepts=concepts,
        ),
        "dung": _build_lookup_table(
            bindings=DUNG_BINDINGS,
            native_inventory=dung_inventory,
            concepts=concepts,
        ),
        "ibis": _build_lookup_table(
            bindings=IBIS_BINDINGS,
            native_inventory=ibis_inventory,
            concepts=concepts,
        ),
        "pdtb": _build_lookup_table(
            bindings=PDTB3_SENSE_BINDINGS,
            native_inventory=pdtb_inventory,
            concepts=concepts,
        ),
        "sdrt": _build_lookup_table(
            bindings=SDRT_STRUCTURAL_BINDINGS,
            native_inventory=sdrt_structural_inventory,
            concepts=concepts,
        ),
        "toulmin": _build_lookup_table(
            bindings=TOULMIN_ROLE_BINDINGS,
            native_inventory=toulmin_inventory,
            concepts=concepts,
        ),
        "walton": _build_lookup_table(
            bindings=WALTON_SCHEME_BINDINGS,
            native_inventory=walton_inventory,
            concepts=concepts,
        ),
    }

    observed_vocabularies: dict[str, dict[str, Any]] = {
        "gum_erst_groups": {
            "matching": "case_insensitive_label",
            **_build_lookup_table(
                bindings=GUM_ERST_COARSE_BINDINGS,
                native_inventory=gum_coarse_inventory,
                concepts=concepts,
            ),
        },
        "gum_erst_relations": {
            "matching": "case_insensitive_label",
            **_build_lookup_table(
                bindings=GUM_ERST_FINE_BINDINGS,
                native_inventory=gum_fine_inventory,
                concepts=concepts,
            ),
        },
        "pdtb3_senses": {
            "matching": "exact_key",
            **_build_lookup_table(
                bindings=PDTB3_SENSE_BINDINGS,
                native_inventory=pdtb_inventory,
                concepts=concepts,
            ),
        },
        "rst_dt_coarse": {
            "matching": "rst_dt_coarse_group",
            **_build_lookup_table(
                bindings=RST_DT_COARSE_BINDINGS,
                native_inventory=rst_dt_coarse_inventory,
                concepts=concepts,
            ),
        },
        "rst_dt_relations": {
            "matching": "rst_dt_corpus_label",
            **_build_lookup_table(
                bindings=RST_DT_FINE_BINDINGS,
                native_inventory=rst_dt_fine_inventory,
                concepts=concepts,
            ),
        },
        "sdrt_relations": {
            "matching": "case_insensitive_label",
            **_build_lookup_table(
                bindings=SDRT_RELATION_BINDINGS,
                native_inventory=tuple(SDRT_RELATION_BINDINGS),
                concepts=concepts,
            ),
        },
        "walton_profile": {
            "curie_to_native": {},
            "declared_inventory": [],
            "matching": "walton_native_profile",
            "native_to_curie": {},
            "unmapped_native_values": [],
        },
    }

    return {
        "authority": "Central_Configs",
        "central_version": EXPECTED_CENTRAL_VERSION,
        "concepts": {
            cid: {
                "collection_name": entry["collection_name"],
                "id": cid,
                "in_scheme": SCHEME,
                "label": entry["label"],
            }
            for cid, entry in sorted(concepts.items())
        },
        "native_frameworks": native_frameworks,
        "observed_vocabularies": observed_vocabularies,
        "scheme": SCHEME,
        "source": str(discourse["source"]),
        "source_sha256": str(discourse["source_sha256"]),
    }


def render(projection: dict[str, Any]) -> str:
    return json.dumps(projection, sort_keys=True, ensure_ascii=False, indent=2) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--central-root", type=Path, default=CENTRAL_ROOT)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--vocabulary-output", type=Path, default=VOCABULARY_OUTPUT)
    parser.add_argument("--check", action="store_true", help="fail if committed projections differ")
    args = parser.parse_args()

    for output, projection in (
        (args.output, project(args.central_root)),
        (args.vocabulary_output, project_vocabularies(args.central_root)),
    ):
        expected = render(projection)
        if args.check:
            if not output.is_file() or output.read_text(encoding="utf-8") != expected:
                print(f"Discourse concept projection is stale: {output}")
                return 1
            print(f"Projection matches Central_Configs v6.0.0: {output}")
        else:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(expected, encoding="utf-8")
            print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
