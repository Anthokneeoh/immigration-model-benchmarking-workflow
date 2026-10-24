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
from ..schemas import (AttachmentLifecycleStatus, AttachmentRecord, ExecutionRecord, ExecutionResponse,
                       ExecutionStage, FeedbackRecord, FeedbackRequest, FeedbackResponse, OptimizationStatus)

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
    async def check_attachment_storage_readiness(self) -> bool: ...
    async def readiness(self) -> tuple[bool, str | None]: ...
    def hash_session(self, session_id: str) -> str: ...
    async def create_attachment(self, record: AttachmentRecord) -> AttachmentRecord: ...
    async def update_attachment_status(
        self,
        attachment_id: str,
        *,
        status: AttachmentLifecycleStatus,
        cloudinary_asset_id: str | None = None,
        cloudinary_version: int | None = None,
        failure_code: str | None = None,
    ) -> AttachmentRecord: ...
    async def get_attachment(self, attachment_id: str) -> AttachmentRecord: ...
    async def get_attachment_by_idempotency(self, session_hash: str, idempotency_key: str) -> AttachmentRecord | None: ...
    async def list_active_session_attachments(self, session_hash: str, now: datetime | None = None) -> list[AttachmentRecord]: ...
    async def list_execution_attachments(self, execution_id: str) -> list[str]: ...
    async def list_referenced_attachment_public_ids(self) -> set[str]: ...
    async def save_execution(self, execution: ExecutionResponse, scenario_id: str | None, attachment_ids: list[str] | None = None) -> None: ...
    async def get_execution(self, execution_id: str) -> ExecutionRecord: ...
    async def save_feedback(self, execution_id: str, payload: FeedbackRequest) -> FeedbackResponse: ...
    async def list_feedback(self, execution_id: str) -> list[FeedbackRecord]: ...


class MemoryRepository:
    """Process-local test adapter only. Never use for shared staging persistence."""
    def __init__(self, hmac_secret: str = "test-hmac-secret"):
        self.available = True
        self.attachment_storage_available = True
        self.hmac_secret = hmac_secret
        self.executions: dict[str, ExecutionRecord] = {}
        self.feedback: dict[str, FeedbackResponse] = {}
        self.feedback_payloads: dict[str, FeedbackRecord] = {}
        self.idempotency: set[str] = set()
        self.attachments: dict[str, AttachmentRecord] = {}
        self.attachment_idempotency: dict[tuple[str, str], str] = {}
        self.execution_attachments: dict[str, list[str]] = {}

    async def check_database_readiness(self) -> bool:
        return self.available

    async def check_attachment_storage_readiness(self) -> bool:
        return self.available and self.attachment_storage_available

    async def readiness(self) -> tuple[bool, str | None]:
        return False, "test_adapter"

    def hash_session(self, session_id: str) -> str:
        if not self.hmac_secret:
            raise PersistenceUnavailable("FEEDBACK_HMAC_SECRET is required for session hashing")
        return hmac.new(self.hmac_secret.encode(), session_id.encode(), hashlib.sha256).hexdigest()

    async def create_attachment(self, record: AttachmentRecord) -> AttachmentRecord:
        if not await self.check_attachment_storage_readiness():
            raise PersistenceUnavailable()
        key = (record.session_hash, record.idempotency_key)
        existing_id = self.attachment_idempotency.get(key)
        if existing_id and existing_id in self.attachments:
            return self.attachments[existing_id]
        if any(item.cloudinary_public_id == record.cloudinary_public_id for item in self.attachments.values()):
            raise ValueError("duplicate_attachment_public_id")
        stored = AttachmentRecord(**record.model_dump())
        self.attachments[stored.attachment_id] = stored
        self.attachment_idempotency[key] = stored.attachment_id
        return stored

    async def update_attachment_status(
        self,
        attachment_id: str,
        *,
        status: AttachmentLifecycleStatus,
        cloudinary_asset_id: str | None = None,
        cloudinary_version: int | None = None,
        failure_code: str | None = None,
    ) -> AttachmentRecord:
        if not await self.check_attachment_storage_readiness():
            raise PersistenceUnavailable()
        if attachment_id not in self.attachments:
            raise NotFoundError("Attachment record not found")
        current = self.attachments[attachment_id]
        updated = current.model_copy(
            update={
                "status": status,
                "cloudinary_asset_id": cloudinary_asset_id if cloudinary_asset_id is not None else current.cloudinary_asset_id,
                "cloudinary_version": cloudinary_version if cloudinary_version is not None else current.cloudinary_version,
                "failure_code": failure_code,
                "updated_at": datetime.now(timezone.utc),
            }
        )
        self.attachments[attachment_id] = updated
        return updated

    async def get_attachment(self, attachment_id: str) -> AttachmentRecord:
        if not await self.check_attachment_storage_readiness():
            raise PersistenceUnavailable()
        record = self.attachments.get(attachment_id)
        if record is None:
            raise NotFoundError("Attachment record not found")
        return record

    async def get_attachment_by_idempotency(self, session_hash: str, idempotency_key: str) -> AttachmentRecord | None:
        if not await self.check_attachment_storage_readiness():
            raise PersistenceUnavailable()
        attachment_id = self.attachment_idempotency.get((session_hash, idempotency_key))
        return self.attachments.get(attachment_id) if attachment_id else None

    async def list_active_session_attachments(self, session_hash: str, now: datetime | None = None) -> list[AttachmentRecord]:
        if not await self.check_attachment_storage_readiness():
            raise PersistenceUnavailable()
        ref_now = now or datetime.now(timezone.utc)
        return [
            item
            for item in self.attachments.values()
            if item.session_hash == session_hash
            and item.status in {AttachmentLifecycleStatus.uploading, AttachmentLifecycleStatus.ready}
            and item.expires_at > ref_now
        ]

    async def list_execution_attachments(self, execution_id: str) -> list[str]:
        if execution_id not in self.executions:
            raise NotFoundError()
        return list(self.execution_attachments.get(execution_id, []))

    async def list_referenced_attachment_public_ids(self) -> set[str]:
        now = datetime.now(timezone.utc)
        linked_ids = {att_id for ids in self.execution_attachments.values() for att_id in ids}
        protected: set[str] = set()
        for item in self.attachments.values():
            if item.attachment_id in linked_ids or (
                item.status in {AttachmentLifecycleStatus.uploading, AttachmentLifecycleStatus.ready}
                and item.expires_at > now
            ):
                protected.add(item.cloudinary_public_id)
        return protected

    async def save_execution(self, execution, scenario_id=None, attachment_ids: list[str] | None = None):
        linked = list(attachment_ids or [])
        for attachment_id in linked:
            if attachment_id not in self.attachments:
                raise NotFoundError("Referenced attachment record does not exist")
        self.executions[execution.execution_id] = ExecutionRecord(
            **execution.model_dump(),
            attachment_ids=linked,
        )
        if linked:
            self.execution_attachments[execution.execution_id] = linked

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

    def hash_session(self, session_id: str) -> str:
        if not self.hmac_secret:
            raise PersistenceUnavailable("FEEDBACK_HMAC_SECRET is required for session hashing")
        return hmac.new(self.hmac_secret.encode(), session_id.encode(), hashlib.sha256).hexdigest()

    def _check_attachment_tables_sync(self) -> bool:
        with self._connect() as conn:
            with conn.cursor(row_factory=self.dict_row) as cur:
                cur.execute("""SELECT
                    has_schema_privilege(current_user, 'public', 'USAGE') AS schema_usage,
                    has_table_privilege(current_user, 'public.ai_eval_attachments', 'SELECT') AS attachments_select,
                    has_table_privilege(current_user, 'public.ai_eval_attachments', 'INSERT') AS attachments_insert,
                    has_column_privilege(current_user, 'public.ai_eval_attachments', 'status', 'UPDATE') AS update_status,
                    has_column_privilege(current_user, 'public.ai_eval_attachments', 'cloudinary_asset_id', 'UPDATE') AS update_asset_id,
                    has_column_privilege(current_user, 'public.ai_eval_attachments', 'cloudinary_version', 'UPDATE') AS update_version,
                    has_column_privilege(current_user, 'public.ai_eval_attachments', 'failure_code', 'UPDATE') AS update_failure,
                    has_column_privilege(current_user, 'public.ai_eval_attachments', 'updated_at', 'UPDATE') AS update_updated_at,
                    has_table_privilege(current_user, 'public.ai_eval_execution_attachments', 'SELECT') AS exec_attachments_select,
                    has_table_privilege(current_user, 'public.ai_eval_execution_attachments', 'INSERT') AS exec_attachments_insert""")
                privileges = cur.fetchone()
                if not privileges or not all(privileges.values()):
                    return False

                cur.execute("""SELECT rolname,
                    has_table_privilege(oid, 'public.ai_eval_attachments', 'SELECT') AS attachments_select,
                    has_table_privilege(oid, 'public.ai_eval_attachments', 'INSERT') AS attachments_insert,
                    has_table_privilege(oid, 'public.ai_eval_attachments', 'UPDATE') AS attachments_update,
                    has_table_privilege(oid, 'public.ai_eval_attachments', 'DELETE') AS attachments_delete,
                    has_table_privilege(oid, 'public.ai_eval_execution_attachments', 'SELECT') AS exec_attachments_select,
                    has_table_privilege(oid, 'public.ai_eval_execution_attachments', 'INSERT') AS exec_attachments_insert,
                    has_table_privilege(oid, 'public.ai_eval_execution_attachments', 'UPDATE') AS exec_attachments_update,
                    has_table_privilege(oid, 'public.ai_eval_execution_attachments', 'DELETE') AS exec_attachments_delete
                    FROM pg_roles WHERE rolname IN ('anon','authenticated','service_role')""")
                restricted_keys = ("attachments_select", "attachments_insert", "attachments_update", "attachments_delete",
                                   "exec_attachments_select", "exec_attachments_insert", "exec_attachments_update", "exec_attachments_delete")
                for role in cur.fetchall():
                    if any(role[key] for key in restricted_keys):
                        return False

                cur.execute("""SELECT c.relname, c.relrowsecurity FROM pg_class c
                    JOIN pg_namespace n ON n.oid=c.relnamespace
                    WHERE n.nspname='public' AND c.relname IN ('ai_eval_attachments','ai_eval_execution_attachments')""")
                rls = {row["relname"]: row["relrowsecurity"] for row in cur.fetchall()}
                if rls != {"ai_eval_attachments": True, "ai_eval_execution_attachments": True}:
                    return False

                cur.execute("""SELECT r.rolname FROM pg_roles r WHERE pg_has_role(current_user, r.oid, 'MEMBER')""")
                current_roles = {row["rolname"] for row in cur.fetchall()} | {"public"}
                cur.execute("""SELECT tablename, roles, cmd, qual, with_check FROM pg_policies
                    WHERE schemaname='public' AND tablename IN ('ai_eval_attachments','ai_eval_execution_attachments')""")
                policies = cur.fetchall()
                expected_policies = {
                    "ai_eval_attachments": (("SELECT", "qual"), ("INSERT", "with_check"), ("UPDATE", "with_check")),
                    "ai_eval_execution_attachments": (("SELECT", "qual"), ("INSERT", "with_check")),
                }
                for table, commands in expected_policies.items():
                    for command, predicate in commands:
                        if not any(policy["tablename"] == table and policy["cmd"] == command
                                   and any(role in current_roles for role in policy["roles"])
                                   and policy[predicate] == "true"
                                   for policy in policies):
                            return False
                if any(set(policy["roles"]) & {"anon", "authenticated"} for policy in policies):
                    return False

                cur.execute("SELECT * FROM public.ai_eval_attachments LIMIT 0")
                cur.execute("SELECT * FROM public.ai_eval_execution_attachments LIMIT 0")
                cur.execute("SELECT * FROM public.ai_eval_execution_stages LIMIT 0")
        return True

    async def check_attachment_storage_readiness(self) -> bool:
        try:
            return await asyncio.wait_for(asyncio.to_thread(self._check_attachment_tables_sync), timeout=DB_OPERATION_TIMEOUT_SECONDS)
        except Exception as exc:
            logger.warning("Attachment database readiness failed (%s)", type(exc).__name__)
            return False

    @staticmethod
    def _row_to_attachment(row: dict) -> AttachmentRecord:
        metadata = row.get("optimization_metadata")
        if isinstance(metadata, str):
            metadata = json.loads(metadata)
        return AttachmentRecord(
            attachment_id=str(row["id"]),
            session_hash=row["session_hash"],
            idempotency_key=row["idempotency_key"],
            filename=row["filename"],
            content_type=row["content_type"],
            file_kind=row["file_kind"],
            original_size_bytes=row["original_size_bytes"],
            original_sha256=row["original_sha256"],
            stored_size_bytes=row["stored_size_bytes"],
            stored_sha256=row["stored_sha256"],
            optimization_status=OptimizationStatus(row["optimization_status"]),
            optimization_method=row["optimization_method"],
            optimization_metadata=metadata or {},
            cloudinary_asset_id=row.get("cloudinary_asset_id"),
            cloudinary_public_id=row["cloudinary_public_id"],
            cloudinary_resource_type=row["cloudinary_resource_type"],
            cloudinary_version=row.get("cloudinary_version"),
            delivery_type=row.get("delivery_type", "authenticated"),
            status=AttachmentLifecycleStatus(row["status"]),
            failure_code=row.get("failure_code"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            expires_at=row["expires_at"],
        )

    async def create_attachment(self, record: AttachmentRecord) -> AttachmentRecord:
        row = await self._run(
            """INSERT INTO public.ai_eval_attachments (
                id, session_hash, idempotency_key, filename, content_type, file_kind,
                original_size_bytes, original_sha256, stored_size_bytes, stored_sha256,
                optimization_status, optimization_method, optimization_metadata,
                cloudinary_asset_id, cloudinary_public_id, cloudinary_resource_type,
                cloudinary_version, delivery_type, status, failure_code,
                created_at, updated_at, expires_at
            ) VALUES (
                %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s
            )
            ON CONFLICT (session_hash, idempotency_key) DO NOTHING
            RETURNING id, session_hash, idempotency_key, filename, content_type, file_kind,
                      original_size_bytes, original_sha256, stored_size_bytes, stored_sha256,
                      optimization_status, optimization_method, optimization_metadata,
                      cloudinary_asset_id, cloudinary_public_id, cloudinary_resource_type,
                      cloudinary_version, delivery_type, status, failure_code,
                      created_at, updated_at, expires_at""",
            (
                record.attachment_id,
                record.session_hash,
                record.idempotency_key,
                record.filename,
                record.content_type,
                record.file_kind,
                record.original_size_bytes,
                record.original_sha256,
                record.stored_size_bytes,
                record.stored_sha256,
                record.optimization_status.value,
                record.optimization_method,
                json.dumps(record.optimization_metadata),
                record.cloudinary_asset_id,
                record.cloudinary_public_id,
                record.cloudinary_resource_type,
                record.cloudinary_version,
                record.delivery_type,
                record.status.value,
                record.failure_code,
                record.created_at,
                record.updated_at,
                record.expires_at,
            ),
            returning=True,
        )
        if row is not None:
            return self._row_to_attachment(row)
        existing = await self.get_attachment_by_idempotency(record.session_hash, record.idempotency_key)
        if existing is None:
            raise PersistenceUnavailable("Attachment record could not be created or retrieved")
        return existing

    async def update_attachment_status(
        self,
        attachment_id: str,
        *,
        status: AttachmentLifecycleStatus,
        cloudinary_asset_id: str | None = None,
        cloudinary_version: int | None = None,
        failure_code: str | None = None,
    ) -> AttachmentRecord:
        row = await self._run(
            """UPDATE public.ai_eval_attachments
               SET status = %s,
                   cloudinary_asset_id = COALESCE(%s, cloudinary_asset_id),
                   cloudinary_version = COALESCE(%s, cloudinary_version),
                   failure_code = %s,
                   updated_at = now()
               WHERE id = %s
               RETURNING id, session_hash, idempotency_key, filename, content_type, file_kind,
                         original_size_bytes, original_sha256, stored_size_bytes, stored_sha256,
                         optimization_status, optimization_method, optimization_metadata,
                         cloudinary_asset_id, cloudinary_public_id, cloudinary_resource_type,
                         cloudinary_version, delivery_type, status, failure_code,
                         created_at, updated_at, expires_at""",
            (status.value, cloudinary_asset_id, cloudinary_version, failure_code, attachment_id),
            returning=True,
        )
        if row is None:
            raise NotFoundError("Attachment record not found")
        return self._row_to_attachment(row)

    async def get_attachment(self, attachment_id: str) -> AttachmentRecord:
        row = await self._run(
            """SELECT id, session_hash, idempotency_key, filename, content_type, file_kind,
                      original_size_bytes, original_sha256, stored_size_bytes, stored_sha256,
                      optimization_status, optimization_method, optimization_metadata,
                      cloudinary_asset_id, cloudinary_public_id, cloudinary_resource_type,
                      cloudinary_version, delivery_type, status, failure_code,
                      created_at, updated_at, expires_at
               FROM public.ai_eval_attachments WHERE id = %s""",
            (attachment_id,),
            returning=True,
        )
        if row is None:
            raise NotFoundError("Attachment record not found")
        return self._row_to_attachment(row)

    async def get_attachment_by_idempotency(self, session_hash: str, idempotency_key: str) -> AttachmentRecord | None:
        row = await self._run(
            """SELECT id, session_hash, idempotency_key, filename, content_type, file_kind,
                      original_size_bytes, original_sha256, stored_size_bytes, stored_sha256,
                      optimization_status, optimization_method, optimization_metadata,
                      cloudinary_asset_id, cloudinary_public_id, cloudinary_resource_type,
                      cloudinary_version, delivery_type, status, failure_code,
                      created_at, updated_at, expires_at
               FROM public.ai_eval_attachments
               WHERE session_hash = %s AND idempotency_key = %s""",
            (session_hash, idempotency_key),
            returning=True,
        )
        return self._row_to_attachment(row) if row is not None else None

    async def list_active_session_attachments(self, session_hash: str, now: datetime | None = None) -> list[AttachmentRecord]:
        ref_now = now or datetime.now(timezone.utc)
        rows = await self._run(
            """SELECT id, session_hash, idempotency_key, filename, content_type, file_kind,
                      original_size_bytes, original_sha256, stored_size_bytes, stored_sha256,
                      optimization_status, optimization_method, optimization_metadata,
                      cloudinary_asset_id, cloudinary_public_id, cloudinary_resource_type,
                      cloudinary_version, delivery_type, status, failure_code,
                      created_at, updated_at, expires_at
               FROM public.ai_eval_attachments
               WHERE session_hash = %s
                 AND status IN ('uploading', 'ready')
                 AND expires_at > %s
               ORDER BY created_at""",
            (session_hash, ref_now),
            returning="all",
        )
        return [self._row_to_attachment(row) for row in (rows or [])]

    async def list_execution_attachments(self, execution_id: str) -> list[str]:
        rows = await self._run(
            """SELECT attachment_id FROM public.ai_eval_execution_attachments
               WHERE execution_id = %s ORDER BY ordinal""",
            (execution_id,),
            returning="all",
        )
        return [str(row["attachment_id"]) for row in (rows or [])]

    async def list_referenced_attachment_public_ids(self) -> set[str]:
        rows = await self._run(
            """SELECT DISTINCT a.cloudinary_public_id
               FROM public.ai_eval_attachments a
               LEFT JOIN public.ai_eval_execution_attachments ea ON ea.attachment_id = a.id
               WHERE ea.execution_id IS NOT NULL
                  OR (a.status IN ('uploading', 'ready') AND a.expires_at > now())""",
            returning="all",
        )
        return {row["cloudinary_public_id"] for row in (rows or []) if row.get("cloudinary_public_id")}

    async def save_execution(self, execution, scenario_id=None, attachment_ids: list[str] | None = None):
        result = execution.result.model_dump() if execution.result else None
        error = execution.error.model_dump() if execution.error else None
        linked = list(attachment_ids or [])
        stages = list(execution.stages or [])

        def work():
            with self._connect() as conn:
                with conn.cursor(row_factory=self.dict_row) as cur:
                    cur.execute("""INSERT INTO public.ai_eval_executions
                        (id, workflow_key, model_key, provider, model_id, prompt_version, scenario_id, status, result_json, error_json, latency_ms, input_tokens, output_tokens)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s,%s)""",
                        (execution.execution_id, execution.workflow_key, execution.model_key, execution.provider, execution.model_id,
                         execution.prompt_version, scenario_id, execution.status.value, json.dumps(result) if result else None,
                         json.dumps(error) if error else None, execution.latency_ms, execution.input_tokens, execution.output_tokens))
                    for ordinal, attachment_id in enumerate(linked, 1):
                        cur.execute("""INSERT INTO public.ai_eval_execution_attachments
                            (execution_id, attachment_id, ordinal) VALUES (%s, %s, %s)""",
                            (execution.execution_id, attachment_id, ordinal))
                    for stage in stages:
                        cur.execute("""INSERT INTO public.ai_eval_execution_stages
                            (execution_id, stage_ordinal, pipeline, stage_role, model_key, provider, model_id, status, failure_code, latency_ms, metadata)
                            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)""",
                            (execution.execution_id, stage.stage_ordinal, stage.pipeline, stage.stage_role, stage.model_key,
                             stage.provider, stage.model_id, stage.status.value, stage.failure_code, stage.latency_ms,
                             json.dumps(stage.metadata)))

        try:
            await asyncio.wait_for(asyncio.to_thread(work), timeout=DB_OPERATION_TIMEOUT_SECONDS)
        except Exception as exc:
            logger.warning("Evaluation database operation failed (%s)", type(exc).__name__)
            raise PersistenceUnavailable() from exc

    async def get_execution(self, execution_id):
        row = await self._run("""SELECT id, workflow_key, model_key, provider, model_id, prompt_version,
            status, result_json, error_json, latency_ms, input_tokens, output_tokens, created_at
            FROM public.ai_eval_executions WHERE id=%s""", (execution_id,), returning=True)
        if row is None:
            raise NotFoundError()
        stage_rows = await self._run("""SELECT stage_ordinal, pipeline, stage_role, model_key, provider, model_id,
            status, failure_code, latency_ms, metadata FROM public.ai_eval_execution_stages
            WHERE execution_id=%s ORDER BY stage_ordinal""", (execution_id,), returning="all")
        stages = [ExecutionStage(
            stage_ordinal=item["stage_ordinal"], pipeline=item["pipeline"], stage_role=item["stage_role"],
            model_key=item["model_key"], provider=item["provider"], model_id=item["model_id"],
            status=item["status"], failure_code=item.get("failure_code"), latency_ms=item.get("latency_ms"),
            metadata=item.get("metadata") or {},
        ) for item in (stage_rows or [])]
        ocr_stage = next((item for item in stages if item.stage_role == "ocr_extraction"), None)
        return ExecutionRecord(execution_id=str(row["id"]), workflow_key=row["workflow_key"], model_key=row["model_key"],
            provider=row["provider"], model_id=row["model_id"], prompt_version=row["prompt_version"], status=row["status"],
            result=row["result_json"], error=row["error_json"],
            pipeline=stages[0].pipeline if stages else "direct",
            extraction_model_key=ocr_stage.model_key if ocr_stage else None,
            extraction_model_id=ocr_stage.model_id if ocr_stage else None,
            extraction_provider=ocr_stage.provider if ocr_stage else None,
            extraction_latency_ms=ocr_stage.latency_ms if ocr_stage else None,
            stages=stages,
            latency_ms=row["latency_ms"], input_tokens=row["input_tokens"],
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

    async def check_attachment_storage_readiness(self) -> bool:
        return False

    async def readiness(self) -> tuple[bool, str | None]:
        return False, "DATABASE_URL"

    def hash_session(self, session_id: str) -> str: raise PersistenceUnavailable()
    async def create_attachment(self, *args, **kwargs): raise PersistenceUnavailable()
    async def update_attachment_status(self, *args, **kwargs): raise PersistenceUnavailable()
    async def get_attachment(self, *args, **kwargs): raise PersistenceUnavailable()
    async def get_attachment_by_idempotency(self, *args, **kwargs): raise PersistenceUnavailable()
    async def list_active_session_attachments(self, *args, **kwargs): raise PersistenceUnavailable()
    async def list_execution_attachments(self, *args, **kwargs): raise PersistenceUnavailable()
    async def list_referenced_attachment_public_ids(self, *args, **kwargs): raise PersistenceUnavailable()
    async def save_execution(self, *args, **kwargs): raise PersistenceUnavailable()
    async def get_execution(self, *args, **kwargs): raise PersistenceUnavailable()
    async def save_feedback(self, *args, **kwargs): raise PersistenceUnavailable()
    async def list_feedback(self, *args, **kwargs): raise PersistenceUnavailable()
