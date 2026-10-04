# Immigration Agentic Workflow Benchmark

## Overview

This project is an evaluation framework for benchmarking AI models across immigration-related agentic workflows.

The objective is to establish an evidence-based understanding of how different language and multimodal models perform on the reasoning tasks required to support an immigration case-management workflow before progressing to model selection, workflow orchestration, specialised model adaptation, and production deployment.

The benchmark is designed around three workflow areas:

1. **Documentation Intelligence**
2. **Case Intake**
3. **Case Intelligence**

Rather than evaluating models only on generic question answering, the benchmark tests whether models can reliably interpret case information, extract structured data, identify missing information and contradictions, reason across documents, ask useful follow-up questions, summarise cases, identify risks and gaps, generate next actions, and produce grounded drafts.

The benchmark is designed to measure both **task quality** and **operational reliability**.

---

## Why This Benchmark Exists

Immigration workflows contain large amounts of structured and unstructured information across documents, forms, conversations, case records, and supporting evidence.

An AI system operating in this environment must do more than generate fluent text. It must:

- Extract information accurately
- Preserve uncertainty when information is unavailable or ambiguous
- Avoid inventing facts
- Detect inconsistencies across documents
- Identify missing evidence
- Ask the right follow-up questions
- Summarise cases faithfully
- Surface relevant risks and gaps
- Recommend appropriate next actions
- Produce structured outputs that downstream systems can consume

The benchmark therefore focuses on **grounded reasoning and workflow performance**, rather than general model capability alone.

---

# Benchmark Architecture

The benchmark is organised into three workflow layers.

```text
Documents / Case Information
          |
          v
+-----------------------------+
| Documentation Intelligence  |
|                             |
| Extraction                  |
| Classification              |
| Missing information         |
| Contradiction detection     |
| Uncertainty handling        |
+-----------------------------+
          |
          v
+-----------------------------+
| Case Intake                 |
|                             |
| Adaptive questioning        |
| Case summarisation          |
| Information gathering       |
| Gap identification          |
+-----------------------------+
          |
          v
+-----------------------------+
| Case Intelligence           |
|                             |
| Risk / gap surfacing        |
| Case reasoning              |
| Next-action generation      |
| Prioritisation              |
| Drafting                    |
+-----------------------------+
          |
          v
Grounded Case Understanding
and Actionable Workflow Output
```
