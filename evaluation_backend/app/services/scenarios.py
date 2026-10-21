import json
from pathlib import Path
from ..schemas import Scenario

DATASET = Path(__file__).resolve().parents[3] / "datasets" / "verified_31_case_execution_benchmark.json"


def list_scenarios() -> list[Scenario]:
    try:
        cases = json.loads(DATASET.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    # Only expose approved synthetic cases; never return answer keys or raw scenario input by default.
    return [Scenario(scenario_id=c["id"], workflow_key=c["workflow"], title=f"Verified synthetic scenario {c['id']}", source="verified_31_case_execution_benchmark", synthetic=True)
            for c in cases if c.get("validation_status") == "verified" and c.get("workflow")]
