import asyncio
import hashlib
import hmac
import json
import logging
import re
from datetime import datetime, timezone
from typing import Protocol
from uuid import uuid4

from ..core.config import Settings
from ..core.errors import NotFoundError, PersistenceUnavailable
from ..schemas import (ExecutionRecord, ExecutionResponse, FeedbackRecord, FeedbackRequest,
                       FeedbackResponse)

logger = logging.getLogger(__name__)
DB_CONNECT_TIMEOUT_SECONDS = 3
DB_OPERATION_TIMEOUT_SECONDS = 5
EXPECTED_FEEDBACK_CATEGORIES = {"accuracy", "groundedness", "uncertainty", "completeness", "usefulness", "safety", "other"}


def _compact_sql(expression: str | None) -> str:
    """Normalize catalog-rendered check expressions for whitespace/cast-independent checks."""
    value = (expression or "").lower().replace('::text', '').replace('::integer', '').replace('::smallint', '')
    return re.sub(r'[\s()"`]', '', value)


def _has_enum_check(checks: list[dict], column: str, allowed: set[str]) -> bool:
    for check in checks:
        definition = check.get("definition", "")
        if column in definition:
            values = set(re.findall(r"'([^']*)'", definition))
            if values == allowed:
                return True
    return False


def _has_check(checks: list[dict], required_fragments: tuple[str, ...]) -> bool:
    normalized = " ".join(_compact_sql(row.get("definition")) for row in checks)
    return all(fragment in normalized for fragment in required_fragments)


def _has_range_check(checks: list[dict], expression: str, lower: int, upper: int) -> bool:
    """Accept BETWEEN and equivalent explicit inclusive bounds in one check."""
    column = _compact_sql(expression)
    accepted = (
        f"{column}between{lower}and{upper}",
        f"{column}>={lower}and{column}<={upper}",
        f"{column}<={upper}and{column}>={lower}",
    )
    return any(any(fragment in _compact_sql(row.get("definition")) for fragment in accepted)
        for row in checks)


class Repository(Protocol):
    async def check_database_readiness(self) -> bool: ...
    async def readiness(self) -> tuple[bool, str | None]: ...
    async def save_execution(self, execution: ExecutionResponse, scenario_id: str | None) -> None: ...
    async def get_execution(self, execution_id: str) -> ExecutionRecord: ...
    async def save_feedback(self, execution_id: str, payload: FeedbackRequest) -> FeedbackResponse: ...
    async def list_feedback(self, execution_id: str) -> list[FeedbackRecord]: ...


class MemoryRepository:
    """Process-local test adapter only. Never use for shared staging persistence."""
    def __init__(self):
        self.available = True
        self.executions: dict[str, ExecutionRecord] = {}
        self.feedback: dict[str, FeedbackResponse] = {}
        self.feedback_payloads: dict[str, FeedbackRecord] = {}
        self.idempotency: set[str] = set()

    async def check_database_readiness(self) -> bool:
        return True

    async def readiness(self) -> tuple[bool, str | None]:
        return False, "test_adapter"

    async def save_execution(self, execution, scenario_id=None):
        self.executions[execution.execution_id] = ExecutionRecord(**execution.model_dump())

    async def get_execution(self, execution_id):
        if execution_id not in self.executions:
            raise NotFoundError()
        return self.executions[execution_id]

    async def save_feedback(self, execution_id, payload):
        if execution_id not in self.executions:
            raise NotFoundError()
        fingerprint = hashlib.sha256(f"{execution_id}:{payload.session_id}".encode()).hexdigest()
        if fingerprint in self.idempotency:
            raise ValueError("duplicate_feedback")
        self.idempotency.add(fingerprint)
        obj = FeedbackResponse(feedback_id=str(uuid4()), execution_id=execution_id, created_at=datetime.now(timezone.utc))
        self.feedback[obj.feedback_id] = obj
        self.feedback_payloads[obj.feedback_id] = FeedbackRecord(feedback_id=obj.feedback_id, execution_id=execution_id,
            rating=payload.rating, categories=payload.categories, written_feedback=payload.written_feedback,
            created_at=obj.created_at)
        return obj

    async def list_feedback(self, execution_id):
        if execution_id not in self.executions:
            raise NotFoundError()
        return [item for item in self.feedback_payloads.values() if item.execution_id == execution_id]


class PostgresRepository:
    """Direct PostgreSQL adapter restricted in code to the two public evaluation tables."""
    def __init__(self, url: str, hmac_secret: str | None):
        self.available = True
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise PersistenceUnavailable("Install psycopg[binary] for PostgreSQL persistence") from exc
        self.psycopg, self.dict_row = psycopg, dict_row
        self.url, self.hmac_secret = url, hmac_secret

    def _connect(self):
        return self.psycopg.connect(
            self.url,
            connect_timeout=DB_CONNECT_TIMEOUT_SECONDS,
            options="-c statement_timeout=3000",
        )

    async def _run(self, query: str, params=(), *, returning=False):
        def work():
            with self._connect() as conn:
                with conn.cursor(row_factory=self.dict_row) as cur:
                    cur.execute(query, params)
                    return cur.fetchall() if returning == "all" else (cur.fetchone() if returning else None)
        try:
            return await asyncio.wait_for(asyncio.to_thread(work), timeout=DB_OPERATION_TIMEOUT_SECONDS)
        except Exception as exc:
            logger.warning("Evaluation database operation failed (%s)", type(exc).__name__)
            raise PersistenceUnavailable() from exc

    def _check_tables_sync(self) -> bool:
        with self._connect() as conn:
            with conn.cursor(row_factory=self.dict_row) as cur:
                cur.execute("""SELECT
                    has_schema_privilege(current_user, 'public', 'USAGE') AS schema_usage,
                    has_table_privilege(current_user, 'public.ai_eval_executions', 'SELECT') AS executions_select,
                    has_table_privilege(current_user, 'public.ai_eval_executions', 'INSERT') AS executions_insert,
                    has_table_privilege(current_user, 'public.ai_eval_feedback', 'SELECT') AS feedback_select,
                    has_table_privilege(current_user, 'public.ai_eval_feedback', 'INSERT') AS feedback_insert""")
                privileges = cur.fetchone()
                if not privileges or not all(privileges.values()):
                    return False

                cur.execute("""SELECT rolname,
                    has_table_privilege(oid, 'public.ai_eval_executions', 'SELECT') AS executions_select,
                    has_table_privilege(oid, 'public.ai_eval_executions', 'INSERT') AS executions_insert,
                    has_table_privilege(oid, 'public.ai_eval_feedback', 'SELECT') AS feedback_select,
                    has_table_privilege(oid, 'public.ai_eval_feedback', 'INSERT') AS feedback_insert
                    FROM pg_roles WHERE rolname IN ('anon','authenticated','service_role')""")
                for role in cur.fetchall():
                    if any(role[key] for key in ("executions_select", "executions_insert", "feedback_select", "feedback_insert")):
                        return False

                expected = {
                    "ai_eval_executions": {
                        "id":("uuid","NO",None), "workflow_key":("text","NO",None), "model_key":("text","NO",None),
                        "provider":("text","NO",None), "model_id":("text","NO",None), "prompt_version":("text","NO",None),
                        "scenario_id":("text","YES",None), "status":("text","NO",None), "result_json":("jsonb","YES",None),
                        "error_json":("jsonb","YES",None), "latency_ms":("integer","YES",None),
                        "input_tokens":("integer","YES",None), "output_tokens":("integer","YES",None),
                        "created_at":("timestamp with time zone","NO","now()"),
                    },
                    "ai_eval_feedback": {
                        "id":("uuid","NO","gen_random_uuid()"), "execution_id":("uuid","NO",None),
                        "rating":("smallint","NO",None), "categories":("ARRAY","NO",None),
                        "written_feedback":("text","YES",None), "evaluator_hash":("text","YES",None),
                        "session_hash":("text","NO",None), "created_at":("timestamp with time zone","NO","now()"),
                    },
                }
                for table, required_columns in expected.items():
                    cur.execute("""SELECT column_name, data_type, is_nullable, column_default
                        FROM information_schema.columns WHERE table_schema='public' AND table_name=%s""", (table,))
                    actual = {row["column_name"]:row for row in cur.fetchall()}
                    if set(actual) != set(required_columns):
                        return False
                    for name, (data_type, nullable, expected_default) in required_columns.items():
                        column = actual[name]
                        if column["data_type"] != data_type or column["is_nullable"] != nullable:
                            return False
                        actual_default = column["column_default"]
                        if expected_default is None and actual_default is not None:
                            return False
                        if expected_default is not None and (actual_default is None or expected_default not in actual_default):
                            return False

                cur.execute("""SELECT tn.nspname || '.' || t.relname AS table_name, c.contype, c.convalidated,
                    pg_get_constraintdef(c.oid) AS definition,
                    ARRAY(SELECT a.attname FROM unnest(c.conkey) WITH ORDINALITY AS key(attnum, ord)
                        JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=key.attnum ORDER BY key.ord) AS columns,
                    CASE WHEN c.confrelid=0 THEN NULL ELSE rn.nspname || '.' || rt.relname END AS referenced_table,
                    ARRAY(SELECT a.attname FROM unnest(c.confkey) WITH ORDINALITY AS key(attnum, ord)
                        JOIN pg_attribute a ON a.attrelid=c.confrelid AND a.attnum=key.attnum ORDER BY key.ord) AS referenced_columns,
                    c.confdeltype
                    FROM pg_constraint c
                    JOIN pg_class t ON t.oid=c.conrelid
                    JOIN pg_namespace tn ON tn.oid=t.relnamespace
                    LEFT JOIN pg_class rt ON rt.oid=c.confrelid
                    LEFT JOIN pg_namespace rn ON rn.oid=rt.relnamespace
                    WHERE c.conrelid IN ('public.ai_eval_executions'::regclass, 'public.ai_eval_feedback'::regclass)""")
                constraints = cur.fetchall()
                checks = [row for row in constraints if row["contype"] == "c" and row["convalidated"]]
                execution_checks = [row for row in checks if row["table_name"] == "public.ai_eval_executions"]
                feedback_checks = [row for row in checks if row["table_name"] == "public.ai_eval_feedback"]
                if not (_has_enum_check(execution_checks, "workflow_key", {"documentation_intelligence", "case_intake", "case_intelligence"})
                        and _has_enum_check(execution_checks, "provider", {"openrouter", "novita"})
                        and _has_enum_check(execution_checks, "status", {"succeeded", "failed"})
                        and _has_check(execution_checks, ("status='succeeded'", "result_jsonisnotnull", "error_jsonisnull",
                            "status='failed'", "result_jsonisnull", "error_jsonisnotnull", "latency_ms>=0", "input_tokens>=0", "output_tokens>=0"))
                        and _has_range_check(feedback_checks, "rating", 1, 5)
                        and _has_range_check(feedback_checks, "cardinality(categories)", 1, 7)
                        and _has_check(feedback_checks, ("lengthwritten_feedback<=3000", "categories<@array"))
                        and any(set(re.findall(r"'([^']*)'", row.get("definition", ""))) == EXPECTED_FEEDBACK_CATEGORIES
                            and "categories" in row.get("definition", "") for row in feedback_checks)):
                    return False

                feedback_fk = any(row["contype"] == "f" and row["convalidated"]
                    and row["table_name"] == "public.ai_eval_feedback" and row["columns"] == ["execution_id"]
                    and row["referenced_table"] == "public.ai_eval_executions"
                    and row["referenced_columns"] == ["id"] and row["confdeltype"] == "r" for row in constraints)
                feedback_dedupe = any(row["contype"] == "u" and row["convalidated"]
                    and row["table_name"] == "public.ai_eval_feedback"
                    and row["columns"] == ["execution_id", "session_hash"] for row in constraints)
                if not (feedback_fk and feedback_dedupe):
                    return False
                primary_keys = {(row["table_name"], tuple(row["columns"])) for row in constraints
                    if row["contype"] == "p" and row["convalidated"]}
                if primary_keys != {("public.ai_eval_executions", ("id",)), ("public.ai_eval_feedback", ("id",))}:
                    return False

                cur.execute("""SELECT c.relname, c.relrowsecurity FROM pg_class c
                    JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname='public' AND c.relname IN ('ai_eval_executions','ai_eval_feedback')""")
                rls = {row["relname"]: row["relrowsecurity"] for row in cur.fetchall()}
                if rls != {"ai_eval_executions": True, "ai_eval_feedback": True}:
                    return False

                cur.execute("""SELECT r.rolname FROM pg_roles r WHERE pg_has_role(current_user, r.oid, 'MEMBER')""")
                current_roles = {row["rolname"] for row in cur.fetchall()} | {"public"}

                cur.execute("""SELECT tablename, roles, cmd, qual, with_check FROM pg_policies
                    WHERE schemaname='public' AND tablename IN ('ai_eval_executions','ai_eval_feedback')""")
                policies = cur.fetchall()
                for table in ("ai_eval_executions", "ai_eval_feedback"):
                    for command, predicate in (("SELECT", "qual"), ("INSERT", "with_check")):
                        if not any(policy["tablename"] == table and policy["cmd"] == command
                            and any(role in current_roles for role in policy["roles"]) and policy[predicate] == "true"
                            for policy in policies):
                            return False
                if any(set(policy["roles"]) & {"anon", "authenticated"} for policy in policies):
                    return False

                # SELECT * with LIMIT 0 verifies both relation existence and table-level access
                # without loading evaluation content or assuming column names.
                cur.execute("SELECT * FROM public.ai_eval_executions LIMIT 0")
                cur.execute("SELECT * FROM public.ai_eval_feedback LIMIT 0")
        return True

    async def check_database_readiness(self) -> bool:
        try:
            return await asyncio.wait_for(asyncio.to_thread(self._check_tables_sync), timeout=DB_OPERATION_TIMEOUT_SECONDS)
        except Exception as exc:
            logger.warning("Evaluation database readiness failed (%s)", type(exc).__name__)
            return False

    async def readiness(self) -> tuple[bool, str | None]:
        if not await self.check_database_readiness():
            return False, "evaluation_tables_unavailable"
        if not self.hmac_secret:
            return False, "FEEDBACK_HMAC_SECRET"
        return True, None

    async def save_execution(self, execution, scenario_id=None):
        result = execution.result.model_dump() if execution.result else None
        error = execution.error.model_dump() if execution.error else None
        await self._run("""INSERT INTO public.ai_eval_executions
            (id, workflow_key, model_key, provider, model_id, prompt_version, scenario_id, status, result_json, error_json, latency_ms, input_tokens, output_tokens)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s,%s)""",
            (execution.execution_id, execution.workflow_key, execution.model_key, execution.provider, execution.model_id,
             execution.prompt_version, scenario_id, execution.status.value, json.dumps(result) if result else None,
             json.dumps(error) if error else None, execution.latency_ms, execution.input_tokens, execution.output_tokens))

    async def get_execution(self, execution_id):
        row = await self._run("""SELECT id, workflow_key, model_key, provider, model_id, prompt_version,
            status, result_json, error_json, latency_ms, input_tokens, output_tokens, created_at
            FROM public.ai_eval_executions WHERE id=%s""", (execution_id,), returning=True)
        if row is None:
            raise NotFoundError()
        return ExecutionRecord(execution_id=str(row["id"]), workflow_key=row["workflow_key"], model_key=row["model_key"],
            provider=row["provider"], model_id=row["model_id"], prompt_version=row["prompt_version"], status=row["status"],
            result=row["result_json"], error=row["error_json"], latency_ms=row["latency_ms"], input_tokens=row["input_tokens"],
            output_tokens=row["output_tokens"], created_at=row["created_at"])

    async def save_feedback(self, execution_id, payload):
        if not self.hmac_secret:
            raise PersistenceUnavailable("FEEDBACK_HMAC_SECRET is required for feedback persistence")
        existing = await self._run("SELECT id FROM public.ai_eval_executions WHERE id=%s", (execution_id,), returning=True)
        if existing is None:
            raise NotFoundError()
        evaluator_hash = hmac.new(self.hmac_secret.encode(), (payload.evaluator_id or payload.session_id).encode(), hashlib.sha256).hexdigest()
        session_hash = hmac.new(self.hmac_secret.encode(), payload.session_id.encode(), hashlib.sha256).hexdigest()
        row = await self._run("""INSERT INTO public.ai_eval_feedback
            (execution_id, rating, categories, written_feedback, evaluator_hash, session_hash)
            VALUES (%s,%s,%s,%s,%s,%s)
            ON CONFLICT (execution_id, session_hash) DO NOTHING
            RETURNING id, created_at""",
            (execution_id, payload.rating, [c.value for c in payload.categories], payload.written_feedback, evaluator_hash, session_hash), returning=True)
        if row is None:
            raise ValueError("duplicate_feedback")
        return FeedbackResponse(feedback_id=str(row["id"]), execution_id=execution_id, created_at=row["created_at"])

    async def list_feedback(self, execution_id):
        if await self._run("SELECT id FROM public.ai_eval_executions WHERE id=%s", (execution_id,), returning=True) is None:
            raise NotFoundError()
        rows = await self._run("""SELECT id, execution_id, rating, categories, written_feedback, evaluator_hash, created_at
            FROM public.ai_eval_feedback WHERE execution_id=%s ORDER BY created_at""", (execution_id,), returning="all")
        return [FeedbackRecord(feedback_id=str(row["id"]), execution_id=str(row["execution_id"]), rating=row["rating"],
            categories=row["categories"], written_feedback=row["written_feedback"], evaluator_hash=row["evaluator_hash"], created_at=row["created_at"]) for row in rows]


def create_repository(settings: Settings) -> Repository:
    if settings.environment == "test":
        return MemoryRepository()
    if settings.database_url:
        return PostgresRepository(settings.database_url, settings.feedback_hmac_secret)
    return UnavailableRepository()


class UnavailableRepository:
    available = False

    async def check_database_readiness(self) -> bool:
        return False

    async def readiness(self) -> tuple[bool, str | None]:
        return False, "DATABASE_URL"

    async def save_execution(self, *args, **kwargs): raise PersistenceUnavailable()
    async def get_execution(self, *args, **kwargs): raise PersistenceUnavailable()
    async def save_feedback(self, *args, **kwargs): raise PersistenceUnavailable()
    async def list_feedback(self, *args, **kwargs): raise PersistenceUnavailable()
