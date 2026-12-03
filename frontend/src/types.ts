export type Kind = "research" | "simulation" | "inspection";
export type Summary = {
  task_id: string;
  objective: string;
  status: string;
  kind: string;
};
export type Document = {
  id: string;
  title: string;
  study: string;
  kind: string;
  url: string;
  section: string;
  rights: string;
  date: string;
  publication_notices?: { type: string; pmid?: string }[];
};
export type Claim = {
  id: string;
  document_id: string;
  text: string;
  passage: string;
  section: string;
  quantities: {
    value: number | null;
    lower?: number;
    upper?: number;
    measure: string;
  };
};
export type Annotation = {
  revision: number;
  claim_id: string;
  decision: string;
  reviewer: string;
  note: string;
  replacement: string | null;
  field?: string;
  previous?: string | number | null;
  at: string;
};
export type Research = {
  type: "research";
  simulation?: Simulation;
  uncovered_question_terms?: string[];
  question: string;
  claims: Claim[];
  documents: Document[];
  reviewed_studies?: Research["studies"];
  studies: {
    id: string;
    study: string;
    kind?: string;
    population: string | null;
    outcome: string | null;
    sample: number | null;
    design: string | null;
    follow_up: string | null;
    comparator: string | null;
    intervention: string | null;
  }[];
  comparison: { dimension: string; text: string }[];
  reviews: Annotation[];
  limitations: string[];
  finding: string;
  source_retrieved_at: string;
  corpus_version: string;
};
export type Simulation = {
  type: "simulation";
  config: Record<string, string | number>;
  rows: {
    participant: number;
    arm: string;
    value: number | null;
    event?: boolean | null;
  }[];
  analysis: {
    method?: string;
    reason?: string;
    effect?: number;
    p?: number;
    interval?: number[];
    sample_size_per_arm_normal_approximation?: number;
    sample_size_status?: string;
    survival_at_horizon?: Record<string, number>;
  };
  diagnostic: { measure: string; value: number };
  monte_carlo: {
    replicates: number;
    rejections: number;
    indeterminate: number;
    estimated_power: number;
    mc_interval_95: number[];
  };
  evaluable: { control: number; intervention: number };
  sensitivity: { difference: number; power: number }[] | null;
  dataset_sha256: string;
  limitations: string[];
};
export type Inspection = {
  type?: "inspection";
  environment: string;
  scenario: string;
  target: string;
  outcome: string;
  unresolved: string[];
  issues: string[];
  path: string[];
  safe_stop: boolean;
  inspections: {
    location: string;
    verified: boolean;
    navigation_status: string;
    observation: {
      capture_ms: number | null;
      png_base64: string | null;
      sha256: string | null;
    };
    reading: { decision: string; reason: string };
  }[];
};
export type Task = Summary & {
  artifact: Research | Simulation | Inspection | null;
  diagnostic_artifact?: Research | Simulation | Inspection | null;
  revision: number;
  operations: Record<string, unknown>[];
  events: Record<string, unknown>[];
};
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}
export async function api<T>(
  token: string,
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const res = await fetch("/api/" + path, {
    ...init,
    credentials: "omit",
    headers: {
      "Content-Type": "application/json",
      Authorization: "Bearer " + token,
      ...init.headers,
    },
  });
  if (!res.ok) {
    let message = "Request failed (" + res.status + ")";
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      /* Prefer the HTTP status on non-JSON errors. */
    }
    throw new ApiError(message, res.status);
  }
  return res.json() as Promise<T>;
}
export const sample = {
  outcome: "continuous",
  seed: 17,
  n_per_arm: 40,
  alpha: 0.05,
  dropout: 0.1,
  replicates: 100,
  baseline_mean: 0,
  difference: 0.6,
  standard_deviation: 1,
  desired_power: 0.8,
};
