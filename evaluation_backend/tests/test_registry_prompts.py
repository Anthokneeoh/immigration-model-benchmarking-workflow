import pytest
from app.core.errors import NotFoundError
from app.core.registry import ModelConfig, MODELS, get_model, list_models
from app.core.workflows import WORKFLOWS, load_prompt


def test_registry_has_curated_candidate_keys_and_provider_resolution():
    assert get_model("gemma-4-31b").provider == "openrouter"
    assert get_model("minimax-m2-1").provider == "novita"
    assert {m.provider for m in list_models()} == {"openrouter","novita"}


def test_unknown_and_disabled_models_are_rejected(monkeypatch):
    with pytest.raises(NotFoundError): get_model("provider/arbitrary-model")
    monkeypatch.setitem(MODELS, "disabled-test", ModelConfig("disabled-test","Disabled","openrouter","vendor/model",enabled=False))
    with pytest.raises(NotFoundError): get_model("disabled-test")


def test_each_workflow_maps_to_versioned_prompt():
    for key in WORKFLOWS:
        body, version = load_prompt(key)
        assert version == WORKFLOWS[key].prompt_version == "v2" and len(body) > 100
        assert "JSON object" in body
        assert "`established_facts` and `inferences` (arrays of evidence objects)" in body
        assert "`observed`, `inference`, or `unknown`" in body
        assert "`high`, `medium`, `low`, or `unknown`" in body


def test_case_intake_prompt_requires_single_focused_question_and_json_only():
    body, _ = load_prompt("case_intake")
    assert "Ask only one focused next question" in body
    assert "Return exactly one JSON object and no other text" in body


def test_workflow_result_requires_full_strict_contract():
    from pydantic import ValidationError
    from app.schemas import WorkflowResult

    complete = {"summary":"Synthetic", "established_facts":[], "inferences":[], "missing_information":[],
        "contradictions":[], "risks_or_limitations":[], "recommended_actions":[], "human_review_questions":[],
        "next_question":None, "uncertainty_notes":[]}
    assert WorkflowResult.model_validate(complete).next_question is None
    with pytest.raises(ValidationError):
        WorkflowResult.model_validate({k:v for k,v in complete.items() if k != "uncertainty_notes"})
    with pytest.raises(ValidationError):
        WorkflowResult.model_validate({**complete, "established_facts":["not an evidence object"]})
    with pytest.raises(ValidationError):
        WorkflowResult.model_validate({**complete, "inferences":[{"fact":"x", "kind":"speculation"}]})
    with pytest.raises(ValidationError):
        WorkflowResult.model_validate({**complete, "extra_field":"unexpected"})


def test_unknown_prompt_version_is_rejected():
    with pytest.raises(NotFoundError): load_prompt("case_intake", "v999")


def test_knowledge_manifest_remains_empty_and_loads_no_reference():
    import json
    from pathlib import Path
    from app.services.knowledge import load_references

    manifest_path = Path(__file__).parents[1] / "app" / "knowledge" / "manifest.json"
    assert json.loads(manifest_path.read_text())["sources"] == []
    assert load_references("case_intake") == ([], "none")
