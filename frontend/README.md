# Immigration AI Evaluation Workbench Frontend

Standalone Nuxt 3/Vue 3/TypeScript interface for the Immigration AI Evaluation Workbench. This is an independent demonstration and onboarding reference, separate from production platforms.

## Setup

Use Node.js 20 or newer and npm. From this directory, install from the lockfile with the peer-resolution mode used to create it:

```bash
npm ci --legacy-peer-deps
cp .env.example .env
```

Set `NUXT_EVALUATION_BACKEND_TOKEN` in the private local `.env` to the same local value as `API_TOKEN` in `evaluation_backend/.env`. Keep it server-only; do not add a `NUXT_PUBLIC_` prefix. The backend URL defaults to `http://127.0.0.1:8000`. Do not point the demo at production services or use production credentials/data.

Start the backend in another terminal using the instructions in [`../evaluation_backend/README.md`](../evaluation_backend/README.md), then run:

```bash
npm run dev
```

The interface binds to `127.0.0.1:3000`. The backend should be ready at `127.0.0.1:8000`. Open `http://127.0.0.1:3000`.

## Server-side API routes

The browser calls same-origin `/api/*` routes only. Nuxt injects the shared backend token privately and proxies only workflow, model, scenario, execution, execution retrieval, and feedback operations (including feedback retrieval). Model-list responses are narrowed to public display name, model key, and supported workflows. The client cannot submit provider URLs, provider model IDs, arbitrary metadata, evaluator IDs, or session IDs.

The BFF adds request body limits, fixed-window process-local rate limits, bounded upstream timeouts, a server-generated HttpOnly feedback-session cookie, non-cacheable API responses, and baseline security headers. Scenario text is not logged or written to browser storage. A request timeout after execution submission is reported as an unknown outcome and is never automatically retried.

No login or user accounts are implemented by decision. Anyone with the demonstration URL can use it. Keep the URL restricted to the intended internal audience. The in-memory rate limiter is per process and resets when the server restarts; it is appropriate only for this standalone demo.

Document uploads use same-origin Nuxt routes to request signed Cloudinary upload intents and finalize opaque attachment references. Configure Cloudinary only in the backend `.env`; see `evaluation_backend/README.md` for private delivery, PDF access, limits, retention, and limitations. Do not put provider or Cloudinary secrets in Nuxt public runtime variables.

Nuxt 3 reached end of life on 31 July 2026. The current production dependency audit (2026-10-21) reports 11 high-severity advisories in Nuxt/Nitro transitive dependencies. This implementation is an authorized internal demo; do not deploy it as a production frontend without moving to a supported framework release and reassessing the dependency tree. See [Nuxt's lifecycle notice](https://nuxt.com/docs/3.x/bridge/configuration).

## Checks

```bash
npm run test
npm run typecheck
npm run lint
npm run build
```

The tests cover request validation and the rate-window helper. Backend tests use mocked providers and persistence; they do not prove a live provider or database round trip. The root architecture guide describes the full system lifecycle and known limits.
