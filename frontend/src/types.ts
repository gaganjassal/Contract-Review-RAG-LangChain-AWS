// Shapes returned by the FastAPI backend (see backend/app/api).

export interface Contract {
  contract_id: string;
  title: string;
  vendor: string;
  doc_type: string;
  effective_date: string | null;
  current_version: number;
  current_chunks: number;
}

export interface Version {
  version: number;
  kind: "original" | "amendment";
  source: string;
  amendment_id: string | null;
  changed_clauses: string[];
  created_at: string;
}

export interface ContractDetail extends Contract {
  versions: Version[];
}

export interface ClauseVersion {
  version: number;
  is_current: boolean;
  chunk_ids: string[];
  text: string;
}

export interface Clause {
  clause_key: string;
  clause_heading: string;
  current_version: number;
  text: string;
  chunk_ids: string[];
  versions: ClauseVersion[];
}

export interface Citation {
  n: number;
  chunk_id: string;
  contract_id: string;
  version: number;
  vendor: string | null;
  clause_heading: string;
  score?: number | null;
  snippet: string;
}

export interface Verification {
  checked: boolean;
  revised: boolean;
  unsupported: number;
  claims: { claim: string; docs: number[]; supported: boolean; reason: string }[];
}

export interface AskResponse {
  question: string;
  answer: string;
  refused: boolean;
  citations: Citation[];
  invalid_citations: number[];
  skill: { name: string; method: string };
  verification: Verification;
  sub_questions: { question: string; vendor: string | null }[];
  queries: string[];
  retrieved: { chunk_id: string; clause_heading: string; score: number | null }[];
  usage: Record<string, number>;
}

export interface EvalRunSummary {
  id: number;
  kind: string;
  status: "running" | "done" | "failed";
  release: string | null;
  started_at: string;
  finished_at: string | null;
  error: string | null;
  summary: Record<string, number | string> | null;
}

export interface PipelineResult {
  name: string;
  summary: Record<string, number>;
  by_category: Record<string, Record<string, number>>;
}

export interface TokenRow {
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_input_tokens: number;
  cache_creation_input_tokens: number;
  tokens?: number;
  usd: number;
}

export interface EvalRun extends EvalRunSummary {
  results: {
    tokens?: {
      budget: number | null;
      budget_reached: boolean;
      blocked_calls: number;
      total: TokenRow & { tokens: number };
      by_task: Record<string, TokenRow & { tokens: number }>;
      by_stage: Record<string, TokenRow>;
    };
    retrieval?: { ks: number[]; pipelines: PipelineResult[] };
    generation?: {
      summary: Record<string, number | null>;
      by_category: Record<string, { accuracy: number; n: number }>;
      questions: { id: string; question: string; expected: string[]; answer: string; correct: boolean }[];
    };
    skills?: {
      per_skill: Record<string, { n: number; skill: number; generic: number; gain: number }>;
      optimization: null | {
        skill: string;
        before_avg: number;
        after_avg: number;
        old_rules: string[];
        new_rules: string[];
        rationale: string;
      };
    };
  } | null;
}
