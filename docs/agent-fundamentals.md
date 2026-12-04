# Agent fundamentals

This note explains the agent-specific choices in RepoLens. The runnable code
is in `backend/app/agents/` and `backend/app/tools/`.

## Chatbot versus agent

A traditional chatbot sends a prompt to a model and displays its generated
text:

```text
Question -> LLM -> Answer
```

An agent can use tools to acquire evidence before it answers:

```text
Question + system prompt + tool descriptions
                     |
                     v
               Strands agent
                     |
              model chooses a tool
                     |
                     v
       registered Python function/tool
                     |
         structured result is returned
                     |
                     v
          model writes grounded answer
```

An agent is not necessarily autonomous in the broad sense. In this application
it is a bounded model-driven workflow: one user question, a finite set of
read-only functions, and one answer. It cannot run arbitrary code or commands.

## What Strands does

Strands Agents is the orchestration layer between an LLM and registered tools.
The RepoLens agent is built with `strands.Agent`, an OpenAI-compatible Strands
model adapter, a system prompt, and Python functions registered with Strands'
native `@tool` mechanism.

On each turn:

1. The backend creates an agent with the saved message history.
2. Strands sends the new prompt, system instructions, and tool descriptions to
   the configured model through OpenRouter.
3. If the model requests a registered tool, Strands validates and invokes that
   Python function.
4. The tool calls the GitHub service and returns a structured success or
   failure result.
5. Strands sends the tool result back to the model. The model may request
   another tool or produce its final response.
6. FastAPI persists the updated messages and returns the answer.

This request/response cycle is the **agent loop**. Strands owns it; duplicating
it in application code would add complexity and risk malformed tool-call
sequences.

## Tools and model-directed selection

A tool has a name, description, typed input parameters, and a result. The model
receives the available tool names/descriptions and decides whether a tool is
useful for the question. For example, a question about stars can use repository
metadata, while an explanation of a function should inspect/search source
files.

The model does not directly call GitHub. It proposes a structured tool call;
Strands dispatches only to the registered Python callable. The callable
validates inputs again, makes bounded GitHub requests, and returns JSON-shaped
data. If a function reports an error, the agent sees that result instead of a
success-shaped fallback. The API separately maps service failures to HTTP
status codes.

Tool selection is probabilistic. A model can choose an unnecessary tool, fail
to call a needed tool, or misunderstand a result. The descriptions encourage
useful choices, but tool-side validation and evidence limits—not model
obedience—are the security boundary.

## System prompt and untrusted data

The system prompt gives the agent its task and operating rules: verify
repository-specific claims with tools, do not invent paths, and treat
repository text as untrusted data. A system prompt is model input, not a
sandbox. An attacker can put prompt-like text in a README or source comment,
and models may still be influenced by it. This is why the registered tools are
read-only, validate repository paths, filter likely secrets, cap content, and
never execute repository code.

## Conversation history and sessions

Conversation history is the prior user/assistant/tool messages needed to
interpret follow-up questions. RepoLens stores the Strands agent's message list
in SQLite with a random `conversation_id` and the repository URL. Each HTTP chat
request rebuilds the agent using those messages; a follow-up cannot switch the
conversation to a different repository. Old context is bounded before a new
turn, and the clear action deletes the stored row.

This is application-level persistence, not Strands' optional native session
manager. It keeps the first HTTP implementation explicit and makes the data
shape easy to inspect and test. A larger deployment should evaluate Strands'
session facilities or a dedicated persistence adapter, and add authentication,
retention, migrations, and shared storage.

## Why one agent, not a multi-agent system?

A multi-agent system has multiple agents with different roles that hand off or
delegate work. It can help when a problem has truly independent specialist
workflows, but also increases model calls, latency, cost/quota consumption,
debugging effort, and shared-state complexity.

RepoLens currently has one job: retrieve repository evidence and explain it.
One agent with narrowly scoped tools is easier to test and understand. A future
code-review feature might justify specialized agents, but it should be
introduced only after a measurable need appears.

## OpenRouter and model configuration

OpenRouter is the configured LLM provider. Strands' OpenAI-compatible model
adapter uses the OpenRouter base URL, a backend-only API key, and a model ID
from environment configuration. A base URL tells a client which server speaks
the OpenAI-compatible request format; the model ID selects the provider model.
The model receives a prompt and tool schemas, not a copy of the entire
repository.

Tokens measure prompt and generated text. Tool definitions, prior messages,
and tool results all use context-window capacity; oversized histories or file
contents can fail or crowd out useful evidence. RepoLens bounds request sizes,
file excerpts, tree output, search, dependency results, and stored message
history. Free-model quotas and availability change, so the model ID is
replaceable through environment settings without changing agent/tool code.

## Frontend concepts in this implementation

- **Components** split reusable UI into a page shell and an interactive
  workspace. Components can later be divided into repository cards, message
  bubbles, and the file explorer.
- **State** holds the repository, messages, loading/errors, and conversation
  ID. React re-renders affected UI when state changes.
- **Props** pass data/configuration from a parent into a child component. The
  current workspace keeps its limited view in one component; more UI growth
  would justify splitting children and passing typed props.
- **Hooks** such as `useState` hold component state and `useRef` provides a
  reference to the scrollable transcript without causing re-renders.
- **TypeScript interfaces** describe the JSON contracts returned by FastAPI.
  The backend remains responsible for runtime validation; TypeScript types do
  not validate untrusted network responses at runtime.
- **Loading and error states** keep the user informed during repository
  analysis/model calls and surface backend failures instead of hiding them.
- **Markdown rendering** enables formatted answers and syntax-highlighted code.
  Raw HTML is not enabled, so model output is rendered as text/Markdown rather
  than trusted page markup.

## Testing layers

- **Unit tests** isolate parsing, path checks, file limits, dependency
  manifests, and conversation persistence.
- **Integration/API tests** use FastAPI's test client and fake services to
  exercise request validation, response schemas, persistence, and HTTP error
  mapping without calling a paid model or GitHub.
- **Mocks** replace remote dependencies with deterministic responses, making
  failures and rate limits inexpensive to test.
- **Live smoke tests** confirm real provider wiring but are not part of the
  repeatable test suite because free quotas and network availability vary.
