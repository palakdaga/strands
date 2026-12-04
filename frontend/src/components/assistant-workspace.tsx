"use client";

import ReactMarkdown from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import remarkGfm from "remark-gfm";
import {
  FormEvent,
  KeyboardEvent,
  useRef,
  useState,
} from "react";

import {
  analyzeRepository,
  deleteConversation,
  sendChatMessage,
} from "@/services/api";
import type {
  ChatMessage,
  RepositoryAnalysis,
} from "@/types/api";

const SUGGESTIONS = [
  {
    icon: "⌘",
    title: "Give me the overview",
    prompt: "What does this project do? Give me a concise overview.",
  },
  {
    icon: "⌂",
    title: "Explain the architecture",
    prompt: "Explain the architecture and how the main parts fit together.",
  },
  {
    icon: "{ }",
    title: "Explore the code",
    prompt: "What are the most important files and where does the app start?",
  },
  {
    icon: "↗",
    title: "Find the dependencies",
    prompt: "Analyze this repository's dependencies and main technologies.",
  },
];

function Icon({
  name,
  size = 18,
}: {
  name: "brand" | "plus" | "panel" | "github" | "send" | "trash" | "spark";
  size?: number;
}) {
  const common = {
    width: size,
    height: size,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true as const,
  };
  if (name === "brand") {
    return (
      <svg {...common} fill="none">
        <path d="M12 2.8 3.8 7.4v9.2l8.2 4.6 8.2-4.6V7.4L12 2.8Z" />
        <path d="m3.8 7.4 8.2 4.7 8.2-4.7M12 12.1v9.1" />
        <path d="m8 5.1 8.2 4.7" opacity=".55" />
      </svg>
    );
  }
  if (name === "plus") {
    return (
      <svg {...common}>
        <path d="M12 5v14M5 12h14" />
      </svg>
    );
  }
  if (name === "panel") {
    return (
      <svg {...common}>
        <rect x="3" y="4" width="18" height="16" rx="3" />
        <path d="M9 4v16" />
      </svg>
    );
  }
  if (name === "github") {
    return (
      <svg {...common}>
        <path d="M9 19c-4.2 1.3-4.2-2.1-5.9-2.5M15 21v-3.4a3 3 0 0 0-.8-2.3c2.7-.3 5.5-1.3 5.5-6a4.7 4.7 0 0 0-1.3-3.3 4.3 4.3 0 0 0-.1-3.3s-1-.3-3.4 1.3a11.7 11.7 0 0 0-6.2 0C6.3 2.4 5.3 2.7 5.3 2.7a4.3 4.3 0 0 0-.1 3.3 4.7 4.7 0 0 0-1.3 3.3c0 4.7 2.8 5.7 5.5 6A3 3 0 0 0 8.6 18v3" />
      </svg>
    );
  }
  if (name === "send") {
    return (
      <svg {...common}>
        <path d="m21 3-7.2 18-3.9-7.9L2 9.2 21 3Z" />
        <path d="M9.9 13.1 21 3" />
      </svg>
    );
  }
  if (name === "trash") {
    return (
      <svg {...common}>
        <path d="M4 7h16M10 11v6M14 11v6M5 7l1 14h12l1-14M9 7V4h6v3" />
      </svg>
    );
  }
  return (
    <svg {...common}>
      <path d="m12 3 1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7L12 3Z" />
      <path d="m19 15 .9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9L19 15Z" />
    </svg>
  );
}

function formatNumber(value: number) {
  return new Intl.NumberFormat("en", {
    notation: value >= 1_000 ? "compact" : "standard",
    maximumFractionDigits: 1,
  }).format(value);
}

function getTreeEntries(structure: string) {
  const folders: string[] = [];
  return structure.split("\n").flatMap((line) => {
    const depth = Math.floor((line.match(/^ */)?.[0].length ?? 0) / 2);
    const name = line.trim();
    if (!name || name.startsWith("... tree output truncated")) return [];
    const isFolder = name.endsWith("/");
    const pathParts = [...folders.slice(0, depth), name.replace(/\/$/, "")];
    if (isFolder) folders[depth] = pathParts[depth];
    folders.length = isFolder ? depth + 1 : Math.min(folders.length, depth);
    return [{ name: pathParts[pathParts.length - 1], path: pathParts.join("/"), depth, isFolder }];
  });
}

export default function AssistantWorkspace() {
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [repositoryUrl, setRepositoryUrl] = useState("");
  const [analysis, setAnalysis] = useState<RepositoryAnalysis | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversationId, setConversationId] = useState<string>();
  const [question, setQuestion] = useState("");
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const transcriptRef = useRef<HTMLDivElement>(null);

  async function handleAnalyze(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!repositoryUrl.trim() || isAnalyzing) return;
    setError("");
    setIsAnalyzing(true);
    try {
      const result = await analyzeRepository(repositoryUrl.trim());
      setAnalysis(result);
      setMessages([]);
      setConversationId(undefined);
      setQuestion("");
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Repository analysis failed.",
      );
    } finally {
      setIsAnalyzing(false);
    }
  }

  async function askQuestion(text: string) {
    const prompt = text.trim();
    if (!prompt || !analysis || isSending) return;
    setError("");
    setQuestion("");
    setIsSending(true);
    setStatus("Checking repository details");
    const userMessage: ChatMessage = {
      id: crypto.randomUUID(),
      role: "user",
      content: prompt,
    };
    const pendingMessages = [...messages, userMessage];
    setMessages(pendingMessages);
    try {
      const response = await sendChatMessage(
        repositoryUrl.trim(),
        prompt,
        conversationId,
      );
      setConversationId(response.conversation_id);
      setMessages([
        ...pendingMessages,
        {
          id: crypto.randomUUID(),
          role: "assistant",
          content: response.answer,
          toolsUsed: response.tools_used,
        },
      ]);
      requestAnimationFrame(() =>
        transcriptRef.current?.scrollTo({
          top: transcriptRef.current.scrollHeight,
          behavior: "smooth",
        }),
      );
    } catch (reason) {
      setMessages(pendingMessages.slice(0, -1));
      setError(
        reason instanceof Error ? reason.message : "The assistant could not respond.",
      );
    } finally {
      setStatus("");
      setIsSending(false);
    }
  }

  function handleQuestionSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void askQuestion(question);
  }

  function handleComposerKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  async function clearConversation(): Promise<boolean> {
    if (conversationId) {
      try {
        await deleteConversation(conversationId);
      } catch (reason) {
        setError(
          reason instanceof Error
            ? reason.message
            : "Could not delete the saved conversation.",
        );
        return false;
      }
    }
    setMessages([]);
    setConversationId(undefined);
    setQuestion("");
    setError("");
    return true;
  }

  async function startNewAnalysis() {
    if (!(await clearConversation())) return;
    setAnalysis(null);
    setRepositoryUrl("");
  }

  const fileRows = analysis ? getTreeEntries(analysis.structure.structure) : [];
  const repo = analysis?.repository;

  return (
    <div className="workspace">
      {sidebarOpen && (
        <aside className="sidebar">
          <div className="sidebar-top">
            <a className="brand" href="#" aria-label="Repository Assistant home">
              <span className="brand-mark">
                <Icon name="brand" size={23} />
              </span>
              <span>repo<span className="brand-accent">lens</span></span>
            </a>
            <button
              className="icon-button sidebar-collapse"
              onClick={() => setSidebarOpen(false)}
              aria-label="Collapse sidebar"
              type="button"
            >
              <Icon name="panel" />
            </button>
          </div>
          <button className="new-chat-button" onClick={startNewAnalysis} type="button">
            <Icon name="plus" size={17} />
            <span>New analysis</span>
            <kbd>⌘ K</kbd>
          </button>
          <div className="sidebar-section-label">Workspace</div>
          <div className="sidebar-link active">
            <Icon name="github" size={17} />
            <span>Repository chat</span>
          </div>
          <div className="sidebar-bottom">
            <div className="sidebar-note">
              <span className="note-icon"><Icon name="spark" size={15} /></span>
              <div>
                <strong>Grounded in code</strong>
                <p>Answers are based on real repository files.</p>
              </div>
            </div>
            <div className="profile-row">
              <span className="profile-avatar">R</span>
              <span className="profile-name">Repository workspace</span>
              <span className="profile-menu">···</span>
            </div>
          </div>
        </aside>
      )}

      <main className="main-panel">
        <header className="topbar">
          <div className="topbar-left">
            {!sidebarOpen && (
              <button
                className="icon-button"
                onClick={() => setSidebarOpen(true)}
                aria-label="Open sidebar"
                type="button"
              >
                <Icon name="panel" />
              </button>
            )}
            <span className="topbar-title">Repository assistant</span>
            <span className="topbar-divider">/</span>
            <span className="topbar-context">{repo ? `${repo.owner}/${repo.name}` : "New workspace"}</span>
          </div>
          <div className="topbar-right">
            <span className="status-dot" />
            <span>Public repositories</span>
          </div>
        </header>

        <div className="content-layout">
          <section className="conversation-column">
            {!analysis ? (
              <div className="welcome-view">
                <div className="welcome-mark">
                  <Icon name="brand" size={27} />
                </div>
                <div className="eyebrow"><span /> YOUR REPOSITORY, UNDERSTOOD</div>
                <h1>Meet your codebase<br /><span>where it is.</span></h1>
                <p className="welcome-copy">
                  Get clear, grounded answers about any public GitHub repository.
                  No cloning, no guesswork — just ask.
                </p>
                <form className="repository-form" onSubmit={handleAnalyze}>
                  <label htmlFor="repository-url">GitHub repository URL</label>
                  <div className="repository-input-wrap">
                    <Icon name="github" size={19} />
                    <input
                      id="repository-url"
                      type="url"
                      placeholder="https://github.com/owner/repository"
                      value={repositoryUrl}
                      onChange={(event) => setRepositoryUrl(event.target.value)}
                      autoComplete="url"
                      required
                    />
                    <button className="analyze-button" disabled={isAnalyzing} type="submit">
                      {isAnalyzing ? (
                        <><span className="spinner" /> Analyzing</>
                      ) : (
                        <>Analyze repository <span aria-hidden="true">→</span></>
                      )}
                    </button>
                  </div>
                  <div className="form-hint">
                    <span>Try an example</span>
                    <button
                      type="button"
                      onClick={() => setRepositoryUrl("https://github.com/psf/requests")}
                    >
                      github.com/psf/requests
                    </button>
                    <span className="hint-separator">·</span>
                    <span>Public repositories only</span>
                  </div>
                </form>
                {error && <div className="error-banner" role="alert">{error}</div>}
                <div className="feature-grid">
                  <div className="feature-card">
                    <span className="feature-icon purple">⌘</span>
                    <strong>Understand the big picture</strong>
                    <p>Architecture, technologies, and how everything connects.</p>
                  </div>
                  <div className="feature-card">
                    <span className="feature-icon blue">{"{}"}</span>
                    <strong>Navigate with confidence</strong>
                    <p>Find key files, functions, dependencies, and entry points.</p>
                  </div>
                  <div className="feature-card">
                    <span className="feature-icon green">◈</span>
                    <strong>Answers with evidence</strong>
                    <p>The assistant checks actual files before it responds.</p>
                  </div>
                </div>
                <div className="privacy-line">
                  <span className="privacy-lock">⌑</span>
                  Your OpenRouter key stays on your backend. Repository code is never executed.
                </div>
              </div>
            ) : (
              <>
                <div className="conversation-content" ref={transcriptRef}>
                  {messages.length === 0 ? (
                    <div className="repo-welcome">
                      <div className="repo-heading">
                        <div className="repo-avatar"><Icon name="github" size={23} /></div>
                        <div>
                          <span className="repo-kicker">REPOSITORY CONNECTED</span>
                          <h1>{repo?.owner}<span>/</span>{repo?.name}</h1>
                        </div>
                        <a
                          className="external-repo-link"
                          href={repositoryUrl}
                          target="_blank"
                          rel="noreferrer"
                          aria-label="Open repository on GitHub"
                        >↗</a>
                      </div>
                      <p className="repo-description">
                        {repo?.description || "No description provided by this repository."}
                      </p>
                      <div className="repo-metadata">
                        <span><i className="language-dot" />{repo?.primary_language || "Language not detected"}</span>
                        <span>☆ {formatNumber(repo?.stars ?? 0)} stars</span>
                        <span>⑂ {formatNumber(repo?.forks ?? 0)} forks</span>
                        <span className="branch-chip">⑂ {repo?.default_branch}</span>
                      </div>
                      <div className="conversation-divider"><span>START A CONVERSATION</span></div>
                      <h2 className="suggestion-title">What would you like to know?</h2>
                      <div className="suggestion-grid">
                        {SUGGESTIONS.map((suggestion) => (
                          <button
                            className="suggestion-card"
                            key={suggestion.title}
                            onClick={() => void askQuestion(suggestion.prompt)}
                            disabled={isSending}
                            type="button"
                          >
                            <span className="suggestion-icon">{suggestion.icon}</span>
                            <span>{suggestion.title}</span>
                            <span className="suggestion-arrow">↗</span>
                          </button>
                        ))}
                      </div>
                    </div>
                  ) : (
                    <div className="message-list">
                      {messages.map((message) => (
                        <article className={`message message-${message.role}`} key={message.id}>
                          <div className={`message-avatar ${message.role === "assistant" ? "assistant-avatar" : ""}`}>
                            {message.role === "assistant" ? <Icon name="brand" size={17} /> : "Y"}
                          </div>
                          <div className="message-body">
                            <div className="message-author">
                              {message.role === "assistant" ? "RepoLens" : "You"}
                              {message.toolsUsed && message.toolsUsed.length > 0 && (
                                <span className="tool-badge"><Icon name="spark" size={12} /> Checked {message.toolsUsed.join(", ")}</span>
                              )}
                            </div>
                            {message.role === "assistant" ? (
                              <div className="markdown-content">
                                <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeHighlight]}>
                                  {message.content}
                                </ReactMarkdown>
                              </div>
                            ) : (
                              <p className="user-message-text">{message.content}</p>
                            )}
                          </div>
                        </article>
                      ))}
                      {isSending && (
                        <article className="message message-assistant">
                          <div className="message-avatar assistant-avatar"><Icon name="brand" size={17} /></div>
                          <div className="message-body">
                            <div className="message-author">RepoLens</div>
                            <div className="thinking-state"><span className="thinking-dots"><i /><i /><i /></span>{status}</div>
                          </div>
                        </article>
                      )}
                      {error && <div className="error-banner chat-error" role="alert">{error}</div>}
                    </div>
                  )}
                </div>
                <div className="composer-area">
                  {messages.length > 0 && (
                    <div className="quick-prompts">
                      {SUGGESTIONS.slice(0, 3).map((suggestion) => (
                        <button
                          key={suggestion.title}
                          onClick={() => void askQuestion(suggestion.prompt)}
                          disabled={isSending}
                          type="button"
                        >{suggestion.title}</button>
                      ))}
                    </div>
                  )}
                  <form className="chat-composer" onSubmit={handleQuestionSubmit}>
                    <textarea
                      aria-label="Ask about this repository"
                      placeholder="Ask anything about this repository..."
                      value={question}
                      onChange={(event) => setQuestion(event.target.value)}
                      onKeyDown={handleComposerKeyDown}
                      maxLength={4000}
                      rows={2}
                      disabled={isSending}
                    />
                    <div className="composer-footer">
                      <span className="composer-disclaimer"><Icon name="spark" size={13} /> Grounded in repository files</span>
                      <div className="composer-actions">
                        <span className="keyboard-hint">↵ to send · shift + ↵ for new line</span>
                        <button
                          className="send-button"
                          type="submit"
                          disabled={!question.trim() || isSending}
                          aria-label="Send message"
                        >
                          <Icon name="send" size={17} />
                        </button>
                      </div>
                    </div>
                  </form>
                  <p className="composer-footnote">AI can make mistakes. Verify important details in the source.</p>
                </div>
              </>
            )}
          </section>

          {analysis && (
            <aside className="repository-panel">
              <div className="panel-heading">
                <div>
                  <span className="panel-kicker">PROJECT CONTEXT</span>
                  <h2>Repository</h2>
                </div>
                <button
                  type="button"
                  className="icon-button clear-chat-button"
                  onClick={() => void clearConversation()}
                  aria-label="Clear conversation"
                  title="Clear conversation"
                ><Icon name="trash" size={16} /></button>
              </div>
              <div className="context-repo">
                <div className="context-repo-icon"><Icon name="github" size={17} /></div>
                <div className="context-repo-name">
                  <strong>{repo?.owner}/{repo?.name}</strong>
                  <span>Public repository</span>
                </div>
                <span className="connected-check">✓</span>
              </div>
              <div className="context-stats">
                <div><span>Language</span><strong><i className="language-dot" />{repo?.primary_language || "Unknown"}</strong></div>
                <div><span>Stars</span><strong>☆ {formatNumber(repo?.stars ?? 0)}</strong></div>
                <div><span>Forks</span><strong>⑂ {formatNumber(repo?.forks ?? 0)}</strong></div>
                <div><span>Default branch</span><strong className="branch-value">{repo?.default_branch}</strong></div>
              </div>
              <div className="tree-heading">
                <span>FILE STRUCTURE</span>
                <span className="file-count">{analysis.structure.entry_count} items</span>
              </div>
              <div className="file-tree">
                {fileRows.slice(0, 80).map((entry, index) => {
                  const fileContents = (
                    <>
                      <span className={entry.isFolder ? "folder-glyph" : "file-glyph"}>
                        {entry.isFolder ? "▰" : entry.name.endsWith(".py") ? "●" : entry.name.endsWith(".ts") || entry.name.endsWith(".tsx") ? "◆" : "·"}
                      </span>
                      <span className="file-name">{entry.name}</span>
                    </>
                  );
                  if (entry.isFolder) {
                    return (
                      <div
                        className="file-row folder-row"
                        key={`${index}-${entry.path}`}
                        style={{ paddingLeft: `${12 + entry.depth * 12}px` }}
                      >
                        {fileContents}
                      </div>
                    );
                  }
                  return (
                    <button
                      className="file-row file-button"
                      key={`${index}-${entry.path}`}
                      style={{ paddingLeft: `${12 + entry.depth * 12}px` }}
                      type="button"
                      aria-label={`Explain ${entry.path}`}
                      title={`Explain ${entry.path}`}
                      disabled={isSending}
                      onClick={() =>
                        void askQuestion(
                          `Explain the purpose and important parts of \`${entry.path}\`.`,
                        )
                      }
                    >{fileContents}</button>
                  );
                })}
                {analysis.structure.truncated && (
                  <div className="tree-truncated">Showing a bounded repository tree.</div>
                )}
              </div>
              <div className="panel-footer">
                <span className="footer-shield">◈</span>
                Read-only access · no code execution
              </div>
            </aside>
          )}
        </div>
      </main>
    </div>
  );
}
