import type { ChatResponse, RepositoryAnalysis } from "@/types/api";

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";

function getErrorMessage(data: unknown, status: number): string {
  if (typeof data !== "object" || data === null) {
    return `The request failed (${status}).`;
  }

  const body = data as {
    detail?: unknown;
    errors?: unknown;
  };
  const issues = Array.isArray(body.errors)
    ? body.errors.flatMap((issue) => {
        if (typeof issue !== "object" || issue === null) return [];
        const validationIssue = issue as {
          location?: unknown;
          message?: unknown;
        };
        if (typeof validationIssue.message !== "string") return [];
        const location = Array.isArray(validationIssue.location)
          ? validationIssue.location.filter(
              (part): part is string | number =>
                typeof part === "string" || typeof part === "number",
            )
          : [];
        const field = location.filter((part) => part !== "body").join(".");
        return [field ? `${field}: ${validationIssue.message}` : validationIssue.message];
      })
    : [];

  if (issues.length > 0) {
    const summary =
      typeof body.detail === "string" ? body.detail : "Request validation failed.";
    return `${summary} ${issues.join("; ")}`;
  }
  if (typeof body.detail === "string") return body.detail;
  return `The request failed (${status}).`;
}

async function request<T>(path: string, init: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...init.headers,
      },
    });
  } catch {
    throw new Error(
      "Could not reach the assistant API. Check that the backend is running.",
    );
  }

  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(getErrorMessage(data, response.status));
  }
  return data as T;
}

export function analyzeRepository(repositoryUrl: string) {
  return request<RepositoryAnalysis>("/api/repository/analyze", {
    method: "POST",
    body: JSON.stringify({ repository_url: repositoryUrl }),
  });
}

export function sendChatMessage(
  repositoryUrl: string,
  message: string,
  conversationId?: string,
) {
  return request<ChatResponse>("/api/chat", {
    method: "POST",
    body: JSON.stringify({
      repository_url: repositoryUrl,
      message,
      ...(conversationId ? { conversation_id: conversationId } : {}),
    }),
  });
}

export function deleteConversation(conversationId: string) {
  return request<void>(`/api/chat/${encodeURIComponent(conversationId)}`, {
    method: "DELETE",
  });
}
