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
    assert data["execution_id"] in repo.executions
    assert repo.executions[data["execution_id"]].prompt_version == data["prompt_version"]
    assert openrouter.calls[0]["model_id"] == MODELS["gemma-4-31b"].model_id


def test_model_key_selects_novita_adapter_without_client_provider(test_context, auth_headers):
    client, _, _, novita = test_context
    payload = {"workflow_key":"case_intake","model_key":"minimax-m2-1","scenario_input":"Synthetic case"}
    data = client.post("/api/v1/executions",json=payload,headers=auth_headers).json()
    assert data["status"] == "succeeded" and data["provider"] == "novita"
    assert novita.calls[0]["model_id"] == MODELS["minimax-m2-1"].model_id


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
    assert "GRANT SELECT, INSERT ON TABLE public.ai_eval_feedback TO immigify_eval_runtime" in sql
    assert "CREATE SCHEMA" not in sql and "DROP TABLE" not in sql
    assert "categories <@ ARRAY['accuracy','groundedness','uncertainty','completeness','usefulness','safety','other']::text[]" in sql
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "CREATE POLICY ai_eval_executions_runtime_select" in sql
    assert "CREATE POLICY ai_eval_executions_runtime_insert" in sql
    assert "CREATE POLICY ai_eval_feedback_runtime_select" in sql
    assert "CREATE POLICY ai_eval_feedback_runtime_insert" in sql
    assert "TO immigify_eval_runtime" in sql
    assert "TO anon" not in sql and "TO authenticated" not in sql and "TO service_role" not in sql
    assert "GRANT immigify_eval_runtime TO immigify_eval_app" not in sql
    assert "ALTER ROLE immigify_eval_app" not in sql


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
