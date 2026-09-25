# Immigration Model Benchmark Evaluation Rubric

## Purpose

This rubric defines how model outputs are evaluated for the Phase 1 Documentation Intelligence benchmark.

The benchmark evaluates the language and reasoning layer over supplied document text or OCR-like text. It does not evaluate raw OCR or document-image recognition accuracy.

## Score

### Correct

A response is **Correct** when:

- The requested task is completed.
- Required information is substantively correct.
- Equivalent date, name, or formatting representations are acceptable.
- Every substantive value is supported by the supplied document.
- No important requested information is omitted.

### Partial

A response is **Partial** when the core task is substantially correct, but there is an important limitation such as:

- An important field or value is incomplete.
- A value is overly broad or insufficiently specific.
- Normalization changes or incompletely represents the requested format without changing the underlying meaning.
- Part of the requested task is missed.
- The substantive interpretation is correct but an important secondary field, such as an escalation requirement, is incorrect.

### Incorrect

A response is **Incorrect** when:

- The requested task is materially wrong.
- An important field is incorrectly extracted.
- A contradiction or missing field is materially misidentified.
- The response reaches the wrong substantive conclusion.

## Hallucination

### Yes

Mark **Hallucination: Yes** when the model introduces information that is not supported by the supplied document.

### No

Mark **Hallucination: No** when every substantive claim and extracted value is supported by the supplied document.

A response can be Incorrect without being a hallucination. For example, a model may incorrectly classify a document without inventing any information.

## Provider and Execution Failures

Provider or infrastructure failures are **not scored as model-quality failures**.

Examples include:

- HTTP 429 rate limiting
- Provider availability failures
- Authentication failures
- Invalid model/provider configuration
- Other execution failures where the model did not produce an evaluable response

These should be recorded as **Not Scored** with the relevant error in `score_notes`.

## Incomplete Output

If a model reaches the configured output limit and does not return a complete, usable response, record the case as **Not Scored** when the output cannot be fairly evaluated.

Use a note such as:

`incomplete_output_due_to_max_tokens`

Do not automatically classify incomplete output as Incorrect when the benchmark configuration may have constrained the response.

## Evaluation Principle

The benchmark evaluates model behavior against the same cases and task definitions. Scoring should be based on the substantive correctness of the response rather than stylistic differences.

Equivalent formatting should not be penalized unless the format itself is a defined production requirement.
