# Immigration Model Benchmark

## Overview

This repository contains the Phase 1 benchmark for an Immigration Documentation Intelligence capability.

The objective is to evaluate candidate language models for the **language and reasoning layer** of the Documentation Intelligence workflow before making decisions about model selection, adaptation, hosting, and production integration.

The benchmark focuses on how well a model can interpret supplied document text, extract structured information, identify missing information, detect contradictions, classify documents, and produce structured outputs.

## Phase 1 Scope

The current benchmark evaluates:

- Document field extraction
- Document classification
- Missing-information detection
- Contradiction detection
- Handling of ambiguous or degraded document text
- Structured JSON output
- Output reliability
- Latency
- Token usage as a cost-efficiency proxy
- Model and provider execution reliability

The benchmark uses synthetic and representative document text based on immigration-related workflows, including Nigerian documents and scenarios.

## Model Access

Candidate models are evaluated through hosted inference APIs:

- **OpenRouter**
- **Novita**

The benchmark is intentionally infrastructure-agnostic at this stage. Self-hosted inference and infrastructure optimization are separate evaluation activities.

## What This Benchmark Tests

The current benchmark tests the reasoning layer after document content has been made available as text.

Conceptually:

Raw document
→ document extraction/OCR layer
→ extracted document text
→ **LLM reasoning layer**
→ structured findings

The current benchmark begins at the extracted-text stage.

It therefore evaluates how well the language model interprets and structures document information, rather than measuring raw OCR or computer-vision accuracy.

## Out of Scope

The following are outside the current Phase 1 benchmark:

- Raw image/PDF OCR accuracy
- Vision model accuracy on real document images
- Production document-upload pipelines
- Case Intake
- Case Intelligence
- Production RAG and policy retrieval
- Production workflow orchestration
- Fine-tuning or specialist model training
- Self-hosted model deployment
- Production deployment

These capabilities are intended for later phases of the Immigration AI strategy.

## Repository Contents

- `benchmark_runner.py` — benchmark execution script
- `test_cases.json` — consolidated benchmark cases
- `evaluation_rubric.md` — evaluation and scoring criteria
- `requirements.txt` — Python dependencies
- `.env.example` — required environment variables

Generated benchmark results and local credentials are intentionally excluded from version control.

## Current Phase

Phase 1 is focused on establishing an evidence-based understanding of candidate model performance, failure modes, latency, cost proxies, and provider reliability for Documentation Intelligence.

The benchmark results inform the next stage of model evaluation and the broader Immigration AI implementation roadmap.
