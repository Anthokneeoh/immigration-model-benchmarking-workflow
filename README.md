# Immigration Agentic Workflow Benchmark

This repository evaluates model quality and operational reliability across three immigration-related workflows: **Documentation Intelligence**, **Case Intake**, and **Case Intelligence**. It is a research and stakeholder-evaluation prototype, not legal advice or an autonomous decision system. Use synthetic or properly anonymized inputs and require qualified human review.

## Repository map

| Path | Purpose |
|---|---|
| `scripts/` | Existing OpenAI-compatible model benchmark runners and smoke test |
| `datasets/` | Benchmark cases and vision manifest; answer keys stay out of model requests |
| `sample_documents/` | Local sample images for vision experiments |
| `results/` | Locally generated CSV benchmark outputs |
| `evaluation_backend/` | Separate FastAPI evaluation workbench, prompts, reference registry, migration, and tests |
| `requirements.txt` | Dependencies for the existing benchmark scripts |
| `evaluation_backend/requirements.txt` | Dependencies for the independently runnable backend |

The two requirement files have different owners and should be installed separately. For the canonical backend setup, authentication, persistence, migration warning, and frontend guidance, see the [Evaluation Workbench Backend guide](evaluation_backend/README.md).

## Run the existing benchmark scripts

From the repository root, install the benchmark-script dependencies:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

The Documentation Intelligence runner defaults to `datasets/verified_31_case_execution_benchmark.json`; its dry-run form validates the dataset without provider calls:

```bash
python scripts/benchmark_runner.py --dataset datasets/verified_31_case_execution_benchmark.json --dry-run
```

The Case Intake and Case Intelligence runner requires both dataset and workflow:

```bash
python scripts/workflow_benchmark_runner.py --dataset datasets/verified_31_case_execution_benchmark.json --workflow case_intake --dry-run
python scripts/workflow_benchmark_runner.py --dataset datasets/verified_31_case_execution_benchmark.json --workflow case_intelligence --dry-run
```

The vision runner accepts a manifest and one of the three workflow keys:

```bash
python scripts/vision_benchmark_runner_phase1.py --manifest datasets/vision_cases.json --workflow documentation_intelligence --dry-run
```

Remove `--dry-run` only for an approved live benchmark; those runs call model providers and write timestamped CSV files under `results/`. The standalone `scripts/smoke_test.py` also calls providers and is not an automated test.

## Run the backend tests

The repository-root pytest configuration discovers the backend tests and adds `evaluation_backend/` to Python’s import path. Install backend test/runtime dependencies into the same virtualenv before running them:

```bash
pip install -r evaluation_backend/requirements.txt
./.venv/bin/python -m pytest -q
```

The same suite can be run from the backend directory with `../.venv/bin/python -m pytest -q tests`. Tests use mocked providers and persistence adapters.
