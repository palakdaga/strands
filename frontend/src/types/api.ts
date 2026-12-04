export interface RepositoryInfo {
  name: string;
  owner: string;
  description: string | null;
  primary_language: string | null;
  stars: number;
  forks: number;
  default_branch: string;
}

export interface RepositoryStructure {
  repository: string;
  default_branch: string;
  entry_count: number;
  truncated: boolean;
  structure: string;
}

export interface RepositoryAnalysis {
  repository: RepositoryInfo;
  structure: RepositoryStructure;
}

export interface ChatResponse {
  conversation_id: string;
  answer: string;
  tools_used: string[];
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  toolsUsed?: string[];
}
