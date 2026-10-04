#!/usr/bin/env python3
"""Run the task-aware Case Intake / Case Intelligence benchmark.

Default behaviour is deliberately strict: the runner refuses cases outside the
verified Phase 1 working set. Use --dry-run first to validate dataset shape
without making API calls.
"""
import argparse
import csv
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path


MODELS = [
    {"name": "Deepseek V3.2", "provider": "novita", "model": "deepseek/deepseek-v3.2"},
    {"name": "Kimi K3", "provider": "novita", "model": "moonshotai/kimi-k3"},
    {"name": "Gemma-4-31B", "provider": "openrouter", "model": "google/gemma-4-31b-it"},
    {"name": "NVIDIA Nemotron 3 Super", "provider": "openrouter", "model": "nvidia/nemotron-3-super-120b-a12b"},
    {"name": "Qwen3.8-2.4T-A95B", "provider": "novita", "model": "qwen/qwen3.8-2.4t-a95b"},
    {"name": "MiniMax M2.1", "provider": "novita", "model": "minimax/minimax-m2.1"},
    {"name": "Zai GLM 5.1", "provider": "novita", "model": "zai-org/glm-5.1"},
    {"name": "Moonshot K2.6", "provider": "novita", "model": "moonshotai/kimi-k2.6"},
    {"name": "Xiaomi MiMo-V2.6-Flash", "provider": "openrouter", "model": "xiaomi/mimo-v2.6-flash"},
    {"name": "Qwen3.6 27B", "provider": "novita", "model": "qwen/qwen3.6-27b"},
    {"name": "Hy4 Preview", "provider": "novita", "model": "tencent/hy4-preview"},
    {"name": "Deepseek V4.1 Flash", "provider": "novita", "model": "deepseek/deepseek-v4.1-flash"},
    {"name": "Zai GLM 5.3 Flash", "provider": "novita", "model": "zai-org/glm-5.3-flash"},
    {"name": "Macaron-V1-Venti", "provider": "novita", "model": "mindai/macaron-v1-venti"},
    {"name": "Gemma-4-26B-A4B-IT", "provider": "novita", "model": "google/gemma-4-26b-a4b-it"},
    {"name": "Meta Muse Spark 1.2", "provider": "openrouter", "model": "meta/muse-spark-1.2"},
    {"name": "x-ai Grok 4.5", "provider": "openrouter", "model": "x-ai/grok-4.5"},
    {"name": "Gemini 3.8 Flash", "provider": "openrouter", "model": "google/gemini-3.8-flash"},
    {"name": "Minimax M3", "provider": "openrouter", "model": "minimax/minimax-m3"},
    {"name": "DeepSeek OCR 2", "provider": "novita", "model": "deepseek/deepseek-ocr-2"},
    {"name": "Step 3.7 Flash", "provider": "openrouter", "model": "stepfun/step-3.7-flash"},
    {"name": "Qwen3.8-27B", "provider": "openrouter", "model": "qwen/qwen3.8-27b"},
]

VERIFIED_IDS = {
    "documentation_intelligence": {f"doc-{i:03d}" for i in range(1, 20)},
    "case_intake": {f"intake-{i:03d}" for i in range(1, 7)},
    "case_intelligence": {f"intel-{i:03d}" for i in range(1, 7)},
}
EXPECTED_COUNTS = {"case_intake": 6, "case_intelligence": 6}


def sys_prompt(workflow: str) -> str:
    common = (
        "You are an AI assistant inside an immigration case-management platform. "
        "Use only supplied case facts. Do not invent facts. Do not guarantee immigration outcomes. "
        "If information is unavailable, say so. Return valid JSON only."
    )
    if workflow == "case_intake":
        return common + (
            " Prioritize high-value missing information, avoid repeating known facts, "
            "surface risk-relevant questions, and do not make eligibility determinations."
        )
    return common + (
        " Summarize faithfully, surface only grounded gaps/risks, prioritize actions using "
        "urgency and dependency, and distinguish facts, gaps and recommendations."
    )


def load_and_validate_dataset(path: str, workflow: str):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("Dataset must be a JSON array of case objects.")

    cases = [x for x in data if x.get("workflow") == workflow]
    ids = [x.get("id") for x in cases]
    expected = VERIFIED_IDS[workflow]
    unexpected = sorted(set(ids) - expected)
    missing = sorted(expected - set(ids))
    duplicates = sorted({x for x in ids if ids.count(x) > 1})

    if unexpected or missing or duplicates:
        raise ValueError(
            f"Strict Phase 1 dataset validation failed for {workflow}: "
            f"unexpected={unexpected}, missing={missing}, duplicates={duplicates}."
        )

    if len(cases) != EXPECTED_COUNTS[workflow]:
        raise ValueError(
            f"Expected {EXPECTED_COUNTS[workflow]} verified {workflow} cases, got {len(cases)}."
        )

    for case in cases:
        if case.get("validation_status") not in ("draft_unvalidated", "draft"):
            raise ValueError(f"Case {case['id']} has unexpected validation_status={case.get('validation_status')!r}.")
        if not case.get("provenance"):
            raise ValueError(f"Case {case['id']} is missing provenance metadata.")

    return cases


def call(client, model, workflow, case):
    payload = {
        "case_id": case["id"],
        "workflow": workflow,
        "task_type": case.get("task_type"),
        "vertical": case.get("vertical"),
        "scenario": case.get("scenario"),
        "input": case.get("input"),
        "expected_output_rubric": case.get("expected_output_rubric"),
        "instruction": "Answer the case task. Return an answer object and concise rationale.",
    }
    for attempt in range(3):
        start = time.time()
        try:
            response = client.chat.completions.create(
                model=model["model"],
                messages=[
                    {"role": "system", "content": sys_prompt(workflow)},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ],
                temperature=0,
                max_tokens=2000,
            )
            usage = getattr(response, "usage", None)
            return {
                "output": response.choices[0].message.content,
                "latency_s": round(time.time() - start, 3),
                "input_tokens": getattr(usage, "prompt_tokens", None) if usage else None,
                "output_tokens": getattr(usage, "completion_tokens", None) if usage else None,
                "error": None,
            }
        except Exception as exc:
            if attempt == 2:
                return {
                    "output": None,
                    "latency_s": round(time.time() - start, 3),
                    "input_tokens": None,
                    "output_tokens": None,
                    "error": str(exc),
                }
            time.sleep(2 ** attempt)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--workflow", required=True, choices=["case_intake", "case_intelligence"])
    parser.add_argument("--models", default="", help="Comma-separated model display names. Default: all configured models.")
    parser.add_argument("--dry-run", action="store_true", help="Validate dataset and print run size without making API calls.")
    args = parser.parse_args()

    cases = load_and_validate_dataset(args.dataset, args.workflow)

    models = MODELS
    if args.models:
        wanted = {item.strip().lower() for item in args.models.split(",")}
        models = [model for model in MODELS if model["name"].lower() in wanted]
        if not models:
            raise ValueError("No configured models matched --models.")

    total_calls = len(cases) * len(models)
    print(f"Validated {len(cases)} {args.workflow} cases.")
    print(f"Models: {len(models)} | Planned API calls: {total_calls}")

    if args.dry_run:
        print("Dry run only. No API calls made.")
        return

    from dotenv import load_dotenv
    from openai import OpenAI

    load_dotenv()
    clients = {
        "openrouter": OpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=os.environ.get("OPENROUTER_API_KEY", ""),
        ),
        "novita": OpenAI(
            base_url="https://api.novita.ai/openai",
            api_key=os.environ.get("NOVITA_API_KEY", ""),
        ),
    }

    rows = []
    for case in cases:
        for model in models:
            print(f"{case['id']} -> {model['name']}")
            result = call(clients[model["provider"]], model, args.workflow, case)
            rows.append(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "case_id": case["id"],
                    "workflow": args.workflow,
                    "task_type": case.get("task_type"),
                    "vertical": case.get("vertical"),
                    "model": model["name"],
                    "provider": model["provider"],
                    "model_id": model["model"],
                    "model_output": result["output"],
                    "latency_s": result["latency_s"],
                    "input_tokens": result["input_tokens"],
                    "output_tokens": result["output_tokens"],
                    "error": result["error"],
                    "expected_output": json.dumps(case.get("expected_output"), ensure_ascii=False),
                    "expected_output_rubric": case.get("expected_output_rubric"),
                    "score": "",
                    "score_notes": "",
                    "failure_code": "",
                }
            )

    path = f"results/{args.workflow}_results_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} rows to {path}")


if __name__ == "__main__":
    main()
