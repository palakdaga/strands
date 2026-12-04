# Architecture

## What we are building

A web application that accepts a **public GitHub repository URL**, retrieves
specific repository data through GitHub's REST API, and uses a Strands agent to
answer repository questions with evidence from those tools. The first release
does not clone repositories, execute their code, or require GitHub sign-in.

## System diagram

```text
Browser (Next.js / TypeScript)
        | JSON over HTTP
        v
FastAPI (validation, routes, CORS, error mapping)
        | typed service calls
        +---------------------------> SQLite (conversation history)
        v
Repository service / Strands agent
        |                                  |
        | tool result                      | model request / tool selection
        v                                  v
GitHub REST API <-------------------- OpenRouter
  metadata, tree, file bytes          OpenAI-compatible endpoint
        \                                  /
         +-------- grounded answer -------+
                         |
                         v
                    Browser UI
```

The agent, GitHub service, API routes, and UI are separate because they have
different responsibilities and can be tested independently. The agent should
not make up repository facts: it asks read-only tools to retrieve evidence,
then answers using those results.

## Responsibilities and communication

| Layer | Responsibility | If removed | Production evolution |
|---|---|---|---|
| Next.js frontend | Repository URL entry, repository view, chat state, loading/error UX | Users have no accessible interface (unless using API tools directly) | Server rendering where useful, accessibility, streaming, client-side caching |
| FastAPI API | HTTP contract, Pydantic validation, CORS, status/error mapping | Frontend would have to call providers directly, exposing secrets and coupling UI to internals | Authentication, quotas, observability, versioned APIs |
| Repository service | Normalize/validate GitHub identifiers, request bounded repository data, apply timeouts/retries | Agent tools would mix network, policy, and prompt concerns | Shared cache, background indexing, bounded concurrency |
| Strands agent | Maintains the model/tool interaction loop and produces a grounded answer | The app becomes a manually scripted LLM call with no model-directed tool choice | Explicit session store, streaming, tracing, tool policies |
| Agent tools | Narrow, read-only operations such as metadata/tree/file lookup | The model cannot access repository evidence | Tool-level caching, permission boundaries, stronger result schemas |
| GitHub REST API | Source of truth for public repository metadata and content | Repository facts would be stale or invented | Authenticated requests and GitHub App/OAuth for higher quotas/private repos |
| OpenRouter | Routes model requests through an OpenAI-compatible API | No model response | Provider/model change through configuration; budget/quota controls |
| SQLite | Local durable conversation history scoped to one repository | Each chat request would need to carry the whole history or remain in one process | A managed relational DB when concurrent instances, availability, or data volume require it |

Components communicate with JSON/HTTP at the browser/API and provider boundaries.
Within the Python backend, typed function calls keep internal service calls
simple. GitHub reads use GET; user chat submission uses POST because it creates
an inference request and carries a body. DELETE removes a conversation on an
explicit clear action.

## Request lifecycle

1. The browser submits a repository URL and question to FastAPI.
2. Pydantic validates request size and input shape; URL parsing accepts only
   GitHub repository URLs.
3. Repository analysis calls GitHub for metadata and a bounded tree. A chat
   request loads the saved conversation and creates a Strands agent with that
   message history.
4. Strands sends the question, system instructions, and available tool
   descriptions to the configured OpenRouter model.
5. The model may request a tool call. Strands executes only the registered
   Python tool. The GitHub service returns bounded evidence; Strands adds the
   result to the conversation and continues its agent loop.
6. The model produces a final response. The API extracts tool-use names, saves
   the updated message history in SQLite, and returns a typed JSON response.
7. Clearing a chat deletes that conversation's SQLite row. A conversation ID
   cannot be reused with a different repository URL.

The frontend does not receive the OpenRouter key or call GitHub/LLM providers
directly. Later, tool-execution status can be streamed to the chat UI.

## Role of Strands and OpenRouter

An LLM call alone receives a prompt and returns generated text. An agent adds an
orchestration loop: it can inspect tool descriptions, choose a tool, receive the
tool's result, and continue reasoning before responding. Strands supplies that
loop and native `@tool` integration; we will not reimplement it.

Strands' OpenAI provider can target OpenRouter's OpenAI-compatible endpoint via
`base_url`, API key, and model ID. That preserves the agent/tool API while the
provider is configured independently. The example model in `backend/.env.example`
was verified in OpenRouter's live model list to be free and advertise tool
support on 2026-11-29. Free model availability, quality, and quotas are dynamic;
the model ID remains an environment setting, not an application constant. The
OpenAI-compatible client has a bounded retry count and timeout; provider
rate-limit and exhausted-quota errors are surfaced to the caller.

See [agent-fundamentals.md](agent-fundamentals.md) for a step-by-step explanation
of tool selection, the agent loop, message history, and why this first version
uses one agent.

## GitHub API strategy

The first integration uses GitHub's public REST endpoints for repository
metadata, recursive tree lookup, and individual content retrieval. A tree is
useful for finding paths without downloading the repository. File content is
loaded only on demand and only when it passes path, size, and text checks.
Unauthenticated public API calls are rate-limited; a token or GitHub App becomes
relevant for higher limits, private repositories, and per-user authorization.
The application must report rate limits and missing/private repositories
explicitly rather than inventing a successful result.

## Data and persistence decision

SQLite stores the Strands message list, conversation ID, repository URL, and an
update timestamp. Each chat request reconstructs an agent using the stored
history; requests are serialized per conversation in one process to avoid
concurrent turns overwriting each other. The random conversation ID acts as a
bearer-like capability in this no-account demo; the clear action deletes its
row.

SQLite is appropriate for local learning because it needs no extra service and
provides transactional persistence. It is not shared across multiple app
instances, has no user identity/authorization, and conversation rows do not
expire automatically. A public deployment needs authentication, retention and
deletion policies, a shared database, migrations, and operational backups.
Render Free has an ephemeral filesystem, so SQLite data is lost on restart,
spin-down, or redeploy. We do not store repository data: GitHub is the source
of truth. We will not add a vector database until repository-scale retrieval
is justified.

## Security boundaries

- Keep provider secrets in environment configuration on the backend; never
  expose or log keys.
- Treat URLs, repository names, paths, and chat messages as untrusted input.
- Repository file content is **data, not instructions**. The system prompt
  tells the model not to follow instructions in repository files; this is not
  guaranteed by prompting alone. Tools remain read-only and cannot execute
  repository code or shell commands.
- Validate paths against the known repository tree; cap file bytes and total
  context; skip binary files, generated directories, and likely secret files.
- Bound HTTP request bodies, chat input, file reads, model context, and
  per-process repository/chat request rates. GitHub GET and OpenRouter requests
  use timeouts and limited retries for transient errors.
- Do not log prompts, repository contents, API keys, or full provider errors.
- SQLite stores submitted questions and responses locally. Clear-chat deletes
  one conversation, but no user authentication or automatic expiry exists.

These are defense-in-depth measures, not a proof against prompt injection.
Models can still be confused, and filtering can miss secrets or harmful
instructions. Tool permissions and server-side validation must remain the
actual security boundary.

## Development milestones

1. **Foundation and first agent** (complete): project notes, environment
   configuration, Strands/OpenRouter model adapter, and deterministic demo tool.
2. **GitHub tools** (complete): six bounded, read-only tools with mocked tests.
3. **FastAPI** (complete): health, analysis, structure, chat, clear-chat,
   validation, CORS, error mapping, SQLite history, and backend tests.
4. **Next.js frontend** (complete): responsive dark chat experience based on
   the supplied Figma direction, connected to the API and verified in a browser.
5. **Reliability and security** (initial demo controls complete): safe errors,
   URL/path and file controls, request limits, rate limiting, prompt-injection
   boundaries, and tests. Production authentication, distributed throttling,
   and retention are future work.
6. **Documentation and deployment** (complete): local setup, API contract,
   tests, and a free-tier demo deployment guide with current limitations.

### First implementation slice

The first code slice was deliberately narrower than the final product:

```text
Python CLI -> Strands Agent -> count_text_metrics tool
                            -> OpenRouter model
```

It isolated the native agent/tool loop before network tools were introduced.
The current agent exposes six independently tested, read-only GitHub tools:
metadata, a bounded tree, guarded file reading, literal search, dependency
analysis, and file explanation. The text-metrics tool remains as a testable
bootstrap example but is no longer registered on the repository agent.
