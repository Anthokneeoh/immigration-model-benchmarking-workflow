"""
benchmark_runner.py

Runs the test cases in test_cases.json against each candidate model
(via OpenRouter and/or Novita, both OpenAI-compatible APIs), logs
latency, token counts, and raw output to a timestamped CSV.

Usage:
    python scripts/benchmark_runner.py
"""

import os
import json
import time
import csv
from datetime import datetime, timezone

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

# ---------------------------------------------------------------------------
# CONFIG
#
# Each model must use the EXACT model slug from its provider.
#
# OpenRouter:
#   https://openrouter.ai/models
#
# Novita:
#   https://novita.ai/models
# ---------------------------------------------------------------------------

MODELS = [
    {
        "name": "Deepseek V3.2",
        "provider": "novita",
        "model": "deepseek/deepseek-v3.2",
    },
    {
        "name": "Kimi K3",
        "provider": "novita",
        "model": "moonshotai/kimi-k3",
    },
    {
        "name": "Gemma-4-31B",
        "provider": "openrouter",
        "model": "google/gemma-4-31b-it",
    },
    {
        "name": "NVIDIA: Nemotron 3 Super",
        "provider": "openrouter",
        "model": "nvidia/nemotron-3-super-120b-a12b",
    },
    {
        "name": "Qwen3.8-2.4T-A95B",
        "provider": "novita",
        "model": "qwen/qwen3.8-2.4t-a95b",
    },
    {
        "name": "MiniMax M2.1",
        "provider": "novita",
        "model": "minimax/minimax-m2.1",
    },
    {
        "name": "Zai GLM 5.1",
        "provider": "novita",
        "model": "zai-org/glm-5.1",
    },
    {
        "name": "Moonshot K2.6",
        "provider": "novita",
        "model": "moonshotai/kimi-k2.6",
    },
    {
        "name": "Xiaomi: MiMo-V2.6-Flash",
        "provider": "openrouter",
        "model": "xiaomi/mimo-v2.6-flash",
    },
    {
        "name": "Qwen3.6 27B",
        "provider": "novita",
        "model": "qwen/qwen3.6-27b",
    },
    {
        "name": "Hy4 Preview",
        "provider": "novita",
        "model": "tencent/hy4-preview",
    },
    {
        "name": "Deepseek V4.1 Flash",
        "provider": "novita",
        "model": "deepseek/deepseek-v4.1-flash",
    },
    {
        "name": "Zai GLM 5.3 Flash",
        "provider": "novita",
        "model": "zai-org/glm-5.3-flash",
    },
    {
        "name": "Macaron-V1-Venti",
        "provider": "novita",
        "model": "mindai/macaron-v1-venti",
    },
    {
        "name": "Gemma-4-26B-A4B-IT",
        "provider": "novita",
        "model": "google/gemma-4-26b-a4b-it",
    },
    {
        "name": "Meta Muse Spark 1.2",
        "provider": "openrouter",
        "model": "meta/muse-spark-1.2",
    },
    {
        "name": "x-ai Grok 4.5",
        "provider": "openrouter",
        "model": "x-ai/grok-4.5",
    },
    {
        "name": "Gemini 3.8 Flash",
        "provider": "openrouter",
        "model": "google/gemini-3.8-flash",
    },
    {
        "name": "Minimax M3",
        "provider": "openrouter",
        "model": "minimax/minimax-m3",
    },
    {
        "name": "DeepSeek OCR 2",
        "provider": "novita",
        "model": "deepseek/deepseek-ocr-2",
    },
    {
        "name": "Step 3.7 Flash",
        "provider": "openrouter",
        "model": "stepfun/step-3.7-flash",
    },
    {
        "name": "Qwen3.8-27B",
        "provider": "openrouter",
        "model": "qwen/qwen3.8-27b",
    },
]

# ---------------------------------------------------------------------------
# ENVIRONMENT
# ---------------------------------------------------------------------------

REQUIRED_ENV = [
    "OPENROUTER_API_KEY",
    "NOVITA_API_KEY",
]

missing = [key for key in REQUIRED_ENV if not os.environ.get(key)]

if missing:
    raise SystemExit(
        f"Missing environment variable(s): {', '.join(missing)}. "
        "Copy .env.example to .env and fill in your API keys."
    )

# ---------------------------------------------------------------------------
# API CLIENTS
# ---------------------------------------------------------------------------

CLIENTS = {
    "openrouter": OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=os.environ["OPENROUTER_API_KEY"],
    ),
    "novita": OpenAI(
        base_url="https://api.novita.ai/openai",
        api_key=os.environ["NOVITA_API_KEY"],
    ),
}

# ---------------------------------------------------------------------------
# BENCHMARK PROMPT
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = (
"You are a document intelligence assistant for an immigration case "
"management platform. Given a document excerpt, complete the requested "
"task and return a strict JSON object. Respond with the JSON object "
"only. Do not include reasoning, explanation, commentary, or markdown "
"code fences before or after the JSON."
)

TEST_CASES_PATH = "datasets/test_cases.json"

RESULTS_PATH = (
    f"results/results_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
)


# ---------------------------------------------------------------------------
# LOAD TEST CASES
# ---------------------------------------------------------------------------

def load_test_cases(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# CALL MODEL
# ---------------------------------------------------------------------------

def call_model(provider, model, user_prompt, max_retries=2):
    client = CLIENTS[provider]
    last_error = None

    for attempt in range(max_retries + 1):
        try:
            start = time.time()

            response = client.chat.completions.create(
                model=model,
                messages=[
                    {
                        "role": "system",
                        "content": SYSTEM_PROMPT,
                    },
                    {
                        "role": "user",
                        "content": user_prompt,
                    },
                ],
                temperature=0,
                max_tokens=2000,
            )

            latency = time.time() - start

            text = response.choices[0].message.content

            usage = getattr(response, "usage", None)

            input_tokens = (
                getattr(usage, "prompt_tokens", None)
                if usage
                else None
            )

            output_tokens = (
                getattr(usage, "completion_tokens", None)
                if usage
                else None
            )

            return {
                "output": text,
                "latency_s": round(latency, 2),
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "error": None,
            }

        except Exception as error:
            last_error = str(error)

            error_text = str(error).lower()

            retryable = any(
                code in error_text
                for code in [
                    "429",
                    "500",
                    "502",
                    "503",
                    "504",
                    "rate limit",
                    "rate_limit",
                    "temporarily unavailable",
                ]
            )

            if not retryable:
                break

            if attempt < max_retries:
                wait_seconds = 3 * (attempt + 1)
                time.sleep(wait_seconds)

    return {
        "output": None,
        "latency_s": None,
        "input_tokens": None,
        "output_tokens": None,
        "error": last_error,
    }


# ---------------------------------------------------------------------------
# MAIN BENCHMARK
# ---------------------------------------------------------------------------

def main():
    test_cases = load_test_cases(TEST_CASES_PATH)

    if not test_cases:
        raise SystemExit("test_cases.json is empty.")

    rows = []

    total_calls = len(test_cases) * len(MODELS)
    call_num = 0

    print(
        f"Starting benchmark: "
        f"{len(test_cases)} test cases x "
        f"{len(MODELS)} models = "
        f"{total_calls} API calls\n"
    )

    for case in test_cases:
        for model_config in MODELS:

            call_num += 1

            print(
                f"[{call_num}/{total_calls}] "
                f"case={case['id']} "
                f"model={model_config['name']}"
            )

            result = call_model(
                model_config["provider"],
                model_config["model"],
                case["input"],
            )

            rows.append(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "case_id": case["id"],
                    "task_type": case.get("task_type", ""),
                    "model": model_config["name"],
                    "provider": model_config["provider"],
                    "input": case["input"],
                    "expected_output": json.dumps(
                        case.get("expected_output", {})
                    ),
                    "model_output": result["output"],
                    "latency_s": result["latency_s"],
                    "input_tokens": result["input_tokens"],
                    "output_tokens": result["output_tokens"],
                    "error": result["error"],

                    # Manual evaluation fields.
                    # Fill these after the benchmark run.
                    "score": "",
                    "hallucination": "",
                    "score_notes": "",
                }
            )

    if not rows:
        raise SystemExit("No benchmark results were generated.")

    fieldnames = list(rows[0].keys())

    with open(
        RESULTS_PATH,
        "w",
        newline="",
        encoding="utf-8",
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=fieldnames,
        )

        writer.writeheader()
        writer.writerows(rows)

    print(
        f"\nDone. {len(rows)} rows written to {RESULTS_PATH}"
    )

    print(
        "\nNext step:"
        "\nOpen the CSV and fill in:"
        "\n  score = correct / partial / incorrect"
        "\nhallucination = yes / no"
        "\nscore_notes = brief explanation"
    )


# ---------------------------------------------------------------------------
# ENTRY POINT
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    main()