---
name: Immigration AI Evaluation Workbench
description: Implemented design system for a human-reviewed, cross-vertical model evaluation workbench. Immigration is the current use case.
colors:
  ink: '#1D303F'
  ink-soft: '#465967'
  muted: '#53616A'
  paper: '#FFFFFF'
  canvas: '#F5F7F6'
  line: '#D9E0DD'
  control-line: '#AEBBB8'
  placeholder: '#65737B'
  success-line: '#B6C9BD'
  warning-line: '#D7C69B'
  nav-border-muted: '#647782'
  accent: '#8D493E'
  accent-soft: '#F3E6E1'
  success: '#526D5E'
  success-soft: '#E6EEE8'
  warning: '#76591F'
  warning-soft: '#F4EEDC'
  danger: '#963D39'
  danger-soft: '#F8E9E6'
  focus: '#BD7B43'
  brand-mark: '#F0D1AE'
  nav-muted: '#BEC9CA'
  nav-current: '#344858'
  nav-rule: '#445763'
typography:
  metadata:
    fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif'
    fontSize: '12px'
    fontWeight: 400
    lineHeight: 1.4
  compact:
    fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif'
    fontSize: '13px'
    fontWeight: 400
    lineHeight: 1.5
  control:
    fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif'
    fontSize: '14px'
    fontWeight: 600
    lineHeight: 1.35
  ui:
    fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif'
    fontSize: '15px'
    fontWeight: 400
    lineHeight: 1.5
  subheading:
    fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif'
    fontSize: '16px'
    fontWeight: 600
    lineHeight: 1.35
  section:
    fontFamily: 'Georgia, Times New Roman, serif'
    fontSize: '24px'
    fontWeight: 500
    lineHeight: 1.25
  editorial:
    fontFamily: 'Georgia, Times New Roman, serif'
    fontSize: '30px'
    fontWeight: 500
    lineHeight: 1.15
rounded:
  sm: '4px'
  md: '8px'
  lg: '12px'
spacing:
  xs: '4px'
  sm: '8px'
  md: '16px'
  lg: '24px'
  xl: '32px'
  '2xl': '48px'
components:
  button-primary:
    backgroundColor: '{colors.accent}'
    textColor: '{colors.paper}'
    rounded: '{rounded.sm}'
    padding: '0 17px'
---

# Immigration AI Evaluation Workbench

## Overview

**Status: approved and implemented for the demonstration.** The workbench is a standalone demonstration and ML-engineer onboarding reference, not an enterprise production platform. The direction is a familiar task interface with editorial evidence details: direct navigation and predictable controls paired with careful source, confidence, uncertainty, and reviewer cues. It should feel calm, exact, and useful to domain experts and technical evaluators. Immigration is the current use case, while the product structure remains suitable for other business verticals.

This demo intentionally has no login. Anyone with the demonstration URL can use it. This scope decision is specific to the restricted demonstration and does not recommend unauthenticated production access. Apply proportionate server-side safeguards and keep all shared/provider/database credentials private.

Use a white-led canvas, deep blue-grey ink, hairline dividers, and a restrained clay action color. Editorial serif type is reserved for a few page and section titles; functional text uses a highly legible sans serif. Prefer open layouts and rules to stacks of generic cards. Avoid gradient-heavy AI styling, decorative motion, dashboard chrome, visual rankings unsupported by data, and legal-file theatrics.

No external reference screenshots were supplied. The standalone composition at `docs/ui-design/references/workbench-review.html` is an internal design artifact, not an existing product screenshot and not connected to the backend. The canonical screen and state specification is `docs/ui-design/design-brief.md`.

## Colors

| Token | Value | Use |
|---|---|---|
| `ink` | `#1D303F` | Primary text and strong navigation |
| `ink-soft` | `#465967` | Supporting content |
| `muted` | `#53616A` | Secondary labels; verify against actual surface |
| `paper` | `#FFFFFF` | Main reading and form surface |
| `canvas` | `#F5F7F6` | Page surround and subtle grouping |
| `line` | `#D9E0DD` | Dividers and control borders; never the only state cue |
| `control-line` | `#AEBBB8` | Form-control and secondary-button borders |
| `placeholder` | `#65737B` | Placeholder text in form fields |
| `success-line` | `#B6C9BD` | Subtle success and observed-evidence borders |
| `warning-line` | `#D7C69B` | Caution and empty-state borders |
| `nav-border-muted` | `#647782` | Demo label border over the dark header |
| `accent` | `#8D493E` | Primary action and selected emphasis |
| `accent-soft` | `#F3E6E1` | Selected action background |
| `success` | `#526D5E` | Successful execution text/icon |
| `success-soft` | `#E6EEE8` | Success status background |
| `warning` | `#76591F` | Caution status text/icon |
| `warning-soft` | `#F4EEDC` | Caution status background |
| `danger` | `#963D39` | Failure text/icon |
| `danger-soft` | `#F8E9E6` | Failure status background |

Use semantic color together with explicit status words and icons. Text and controls must meet WCAG 2.2 AA contrast (4.5:1 normal text, 3:1 large text and meaningful non-text UI). Validate every foreground/background pairing in the implemented component, including hover, focus, disabled, and selected states. Do not use muted text for essential small print unless verified at its actual size.

Contrast was calculated for these proposed pairings: ink/paper 13.58:1; ink-soft/paper 7.28:1; muted/paper 6.39:1; white/accent button 6.66:1; success/success-soft 4.79:1; warning/warning-soft 5.63:1; danger/danger-soft 5.88:1; nav-muted/nav 8.01:1; ink/brand-mark 9.33:1; focus/paper 3.46:1 (non-text focus indicator). These token calculations do not replace checking rendered component states.

## Typography

Use Inter when bundled or available, with system sans-serif fallbacks. Use Georgia/Times as the editorial face for page titles and a few evidence section headings only. Do not use serif for controls, metadata, or dense results. Use sentence case, descriptive headings, and plain-language labels. Functional text must be at least 12px in the proposed design; implementation must remain comfortably readable at browser zoom and on mobile. Avoid uppercase micro-labels as the primary hierarchy.

| Role | Proposed size / line height | Weight |
|---|---|---|
| Page title | 30–36px / 1.15 | 500 |
| Section title | 20–24px / 1.25 | 500 |
| Body | 15–16px / 1.5 | 400 |
| Control label | 14–16px / 1.35 | 600 |
| Metadata | 12–14px / 1.4 | 400–500 |

## Layout

Use a 4px base spacing scale: 4, 8, 12, 16, 24, 32, 40, 48, 64. Keep content readable with a max width near 1320px and body copy near 68 characters per line. Forms are single-column at phone widths. Desktop may use a persistent step rail and contextual side panel; tablet should simplify these before compressing the main content.

The five-step task order is **Workflow → Models → Scenario → Results → Feedback**. Preserve this order on all screens. On mobile, use a compact header, concise progress indicator, one-column content, and reachable bottom action. On tablet, use a compact progress rail and modest two-column choice lists only when labels remain legible. On desktop, use a stable navigation rail and wide result area. Result comparisons must collapse to one execution at a time whenever aligned columns would become cramped.

## Elevation & Depth

Prefer borders, whitespace, and surface shifts. Use one subtle shadow for transient overlays only. Avoid nested cards, large blurred shadows, glass effects, and elevation as a substitute for hierarchy. Status and selected states must remain clear without relying on shadow.

## Shapes

Use 4–8px corner radii for buttons, inputs, and compact controls; use 8–12px for larger containers. Prefer square-edged sections and rules for editorial evidence grouping. Use circular shapes only for radio/step indicators or compact identity marks. Provide at least 44×44px touch targets where practical, and never below platform accessibility minimums.

## Components

- **Step navigation:** named steps, current step announced semantically, completed steps distinguishable without color alone.
- **Workflow option:** single-select row showing backend-provided name, description, and prompt version.
- **Model option:** checkbox row showing backend-provided display name and workflow availability; no routine provider-architecture detail or fabricated capability claims.
- **Scenario input:** explicit label, character counter/limit, synthetic/anonymised data notice, and visible validation.
- **Execution status:** textual status (`succeeded`, `failed`, or request-level error), execution identity, and honest elapsed time. No fake percentage or inferred completion.
- **Evidence item:** returned `fact`, `source`, `confidence`, and `kind` shown without altering their meaning. Unknown and missing values remain explicit.
- **Metric:** show returned latency/token values; use “Not reported” for null values, never zero.
- **Feedback control:** accessible 1–5 rating, category checkboxes, optional comment, and submission receipt tied to an execution.
- **Buttons:** one primary action per step, neutral secondary actions, descriptive in-progress text, disabled state with a reason, and visible keyboard focus.
- **Alerts:** concise title, plain-language consequence, and next action. Never treat a persisted model failure as an unpersisted request error.

Every component needs default, hover, keyboard-focus, pressed, disabled, loading, invalid/error, and success states where applicable. Motion is functional only: 150–200ms for selection or panel changes, no motion to simulate model progress, and honor `prefers-reduced-motion`.

## Do’s and Don’ts

**Do**

- Show exactly what the backend returned and label inferred or reviewer-authored material separately.
- Preserve failed executions in comparisons.
- Explain that case text is sent to the selected model provider.
- Show prompt version, elapsed latency, token counts when available, and execution ID; keep provider identifiers in secondary execution details.
- Use “Not reported” for absent metrics and “No items returned” for empty arrays.
- Keep the review limitation visible around model outputs.

**Don’t**

- Invent scores, winners, confidence summaries, status, timestamps, or progress indicators.
- Claim workflow-specific result schemas where the backend currently returns one shared `WorkflowResult` shape.
- imply scenario selection where the curated scenario list is empty.
- Retry a potentially billable request automatically after a client or proxy timeout.
- Put provider/database credentials or the shared backend token into browser code.
- Present the prototype as legal advice or an autonomous decision-maker.
