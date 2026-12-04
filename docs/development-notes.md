# Development notes

## Checklist

- [x] Phase 1: document architecture, responsibilities, data flow, security, and milestones
- [x] Phase 2: add backend/frontend environment examples and local setup instructions
- [x] Phase 3: build and verify one Strands agent with OpenRouter and a native tool
- [x] Phase 4: add and test six read-only GitHub repository tools
- [x] Phase 5: add FastAPI routes, validation, error mapping, and backend tests
- [x] Phase 6: implement the responsive Next.js chat workspace from the supplied Figma direction
- [x] Phase 7: add request limits, rate limiting, guarded repository reads, safe errors, and security notes
- [x] Phase 8: document setup, API, tests, and current free-tier deployment constraints

## Completed features

- Modular Python backend with FastAPI, Pydantic schemas, a GitHub REST API
  service, Strands agent, and six native read-only tools:
  `get_repository_info`, `get_repository_structure`, `read_repository_file`,
  `search_repository`, `analyze_dependencies`, and `explain_file`.
- Tool coverage includes validated GitHub URLs and paths, public repository
  errors, GitHub rate-limit errors, bounded trees and files, binary/secret
  filtering, common dependency manifests, and transient GitHub GET retries.
- The OpenRouter model is configured from the backend environment, uses an
  explicit timeout and bounded retries, and is verified through the configured
  free model. Model and free-tier availability can change.
- FastAPI exposes health, repository analysis, tree retrieval, chat, and
  conversation deletion. It validates request shapes, restricts CORS, caps
  request bodies, applies a process-local rate limit, and maps GitHub/LLM
  failures to explicit HTTP errors.
- SQLite stores message history and binds each conversation to one repository.
  Turns are serialized per conversation in one process. The clear-chat
  endpoint deletes the saved row.
- Responsive dark Next.js App Router UI includes repository entry, metadata,
  bounded file tree, suggested questions, message history, loading/error
  states, Markdown, code highlighting, tool-use labels, and clear/new actions.
- Setup, API, security, testing, and free-tier demo deployment instructions are
  in the root README and architecture guide.

## Validation completed

- Backend: `41 passed` with `pytest`; Python `compileall` succeeds.
- Frontend: ESLint, TypeScript `--noEmit`, and optimized Next.js production
  build succeed.
- API: local health, CORS preflight, repository analysis, and chat endpoints
  were exercised.
- Browser: analyzed `psf/requests`, viewed its metadata/tree, and asked a
  README-grounded question. The agent used `read_repository_file` and returned
  the concise answer: “Requests is a simple, yet elegant, HTTP library for
  Python.”
- Responsive check: the document stays within the viewport while a large tree
  scrolls inside its panel; the mobile sidebar opens/collapses.

## Pending improvements

- Add authentication/authorization before exposing chats to multiple users.
- Move rate limiting and per-session locks to a shared store for multi-instance
  deployment.
- Introduce conversation retention/expiry, schema migrations, and managed
  storage for deployments that need durability.
- Add streaming responses so tool execution can be shown as it happens.
- Add automated browser tests and additional accessibility checks.
- Add cache/concurrency controls for high-volume GitHub reads and richer
  directory navigation for very large repositories.
- Consider retrieval/embeddings only when bounded tool retrieval no longer
  provides enough evidence for the target repository size.

## Known limitations

- Only public GitHub repositories and direct HTTPS repository URLs are
  supported. There is no GitHub OAuth or authenticated private-repository
  access.
- The tool deliberately bounds tree output and file/search/dependency reads.
  It does not recursively download the full repository; a result may omit
  files in very large repositories.
- Secret filtering uses filename and pattern heuristics. It can miss secrets
  and can withhold benign configuration content. Repository text remains
  untrusted, and prompt-injection defense is not guaranteed by prompting alone.
- The API does not execute repository code or shell commands.
- OpenRouter free model names, quotas, latency, context limits, and tool-call
  quality can change. Exhausted quota is reported; users must choose another
  currently available free tool-capable model in `.env`.
- Local SQLite rows have no automatic expiry. The UI's clear action deletes a
  conversation, but there are no user accounts or an all-sessions history
  screen.
- In-memory rate limiting and session locks work in one process only. Render
  Free has an ephemeral filesystem, so its SQLite file is lost on restart,
  spin-down, and redeploy. Deployment notes and official links are in the
  README.
