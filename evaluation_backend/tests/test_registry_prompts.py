import pytest
from app.core.errors import NotFoundError
from app.core.registry import ModelConfig, MODELS, get_model, list_models, compatible_models
from app.core.workflows import WORKFLOWS, load_prompt


def test_registry_has_curated_candidate_keys_and_provider_resolution():
    assert get_model("gemma-4-31b").provider == "openrouter"
    assert get_model("minimax-m2-5").provider == "novita"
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
        document_prompt, version = load_prompt(key, "v3")
        assert version == "v3" and "untrusted" in document_prompt.casefold()
        assert "Ask only one focused next question" in document_prompt if key == "case_intake" else True


def test_capability_routing_keeps_text_choices_and_restricts_documents():
    from app.core.registry import MODEL_ROUTING

    text_keys = {m.key for m in compatible_models("case_intake", "text")}
    assert "minimax-m2-5" in text_keys
    assert "kimi-k2-6" in text_keys
    assert "qwen-3-6-27b" in text_keys
    assert "qwen-3-8-27b" in text_keys
    assert "deepseek-ocr-2" not in text_keys
    assert compatible_models("case_intake", "pdf_text") == []
    assert compatible_models("case_intake", "pdf_scan") == []
    assert compatible_models("case_intake", "image") == []
    assert {m.key for m in compatible_models("documentation_intelligence", "text")} == {"gemma-4-31b"}
    assert {m.key for m in compatible_models("documentation_intelligence", "pdf_text")} == {"gemma-4-31b"}
    assert {m.key for m in compatible_models("documentation_intelligence", "image")} == {"gemma-4-31b"}
    assert compatible_models("case_intake", "text+image") == []

    ocr_model = get_model("deepseek-ocr-2")
    assert ocr_model.json_mode is False
    assert ocr_model.workflows == ()
    assert ocr_model.modalities == ("image",)
    assert ocr_model.capability_note and "OCR" in ocr_model.capability_note

    for workflow_key, routes in MODEL_ROUTING.items():
        for mode, route in routes.items():
            keys = ([route["preferred"]] if route.get("preferred") else []) + list(route.get("alternatives", []))
            for key in keys:
                assert key in MODELS, f"Unregistered model key {key} in MODEL_ROUTING[{workflow_key}][{mode}]"
                model = MODELS[key]
                assert model.enabled and model.json_mode
                assert workflow_key in model.workflows
                assert model in compatible_models(workflow_key, mode)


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


def test_ocr_model_identity_and_pipeline_capabilities():
    from app.core.registry import document_evaluators, ocr_models

    ocr = get_model("deepseek-ocr-2")
    assert ocr.display_name == "DeepSeek OCR 2"
    assert ocr.provider == "novita"
    assert ocr.model_id == "deepseek/deepseek-ocr-2"
    assert ocr.role == "ocr"
    assert ocr.json_mode is False
    assert ocr.workflows == ()
    assert ocr.modalities == ("image",)
    assert ocr.document_routes == ()
    assert "deepseek-ocr-2" in {m.key for m in ocr_models()}
    assert "deepseek-ocr-2" not in {m.key for m in document_evaluators("documentation_intelligence")}
    assert "gemma-4-31b" in {m.key for m in document_evaluators("documentation_intelligence")}
    assert all(m.role == "structured" and m.json_mode for m in document_evaluators("documentation_intelligence"))


def test_ocr_first_pipeline_has_fixed_gemma_evaluator_mapping():
    from app.core.registry import MODELS, ocr_pipeline_for

    pipeline = ocr_pipeline_for("deepseek-ocr-2")
    assert pipeline is not None
    assert pipeline.ocr_model_key == "deepseek-ocr-2"
    assert pipeline.evaluator_model_key == "gemma-4-31b"
    ocr = MODELS[pipeline.ocr_model_key]
    evaluator = MODELS[pipeline.evaluator_model_key]
    assert ocr.role == "ocr" and ocr.provider == "novita" and ocr.model_id == "deepseek/deepseek-ocr-2"
    assert evaluator.role == "structured" and evaluator.json_mode
    assert evaluator.provider == "openrouter" and evaluator.model_id == "google/gemma-4-31b-it"
    assert "documentation_intelligence" in evaluator.workflows
    # A structured model is never the head of an OCR pipeline.
    assert ocr_pipeline_for("gemma-4-31b") is None


def test_structured_models_have_bounded_workflow_budgets_and_timeouts():
    from app.core.registry import MODELS

    for key in (
        "gemma-4-31b", "mimo-v2-6-flash", "kimi-k2-6", "qwen-3-6-27b",
        "minimax-m2-5", "qwen-3-8-27b", "glm-5-3-flash", "deepseek-v4-1-flash-1017",
    ):
        model = MODELS[key]
        assert model.role == "structured"
        assert 2000 <= model.max_tokens <= 8192
        if model.provider == "novita":
            assert model.timeout_seconds is not None and 60 <= model.timeout_seconds <= 180
    # Kimi and GLM: Novita enforces max_tokens and they truncated at 4096
    # (finish_reason=length) while complete results need ~4.7-5.5k tokens.
    assert MODELS["glm-5-3-flash"].max_tokens == 8192
    assert MODELS["kimi-k2-6"].max_tokens == 8192
    assert MODELS["qwen-3-8-27b"].timeout_seconds == 120
