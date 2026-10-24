from dataclasses import dataclass
from pathlib import Path
from .errors import NotFoundError

PROMPT_ROOT = Path(__file__).resolve().parents[1] / "prompts"


@dataclass(frozen=True)
class Workflow:
    key: str
    name: str
    description: str
    prompt_version: str = "v2"


WORKFLOWS = {
    "documentation_intelligence": Workflow("documentation_intelligence", "Documentation Intelligence", "Evaluate document understanding and evidence extraction."),
    "case_intake": Workflow("case_intake", "Case Intake", "Evaluate grounded immigration-related intake and follow-up questioning."),
    "case_intelligence": Workflow("case_intelligence", "Case Intelligence", "Evaluate synthesis of a case scenario and its supporting evidence."),
}


def get_workflow(key: str) -> Workflow:
    if key not in WORKFLOWS:
        raise NotFoundError("Unknown workflow key")
    return WORKFLOWS[key]


def load_prompt(workflow_key: str, version: str | None = None) -> tuple[str, str]:
    workflow = get_workflow(workflow_key)
    resolved = version or workflow.prompt_version
    if resolved == "v3":
        base, _ = load_prompt(workflow_key, "v2")
        try:
            addendum = (PROMPT_ROOT / workflow_key / "v3.md").read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise NotFoundError("Prompt version is unavailable") from exc
        return base + "\n\n" + addendum, resolved
    path = PROMPT_ROOT / workflow_key / f"{resolved}.md"
    try:
        return path.read_text(encoding="utf-8"), resolved
    except FileNotFoundError as exc:
        raise NotFoundError("Prompt version is unavailable") from exc
