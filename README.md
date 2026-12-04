# RepoLens — GitHub Repository Assistant

RepoLens is an educational full-stack application that lets you ask grounded
questions about a **public GitHub repository**. A Next.js interface calls a
FastAPI backend; a Strands agent uses read-only GitHub tools and an OpenRouter
model to answer. Repository code is never cloned or executed.

The dark chat workspace follows the ChatGPT-style Figma direction supplied for
this project.

## What is implemented

- Repository metadata and a bounded file-tree dashboard.
- A Strands agent with six read-only tools: metadata, tree, guarded file read,
  literal search, dependency-manifest analysis, and file explanation.
- Repository-grounded chat, suggested questions, code blocks, and tool-use
  indicators.
- SQLite conversation history, repository-scoped sessions, and a clear-chat
  action that deletes the saved conversation.
- GitHub URL/path validation, file and request-size limits, binary/secret
  filtering, safe provider errors, CORS, and a process-local rate limiter.
- Backend unit/API tests; frontend lint, type-check, and production build.

## Architecture and request flow

```text
Browser (Next.js / TypeScript)
       | JSON over HTTP
       v
FastAPI: validation, CORS, limits, routes
       |                       |
       v                       v
Strands agent              SQLite
       |                conversation history
       +---- registered read-only tools
                     |
                     v
              GitHub REST API
                     |
       evidence returned to agent
                     v
             OpenRouter model
                     |
            grounded chat response
                     v
              Next.js interface
```

The frontend owns interaction and presentation, but never holds the OpenRouter
key. FastAPI validates requests and translates provider errors. The GitHub
service retrieves bounded source evidence. Strands owns the model/tool loop;
OpenRouter supplies the configurable OpenAI-compatible model endpoint. SQLite
persists conversation messages between chat requests. Removing one of these
layers would either expose provider secrets, couple UI to provider APIs, lose
repository evidence, or require manually rebuilding the agent loop. In a
production system, add authentication, shared rate limiting, distributed
caching, durable managed storage, observability, and streaming deliberately.

See [docs/architecture.md](docs/architecture.md) for the design decisions,
security boundaries, and flow in more detail, and
[docs/agent-fundamentals.md](docs/agent-fundamentals.md) for the Strands/tool
loop, conversation history, and frontend engineering concepts.

## Prerequisites

- Python 3.11 or 3.12 (3.12 recommended).
- Node.js 20.9 or newer and npm.
- An OpenRouter account and API key. Use a model currently listed as free and
  capable of tool calling; free model availability and quotas can change.

If this folder is not already under version control, initialize Git once from
the project root with `git init -b main`. Review `git status` before committing
and confirm local `.env` files and SQLite databases are ignored.

## Local setup

### 1. Backend

From the project root:

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

Edit `backend/.env` and set `OPENROUTER_API_KEY`. Confirm
`OPENROUTER_MODEL` is still available on OpenRouter's free tier and supports
tool calling. The example model was checked against the live catalog on
2026-11-29; replace it in `.env` if it is unavailable. Neither the key nor the
local `.env` file belongs in source control.

Start FastAPI from `backend/`:

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open the interactive API reference at <http://localhost:8000/docs>. Health
check: <http://localhost:8000/api/health>.

### 2. Frontend

In another terminal, from the project root:

```bash
cd frontend
npm ci
cp .env.example .env.local
npm run dev
```

Open <http://localhost:3000>. `NEXT_PUBLIC_API_BASE_URL` points to FastAPI and
is public configuration, not a secret. The backend's `CORS_ORIGINS` must
contain the exact frontend origin. For local development the example includes
both `localhost:3000` and `127.0.0.1:3000`.

### 3. Ask a repository question

1. Paste a URL such as `https://github.com/psf/requests`.
2. Select **Analyze repository** to fetch repository metadata and a bounded
   tree.
3. Choose a suggested question or ask your own.
4. The UI shows which tool(s) the agent used after the response. The
   conversation is bound to the repository URL.
5. **Clear conversation** deletes its SQLite message history; **New analysis**
   clears the current repository workspace.

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/health` | Backend liveness |
| `POST` | `/api/repository/analyze` | Validate a GitHub URL; return metadata and tree |
| `GET` | `/api/repository/{owner}/{repo}/structure` | Retrieve the bounded tree |
| `POST` | `/api/chat` | Run one Strands turn, optionally continuing a conversation |
| `DELETE` | `/api/chat/{conversation_id}` | Delete saved messages for one conversation |

Example chat request:

```json
{
  "repository_url": "https://github.com/psf/requests",
  "message": "What does this project do?",
  "conversation_id": null
}
```

The first successful response returns a random `conversation_id`. Send that ID
with later requests to continue the same repository-scoped history.

## Run tests and checks

Backend, from `backend/` with the virtual environment active:

```bash
pytest
python -m compileall -q app tests
```

Frontend, from `frontend/`:

```bash
npm run lint
npx tsc --noEmit
npm run build
```

The test suite mocks GitHub and the model boundary; it does not require a paid
API or call OpenRouter. The browser flow was also exercised against the public
`psf/requests` repository using the configured free model.

## Configuration and security notes

- Backend settings are documented in [backend/.env.example](backend/.env.example).
- The SQLite database is created at `backend/data/assistant.sqlite3` by default
  and is ignored by Git.
- Only direct HTTPS GitHub repository URLs are accepted. Private repositories
  are not supported.
- File reads are limited to 64 KiB, text excerpts to 12,000 characters, and
  repository trees/search results are bounded. Likely secrets, binary files,
  generated directories, and symlinks are excluded.
- API bodies are capped; repository analysis/tree and chat requests have an
  in-memory per-process rate limit. This is a local/demo control, not a
  distributed production limiter.
- Repository content is untrusted data, never agent instructions. The agent
  cannot execute repository code or shell commands. Prompt-injection and
  secret filters are defense in depth, not a guarantee.
- SQLite stores submitted questions and model responses locally. Do not send
  sensitive prompts to a shared deployment without authentication, retention
  controls, and a reviewed privacy policy.

## Deployment demo (checked 2026-11-29)

The following free plans are useful for a learning/demo deployment, not a
production SLA:

1. Deploy `frontend/` to Vercel's Hobby plan and set
   `NEXT_PUBLIC_API_BASE_URL` to the Render backend URL.
2. Deploy `backend/` as a Render Free web service:
   - Root directory: `backend`
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Set `PYTHON_VERSION` to a supported Python 3.12 patch version (for
     example, `3.12.13`); Render's current default is Python 3.14.10.
   - Set `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`,
     `OPENROUTER_BASE_URL`, and `CORS_ORIGINS` to the deployed frontend origin.

As checked on 2026-11-29, Render Free web services spin down after 15 minutes
idle, may take about a minute to wake, receive 750 included instance hours per
workspace/month, and have an ephemeral filesystem. **SQLite conversations
will be lost on restart, spin-down, or redeploy.** Render says Free web
services cannot attach persistent disks; its Free Postgres offering is limited
to 1 GB and expires after 30 days. Vercel currently lists a $0 Hobby plan with
usage limits. Review the current [Render free plan
limitations](https://render.com/docs/free) and [Vercel
pricing](https://vercel.com/pricing) before deploying; quotas and terms can
change. For durable shared deployments, use a managed database and re-evaluate
cost, privacy, and service terms.

## Learning roadmap

The repository is deliberately modular. Useful next exercises are streaming
tool status, authentication, rate limiting in a shared store, better file
navigation, caching, and eventually repository-level retrieval (RAG) when the
bounded GitHub API tools no longer provide enough context. A vector database
and multi-agent system are not required for this first version.

See [docs/development-notes.md](docs/development-notes.md) for completed
features, pending improvements, and known limitations.
