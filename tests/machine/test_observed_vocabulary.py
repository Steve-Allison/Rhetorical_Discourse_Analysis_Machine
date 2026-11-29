"""Observed terms resolve via explicit v6.0.0 lookup tables and preserve unmapped labels."""

import pytest

from rdam.ontology import (
    ObservedVocabularyAlignment,
    lookup_curie_for_native,
    lookup_native_for_curie,
    observed_vocabulary_alignment,
    walton_profile_alignment,
)
from rdam.pdtb.relations import PdtbSense
from rdam.rst.contracts.enums import RelationSchemeEnum
from rdam.rst.ontology import OntologyAdapter, load_ontology_lock
from rdam.walton.schemes import SCHEMES


def test_pdtb_senses_resolve_via_explicit_lookup_table() -> None:
    native = tuple(item.value for item in PdtbSense)
    alignment = observed_vocabulary_alignment("pdtb3_senses", native)
    mapped = {item.native_value: item for item in alignment.mappings}
    unmapped = {item.native_value for item in alignment.unmapped}
    assert set(mapped).isdisjoint(unmapped)
    assert set(mapped) | unmapped == set(native)
    assert mapped["Contingency.Cause.Result"].concept_id == "fwk_s828wgsx"
    assert mapped["Comparison.Contrast"].concept_id == "fwk_qe15qh3r"
    direct = lookup_curie_for_native("pdtb3_senses", "Comparison.Contrast")
    assert direct is not None and direct.concept_id == "fwk_qe15qh3r"
    assert "Comparison.Contrast" in lookup_native_for_curie("pdtb3_senses", "fwk_qe15qh3r")


def test_sdrt_preserves_unknown_labels_without_guessing_synonyms() -> None:
    alignment = observed_vocabulary_alignment(
        "sdrt_relations",
        ("Narration", "narration", "Result", "Consequence", "cause", " Narration", "Narration"),
    )
    assert tuple(item.native_value for item in alignment.mappings) == (
        "Narration",
        "narration",
        "Result",
        "Consequence",
    )
    assert alignment.mappings[0].concept_id == alignment.mappings[1].concept_id == "fwk_0t8z5nqa"
    assert alignment.mappings[2].concept_id == "fwk_1smby2jd"
    assert alignment.mappings[3].concept_id == "fwk_semb0zhd"
    assert tuple(item.native_value for item in alignment.unmapped) == ("cause", " Narration")
    assert ObservedVocabularyAlignment.model_validate_json(alignment.model_dump_json()) == alignment


def test_gum_fine_inventory_accounts_for_mapped_and_corpus_specific_labels() -> None:
    native = tuple(load_ontology_lock().gum_fine_to_coarse)
    alignment = observed_vocabulary_alignment("gum_erst_relations", native)
    mapped = {item.native_value: item.concept_id for item in alignment.mappings}
    unmapped = {item.native_value for item in alignment.unmapped}
    assert set(mapped).isdisjoint(unmapped)
    assert set(mapped) | unmapped == set(native)
    assert mapped["causal-cause"] == "fwk_1smby2jd"
    assert mapped["adversative-concession"] == "fwk_kz4am3vg"
    assert mapped["adversative-contrast"] == "fwk_j1gctaht"
    assert "attribution-positive" in unmapped


def test_rst_dt_labels_and_negative_attribution_resolve_via_lookup_table() -> None:
    raw = ("cause", "result", "consequence-n-e", "consequence-s", "attribution-n", "attribution")
    alignment = OntologyAdapter.central_alignment(raw, RelationSchemeEnum.RST_DT_FINE)
    mapped = {item.native_value: item.concept_id for item in alignment.mappings}
    unmapped = {item.native_value for item in alignment.unmapped}
    assert mapped == {
        "cause": "fwk_1smby2jd",
        "result": "fwk_1smby2jd",
        "consequence-n-e": "fwk_1smby2jd",
        "consequence-s": "fwk_1smby2jd",
    }
    assert unmapped == {"attribution-n", "attribution"}


def test_coarse_crosswalks_account_for_each_trained_corpus_inventory() -> None:
    lock = load_ontology_lock()
    for raw, scheme in (
        (tuple(lock.coarse_concepts), RelationSchemeEnum.RST_DT_COARSE_18),
        (tuple(item.label for item in lock.dmrst_gum_model_27.values()), RelationSchemeEnum.GUM_ERST_COARSE),
    ):
        alignment = OntologyAdapter.central_alignment(raw, scheme)
        accounted = {item.native_value for item in alignment.mappings} | {
            item.native_value for item in alignment.unmapped
        }
        assert accounted == set(raw)
        assert alignment.mappings


def test_walton_accounts_for_every_native_slot_without_inventing_equivalence() -> None:
    alignment = walton_profile_alignment(tuple(SCHEMES))
    expected = {
        key
        for scheme_id, scheme in SCHEMES.items()
        for key in (
            *(f"{scheme_id}/premise/{role}" for role in scheme.premise_roles),
            *(f"{scheme_id}/question/{index}" for index in range(len(scheme.critical_questions))),
        )
    }
    mapped = {item.native_value: item for item in alignment.mappings}
    unmapped = {item.native_value for item in alignment.unmapped}
    assert set(mapped).isdisjoint(unmapped)
    assert set(mapped) | unmapped == expected
    assert "expert_opinion/premise/source" in unmapped
    assert "sign/premise/indicated" in unmapped
    assert "cause_to_effect/premise/cause" in unmapped
    assert mapped["expert_opinion/question/3"].concept_id == "fwk_gzyfyhr4"
    assert mapped["analogy/question/0"].concept_id == "fwk_60kdx4ej"
    assert mapped["analogy/question/0"].relationship == "broader"
    assert mapped["cause_to_effect/question/0"].concept_id == "fwk_1tn6a34h"
    assert mapped["cause_to_effect/question/3"].concept_id == "fwk_gf4y7d7b"
    assert mapped["example/question/4"].concept_id == "fwk_4c5za7jp"
    assert mapped["position_to_know/question/0"].concept_id == "fwk_1hat8xt8"
    assert mapped["slippery_slope/question/0"].concept_id == "fwk_98nmptad"
    assert all(item.reason == "equivalence_not_established" and item.explanation for item in alignment.unmapped)
    assert alignment.consumer_profile_identity is not None
    assert ObservedVocabularyAlignment.model_validate_json(alignment.model_dump_json()) == alignment


def test_walton_observed_profile_excludes_unused_schemes() -> None:
    alignment = walton_profile_alignment(("expert_opinion",))
    assert all(value.startswith("expert_opinion/") for value in alignment.native_values)
    assert not walton_profile_alignment(()).native_values


def test_walton_non_equivalence_explanation_cannot_be_replaced_or_removed() -> None:
    alignment = walton_profile_alignment(("cause_to_effect",))
    assert any(item.native_value == "cause_to_effect/premise/cause" for item in alignment.unmapped)
    for explanation in (None, "This premise slot has an exact canonical equivalent."):
        payload = alignment.model_dump()
        payload["unmapped"][0]["explanation"] = explanation
        with pytest.raises(ValueError):
            ObservedVocabularyAlignment.model_validate(payload)


@pytest.mark.parametrize("mutation", ("missing", "invented", "source", "duplicate"))
def test_observed_resolution_rejects_forgery(mutation: str) -> None:
    alignment = observed_vocabulary_alignment("sdrt_relations", ("Narration", "unknown"))
    payload = alignment.model_dump()
    match mutation:
        case "missing":
            payload["unmapped"] = ()
        case "invented":
            payload["mappings"][0]["concept_id"] = "fwk_99999999"
        case "source":
            payload["source"] = "invented"
        case "duplicate":
            payload["native_values"] = ("Narration", "Narration", "unknown")
        case _:
            raise ValueError(f"Unknown mutation: {mutation}")
    with pytest.raises(ValueError):
        ObservedVocabularyAlignment.model_validate(payload)
