import json
import re
from dataclasses import dataclass
from pathlib import Path

KNOWLEDGE_ROOT = Path(__file__).resolve().parents[1] / "knowledge"
SOURCE_STATUSES = {"draft", "in_review", "approved", "rejected", "retired"}

_STOPWORDS = frozenset(
    "a an and are as at be but by for from has have if in is it its of on or "
    "that the this to was were what when where which who will with you your "
    "us we our not do does did can could should would may might must per via".split()
)


def load_references(workflow_key: str, *, max_chars: int = 3000) -> tuple[list[dict], str]:
    """Only load explicitly approved docs linked to this workflow; references are guidance, never evidence."""
    manifest = json.loads((KNOWLEDGE_ROOT / "manifest.json").read_text(encoding="utf-8"))
    result, remaining = [], max_chars
    for entry in manifest["sources"]:
        if entry.get("status") not in SOURCE_STATUSES or workflow_key not in entry.get("workflows", ()) or entry["status"] != "approved":
            continue
        path = (KNOWLEDGE_ROOT / entry["path"]).resolve()
        if KNOWLEDGE_ROOT.resolve() not in path.parents or not path.is_file():
            continue
        body = path.read_text(encoding="utf-8")[:remaining]
        if body:
            result.append({"source_id":entry["source_id"],"version":entry["version"],"owner":entry["owner"],"review_date":entry["review_date"],"text":body})
            remaining -= len(body)
        if remaining <= 0: break
    provenance = ", ".join(f"{x['source_id']}@{x['version']}" for x in result) or "none"
    return result, provenance


@dataclass(frozen=True)
class RetrievedPassage:
    source_id: str
    version: str
    review_date: str
    path: str
    heading: str
    text: str
    score: int


def _tokenize(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9][a-z0-9+#.\-]*", text.casefold())
    return {t for t in tokens if t not in _STOPWORDS and len(t) > 2}


def _split_passages(body: str) -> list[tuple[str, str]]:
    """Split markdown into (heading, passage) chunks by headings and blank-line groups."""
    passages: list[tuple[str, str]] = []
    heading = ""
    buffer: list[str] = []
    for line in body.splitlines():
        match = re.match(r"^(#{1,6})\s+(.*)$", line)
        if match:
            chunk = "".join(buffer).strip()
            if chunk:
                passages.append((heading, chunk))
            heading = match.group(2).strip()
            buffer = []
        else:
            buffer.append(line + "\n")
    chunk = "".join(buffer).strip()
    if chunk:
        passages.append((heading, chunk))
    if not passages and body.strip():
        passages.append(("", body.strip()))
    return passages


def retrieve(
    workflow_key: str,
    query: str,
    *,
    max_passages: int = 4,
    max_chars: int = 3000,
    root: Path | None = None,
) -> list[RetrievedPassage]:
    """Deterministic local search over approved knowledge-base passages for a workflow.

    No embeddings or external services: keyword overlap scoring over markdown
    passages. Returns the top passages (bounded) with source metadata. Returns an
    empty list when the knowledge base has no approved, matching material.
    """
    base = (root or KNOWLEDGE_ROOT).resolve()
    manifest_path = base / "manifest.json"
    if not manifest_path.is_file():
        return []
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    query_tokens = _tokenize(query)
    if not query_tokens:
        return []

    scored: list[RetrievedPassage] = []
    for entry in manifest.get("sources", []):
        if entry.get("status") != "approved" or workflow_key not in entry.get("workflows", ()):
            continue
        rel = entry.get("path", "")
        path = (base / rel).resolve()
        if base not in path.parents and path != base:
            continue
        if not path.is_file():
            continue
        try:
            body = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for heading, passage in _split_passages(body):
            if not passage:
                continue
            score = len(query_tokens & _tokenize(heading + " " + passage))
            if _tokenize(heading) & query_tokens:
                score += 1
            if score > 0:
                scored.append(
                    RetrievedPassage(
                        source_id=entry["source_id"],
                        version=entry.get("version", ""),
                        review_date=entry.get("review_date", ""),
                        path=rel,
                        heading=heading,
                        text=passage[:600],
                        score=score,
                    )
                )
    scored.sort(key=lambda p: (-p.score, p.source_id, p.heading))

    selected: list[RetrievedPassage] = []
    remaining = max_chars
    for passage in scored:
        if len(passage.text) > remaining and selected:
            continue
        selected.append(passage)
        remaining -= len(passage.text)
        if len(selected) >= max_passages or remaining <= 0:
            break
    return selected


def build_knowledge_prompt(workflow_key: str, query: str, *, root: Path | None = None) -> tuple[str, list[str]]:
    """Return (prompt_addition, source_ids) grounding specific U.S. policy claims.

    With material: inject the passages + a ground-only-in-these instruction.
    Without material: inject an explicit abstention instruction (never assert a
    specific U.S. rule from general knowledge).
    """
    passages = retrieve(workflow_key, query, root=root)
    sources = [p.source_id for p in passages]
    if not passages:
        abstention = (
            "\n\nU.S. IMMIGRATION KNOWLEDGE BASE: No approved knowledge-base passage is available "
            "for this request. For any SPECIFIC U.S. immigration rule, eligibility requirement, "
            "deadline, fee, form instruction, or government procedure, state that the knowledge base "
            "does not provide evidence to confirm it and do not assert it from general knowledge. "
            "Separate established case facts (from the scenario or documents) from unsupported policy "
            "questions, and recommend confirmation with an official U.S. source or a qualified "
            "immigration professional where a specific rule would matter."
        )
        return abstention, []

    blocks = [
        f"[source: {p.source_id}@{p.version} | reviewed {p.review_date} | section: {p.heading or 'n/a'}]\n{p.text}"
        for p in passages
    ]
    text = (
        "\n\nU.S. IMMIGRATION KNOWLEDGE BASE (server-provided; authoritative for specific policy claims):\n"
        + "\n\n".join(blocks)
        + "\nGround any specific U.S. immigration rule, eligibility requirement, deadline, fee, form "
        "instruction, or government procedure ONLY in the passages above, citing the source id shown in "
        "square brackets. If a specific rule you would otherwise state is NOT supported by a passage "
        "above, do not assert it; record it in uncertainty_notes as a policy question the knowledge "
        "base does not confirm. Never cite a source that is not listed above."
    )
    if len({p.review_date for p in passages}) > 1 and len({p.source_id for p in passages}) > 1:
        text += (
            "\nThe retrieved sources have different review dates. If they conflict, or a source may be "
            "stale, flag the conflict and uncertainty explicitly rather than silently choosing one."
        )
    return text, sources
