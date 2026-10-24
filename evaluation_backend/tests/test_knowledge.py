import json

import pytest

from app.core.workflows import load_prompt
from app.services.knowledge import KNOWLEDGE_ROOT, build_knowledge_prompt, retrieve

US_PASSAGE = (
    "# H-4 Dependent Spouse Employment\n"
    "An H-4 dependent spouse may apply for an Employment Authorization Document (EAD) "
    "when the H-1B principal has qualifying status. The application uses Form I-765.\n\n"
    "## Filing\n"
    "Filing must be done with the correct supporting evidence and fee for the category.\n"
)

CONFLICT_PASSAGE_A = (
    "# H-4 Spouse Filing Window\n"
    "The H-4 dependent spouse filing window opens 90 days before the principal's validity period.\n"
)
CONFLICT_PASSAGE_B = (
    "# H-4 Spouse Filing Window\n"
    "The H-4 dependent spouse filing window opens 60 days before the principal's validity period.\n"
)


def _make_kb(tmp_path, sources):
    refs = tmp_path / "references"
    refs.mkdir()
    manifest_sources = []
    for s in sources:
        (refs / s["path"]).write_text(s["body"], encoding="utf-8")
        manifest_sources.append({
            "source_id": s["source_id"], "version": s["version"], "owner": "test-reviewer",
            "review_date": s["review_date"], "workflows": s["workflows"],
            "status": s["status"], "path": f"references/{s['path']}",
        })
    (tmp_path / "manifest.json").write_text(
        json.dumps({"schema_version": 1, "sources": manifest_sources}), encoding="utf-8"
    )


def test_retrieve_returns_relevant_approved_passage_with_metadata(tmp_path):
    _make_kb(tmp_path, [{
        "source_id": "us-h4-ead", "version": "3", "review_date": "2026-01-15",
        "workflows": ["case_intake", "case_intelligence"], "status": "approved",
        "path": "h4_ead.md", "body": US_PASSAGE,
    }])
    results = retrieve("case_intelligence", "Can my H-4 dependent spouse get a work permit (EAD)?", root=tmp_path)
    assert results
    top = results[0]
    assert top.source_id == "us-h4-ead"
    assert top.review_date == "2026-01-15"
    assert "H-4" in top.heading
    assert "I-765" in top.text


def test_retrieve_ignores_unapproved_and_other_workflow_sources(tmp_path):
    _make_kb(tmp_path, [
        {"source_id": "draft-src", "version": "1", "review_date": "2026-01-01",
         "workflows": ["case_intelligence"], "status": "draft", "path": "draft.md", "body": "H-4 dependent spouse work permit EAD form"},
        {"source_id": "other-wf", "version": "1", "review_date": "2026-01-01",
         "workflows": ["documentation_intelligence"], "status": "approved", "path": "other.md", "body": "H-4 dependent spouse work permit EAD form"},
        {"source_id": "approved-src", "version": "1", "review_date": "2026-01-01",
         "workflows": ["case_intelligence"], "status": "approved", "path": "ok.md", "body": "H-4 dependent spouse work permit EAD form"},
    ])
    results = retrieve("case_intelligence", "H-4 dependent spouse work permit EAD", root=tmp_path)
    assert [p.source_id for p in results] == ["approved-src"]


def test_retrieve_returns_empty_for_the_empty_production_manifest():
    # The live knowledge base has no approved sources, so retrieval must abstain.
    assert json.loads((KNOWLEDGE_ROOT / "manifest.json").read_text())["sources"] == []
    assert retrieve("case_intake", "H-1B dependent spouse work permit", root=KNOWLEDGE_ROOT) == []


def test_build_prompt_abstains_and_cites_nothing_when_no_material():
    text, sources = build_knowledge_prompt("case_intake", "What is the H-1B cap?", root=KNOWLEDGE_ROOT)
    assert sources == []
    assert "No approved knowledge-base passage" in text
    assert "does not confirm" in text or "does not provide evidence" in text
    assert "[source:" not in text  # nothing to cite, so no fabricated citation


def test_build_prompt_grounds_in_passages_and_lists_sources(tmp_path):
    _make_kb(tmp_path, [{
        "source_id": "us-h4-ead", "version": "3", "review_date": "2026-01-15",
        "workflows": ["case_intelligence"], "status": "approved", "path": "h4.md", "body": US_PASSAGE,
    }])
    text, sources = build_knowledge_prompt("case_intelligence", "H-4 dependent spouse EAD work permit", root=tmp_path)
    assert sources == ["us-h4-ead"]
    assert "us-h4-ead@3" in text
    assert "ONLY in the passages above" in text
    assert "Never cite a source that is not listed above" in text


def test_conflicting_review_dates_are_flagged(tmp_path):
    _make_kb(tmp_path, [
        {"source_id": "src-a", "version": "1", "review_date": "2024-05-01",
         "workflows": ["case_intake"], "status": "approved", "path": "a.md", "body": CONFLICT_PASSAGE_A},
        {"source_id": "src-b", "version": "2", "review_date": "2026-02-01",
         "workflows": ["case_intake"], "status": "approved", "path": "b.md", "body": CONFLICT_PASSAGE_B},
    ])
    text, sources = build_knowledge_prompt("case_intake", "H-4 spouse filing window days before validity", root=tmp_path)
    assert set(sources) == {"src-a", "src-b"}
    assert "different review dates" in text
    assert "conflict" in text


def test_all_workflow_prompts_enforce_us_scope_and_grounding():
    for workflow_key in ("case_intake", "case_intelligence", "documentation_intelligence"):
        body, _ = load_prompt(workflow_key)
        assert "U.S. immigration only" in body
        assert "another jurisdiction" in body
        assert "do not misrepresent a foreign document as a U.S. document" in body
        assert "knowledge base does not confirm it" in body
        assert "never cite a source that was not provided" in body


def test_document_extraction_reports_facts_without_unsupported_legal_conclusions():
    body, _ = load_prompt("documentation_intelligence")
    # Document facts may be reported; foreign-law guidance and unsupported policy must not be.
    assert "a foreign passport or foreign-issued document is allowed" in body
    assert "do not give authoritative guidance on the foreign country's immigration law" in body
    # The existing bounded-output contract is preserved.
    assert "at most 15 established facts" in body
