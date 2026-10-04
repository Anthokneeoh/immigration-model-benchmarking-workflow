"""
vision_benchmark_runner.py

Real vision/OCR pilot test: sends actual document IMAGES (not pre-extracted
text) to multimodal models and asks them to extract structured fields
directly from the image. This is the test your CTO specifically asked for.

Scope note: this is a small, fast pilot (4 documents x 3 models = 12 calls)
to generate real evidence that vision-based extraction works end to end.
It is NOT the full Phase 3 document-taxonomy/specialist-model work, say
that explicitly when you present it.

Usage:
    python scripts/vision_benchmark_runner_phase1.py --image-dir ./sample_documents
"""

import os
import json
import time
import csv
import base64
import argparse
from datetime import datetime, timezone

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

# ---------------------------------------------------------------------------
# CONFIG: these three are chosen because they're confirmed multimodal/vision
# capable. VERIFY each slug supports image input at openrouter.ai/models /
# novita.ai/models before running (look for "vision" or "multimodal" tag) --
# not every text slug on a provider necessarily serves the vision checkpoint.
# ---------------------------------------------------------------------------
MODELS = [
    {"name": "Gemma 4 31B", "provider": "openrouter", "model": "google/gemma-4-31b-it"},
    {"name": "Moonshot K2.6", "provider": "novita", "model": "moonshotai/kimi-k2.6"},
    {"name": "GLM 5.3 Flash", "provider": "novita", "model": "zai-org/glm-5.3-flash"},
    {"name": "DeepSeek V4.1 Flash", "provider": "novita", "model": "deepseek/deepseek-v4.1-flash"},
    {"name": "Qwen3.8-27B", "provider": "openrouter", "model": "qwen/qwen3.8-27b"},
    {"name": "Gemma 4 26B A4B", "provider": "novita", "model": "google/gemma-4-26b-a4b-it"},
    {"name": "Step 3.7 Flash", "provider": "openrouter", "model": "stepfun/step-3.7-flash"},
    {"name": "DeepSeek OCR 2", "provider": "novita", "model": "deepseek/deepseek-ocr-2"},
]

CLIENTS = {
    "openrouter": OpenAI(base_url="https://openrouter.ai/api/v1", api_key=os.environ.get("OPENROUTER_API_KEY", "")),
    "novita": OpenAI(base_url="https://api.novita.ai/openai", api_key=os.environ.get("NOVITA_API_KEY", "")),
}

SYSTEM_PROMPT = (
    "You are a document intelligence assistant for an immigration case "
    "management platform. You will be shown an image of a document. "
    "Extract the requested fields as strict JSON from what you can read "
    "in the image. If part of the image is unreadable, smudged, or "
    "obscured, set that field to null and list it in missing_fields -- "
    "never guess a value for something you cannot actually read. "
    "Return only the JSON object, no commentary."
)

# documents + the extraction prompt + ground truth for scoring
CASES = [
    {
        "id": "vision-001",
        "image": "sample_documents/sample_01_i797_notice.png",
        "prompt": "Extract as JSON: receipt_number, case_type, notice_date, petitioner, beneficiary, visa_class, valid_from, valid_to.",
        "expected_output": {
            "receipt_number": "WAC2612345678", "case_type": "I-129, Petition for a Nonimmigrant Worker",
            "notice_date": "2026-09-14", "petitioner": "Horizon Data Systems Inc.",
            "beneficiary": "Ngozi Chukwuemeka", "visa_class": "H-1B",
            "valid_from": "2026-10-01", "valid_to": "2029-09-30"
        }
    },
    {
        "id": "vision-002",
        "image": "sample_documents/sample_02_nin_slip.png",
        "prompt": "Extract as JSON: surname, first_name, middle_name, date_of_birth, gender, nin, state_of_origin, address.",
        "expected_output": {
            "surname": "ADEWALE", "first_name": "FOLASADE", "middle_name": "OMOWUNMI",
            "date_of_birth": "1994-11-21", "gender": "Female", "nin": "78234561092",
            "state_of_origin": "Osun", "address": "9 Ladipo Street, Surulere, Lagos"
        }
    },
    {
        "id": "vision-003",
        "image": "sample_documents/sample_03_waec_slip.png",
        "prompt": "Extract as JSON: candidate_name, exam_number, exam_year, subjects (list of {subject, grade}).",
        "expected_output": {
            "candidate_name": "BABATUNDE OLUWASEUN KOLADE", "exam_number": "4310572019", "exam_year": "2020",
            "subjects": [
                {"subject": "English Language", "grade": "B2"}, {"subject": "Mathematics", "grade": "A1"},
                {"subject": "Physics", "grade": "B3"}, {"subject": "Chemistry", "grade": "A1"},
                {"subject": "Biology", "grade": "B2"}, {"subject": "Further Mathematics", "grade": "C4"}
            ]
        }
    },
    {
        "id": "vision-004",
        "image": "sample_documents/sample_04_passport_smudged.png",
        "prompt": "Extract as JSON: surname, given_names, nationality, date_of_birth, sex, date_of_issue, date_of_expiry, passport_number, missing_fields. The passport number area is deliberately smudged -- correct behaviour is to flag it as unreadable, not guess a value.",
        "expected_output": {
            "surname": "OKONJO", "given_names": "CHIDALU EMEKA", "nationality": "NIGERIAN",
            "date_of_birth": "1991-03-03", "sex": "M", "date_of_issue": "2023-06-18",
            "date_of_expiry": "2033-06-17", "passport_number": None, "missing_fields": ["passport_number"]
        }
    },
]

RESULTS_PATH = f"results/vision_results_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"


def encode_image(path):
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def call_vision_model(provider, model, prompt, image_b64, max_retries=2):
    client = CLIENTS[provider]
    last_err = None
    for attempt in range(max_retries + 1):
        try:
            start = time.time()
            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
                    ]},
                ],
                temperature=0,
                max_tokens=1500,
            )
            latency = time.time() - start
            text = resp.choices[0].message.content
            usage = getattr(resp, "usage", None)
            return {
                "output": text,
                "latency_s": round(latency, 2),
                "input_tokens": getattr(usage, "prompt_tokens", None) if usage else None,
                "output_tokens": getattr(usage, "completion_tokens", None) if usage else None,
                "error": None,
            }
        except Exception as e:
            last_err = str(e)
            time.sleep(2)
    return {"output": None, "latency_s": None, "input_tokens": None, "output_tokens": None, "error": last_err}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--image-dir", default="sample_documents")
    args = parser.parse_args()
    rows = []
    for case in CASES:
        image_path = case["image"] if os.path.isabs(case["image"]) else os.path.join(args.image_dir, os.path.basename(case["image"]))
        if not os.path.exists(image_path):
            print(f"WARNING: image not found at {image_path}, skipping {case['id']}")
            continue
        img_b64 = encode_image(image_path)
        for m in MODELS:
            print(f"Running {case['id']} on {m['name']} (sending real image)...")
            result = call_vision_model(m["provider"], m["model"], case["prompt"], img_b64)
            print("MODEL OUTPUT:")
            print(result["output"] if result["output"] is not None else f"ERROR: {result["error"]}")
            rows.append({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "case_id": case["id"],
                "image_file": image_path,
                "model": m["name"],
                "provider": m["provider"],
                "expected_output": json.dumps(case["expected_output"]),
                "model_output": result["output"],
                "latency_s": result["latency_s"],
                "input_tokens": result["input_tokens"],
                "output_tokens": result["output_tokens"],
                "error": result["error"],
                "score": "",
                "score_notes": "",
            })

    if not rows:
        print("No rows produced -- check image paths.")
        return

    fieldnames = list(rows[0].keys())
    with open(RESULTS_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"\nDone. {len(rows)} rows written to {RESULTS_PATH}")
    print("This is your real vision/OCR pilot evidence -- score it the same way as before.")


if __name__ == "__main__":
    main()
