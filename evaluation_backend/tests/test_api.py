import pytest
from app.core.registry import MODELS
from app.core.errors import ProviderTimeout


def test_health_readiness_and_auth(test_context, auth_headers):
    client, *_ = test_context
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/health").json()["status"] == "ok"
    readiness = client.get("/api/v1/ready")
    assert readiness.status_code == 503 and readiness.json()["status"] == "not_ready"
    assert "test-token" not in readiness.text and "postgresql://" not in readiness.text
    assert client.get("/api/v1/models").status_code == 401
    assert client.get("/api/v1/models", headers={"Authorization":"Basic dGVzdA=="}).status_code == 401
    assert client.get("/api/v1/models", headers={"Authorization":"Bearer wrong-token"}).status_code == 401
    assert client.get("/api/v1/models", headers=auth_headers).status_code == 200
    capabilities = client.get("/api/v1/capabilities", headers=auth_headers).json()
    assert "gemma-4-31b" in capabilities["routes"]["documentation_intelligence"]["pdf_text"]
    assert "minimax-m2-5" not in capabilities["routes"]["documentation_intelligence"]["image"]


def test_openapi_documents_bearer_auth_on_all_protected_routes(test_context):
    client, *_ = test_context
    spec = client.get("/openapi.json").json()
    scheme = spec["components"]["securitySchemes"]["BearerAuth"]
    assert scheme["type"] == "http" and scheme["scheme"] == "bearer"
    protected = {
        ("get", "/api/v1/workflows"), ("get", "/api/v1/models"), ("get", "/api/v1/scenarios"),
        ("post", "/api/v1/executions"), ("get", "/api/v1/executions/{execution_id}"),
        ("post", "/api/v1/executions/{execution_id}/feedback"),
        ("get", "/api/v1/executions/{execution_id}/feedback"),
    }
    for method, path in protected:
        assert {"BearerAuth": []} in spec["paths"][path][method]["security"]


def test_missing_configured_api_token_returns_generic_unauthorized():
    from fastapi.testclient import TestClient
    from app.core.config import Settings
    from app.main import create_app
    from app.services.persistence import MemoryRepository

    settings = Settings(_env_file=None, environment="test", api_token=None)
    client = TestClient(create_app(settings, MemoryRepository(), {"openrouter":object(), "novita":object()}))
    response = client.get("/api/v1/models", headers={"Authorization":"Bearer submitted-token"})
    assert response.status_code == 401
    assert "configured" not in response.text and "submitted-token" not in response.text


def test_unknown_model_and_workflow_rejected(test_context, auth_headers):
    client, *_ = test_context
    body = {"workflow_key":"case_intake","model_key":"fake-provider/model","scenario_input":"Synthetic example"}
    assert client.post("/api/v1/executions",json=body,headers=auth_headers).status_code == 404
    body["model_key"] = "gemma-4-31b"; body["workflow_key"] = "unknown"
    assert client.post("/api/v1/executions",json=body,headers=auth_headers).status_code == 404


def test_success_returns_validated_result_and_persists_execution(test_context, auth_headers):
    client, repo, openrouter, _ = test_context
    body = {"workflow_key":"documentation_intelligence","model_key":"gemma-4-31b","scenario_id":"synthetic-1","scenario_input":"Synthetic, anonymized scenario"}
    response = client.post("/api/v1/executions",json=body,headers=auth_headers)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "succeeded" and data["result"]["summary"] == "Review required"
    assert data["provider"] == "openrouter" and data["prompt_version"] == "v2"
    assert data["pipeline"] == "direct"
    assert len(data["stages"]) == 1
    assert data["stages"][0]["stage_role"] == "structured_evaluation"
    assert data["stages"][0]["model_id"] == MODELS["gemma-4-31b"].model_id
    assert data["stages"][0]["status"] == "succeeded"
    assert data["execution_id"] in repo.executions
    assert repo.executions[data["execution_id"]].prompt_version == data["prompt_version"]
    assert repo.executions[data["execution_id"]].stages[0].stage_role == "structured_evaluation"
    assert openrouter.calls[0]["model_id"] == MODELS["gemma-4-31b"].model_id


def test_model_key_selects_novita_adapter_without_client_provider(test_context, auth_headers):
    client, _, _, novita = test_context
    payload = {"workflow_key":"case_intake","model_key":"minimax-m2-5","scenario_input":"Synthetic case"}
    data = client.post("/api/v1/executions",json=payload,headers=auth_headers).json()
    assert data["status"] == "succeeded" and data["provider"] == "novita"
    assert novita.calls[0]["model_id"] == MODELS["minimax-m2-5"].model_id


def test_image_input_rejects_incompatible_text_model_without_substitution(test_context, auth_headers, monkeypatch):
    from app.services import execution as service_module
    from app.services.uploads import Attachment
    client, repo, openrouter, _ = test_context
    manager = client.app.state.upload_manager
    session = "a" * 48
    ref = "opaque-image-reference-12345678901234567890"
    manager.attachments[ref] = Attachment(ref, session, "immigration-workbench/id", "asset-id", "image", "scan.png", "image/png", 10, 9999999999)
    monkeypatch.setattr(service_module, "process_documents", lambda *_: ([{"type":"text","text":"Synthetic image input"},{"type":"image_url","image_url":{"url":"data:image/png;base64,AA=="}}], "image"))
    payload = {"workflow_key":"documentation_intelligence","model_key":"minimax-m2-5","scenario_input":"Extract visible fields","attachment_refs":[ref],"session_id":session}
    response = client.post("/api/v1/executions",json=payload,headers=auth_headers)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_document_input"
    assert "Gemma 4 31B" in response.json()["detail"]["message"]
    assert openrouter.calls == []
    assert repo.executions == {}


def test_selected_structured_model_is_called_without_substitution(test_context, auth_headers):
    client, repo, openrouter, novita = test_context
    payload = {"workflow_key":"case_intake","model_key":"mimo-v2-6-flash","scenario_input":"Synthetic text"}
    response = client.post("/api/v1/executions",json=payload,headers=auth_headers)
    data = response.json()
    assert response.status_code == 200 and data["status"] == "succeeded"
    assert data["model_key"] == "mimo-v2-6-flash" and data["provider"] == "openrouter"
    assert openrouter.calls[-1]["model_id"] == MODELS["mimo-v2-6-flash"].model_id
    assert novita.calls == []
    assert repo.executions[data["execution_id"]].model_key == "mimo-v2-6-flash"


def test_malformed_and_incomplete_output_fail_not_success(test_context, auth_headers):
    client, _, openrouter, _ = test_context
    openrouter.output = "not json"
    payload = {"workflow_key":"case_intake","model_key":"gemma-4-31b","scenario_input":"Anonymized intake"}
    data = client.post("/api/v1/executions",json=payload,headers=auth_headers).json()
    assert data["status"] == "failed" and data["error"]["code"] == "invalid_model_output"
    assert data["error"]["failure_reason"] == "invalid_json"


def test_schema_invalid_json_is_distinguished_and_logged_safely(test_context, auth_headers, caplog):
    client, repo, openrouter, _ = test_context
    openrouter.output = '{"summary":"safe","established_facts":["schema-private-marker"]}'
    payload = {"workflow_key":"case_intake","model_key":"gemma-4-31b","scenario_input":"Synthetic"}
    response = client.post("/api/v1/executions",json=payload,headers=auth_headers)
    data = response.json()
    stored = repo.executions[data["execution_id"]]
    assert response.status_code == 200
    assert data["status"] == "failed" and data["error"]["failure_reason"] == "schema_validation"
    assert stored.error.failure_reason == "schema_validation"
    assert "schema-private-marker" not in caplog.text
    assert "workflow=case_intake" in caplog.text and "prompt_version=v2" in caplog.text
    assert "response_length=" in caplog.text and "established_facts" in caplog.text


def test_schema_validation_returns_sanitized_field_diagnostics(test_context, auth_headers):
    client, _, _, novita = test_context
    # Representative MiniMax-style deviation: an inference item omits the required
    # `kind` and reports a `confidence` value outside the allowed enum.
    novita.output = (
        '{"summary":"Synthetic","established_facts":[]'
        ',"inferences":[{"fact":"may be incomplete","confidence":"HIGH"}]'
        ',"missing_information":[],"contradictions":[]'
        ',"risks_or_limitations":[],"recommended_actions":[]'
        ',"human_review_questions":[],"next_question":null,"uncertainty_notes":[]}'
    )
    response = client.post(
        "/api/v1/executions",
        json={"workflow_key": "case_intelligence", "model_key": "minimax-m2-5", "scenario_input": "Synthetic"},
        headers=auth_headers,
    )
    data = response.json()
    assert response.status_code == 200 and data["status"] == "failed"
    assert data["error"]["failure_reason"] == "schema_validation"
    diagnostics = data["error"]["diagnostics"]
    assert diagnostics
    fields = {item["field"] for item in diagnostics}
    assert "inferences.0.kind" in fields
    assert "inferences.0.confidence" in fields
    assert all("issue" in item and item["issue"] for item in diagnostics)
    # Raw model output never leaks into the returned diagnostics.
    assert "may be incomplete" not in response.text


def test_schema_validation_accepts_a_conformant_minimax_response(test_context, auth_headers):
    client, _, _, novita = test_context
    novita.output = (
        '{"summary":"Synthetic review","established_facts":[{"fact":"stated","kind":"observed"}]'
        ',"inferences":[{"fact":"inferred","kind":"inference"}]'
        ',"missing_information":["a"],"contradictions":[]'
        ',"risks_or_limitations":[],"recommended_actions":["verify"]'
        ',"human_review_questions":[],"next_question":null,"uncertainty_notes":[]}'
    )
    data = client.post(
        "/api/v1/executions",
        json={"workflow_key": "case_intelligence", "model_key": "minimax-m2-5", "scenario_input": "Synthetic"},
        headers=auth_headers,
    ).json()
    assert data["status"] == "succeeded"
    assert data["model_key"] == "minimax-m2-5"
    assert data["result"]["inferences"][0]["kind"] == "inference"


def test_mimo_style_objects_in_string_lists_fail_with_sanitized_diagnostics(test_context, auth_headers):
    """MiMo (OpenRouter) regression: reasoning models emit objects where the
    contract requires plain strings. The failure must stay a schema_validation
    with field-path diagnostics, never a coerced or hidden success."""
    client, _, openrouter, _ = test_context
    openrouter.output = (
        '{"summary":"Synthetic","established_facts":[{"fact":"stated","kind":"observed"}]'
        ',"inferences":[],"missing_information":[{"item":"passport expiry"}]'
        ',"contradictions":[],"risks_or_limitations":[]'
        ',"recommended_actions":[],"human_review_questions":[{"question":"confirm status"}]'
        ',"next_question":null,"uncertainty_notes":[]}'
    )
    response = client.post(
        "/api/v1/executions",
        json={"workflow_key": "case_intelligence", "model_key": "mimo-v2-6-flash", "scenario_input": "Synthetic"},
        headers=auth_headers,
    )
    data = response.json()
    assert response.status_code == 200 and data["status"] == "failed"
    assert data["error"]["failure_reason"] == "schema_validation"
    fields = {item["field"] for item in data["error"]["diagnostics"]}
    assert "missing_information.0" in fields
    assert "human_review_questions.0" in fields
    # Raw output never leaks into the sanitized diagnostics.
    assert "confirm status" not in response.text

    # The corrected (plain-string) representation of the same content is accepted.
    openrouter.output = (
        '{"summary":"Synthetic","established_facts":[{"fact":"stated","kind":"observed"}]'
        ',"inferences":[],"missing_information":["passport expiry"]'
        ',"contradictions":[],"risks_or_limitations":[]'
        ',"recommended_actions":[],"human_review_questions":["confirm current status"]'
        ',"next_question":null,"uncertainty_notes":[]}'
    )
    ok = client.post(
        "/api/v1/executions",
        json={"workflow_key": "case_intelligence", "model_key": "mimo-v2-6-flash", "scenario_input": "Synthetic"},
        headers=auth_headers,
    ).json()
    assert ok["status"] == "succeeded"
    assert ok["result"]["human_review_questions"] == ["confirm current status"]


def test_incomplete_generation_has_distinct_persisted_reason(test_context, auth_headers):
    client, repo, openrouter, _ = test_context
    openrouter.finish_reason = "length"
    payload = {"workflow_key":"case_intake","model_key":"gemma-4-31b","scenario_input":"Synthetic"}
    response = client.post("/api/v1/executions",json=payload,headers=auth_headers)
    data = response.json()
    stored = repo.executions[data["execution_id"]]
    assert response.status_code == 200 and data["status"] == "failed"
    assert data["error"]["failure_reason"] == stored.error.failure_reason == "incomplete_generation"
    assert stored.input_tokens == 10 and stored.output_tokens == 20


def test_empty_content_is_distinguished(test_context, auth_headers):
    client, _, openrouter, _ = test_context
    openrouter.output = ""
    payload = {"workflow_key":"case_intake","model_key":"gemma-4-31b","scenario_input":"Synthetic"}
    data = client.post("/api/v1/executions",json=payload,headers=auth_headers).json()
    assert data["status"] == "failed" and data["error"]["failure_reason"] == "empty_content"


def test_provider_refusal_is_distinguished_without_logging_refusal_text(test_context, auth_headers, caplog):
    client, _, openrouter, _ = test_context
    openrouter.refusal = "private refusal details marker"
    payload = {"workflow_key":"case_intake","model_key":"gemma-4-31b","scenario_input":"Synthetic"}
    data = client.post("/api/v1/executions",json=payload,headers=auth_headers).json()
    assert data["status"] == "failed" and data["error"]["failure_reason"] == "provider_refusal"
    assert "private refusal details marker" not in caplog.text and "private refusal details marker" not in str(data)


@pytest.mark.asyncio
async def test_openrouter_adapter_exposes_refusal_without_external_request(monkeypatch):
    from types import SimpleNamespace
    from app.providers.openrouter import OpenRouterAdapter

    adapter = OpenRouterAdapter("fake-key", timeout=1, retries=0)
    async def mocked_create(**kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content="", refusal="mock refusal detail"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=4, completion_tokens=0))
    monkeypatch.setattr(adapter.client.chat.completions, "create", mocked_create)
    reply = await adapter.complete(model_id="mock/model", system_prompt="synthetic", user_content="synthetic",
        max_tokens=10, temperature=0)
    assert reply.refusal == "mock refusal detail" and reply.content == ""


def test_unexpected_provider_reply_structure_is_distinguished(test_context, auth_headers):
    client, _, openrouter, _ = test_context
    async def malformed_reply(**kwargs): return {"content":"{}"}
    openrouter.complete = malformed_reply
    payload = {"workflow_key":"case_intake","model_key":"gemma-4-31b","scenario_input":"Synthetic"}
    data = client.post("/api/v1/executions",json=payload,headers=auth_headers).json()
    assert data["status"] == "failed"
    assert data["error"]["failure_reason"] == "unexpected_provider_response"


def test_provider_timeout_is_normalized(test_context, auth_headers):
    client, _, openrouter, _ = test_context
    openrouter.error = ProviderTimeout()
    payload = {"workflow_key":"case_intelligence","model_key":"gemma-4-31b","scenario_input":"Synthetic case"}
    data = client.post("/api/v1/executions",json=payload,headers=auth_headers).json()
    assert data["status"] == "failed" and data["error"]["code"] == "provider_timeout"


def test_provider_error_is_normalized_and_not_logged(test_context, auth_headers, caplog):
    client, _, openrouter, _ = test_context
    openrouter.error = RuntimeError("provider-secret-payload-marker")
    payload = {"workflow_key":"case_intake","model_key":"gemma-4-31b","scenario_input":"Synthetic"}
    data = client.post("/api/v1/executions",json=payload,headers=auth_headers).json()
    assert data["status"] == "failed" and data["error"]["code"] == "provider_error"
    assert "provider-secret-payload-marker" not in caplog.text


def test_feedback_validation_relation_and_duplicate_protection(test_context, auth_headers):
    client, _, *_ = test_context
    payload = {"workflow_key":"case_intake","model_key":"gemma-4-31b","scenario_input":"Synthetic example"}
    execution = client.post("/api/v1/executions",json=payload,headers=auth_headers).json()
    feedback = {"rating":5,"categories":["accuracy","groundedness"],"written_feedback":"Helpful","session_id":"session-identifier-0001"}
    url = f"/api/v1/executions/{execution['execution_id']}/feedback"
    assert client.post(url,json={**feedback,"rating":0},headers=auth_headers).status_code == 422
    assert client.post("/api/v1/executions/not-found/feedback",json=feedback,headers=auth_headers).status_code == 404
    assert client.post(url,json=feedback,headers=auth_headers).status_code == 201
    assert client.post(url,json=feedback,headers=auth_headers).status_code == 409
    retrieved = client.get(url,headers=auth_headers)
    assert retrieved.status_code == 200 and retrieved.json()["items"][0]["rating"] == 5


def test_feedback_gets_execution_details(test_context, auth_headers):
    client, _, *_ = test_context
    payload = {"workflow_key":"case_intake","model_key":"gemma-4-31b","scenario_input":"Synthetic example"}
    execution = client.post("/api/v1/executions",json=payload,headers=auth_headers).json()
    retrieved = client.get(f"/api/v1/executions/{execution['execution_id']}",headers=auth_headers)
    assert retrieved.status_code == 200 and retrieved.json()["model_key"] == "gemma-4-31b"


def test_rejects_provider_override_and_sensitive_metadata(test_context, auth_headers):
    client, *_ = test_context
    payload = {"workflow_key":"case_intake","model_key":"gemma-4-31b","provider":"novita","scenario_input":"Synthetic", "metadata":{"email":"x"}}
    assert client.post("/api/v1/executions",json=payload,headers=auth_headers).status_code == 422


def test_validation_error_does_not_echo_input(test_context, auth_headers):
    client, *_ = test_context
    secretish_input = "TEST_SENTINEL_SHOULD_NOT_BE_ECHOED_12345"
    payload = {"workflow_key":"case_intake","model_key":"gemma-4-31b","scenario_input":secretish_input,"metadata":{"email":"private@example.test"}}
    response = client.post("/api/v1/executions",json=payload,headers=auth_headers)
    assert response.status_code == 422
    assert secretish_input not in response.text and "private@example.test" not in response.text


def test_input_size_limit(test_context, auth_headers):
    client, *_ = test_context
    payload = {"workflow_key":"case_intake","model_key":"gemma-4-31b","scenario_input":"x"*20001}
    assert client.post("/api/v1/executions",json=payload,headers=auth_headers).status_code == 422


def test_draft_dataset_is_not_listed_as_synthetic(test_context, auth_headers):
    client, *_ = test_context
    assert client.get("/api/v1/scenarios",headers=auth_headers).json() == []


def test_migration_isolated_namespace_and_dependency_config():
    from pathlib import Path
    migration = Path(__file__).parents[1] / "migrations" / "001_create_ai_eval_schema.sql"
    sql = migration.read_text()
    assert "CREATE TABLE public.ai_eval_executions" in sql
    assert "CREATE TABLE public.ai_eval_feedback" in sql
    assert "REFERENCES public.ai_eval_executions(id)" in sql
    assert "GRANT SELECT, INSERT ON TABLE public.ai_eval_feedback TO evaluation_workbench_runtime" in sql
    assert "CREATE SCHEMA" not in sql and "DROP TABLE" not in sql
    assert "categories <@ ARRAY['accuracy','groundedness','uncertainty','completeness','usefulness','safety','other']::text[]" in sql
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "CREATE POLICY ai_eval_executions_runtime_select" in sql
    assert "CREATE POLICY ai_eval_executions_runtime_insert" in sql
    assert "CREATE POLICY ai_eval_feedback_runtime_select" in sql
    assert "CREATE POLICY ai_eval_feedback_runtime_insert" in sql
    assert "TO evaluation_workbench_runtime" in sql
    assert "TO anon" not in sql and "TO authenticated" not in sql and "TO service_role" not in sql
    assert "GRANT evaluation_workbench_runtime TO evaluation_workbench_app" not in sql
    assert "ALTER ROLE evaluation_workbench_app" not in sql

    attachment_migration = Path(__file__).parents[1] / "migrations" / "002_create_ai_eval_attachments.sql"
    att_sql = attachment_migration.read_text()
    assert "CREATE TABLE public.ai_eval_attachments" in att_sql
    assert "CREATE TABLE public.ai_eval_execution_attachments" in att_sql
    assert "REFERENCES public.ai_eval_executions(id)" in att_sql
    assert "REFERENCES public.ai_eval_attachments(id)" in att_sql
    assert "ENABLE ROW LEVEL SECURITY" in att_sql
    assert "TO evaluation_workbench_runtime" in att_sql
    assert "TO anon" not in att_sql and "TO authenticated" not in att_sql and "TO service_role" not in att_sql

    stage_migration = Path(__file__).parents[1] / "migrations" / "003_create_ai_eval_execution_stages.sql"
    stage_sql = stage_migration.read_text()
    assert "CREATE TABLE public.ai_eval_execution_stages" in stage_sql
    assert "REFERENCES public.ai_eval_executions(id)" in stage_sql
    assert "PRIMARY KEY (execution_id, stage_ordinal)" in stage_sql
    assert "CHECK (stage_ordinal BETWEEN 1 AND 2)" in stage_sql
    assert "stage_role IN ('ocr_extraction', 'structured_evaluation')" in stage_sql
    assert "GRANT SELECT, INSERT ON TABLE public.ai_eval_execution_stages TO evaluation_workbench_runtime" in stage_sql
    assert "ENABLE ROW LEVEL SECURITY" in stage_sql
    assert "TO anon" not in stage_sql and "TO authenticated" not in stage_sql and "TO service_role" not in stage_sql


def test_unconfigured_persistence_blocks_before_provider_call(test_context, auth_headers):
    from app.services.persistence import UnavailableRepository
    from app.core.config import Settings
    from app.main import create_app
    from fastapi.testclient import TestClient
    class NeverCalledAdapter:
        calls = []
        async def complete(self, **kwargs): self.calls.append(kwargs)
    adapter = NeverCalledAdapter()
    settings = Settings(environment="development", api_token="test-token", database_url=None, feedback_hmac_secret=None)
    client = TestClient(create_app(settings, UnavailableRepository(), {"openrouter":adapter,"novita":adapter}))
    payload = {"workflow_key":"case_intake","model_key":"gemma-4-31b","scenario_input":"Synthetic"}
    response = client.post("/api/v1/executions",json=payload,headers=auth_headers)
    assert response.status_code == 503 and adapter.calls == []


def test_database_connectivity_failure_blocks_before_provider_call(auth_headers):
    from app.core.config import Settings
    from app.main import create_app
    from app.services.persistence import MemoryRepository
    from fastapi.testclient import TestClient
    class FailedDatabase(MemoryRepository):
        async def check_database_readiness(self): return False
        async def readiness(self): return False,"evaluation_tables_unavailable"
    class NeverCalledAdapter:
        calls=[]
        async def complete(self, **kwargs): self.calls.append(kwargs)
    adapter=NeverCalledAdapter()
    settings=Settings(environment="development",api_token="test-token",database_url="postgresql://fake.invalid/db")
    client=TestClient(create_app(settings,FailedDatabase(),{"openrouter":adapter,"novita":adapter}))
    payload={"workflow_key":"case_intake","model_key":"gemma-4-31b","scenario_input":"Synthetic"}
    response=client.post("/api/v1/executions",json=payload,headers=auth_headers)
    assert response.status_code == 503 and adapter.calls == []


def test_invalid_database_url_is_rejected_as_configuration():
    from pydantic import ValidationError
    from app.core.config import Settings
    import pytest
    with pytest.raises(ValidationError): Settings(database_url="https://example.invalid/not-postgres")


def test_ready_requires_database_and_feedback_hmac():
    from fastapi.testclient import TestClient
    from app.core.config import Settings
    from app.main import create_app
    from app.services.persistence import UnavailableRepository

    settings = Settings(environment="development", api_token="test-token", database_url=None, feedback_hmac_secret=None)
    app = create_app(settings, UnavailableRepository(), {"openrouter": object(), "novita": object()})
    client = TestClient(app)
    response = client.get("/api/v1/ready")
    status = response.json()
    assert response.status_code == 503 and status["status"] == "not_ready"
    assert "DATABASE_URL" in status["missing_configuration"]
    assert "FEEDBACK_HMAC_SECRET" in status["missing_configuration"]
    assert "test_adapter" not in status["missing_configuration"]


def test_ready_reports_memory_repository_as_test_adapter(test_context):
    client, *_ = test_context
    response = client.get("/api/v1/ready")
    status = response.json()
    assert response.status_code == 503
    assert status["status"] == "not_ready"
    assert "test_adapter" in status["missing_configuration"]


def test_ready_returns_200_only_when_configuration_and_repository_are_ready():
    from fastapi.testclient import TestClient
    from app.core.config import Settings
    from app.main import create_app
    from app.services.persistence import MemoryRepository

    class ReadyRepository(MemoryRepository):
        async def readiness(self): return True, None
    settings = Settings(_env_file=None, environment="development", api_token="test-token",
        openrouter_api_key="mock", novita_api_key="mock", database_url="postgresql://mock.invalid/db",
        feedback_hmac_secret="mock-hmac")
    client = TestClient(create_app(settings, ReadyRepository(), {"openrouter":object(), "novita":object()}))
    response = client.get("/api/v1/ready")
    assert response.status_code == 200 and response.json() == {"status":"ready", "missing_configuration":[]}


def test_scanned_pdf_execution_renders_images_and_routes_to_vision_model(test_context, auth_headers, monkeypatch):
    from app.services import document_processing as processing
    from app.services.uploads import Attachment
    from tests.test_uploads import _synthetic_scanned_pdf_bytes

    client, _, openrouter, novita = test_context
    manager = client.app.state.upload_manager
    session = "a" * 48
    pdf_bytes = _synthetic_scanned_pdf_bytes(num_pages=1, size=(400, 300))
    ref = "opaque-scanned-pdf-reference-123456789012345"
    manager.attachments[ref] = Attachment(
        ref, session, "immigration-workbench/scan.pdf", "asset-scan", "raw",
        "scan.pdf", "application/pdf", len(pdf_bytes), 9999999999,
    )
    monkeypatch.setattr(processing, "download_attachment", lambda *_: pdf_bytes)

    payload = {
        "workflow_key": "documentation_intelligence",
        "model_key": "gemma-4-31b",
        "scenario_input": "Extract visible fields from scanned PDF",
        "attachment_refs": [ref],
        "session_id": session,
    }
    response = client.post("/api/v1/executions", json=payload, headers=auth_headers)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "succeeded"
    assert data["model_key"] == "gemma-4-31b"
    assert data["pipeline"] == "direct"
    assert data["provider"] == "openrouter"
    assert data["prompt_version"] == "v3"
    assert novita.calls == []
    user_content = openrouter.calls[-1]["user_content"]
    assert isinstance(user_content, list)
    assert any(part.get("type") == "text" and "scan.pdf [Page 1]" in part.get("text", "") for part in user_content)
    assert any(part.get("type") == "image_url" and part.get("image_url", {}).get("url", "").startswith("data:image/png;base64,") for part in user_content)


def test_ocr_only_model_is_rejected_and_raw_ocr_text_never_passes_as_workflow_result(test_context, auth_headers):
    from app.services.uploads import Attachment

    client, repo, openrouter, novita = test_context
    text_payload = {
        "workflow_key": "documentation_intelligence",
        "model_key": "deepseek-ocr-2",
        "scenario_input": "Synthetic passport text",
    }
    res_text = client.post("/api/v1/executions", json=text_payload, headers=auth_headers)
    assert res_text.status_code == 422
    assert res_text.json()["detail"]["code"] == "invalid_document_input"
    assert novita.calls == [] and repo.executions == {}

    session = "a" * 48
    ref = "opaque-image-ref-for-ocr-rejection-1234567890"
    client.app.state.upload_manager.attachments[ref] = Attachment(
        ref, session, "immigration-workbench/img.png", "asset-img", "image",
        "img.png", "image/png", 10, 9999999999,
    )
    img_payload = {
        "workflow_key": "documentation_intelligence",
        "model_key": "deepseek-ocr-2",
        "scenario_input": "Extract text",
        "attachment_refs": [ref],
        "session_id": session,
    }
    res_img = client.post("/api/v1/executions", json=img_payload, headers=auth_headers)
    assert res_img.status_code == 422
    assert novita.calls == []
    assert client.app.state.upload_manager.attachments[ref].used is False

    # Even if a vision model returns raw OCR text instead of WorkflowResult JSON, it fails validation.
    openrouter.output = "PASSPORT\nSURNAME: DOE\nGIVEN NAME: JANE"
    fallback_payload = {
        "workflow_key": "documentation_intelligence",
        "model_key": "gemma-4-31b",
        "scenario_input": "Synthetic text",
    }
    raw_res = client.post("/api/v1/executions", json=fallback_payload, headers=auth_headers).json()
    assert raw_res["status"] == "failed"
    assert raw_res["error"]["failure_reason"] == "invalid_json"


def test_failed_preprocessing_does_not_consume_valid_attachment_or_bill_provider(test_context, auth_headers, monkeypatch):
    from app.services import document_processing as processing
    from app.services.uploads import Attachment
    from tests.test_uploads import _synthetic_scanned_pdf_bytes

    client, repo, openrouter, _ = test_context
    manager = client.app.state.upload_manager
    session = "b" * 48
    good_bytes = _synthetic_scanned_pdf_bytes(num_pages=1, size=(300, 200))
    good_ref = "opaque-good-attachment-reference-123456789012"
    bad_ref = "opaque-bad-attachment-reference-1234567890123"
    manager.attachments[good_ref] = Attachment(
        good_ref, session, "immigration-workbench/good.pdf", "asset-good", "raw",
        "good.pdf", "application/pdf", len(good_bytes), 9999999999,
    )
    manager.attachments[bad_ref] = Attachment(
        bad_ref, session, "immigration-workbench/bad.pdf", "asset-bad", "raw",
        "bad.pdf", "application/pdf", 16, 9999999999,
    )
    monkeypatch.setattr(
        processing,
        "download_attachment",
        lambda _settings, item: good_bytes if item.ref == good_ref else b"%PDF-1.7 corrupted",
    )

    failed_payload = {
        "workflow_key": "documentation_intelligence",
        "model_key": "gemma-4-31b",
        "scenario_input": "Check documents",
        "attachment_refs": [good_ref, bad_ref],
        "session_id": session,
    }
    failed_res = client.post("/api/v1/executions", json=failed_payload, headers=auth_headers)
    assert failed_res.status_code == 422
    assert openrouter.calls == []
    assert repo.executions == {}
    assert manager.attachments[good_ref].used is False

    # Recover by removing the bad file and retrying with the valid attachment in the same session.
    retry_payload = {
        "workflow_key": "documentation_intelligence",
        "model_key": "gemma-4-31b",
        "scenario_input": "Check valid document",
        "attachment_refs": [good_ref],
        "session_id": session,
    }
    retry_res = client.post("/api/v1/executions", json=retry_payload, headers=auth_headers)
    assert retry_res.status_code == 200 and retry_res.json()["status"] == "succeeded"
    assert manager.attachments[good_ref].used is True

    # Reusing the claimed attachment a second time is rejected.
    reuse_res = client.post("/api/v1/executions", json=retry_payload, headers=auth_headers)
    assert reuse_res.status_code == 422


def test_reasoning_models_without_final_text_fail_while_think_prefixed_json_succeeds(test_context, auth_headers):
    client, _, openrouter, _ = test_context
    openrouter.output = ""
    openrouter.reasoning_present = True
    payload = {"workflow_key": "case_intake", "model_key": "gemma-4-31b", "scenario_input": "Synthetic"}
    res1 = client.post("/api/v1/executions", json=payload, headers=auth_headers).json()
    assert res1["status"] == "failed" and res1["error"]["failure_reason"] == "empty_content"

    openrouter.reasoning_present = False
    openrouter.output = "<think>Internal reasoning only without closing tag"
    res2 = client.post("/api/v1/executions", json=payload, headers=auth_headers).json()
    assert res2["status"] == "failed" and res2["error"]["failure_reason"] == "empty_content"

    openrouter.output = '<think>Brief reasoning</think>\n{"summary":"Valid after think","established_facts":[],"inferences":[],"missing_information":[],"contradictions":[],"risks_or_limitations":[],"recommended_actions":[],"human_review_questions":[],"next_question":null,"uncertainty_notes":[]}'
    res3 = client.post("/api/v1/executions", json=payload, headers=auth_headers).json()
    assert res3["status"] == "succeeded" and res3["result"]["summary"] == "Valid after think"


@pytest.mark.asyncio
async def test_provider_adapters_distinguish_4xx_5xx_and_never_retry_timeouts(monkeypatch):
    import httpx
    from openai import APIStatusError, APITimeoutError
    from app.core.errors import ProviderError, ProviderTimeout
    from app.providers.novita import NovitaAdapter
    from app.providers.openrouter import OpenRouterAdapter

    req = httpx.Request("POST", "https://api.novita.ai/openai/v1/chat/completions")

    # Timeout must never retry even when retries=1.
    novita = NovitaAdapter("fake-key", timeout=1, retries=1)
    timeout_calls = 0
    async def raise_timeout(**kwargs):
        nonlocal timeout_calls
        timeout_calls += 1
        raise APITimeoutError(req)
    monkeypatch.setattr(novita.client.chat.completions, "create", raise_timeout)
    with pytest.raises(ProviderTimeout):
        await novita.complete(model_id="minimax/minimax-m2.5", system_prompt="s", user_content="u", max_tokens=100, temperature=0)
    assert timeout_calls == 1

    # 4xx must not retry and records provider_http_4xx.
    calls_400 = 0
    async def raise_400(**kwargs):
        nonlocal calls_400
        calls_400 += 1
        resp = httpx.Response(400, request=req)
        raise APIStatusError("bad request secret", response=resp, body=None)
    monkeypatch.setattr(novita.client.chat.completions, "create", raise_400)
    with pytest.raises(ProviderError) as exc_400:
        await novita.complete(model_id="minimax/minimax-m2.5", system_prompt="s", user_content="u", max_tokens=100, temperature=0)
    assert calls_400 == 1
    assert exc_400.value.failure_reason == "provider_http_4xx"
    assert exc_400.value.http_status == 400

    # 5xx retries up to configured retries and records provider_http_5xx.
    openrouter = OpenRouterAdapter("fake-key", timeout=1, retries=1)
    calls_503 = 0
    async def raise_503(**kwargs):
        nonlocal calls_503
        calls_503 += 1
        resp = httpx.Response(503, request=req)
        raise APIStatusError("upstream unavailable", response=resp, body=None)
    monkeypatch.setattr(openrouter.client.chat.completions, "create", raise_503)
    with pytest.raises(ProviderError) as exc_503:
        await openrouter.complete(model_id="google/gemma-4-31b-it", system_prompt="s", user_content="u", max_tokens=100, temperature=0)
    assert calls_503 == 2
    assert exc_503.value.failure_reason == "provider_http_5xx"
    assert exc_503.value.http_status == 503


def test_backend_upload_endpoint_and_evaluation_persist_attachment_relationship(monkeypatch, auth_headers):
    """Mocked test: verifies POST /api/v1/uploads -> POST /api/v1/executions end-to-end with durable repo links."""
    import sys
    import types
    from fastapi.testclient import TestClient
    from app.core.config import Settings
    from app.main import create_app
    from app.services import document_processing as processing
    from app.services.persistence import MemoryRepository
    from tests.conftest import FakeAdapter
    from tests.test_uploads import _synthetic_scanned_pdf_bytes

    pdf_bytes = _synthetic_scanned_pdf_bytes(num_pages=1, size=(400, 300))
    stored_blobs: dict[str, bytes] = {}

    cloudinary = types.ModuleType("cloudinary")
    cloudinary.config = lambda **kwargs: None
    uploader = types.ModuleType("cloudinary.uploader")

    def fake_upload(stream, **kw):
        data = stream.read()
        pub_id = f"{kw['folder']}/{kw['public_id']}"
        stored_blobs[pub_id] = data
        return {
            "asset_id": "asset-e2e-1",
            "public_id": pub_id,
            "resource_type": kw["resource_type"],
            "type": "authenticated",
            "bytes": len(data),
            "version": 10,
        }

    uploader.upload = fake_upload
    cloudinary.uploader = uploader
    monkeypatch.setitem(sys.modules, "cloudinary", cloudinary)
    monkeypatch.setitem(sys.modules, "cloudinary.uploader", uploader)
    monkeypatch.setattr(processing, "download_attachment", lambda _s, item: stored_blobs[item.public_id])

    settings = Settings(
        _env_file=None,
        environment="test",
        api_token="test-token",
        openrouter_api_key="fake",
        novita_api_key="fake",
        feedback_hmac_secret="hmac-secret-value",
        cloudinary_cloud_name="cloud",
        cloudinary_api_key="key",
        cloudinary_api_secret="secret",
    )
    repo = MemoryRepository(hmac_secret="hmac-secret-value")
    openrouter, novita = FakeAdapter(), FakeAdapter()
    client = TestClient(create_app(settings, repo, {"openrouter": openrouter, "novita": novita}))

    session = "e" * 48
    upload_res = client.post(
        "/api/v1/uploads",
        content=pdf_bytes,
        headers={
            **auth_headers,
            "Content-Type": "application/pdf",
            "X-Session-ID": session,
            "X-Upload-Filename": "scanned_passport.pdf",
            "X-Upload-Content-Type": "application/pdf",
        },
    )
    assert upload_res.status_code == 201
    uploaded = upload_res.json()
    assert uploaded["status"] == "ready"
    assert uploaded["file_kind"] == "pdf"
    ref = uploaded["attachment_ref"]

    # Retrieve metadata with owner session vs another session.
    get_ok = client.get(f"/api/v1/uploads/{ref}", headers={**auth_headers, "X-Session-ID": session})
    assert get_ok.status_code == 200 and get_ok.json()["attachment_id"] == uploaded["attachment_id"]
    get_other = client.get(f"/api/v1/uploads/{ref}", headers={**auth_headers, "X-Session-ID": "f" * 48})
    assert get_other.status_code == 404

    # Another session cannot execute with this attachment reference.
    cross_exec = client.post(
        "/api/v1/executions",
        json={
            "workflow_key": "documentation_intelligence",
            "model_key": "gemma-4-31b",
            "scenario_input": "Extract fields",
            "attachment_refs": [ref],
            "session_id": "f" * 48,
        },
        headers=auth_headers,
    )
    assert cross_exec.status_code == 422

    # Owner session executes successfully and links execution -> attachment in repository.
    exec_res = client.post(
        "/api/v1/executions",
        json={
            "workflow_key": "documentation_intelligence",
            "model_key": "gemma-4-31b",
            "scenario_input": "Extract fields",
            "attachment_refs": [ref],
            "session_id": session,
        },
        headers=auth_headers,
    )
    assert exec_res.status_code == 200
    exec_data = exec_res.json()
    assert exec_data["status"] == "succeeded"
    stored_exec = repo.executions[exec_data["execution_id"]]
    assert stored_exec.attachment_ids == [uploaded["attachment_id"]]
    assert repo.execution_attachments[exec_data["execution_id"]] == [uploaded["attachment_id"]]


def test_ocr_first_pipeline_calls_ocr_stage_then_explicit_evaluator(test_context, auth_headers, monkeypatch):
    from app.services import execution as service_module
    from app.services.uploads import Attachment
    client, repo, openrouter, novita = test_context
    manager = client.app.state.upload_manager
    session = "d" * 48
    ref = "opaque-image-ref-for-ocr-pipeline-1234567890"
    manager.attachments[ref] = Attachment(ref, session, "immigration-workbench/img.png", "asset-img", "image", "img.png", "image/png", 10, 9999999999)
    monkeypatch.setattr(service_module, "process_documents", lambda *_: ([{"type":"text","text":"Synthetic image input"},{"type":"image_url","image_url":{"url":"data:image/png;base64,AA=="}}], "image"))
    novita.output = "SURNAME: DOE\nGIVEN NAMES: JANE\nPASSPORT NO: A1234567"

    payload = {"workflow_key":"documentation_intelligence","model_key":"deepseek-ocr-2",
               "evaluator_model_key":"gemma-4-31b","scenario_input":"Extract fields from OCR text",
               "attachment_refs":[ref],"session_id":session}
    response = client.post("/api/v1/executions",json=payload,headers=auth_headers)
    data = response.json()
    assert response.status_code == 200 and data["status"] == "succeeded"
    assert data["pipeline"] == "ocr_first"
    assert data["model_key"] == "gemma-4-31b" and data["provider"] == "openrouter"
    assert data["extraction_model_key"] == "deepseek-ocr-2"
    assert data["extraction_model_id"] == MODELS["deepseek-ocr-2"].model_id
    assert data["extraction_provider"] == "novita"
    assert [stage["stage_role"] for stage in data["stages"]] == ["ocr_extraction", "structured_evaluation"]
    assert [stage["model_key"] for stage in data["stages"]] == ["deepseek-ocr-2", "gemma-4-31b"]
    assert data["stages"][0]["provider"] == "novita"
    assert data["stages"][1]["model_id"] == MODELS["gemma-4-31b"].model_id
    assert repo.executions[data["execution_id"]].stages[0].stage_role == "ocr_extraction"
    assert novita.calls[0]["model_id"] == MODELS["deepseek-ocr-2"].model_id
    assert novita.calls[0]["json_mode"] is False
    assert any(part.get("type") == "image_url" for part in novita.calls[0]["user_content"])
    evaluator_content = openrouter.calls[-1]["user_content"]
    assert isinstance(evaluator_content, list)
    assert any("A1234567" in part.get("text", "") for part in evaluator_content if part.get("type") == "text")
    assert all(part.get("type") != "image_url" for part in evaluator_content)
    assert "OCR" in openrouter.calls[-1]["system_prompt"] or data["prompt_version"] == "v3"


def test_ocr_stage_failure_is_not_presented_as_workflow_success(test_context, auth_headers, monkeypatch):
    from app.services import execution as service_module
    from app.services.uploads import Attachment
    client, repo, openrouter, novita = test_context
    manager = client.app.state.upload_manager
    session = "e" * 48
    ref = "opaque-image-ref-for-ocr-failure-123456789012"
    manager.attachments[ref] = Attachment(ref, session, "immigration-workbench/img.png", "asset-img", "image", "img.png", "image/png", 10, 9999999999)
    monkeypatch.setattr(service_module, "process_documents", lambda *_: ([{"type":"text","text":"Synthetic image input"},{"type":"image_url","image_url":{"url":"data:image/png;base64,AA=="}}], "image"))
    novita.output = ""

    payload = {"workflow_key":"documentation_intelligence","model_key":"deepseek-ocr-2",
               "evaluator_model_key":"gemma-4-31b","scenario_input":"Extract fields",
               "attachment_refs":[ref],"session_id":session}
    data = client.post("/api/v1/executions",json=payload,headers=auth_headers).json()
    assert data["status"] == "failed"
    assert data["error"]["failure_reason"] == "empty_content"
    assert data["model_key"] == "deepseek-ocr-2"
    assert len(data["stages"]) == 1
    assert data["stages"][0]["stage_role"] == "ocr_extraction"
    assert data["stages"][0]["status"] == "failed"
    assert data["stages"][0]["failure_code"] == "empty_content"
    assert openrouter.calls == []


def test_truncated_ocr_stage_records_observability_and_fabricates_no_evaluator(test_context, auth_headers, monkeypatch):
    """A truncated OCR response fails as stage 1 only, with duration + sanitized
    finish-reason/token metadata, and never fabricates a stage 2 or evaluator."""
    from app.services import execution as service_module
    from app.services.uploads import Attachment
    client, repo, openrouter, novita = test_context
    manager = client.app.state.upload_manager
    session = "d" * 48
    ref = "opaque-image-ref-ocr-trunc-1234567890"
    manager.attachments[ref] = Attachment(ref, session, "immigration-workbench/img.png", "asset-img", "image", "img.png", "image/png", 10, 9999999999)
    monkeypatch.setattr(service_module, "process_documents", lambda *_: ([{"type":"text","text":"Synthetic image input"},{"type":"image_url","image_url":{"url":"data:image/png;base64,AA=="}}], "image"))
    # OCR returns a truncated (length) response with a partial extraction.
    novita.output = "PARTIAL OCR TEXT THAT IS TRUNCATED"
    novita.finish_reason = "length"
    manager.attachments[ref].used = False

    payload = {"workflow_key":"documentation_intelligence","model_key":"deepseek-ocr-2",
               "scenario_input":"Extract fields","attachment_refs":[ref],"session_id":session}
    data = client.post("/api/v1/executions", json=payload, headers=auth_headers).json()

    assert data["status"] == "failed"
    assert data["pipeline"] == "ocr_first"
    assert data["error"]["failure_reason"] == "incomplete_generation"
    # Top-level identity is the OCR model (what actually ran/failed), not a fabricated evaluator.
    assert data["model_key"] == "deepseek-ocr-2"
    # Exactly one stage persisted: the failed OCR stage. No fabricated stage 2.
    assert len(data["stages"]) == 1
    stage = data["stages"][0]
    assert stage["stage_ordinal"] == 1
    assert stage["stage_role"] == "ocr_extraction"
    assert stage["model_key"] == "deepseek-ocr-2"
    assert stage["provider"] == "novita"
    assert stage["model_id"] == "deepseek/deepseek-ocr-2"
    assert stage["status"] == "failed"
    assert stage["failure_code"] == "incomplete_generation"
    # Stage-level observability is populated (not null/empty) and sanitized.
    assert isinstance(stage["latency_ms"], int) and stage["latency_ms"] >= 0
    assert stage["metadata"].get("finish_reason") == "length"
    assert stage["metadata"].get("diagnostic") == "incomplete_generation"
    assert stage["metadata"].get("output_tokens") == 20
    # Raw OCR text must not leak into the response or persisted metadata.
    assert "PARTIAL OCR TEXT" not in str(data)
    # The evaluator was never invoked.
    assert openrouter.calls == []

    # Persistence mirrors the single failed stage with the same observability.
    stored = repo.executions[data["execution_id"]]
    assert len(stored.stages) == 1
    assert stored.stages[0].stage_role == "ocr_extraction"
    assert stored.stages[0].status.value == "failed"
    assert isinstance(stored.stages[0].latency_ms, int)
    assert stored.stages[0].metadata.get("finish_reason") == "length"
    assert "PARTIAL OCR TEXT" not in str(stored.model_dump())


def test_ocr_first_pipeline_evaluator_is_fixed_and_cannot_be_overridden(test_context, auth_headers, monkeypatch):
    from app.services import execution as service_module
    from app.services.uploads import Attachment

    client, repo, openrouter, novita = test_context
    manager = client.app.state.upload_manager
    session = "f" * 48
    ref = "opaque-image-ref-without-evaluator-1234567890"
    manager.attachments[ref] = Attachment(ref, session, "immigration-workbench/img.png", "asset-img", "image", "img.png", "image/png", 10, 9999999999)
    monkeypatch.setattr(service_module, "process_documents",
        lambda *_: ([{"type": "text", "text": "Synthetic image input"},
                     {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}], "image"))
    novita.output = "SURNAME: DOE\nGIVEN NAMES: JANE"

    base = {"workflow_key": "documentation_intelligence", "model_key": "deepseek-ocr-2",
            "scenario_input": "Extract fields", "attachment_refs": [ref], "session_id": session}

    def post(payload):
        manager.attachments[ref].used = False  # fresh single-use attachment per run
        return client.post("/api/v1/executions", json=payload, headers=auth_headers)

    # 1) No client evaluator: the service resolves the fixed Gemma evaluator.
    ok = post(base)
    data = ok.json()
    assert ok.status_code == 200 and data["status"] == "succeeded"
    assert data["pipeline"] == "ocr_first"
    assert data["model_key"] == "gemma-4-31b" and data["extraction_model_key"] == "deepseek-ocr-2"
    assert data["extraction_provider"] == "novita" and data["provider"] == "openrouter"
    assert [stage["model_key"] for stage in data["stages"]] == ["deepseek-ocr-2", "gemma-4-31b"]

    # 2) A client evaluator matching the fixed mapping is accepted (idempotent).
    match = post({**base, "evaluator_model_key": "gemma-4-31b"}).json()
    assert match["status"] == "succeeded" and match["model_key"] == "gemma-4-31b"

    # 3) Overriding the fixed evaluator with a different structured model is rejected.
    override = post({**base, "evaluator_model_key": "mimo-v2-6-flash"})
    assert override.status_code == 422
    assert "cannot be overridden" in override.json()["detail"]["message"]

    # 4) Both the OCR model and the evaluator resolving to deepseek-ocr-2 is rejected.
    self_eval = post({**base, "evaluator_model_key": "deepseek-ocr-2"})
    assert self_eval.status_code == 422
    assert "cannot be overridden" in self_eval.json()["detail"]["message"]


def test_ocr_pipeline_runs_stages_sequentially_not_in_parallel(test_context, auth_headers, monkeypatch):
    import asyncio
    from app.services import execution as service_module
    from app.services.uploads import Attachment
    from app.providers.base import ProviderReply

    client, _, _, _ = test_context
    manager = client.app.state.upload_manager
    session = "c" * 48
    ref = "opaque-image-ref-sequential-1234567890"
    manager.attachments[ref] = Attachment(ref, session, "immigration-workbench/img.png", "asset-img", "image", "img.png", "image/png", 10, 9999999999)
    monkeypatch.setattr(service_module, "process_documents",
        lambda *_: ([{"type": "text", "text": "Synthetic image input"},
                     {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}], "image"))

    events: list[str] = []

    class SequentialOcr:
        async def complete(self, **kwargs):
            events.append("ocr_start")
            await asyncio.sleep(0.05)
            events.append("ocr_end")
            return ProviderReply("SURNAME: DOE", 10, 20, "stop", None, reasoning_present=False)

    class SequentialEval:
        async def complete(self, **kwargs):
            events.append("eval_start")
            return ProviderReply(
                '{"summary":"ok","established_facts":[],"inferences":[],"missing_information":[]'
                ',"contradictions":[],"risks_or_limitations":[],"recommended_actions":[]'
                ',"human_review_questions":[],"next_question":null,"uncertainty_notes":[]}',
                10, 20, "stop", None, reasoning_present=False)

    client.app.state.execution_service.adapters = {"novita": SequentialOcr(), "openrouter": SequentialEval()}
    manager.attachments[ref].used = False

    payload = {"workflow_key": "documentation_intelligence", "model_key": "deepseek-ocr-2",
               "scenario_input": "Extract", "attachment_refs": [ref], "session_id": session}
    data = client.post("/api/v1/executions", json=payload, headers=auth_headers).json()
    assert data["status"] == "succeeded" and data["pipeline"] == "ocr_first"
    # The OCR stage must fully finish before the structured evaluator begins.
    assert events == ["ocr_start", "ocr_end", "eval_start"]


def test_registry_keys_are_frontend_safe_and_all_structured_models_execute(test_context, auth_headers):
    import re
    from app.core.registry import MODELS

    client, repo, openrouter, novita = test_context
    pattern = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    for key in MODELS:
        assert pattern.match(key), f"registry key {key!r} is rejected by the Nuxt model-key validator"

    for model in MODELS.values():
        if model.role != "structured":
            continue
        response = client.post(
            "/api/v1/executions",
            json={"workflow_key": "case_intake", "model_key": model.key, "scenario_input": "Synthetic registry test"},
            headers=auth_headers,
        )
        data = response.json()
        assert response.status_code == 200
        assert data["status"] == "succeeded"
        assert data["model_key"] == model.key
        assert data["provider"] == model.provider
        assert data["model_id"] == model.model_id
        assert repo.executions[data["execution_id"]].model_key == model.key


def test_workflow_model_contract_and_stale_request_rejection(test_context, auth_headers):
    from app.core.registry import MODELS, compatible_models

    client, repo, openrouter, novita = test_context
    capabilities = client.get("/api/v1/capabilities", headers=auth_headers).json()

    assert capabilities["direct_models"]["documentation_intelligence"] == ["gemma-4-31b"]
    assert "deepseek-ocr-2" in capabilities["ocr_pipelines"]["documentation_intelligence"]["ocr_models"]
    assert capabilities["ocr_pipelines"]["documentation_intelligence"]["evaluators"] == ["gemma-4-31b"]
    assert set(capabilities["direct_models"]["case_intake"]) == {
        "gemma-4-31b", "mimo-v2-6-flash", "kimi-k2-6", "qwen-3-6-27b",
        "minimax-m2-5", "qwen-3-8-27b", "glm-5-3-flash", "deepseek-v4-1-flash-1017",
    }
    assert capabilities["ocr_pipelines"]["case_intake"] == {"ocr_models": [], "evaluators": []}
    assert compatible_models("case_intake", "image") == []
    assert {m.key for m in compatible_models("documentation_intelligence", "text")} == {"gemma-4-31b"}

    # A hand-crafted document request for a text-only model is rejected without a provider call.
    doc_reject = client.post(
        "/api/v1/executions",
        json={"workflow_key": "documentation_intelligence", "model_key": "mimo-v2-6-flash", "scenario_input": "Synthetic"},
        headers=auth_headers,
    )
    assert doc_reject.status_code == 422
    assert "compatible" in doc_reject.json()["detail"]["message"].lower() or "gemma" in doc_reject.json()["detail"]["message"].lower()
    assert openrouter.calls == [] and novita.calls == []
    assert repo.executions == {}

    # Attachments are rejected outside Documentation Intelligence.
    from app.services.uploads import Attachment
    manager = client.app.state.upload_manager
    session = "9" * 48
    ref = "opaque-doc-ref-for-non-doc-workflow-123456789012"
    manager.attachments[ref] = Attachment(ref, session, "immigration-workbench/doc.pdf", "asset", "raw",
        "doc.pdf", "application/pdf", 10, 9999999999)
    attach_reject = client.post(
        "/api/v1/executions",
        json={"workflow_key": "case_intake", "model_key": "gemma-4-31b", "scenario_input": "Synthetic",
              "attachment_refs": [ref], "session_id": session},
        headers=auth_headers,
    )
    assert attach_reject.status_code == 422
    assert "Documentation Intelligence" in attach_reject.json()["detail"]["message"]
    assert openrouter.calls == [] and novita.calls == []
    assert manager.attachments[ref].used is False
