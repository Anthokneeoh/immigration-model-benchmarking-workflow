from datetime import datetime, timezone
from uuid import uuid4
import json

import pytest
import time
from app.core.errors import PersistenceUnavailable
from app.schemas import ErrorInfo, ExecutionResponse, ExecutionStatus, FeedbackRequest, WorkflowResult
from app.services.persistence import PostgresRepository


EXPECTED_COLUMNS = {
    "ai_eval_executions": {
        "id":("uuid","NO",None), "workflow_key":("text","NO",None), "model_key":("text","NO",None),
        "provider":("text","NO",None), "model_id":("text","NO",None), "prompt_version":("text","NO",None),
        "scenario_id":("text","YES",None), "status":("text","NO",None), "result_json":("jsonb","YES",None),
        "error_json":("jsonb","YES",None), "latency_ms":("integer","YES",None), "input_tokens":("integer","YES",None),
        "output_tokens":("integer","YES",None), "created_at":("timestamp with time zone","NO","now()"),
    },
    "ai_eval_feedback": {
        "id":("uuid","NO","gen_random_uuid()"), "execution_id":("uuid","NO",None), "rating":("smallint","NO",None),
        "categories":("ARRAY","NO",None), "written_feedback":("text","YES",None), "evaluator_hash":("text","YES",None),
        "session_hash":("text","NO",None), "created_at":("timestamp with time zone","NO","now()"),
    },
}

EXPECTED_CATALOG_CONSTRAINTS = [
    ("public.ai_eval_executions", "p", "", ["id"], None, [], ""),
    ("public.ai_eval_executions", "c", "CHECK (workflow_key = ANY (ARRAY['documentation_intelligence'::text,'case_intake'::text,'case_intelligence'::text]))", [], None, [], ""),
    ("public.ai_eval_executions", "c", "CHECK (provider = ANY (ARRAY['openrouter'::text,'novita'::text]))", [], None, [], ""),
    ("public.ai_eval_executions", "c", "CHECK (status = ANY (ARRAY['succeeded'::text,'failed'::text]))", [], None, [], ""),
    ("public.ai_eval_executions", "c", "CHECK ((status='succeeded' AND result_json IS NOT NULL AND error_json IS NULL) OR (status='failed' AND result_json IS NULL AND error_json IS NOT NULL))", [], None, [], ""),
    ("public.ai_eval_executions", "c", "CHECK (latency_ms IS NULL OR latency_ms >= 0)", [], None, [], ""),
    ("public.ai_eval_executions", "c", "CHECK (input_tokens IS NULL OR input_tokens >= 0)", [], None, [], ""),
    ("public.ai_eval_executions", "c", "CHECK (output_tokens IS NULL OR output_tokens >= 0)", [], None, [], ""),
    ("public.ai_eval_feedback", "c", "CHECK (rating BETWEEN 1 AND 5)", [], None, [], ""),
    ("public.ai_eval_feedback", "c", "CHECK (cardinality(categories) BETWEEN 1 AND 7 AND categories <@ ARRAY['accuracy'::text,'groundedness'::text,'uncertainty'::text,'completeness'::text,'usefulness'::text,'safety'::text,'other'::text])", [], None, [], ""),
    ("public.ai_eval_feedback", "c", "CHECK (written_feedback IS NULL OR length(written_feedback) <= 3000)", [], None, [], ""),
    ("public.ai_eval_feedback", "p", "", ["id"], None, [], ""),
    ("public.ai_eval_feedback", "f", "", ["execution_id"], "public.ai_eval_executions", ["id"], "r"),
    ("public.ai_eval_feedback", "u", "", ["execution_id", "session_hash"], None, [], ""),
]


def catalog_constraints():
    return [{"table_name":table, "contype":kind, "convalidated":True, "definition":definition,
        "columns":columns, "referenced_table":referenced, "referenced_columns":referenced_columns, "confdeltype":delete_type}
        for table,kind,definition,columns,referenced,referenced_columns,delete_type in EXPECTED_CATALOG_CONSTRAINTS]


EXPECTED_POLICIES = [
    {"tablename":table, "roles":["evaluation_workbench_runtime"], "cmd":command,
     "qual":"true" if command == "SELECT" else None,
     "with_check":"true" if command == "INSERT" else None}
    for table in ("ai_eval_executions", "ai_eval_feedback") for command in ("SELECT", "INSERT")
]


class FakeCursor:
    def __init__(self, state): self.state, self.result = state, None
    def __enter__(self): return self
    def __exit__(self, *_): return False
    def execute(self, query, params=()):
        self.state["queries"].append((query, params))
        normalized = " ".join(query.split())
        if self.state.get("error"):
            raise self.state["error"]
        if "has_schema_privilege" in query:
            self.result = [{"schema_usage":True,"executions_select":True,"executions_insert":True,"feedback_select":True,"feedback_insert":True}]
        elif "FROM pg_roles WHERE rolname IN" in query:
            self.result = self.state.get("restricted_role_grants", [
                {"rolname":role, "executions_select":False, "executions_insert":False,
                 "feedback_select":False, "feedback_insert":False}
                for role in ("anon", "authenticated", "service_role")])
        elif "information_schema.columns" in query:
            table = params[0]
            self.result = [{"column_name":name,"data_type":kind,"is_nullable":nullable,"column_default":default}
                for name,(kind,nullable,default) in EXPECTED_COLUMNS[table].items()]
        elif "FROM pg_constraint c" in query:
            self.result = self.state.get("constraints", catalog_constraints())
        elif "FROM pg_class c" in query and "relrowsecurity" in query:
            self.result = self.state.get("rls", [
                {"relname":"ai_eval_executions", "relrowsecurity":True},
                {"relname":"ai_eval_feedback", "relrowsecurity":True}])
        elif "pg_has_role" in query:
            self.result = self.state.get("current_roles", [{"rolname": "evaluation_workbench_runtime"}])
        elif "FROM pg_policies" in query:
            self.result = self.state.get("policies", EXPECTED_POLICIES)
        elif normalized.startswith("SELECT id FROM public.ai_eval_executions"):
            self.result = [{"id":self.state["execution_id"]}] if self.state.get("execution_exists",True) else []
        elif normalized.startswith("SELECT id, workflow_key"):
            self.result = [{"id":self.state["execution_id"],"workflow_key":"case_intake","model_key":"gemma-4-31b",
                "provider":"openrouter","model_id":"google/gemma-4-31b-it","prompt_version":"v1","status":"succeeded",
                "result_json":{"summary":"Synthetic evaluation", "established_facts":[], "inferences":[],
                    "missing_information":[], "contradictions":[], "risks_or_limitations":[], "recommended_actions":[],
                    "human_review_questions":[], "next_question":None, "uncertainty_notes":[]},
                "error_json":None,"latency_ms":10,"input_tokens":5,
                "output_tokens":6,"created_at":datetime.now(timezone.utc)}]
        elif normalized.startswith("INSERT INTO public.ai_eval_feedback"):
            if self.state.get("duplicate"):
                self.result=[]
            else:
                row={"id":str(uuid4()),"execution_id":params[0],"rating":params[1],"categories":params[2],
                     "written_feedback":params[3],"evaluator_hash":params[4],"session_hash":params[5],"created_at":datetime.now(timezone.utc)}
                self.state.setdefault("feedback_rows",[]).append(row)
                self.result=[row]
        elif normalized.startswith("SELECT id, execution_id, rating"):
            self.result = self.state.get("feedback_rows",[])
        else:
            self.result = []
    def fetchone(self): return self.result[0] if self.result else None
    def fetchall(self): return self.result or []


class FakeConnection:
    def __init__(self, state): self.state=state
    def __enter__(self): return self
    def __exit__(self, *_): return False
    def cursor(self, row_factory=None): return FakeCursor(self.state)


def repository(monkeypatch, **state_overrides):
    repo = PostgresRepository("postgresql://test.invalid/postgres", "hmac-test")
    state = {"queries":[], "execution_id":str(uuid4()), **state_overrides}
    monkeypatch.setattr(repo.psycopg, "connect", lambda *args, **kwargs: (state.setdefault("connect_args",kwargs), FakeConnection(state))[1])
    return repo, state


def example_execution(execution_id):
    return ExecutionResponse(execution_id=execution_id, workflow_key="case_intake", model_key="gemma-4-31b",
        provider="openrouter", model_id="google/gemma-4-31b-it", prompt_version="v1", status=ExecutionStatus.succeeded,
        result=WorkflowResult(summary="Synthetic evaluation", established_facts=[], inferences=[], missing_information=[],
            contradictions=[], risks_or_limitations=[], recommended_actions=[], human_review_questions=[],
            next_question=None, uncertainty_notes=[]), created_at=datetime.now(timezone.utc))


@pytest.mark.asyncio
async def test_database_readiness_checks_expected_public_tables_columns_and_privileges(monkeypatch):
    repo, state = repository(monkeypatch)
    assert await repo.check_database_readiness() is True
    sql = "\n".join(query for query,_ in state["queries"])
    assert "public.ai_eval_executions" in sql and "public.ai_eval_feedback" in sql
    assert "ai_eval.executions" not in sql and "ai_eval.feedback" not in sql
    assert "search_path" not in state["connect_args"].get("options", "")
    assert state["connect_args"]["connect_timeout"] <= 5
    assert "statement_timeout" in state["connect_args"]["options"]


@pytest.mark.asyncio
async def test_database_readiness_accepts_catalog_range_inequalities(monkeypatch):
    repo, state = repository(monkeypatch)
    state["constraints"] = catalog_constraints()
    rating = next(row for row in state["constraints"] if "rating BETWEEN" in row["definition"])
    rating["definition"] = "CHECK (((rating >= 1) AND (rating <= 5)))"
    categories = next(row for row in state["constraints"] if "cardinality(categories)" in row["definition"])
    categories["definition"] = categories["definition"].replace(
        "cardinality(categories) BETWEEN 1 AND 7",
        "((cardinality(categories) >= 1) AND (cardinality(categories) <= 7))",
    )

    assert await repo.check_database_readiness() is True


@pytest.mark.asyncio
@pytest.mark.parametrize(("target", "bad_bounds"), [
    ("rating", "CHECK ((rating >= 0) AND (rating <= 5))"),
    ("cardinality(categories)", "CHECK ((cardinality(categories) >= 1) AND (cardinality(categories) <= 8) AND categories <@ ARRAY['accuracy'::text,'groundedness'::text,'uncertainty'::text,'completeness'::text,'usefulness'::text,'safety'::text,'other'::text])"),
])
async def test_database_readiness_rejects_incorrect_range_inequalities(monkeypatch, target, bad_bounds):
    repo, state = repository(monkeypatch)
    state["constraints"] = catalog_constraints()
    row = next(row for row in state["constraints"] if target in row["definition"])
    row["definition"] = bad_bounds

    assert await repo.check_database_readiness() is False


@pytest.mark.asyncio
async def test_execution_insert_and_read_use_public_tables(monkeypatch):
    repo, state = repository(monkeypatch)
    execution = example_execution(state["execution_id"])
    await repo.save_execution(execution, "synthetic-1")
    row = await repo.get_execution(state["execution_id"])
    assert row.model_key == execution.model_key
    sql = "\n".join(query for query,_ in state["queries"])
    assert "INSERT INTO public.ai_eval_executions" in sql
    assert "FROM public.ai_eval_executions" in sql
    assert "ai_eval.executions" not in sql


@pytest.mark.asyncio
async def test_feedback_insert_duplicate_and_retrieval_use_public_table(monkeypatch):
    repo, state = repository(monkeypatch)
    feedback = FeedbackRequest(rating=5,categories=["accuracy"],session_id="test-session-identifier-0001")
    saved = await repo.save_feedback(state["execution_id"], feedback)
    assert saved.execution_id == state["execution_id"]
    entries = await repo.list_feedback(state["execution_id"])
    assert len(entries) == 1 and entries[0].rating == 5
    state["duplicate"] = True
    with pytest.raises(ValueError, match="duplicate_feedback"):
        await repo.save_feedback(state["execution_id"], feedback)
    sql = "\n".join(query for query,_ in state["queries"])
    assert "INSERT INTO public.ai_eval_feedback" in sql
    assert "FROM public.ai_eval_feedback" in sql
    assert "ON CONFLICT (execution_id, session_hash) DO NOTHING" in sql
    assert "ai_eval.feedback" not in sql


@pytest.mark.asyncio
async def test_failed_execution_reason_is_saved_in_error_json(monkeypatch):
    repo, state = repository(monkeypatch)
    execution = ExecutionResponse(execution_id=state["execution_id"], workflow_key="case_intake", model_key="gemma-4-31b",
        provider="openrouter", model_id="google/gemma-4-31b-it", prompt_version="v1", status=ExecutionStatus.failed,
        error=ErrorInfo(code="invalid_model_output", message="The model response did not match the required workflow contract.",
            failure_reason="schema_validation"), created_at=datetime.now(timezone.utc))
    await repo.save_execution(execution, None)
    insert = next(params for query, params in state["queries"] if query.startswith("INSERT INTO public.ai_eval_executions"))
    assert json.loads(insert[9])["failure_reason"] == "schema_validation"


@pytest.mark.asyncio
async def test_missing_execution_rejects_feedback(monkeypatch):
    repo, _ = repository(monkeypatch, execution_exists=False)
    feedback = FeedbackRequest(rating=5,categories=["accuracy"],session_id="test-session-identifier-0001")
    from app.core.errors import NotFoundError
    with pytest.raises(NotFoundError): await repo.save_feedback(str(uuid4()), feedback)


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [ConnectionError("connection secret must not be logged"), PermissionError("permission detail secret must not be logged")])
async def test_database_connection_and_permission_failures_are_safe(caplog, monkeypatch, failure):
    repo, state = repository(monkeypatch, error=failure)
    assert await repo.check_database_readiness() is False
    assert await repo.readiness() == (False,"evaluation_tables_unavailable")
    assert "secret must not be logged" not in caplog.text


@pytest.mark.asyncio
async def test_schema_mismatch_fails_readiness(monkeypatch):
    repo, state = repository(monkeypatch)
    original = FakeCursor.execute
    def mismatch(self, query, params=()):
        original(self,query,params)
        if "information_schema.columns" in query:
            self.result=[]
    monkeypatch.setattr(FakeCursor,"execute",mismatch)
    assert await repo.check_database_readiness() is False


@pytest.mark.asyncio
async def test_constraint_or_rls_policy_mismatch_fails_readiness(monkeypatch):
    repo, state = repository(monkeypatch)
    bad_constraints = catalog_constraints()
    category = next(row for row in bad_constraints if "categories" in row["definition"])
    category["definition"] = category["definition"].replace("categories <@", "categories =")
    state["constraints"] = bad_constraints
    assert await repo.check_database_readiness() is False

    repo, state = repository(monkeypatch)
    state["rls"] = [{"relname":"ai_eval_executions", "relrowsecurity":True},
        {"relname":"ai_eval_feedback", "relrowsecurity":False}]
    assert await repo.check_database_readiness() is False

    repo, state = repository(monkeypatch)
    state["restricted_role_grants"] = [{"rolname":"anon", "executions_select":True, "executions_insert":False,
        "feedback_select":False, "feedback_insert":False}]
    assert await repo.check_database_readiness() is False

    repo, state = repository(monkeypatch)
    state["current_roles"] = [{"rolname":"unrelated_role"}]
    assert await repo.check_database_readiness() is False

    repo, state = repository(monkeypatch)
    state["policies"] = [dict(p, roles=["anon"]) for p in EXPECTED_POLICIES]
    assert await repo.check_database_readiness() is False


@pytest.mark.asyncio
async def test_readiness_check_is_bounded(monkeypatch):
    import app.services.persistence as persistence
    repo = PostgresRepository("postgresql://test.invalid/postgres", "secret")
    monkeypatch.setattr(persistence, "DB_OPERATION_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(repo, "_check_tables_sync", lambda: time.sleep(0.05) or True)
    assert await repo.check_database_readiness() is False


@pytest.mark.asyncio
async def test_feedback_requires_hmac_key(monkeypatch):
    repo, _ = repository(monkeypatch)
    repo.hmac_secret = None
    with pytest.raises(PersistenceUnavailable, match="FEEDBACK_HMAC_SECRET"):
        await repo.save_feedback(str(uuid4()), FeedbackRequest(rating=3,categories=["other"],session_id="test-session-identifier-0001"))


@pytest.mark.asyncio
async def test_database_can_be_reachable_but_feedback_readiness_requires_hmac(monkeypatch):
    repo, _ = repository(monkeypatch)
    repo.hmac_secret = None
    assert await repo.readiness() == (False,"FEEDBACK_HMAC_SECRET")


@pytest.mark.asyncio
async def test_postgres_attachment_lifecycle_and_execution_linkage(monkeypatch):
    """Mocked test: verifies PostgresRepository SQL for attachment creation, state transition, and execution linking."""
    from datetime import timedelta
    from app.schemas import AttachmentLifecycleStatus, AttachmentRecord, OptimizationStatus

    repo, state = repository(monkeypatch)
    now = datetime.now(timezone.utc)
    att_id = str(uuid4())
    session_hash = repo.hash_session("a" * 48)
    record = AttachmentRecord(
        attachment_id=att_id,
        session_hash=session_hash,
        idempotency_key="idem-key-12345678",
        filename="passport.pdf",
        content_type="application/pdf",
        file_kind="pdf",
        original_size_bytes=1024,
        original_sha256="a" * 64,
        stored_size_bytes=1024,
        stored_sha256="a" * 64,
        optimization_status=OptimizationStatus.unchanged_original,
        optimization_method="original_retained_lossless_policy",
        optimization_metadata={"optimized": False, "page_count": 1, "bytes_saved": 0},
        cloudinary_asset_id=None,
        cloudinary_public_id=f"immigration-workbench/{att_id.replace('-', '')}.pdf",
        cloudinary_resource_type="raw",
        cloudinary_version=None,
        delivery_type="authenticated",
        status=AttachmentLifecycleStatus.uploading,
        failure_code=None,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(hours=1),
    )

    row_dict = {
        "id": att_id,
        "session_hash": record.session_hash,
        "idempotency_key": record.idempotency_key,
        "filename": record.filename,
        "content_type": record.content_type,
        "file_kind": record.file_kind,
        "original_size_bytes": record.original_size_bytes,
        "original_sha256": record.original_sha256,
        "stored_size_bytes": record.stored_size_bytes,
        "stored_sha256": record.stored_sha256,
        "optimization_status": record.optimization_status.value,
        "optimization_method": record.optimization_method,
        "optimization_metadata": record.optimization_metadata,
        "cloudinary_asset_id": None,
        "cloudinary_public_id": record.cloudinary_public_id,
        "cloudinary_resource_type": record.cloudinary_resource_type,
        "cloudinary_version": None,
        "delivery_type": "authenticated",
        "status": "uploading",
        "failure_code": None,
        "created_at": now,
        "updated_at": now,
        "expires_at": record.expires_at,
    }

    original_execute = FakeCursor.execute

    def attachment_aware_execute(self, query, params=()):
        original_execute(self, query, params)
        normalized = " ".join(query.split())
        if normalized.startswith("INSERT INTO public.ai_eval_attachments"):
            self.result = [dict(row_dict)]
        elif normalized.startswith("UPDATE public.ai_eval_attachments"):
            row_dict["status"] = params[0]
            row_dict["cloudinary_asset_id"] = params[1]
            row_dict["cloudinary_version"] = params[2]
            row_dict["failure_code"] = params[3]
            self.result = [dict(row_dict)]
        elif normalized.startswith("SELECT id, session_hash, idempotency_key") and "WHERE id =" in normalized:
            self.result = [dict(row_dict)]
        elif normalized.startswith("SELECT attachment_id FROM public.ai_eval_execution_attachments"):
            self.result = [{"attachment_id": att_id}]

    monkeypatch.setattr(FakeCursor, "execute", attachment_aware_execute)

    created = await repo.create_attachment(record)
    assert created.status == AttachmentLifecycleStatus.uploading
    ready = await repo.update_attachment_status(
        att_id,
        status=AttachmentLifecycleStatus.ready,
        cloudinary_asset_id="asset-xyz",
        cloudinary_version=7,
    )
    assert ready.status == AttachmentLifecycleStatus.ready
    assert ready.cloudinary_asset_id == "asset-xyz"

    fetched = await repo.get_attachment(att_id)
    assert fetched.attachment_id == att_id and fetched.status == AttachmentLifecycleStatus.ready

    execution = example_execution(state["execution_id"])
    await repo.save_execution(execution, "synthetic-1", attachment_ids=[att_id])
    linked_ids = await repo.list_execution_attachments(state["execution_id"])
    assert linked_ids == [att_id]
    sql = "\n".join(q for q, _ in state["queries"])
    assert "INSERT INTO public.ai_eval_attachments" in sql
    assert "UPDATE public.ai_eval_attachments" in sql
    assert "INSERT INTO public.ai_eval_execution_attachments" in sql


@pytest.mark.asyncio
async def test_postgres_persists_pipeline_stages_with_execution(monkeypatch):
    """Mocked test: verifies stage rows are inserted in the same transaction and read back."""
    from datetime import datetime, timezone
    from app.schemas import ExecutionStage, ExecutionStatus

    repo, state = repository(monkeypatch)
    execution = example_execution(state["execution_id"])
    execution = execution.model_copy(update={
        "pipeline": "ocr_first",
        "extraction_model_key": "deepseek-ocr-2",
        "extraction_model_id": "deepseek/deepseek-ocr-2",
        "extraction_provider": "novita",
        "stages": [
            ExecutionStage(stage_ordinal=1, pipeline="ocr_first", stage_role="ocr_extraction",
                model_key="deepseek-ocr-2", provider="novita", model_id="deepseek/deepseek-ocr-2",
                status=ExecutionStatus.succeeded, latency_ms=1200, metadata={"extracted_characters": 40}),
            ExecutionStage(stage_ordinal=2, pipeline="ocr_first", stage_role="structured_evaluation",
                model_key="gemma-4-31b", provider="openrouter", model_id="google/gemma-4-31b-it",
                status=ExecutionStatus.succeeded, latency_ms=900, metadata={}),
        ],
    })
    await repo.save_execution(execution, "synthetic-1")
    sql = "\n".join(q for q, _ in state["queries"])
    assert "INSERT INTO public.ai_eval_execution_stages" in sql
    stage_params = [params for q, params in state["queries"] if q.startswith("INSERT INTO public.ai_eval_execution_stages")]
    assert len(stage_params) == 2
    assert stage_params[0][2] == "ocr_first" and stage_params[0][3] == "ocr_extraction"
    assert stage_params[1][3] == "structured_evaluation"
