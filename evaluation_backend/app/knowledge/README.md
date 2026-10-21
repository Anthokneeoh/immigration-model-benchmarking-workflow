# Approved workflow references

The `manifest.json` `sources` list is intentionally empty. Do not add or approve immigration-law content as part of routine engineering work.

## Adding a Markdown reference

1. Place the `.md` file under `app/knowledge/references/`.
2. Add one manifest entry with `source_id`, repository-relative `path`, `version`, `owner`, `review_date` (`YYYY-MM-DD`), `workflows` (one or more supported workflow keys), and `status`.
3. Use one of these status values: `draft`, `in_review`, `approved`, `rejected`, or `retired`. Only exact `approved` entries are loaded; all other states remain excluded from model context.
4. Record a named provenance/review owner, document version, and review date. Mark content `approved` only after review by a qualified SME or legal reviewer and record that review through the owner and date fields.
5. Keep the file within this references directory. The loader rejects paths that resolve outside the knowledge root.

Supported workflow keys are `documentation_intelligence`, `case_intake`, and `case_intelligence`. Each entry is loaded only for the workflows listed in its `workflows` field. Reference text is bounded by the loader's `max_chars` limit (3000 characters by default) across all matching documents.

References are server-provided guidance, not evidence about a case. Their contents must never override server-owned system instructions, and quoted reference text is treated as untrusted input. Do not add client documents, private records, or unreviewed legal material here.
