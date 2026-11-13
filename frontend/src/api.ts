// Every call to the backend goes through this file. The types mirror backend/app/schemas.py.
// Requests go to /api/... on the same address as the page (Vite passes them on to FastAPI), so the
// browser sends the login cookie automatically.

export type JobSummary = {
  id: string;
  company: string;
  title: string;
  location: string;
  url: string;
  source: string;
  posted_at: string | null;
  first_seen: string;
  closed_at: string | null;
};

export type JobDetail = JobSummary & { description: string; last_seen: string };

export type JobPage = { total: number; limit: number; offset: number; items: JobSummary[] };

export type User = { id: number; email: string; plan: string; created_at: string };

export type MatchStatus = "new" | "approved" | "skipped" | "applied";

export type Match = {
  id: number;
  status: MatchStatus;
  origin: "auto" | "saved";
  score: number | null;
  recommendation: string | null;
  summary: string | null;
  scoring: "waiting" | "scored" | "failed" | "off";
  score_error: string | null;
  stale: boolean;
  test_only: boolean;
  has_analysis: boolean;
  analysis_pending: boolean;
  created_at: string;
  scored_at: string | null;
  applied_at: string | null;
  job: JobSummary;
};

/** The AI's assessment (see jobagent/scorer.py). Only the parts the website shows are typed. */
export type Verdict = {
  overall_score: number;
  recommendation: string;
  summary: string;
  confidence: string;
  mandatory_requirement_status: string;
  top_strengths: string[];
  top_gaps_or_uncertainties: string[];
  mandatory_issues: { requirement: string; status: string; explanation: string }[];
  score_breakdown: { category: string; applicable: boolean; points_awarded: number; max_points: number; explanation: string }[];
  limitations: string[];
  test_only?: boolean;
  requirement_comparison?: { jd_requirement: string; importance: string; resume_evidence: string; match_classification: string }[];
  application_recommendation?: { worth_the_time: string; most_relevant_strengths: string; disqualifying_vs_learnable_gaps: string; what_would_change_assessment: string };
};

export type MatchDetail = Match & { verdict: Verdict | null; analysis: Verdict | null };

export type ScoringStatus = {
  plan: "free" | "paid";
  payments_enabled: boolean;
  mode: "off" | "fake" | "live";
  spent_usd: number;
  limit_usd: number;
  resets_on: string;
  waiting: number;
  scored: number;
  stale: number;
  has_resume: boolean;
  has_profile: boolean;
  matching: boolean;
  paused: "off" | "no_resume" | "limit" | "site_limit" | null;
};

export type Profile = {
  title_include: string[];
  title_exclude: string[];
  locations: string[];
  location_exclude: string[];
  us_only: boolean;
  max_years_required: number | null;
  exclude_phd_required: boolean;
  preferences: string;
  facts: string;
  updated_at?: string | null;
};

export type FilterPreview = { open_jobs: number; matching: number; blocked: number; examples: JobSummary[] };

export type Resume = {
  id: number;
  filename: string;
  format: "docx" | "latex";
  size_bytes: number;
  is_active: boolean;
  uploaded_at: string;
};

export type ResumeDetail = Resume & { text: string };

export type TailoringEdit = {
  op: "rewrite" | "remove" | "move" | "add";
  target_id: string;
  new_text: string | null;
  anchor_id: string | null;
  position: "before" | "after" | null;
  reason: string;
};

export type TailoringQuestion = { question: string; why_it_matters: string; acceptable_evidence: string };

export type TailoringReport = {
  decision: "tailor" | "skip";
  result: {
    decision_reason: string;
    strategy: string[];
    remaining_gaps: string[];
    questions: TailoringQuestion[];
    limitations: string[];
  };
  applied_edits?: TailoringEdit[];
  originals?: Record<string, string>;   // each changed line as it was in your resume
  audit_actions?: string[];
  dropped_edits?: { edit: TailoringEdit; problems: string[] }[];
  audit?: { overall_verdict: string } | null;
};

export type Tailoring = {
  id: number;
  match_id: number;
  format: "latex" | "docx";
  status: "queued" | "running" | "done" | "skipped" | "failed";
  waiting_for: "analysis" | "limit" | "site_limit" | "off" | null;
  anyway: boolean;
  requested_at: string;
  finished_at: string | null;
  error: string | null;
  pages: number | null;
  file_name: string | null;
  has_file: boolean;
  has_pdf: boolean;
  cost_usd: number | null;
  test_only: boolean;
  report: TailoringReport | null;
};

export type StandardAnswer = { question: string; answer: string };

export type Applicant = {
  first_name: string;
  last_name: string;
  email: string;
  phone: string;
  location: string;
  linkedin: string;
  github: string;
  website: string;
  answers: StandardAnswer[];
  updated_at?: string | null;
};

export type Draft = {
  id: number;
  match_id: number;
  kind: "cover_letter" | "question";
  question: string;
  max_words: number;
  status: "queued" | "running" | "done" | "failed";
  waiting_for: "limit" | "site_limit" | "off" | null;
  requested_at: string;
  finished_at: string | null;
  error: string | null;
  text: string | null;
  report: {
    claims: { claim: string; evidence: string }[];
    placeholders: { placeholder: string; what_to_write: string }[];
    limitations: string[];
    review: { verdict: string; findings: { severity: string; issue: string }[]; action: string | null; rejected_because?: string[] };
    unresolved: string[];
    words: number;
  } | null;
  cost_usd: number | null;
  test_only: boolean;
};

export type ApplyKit = {
  match_id: number;
  status: MatchStatus;
  applied_at: string | null;
  job: JobSummary;
  apply_url: string;
  ai_mode: "off" | "fake" | "live";
  resume: Resume | null;
  tailoring: Tailoring | null;
  applicant: Applicant;
  drafts: Draft[];
};

export type Billing = {
  plan: "free" | "paid";
  status: string | null;
  renews_at: string | null;
  cancel_at_period_end: boolean;
  payments_enabled: boolean;
  free_credit_usd: number;
  pro_credit_usd: number;
  pro_price: string;
  can_manage: boolean;
};

export type JobFilters = {
  q?: string;
  location?: string;
  source?: string;
  max_age_days?: number;
  include_closed?: boolean;
  fits_profile?: boolean;
  limit?: number;
  offset?: number;
};

/** An error the backend answered with, e.g. 401 "Please log in." */
export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, options: { method?: string; body?: unknown } = {}): Promise<T> {
  // A file upload (FormData) is sent as is; the browser sets its own Content-Type. Anything else goes as JSON.
  const isForm = options.body instanceof FormData;
  const response = await fetch(`/api${path}`, {
    method: options.method ?? "GET",
    headers: options.body !== undefined && !isForm ? { "Content-Type": "application/json" } : undefined,
    body: isForm ? (options.body as FormData) : options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(response.status, readableError(data));
  return data as T;
}

/** FastAPI sends {"detail": "text"}, or for invalid input a list of problems; turn either into one sentence. */
function readableError(data: { detail?: unknown }): string {
  const detail = data.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length) {
    const first = detail[0] as { loc?: unknown[]; msg?: string };
    const field = String(first.loc?.[first.loc.length - 1] ?? "");
    if (field === "email") return "Please enter a real email address, like name@gmail.com.";
    if (field.includes("password")) return "Passwords need 10 to 128 characters.";
    // Other fields: Pydantic's message, e.g. "value is not a valid integer" (cut after the first sentence).
    const msg = (first.msg ?? "Invalid input").replace(/^Value error, /, "").split(". ")[0];
    return field ? `${field.replace(/_/g, " ")}: ${msg}` : msg;
  }
  return "Something went wrong. Please try again.";
}

function query(params: Record<string, string | number | boolean | undefined>): string {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "" && value !== false) q.set(key, String(value));
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}

export const api = {
  // accounts
  me: () => request<User>("/auth/me"),
  signup: (email: string, password: string) => request<User>("/auth/signup", { method: "POST", body: { email, password } }),
  login: (email: string, password: string) => request<User>("/auth/login", { method: "POST", body: { email, password } }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  changePassword: (current_password: string, new_password: string) =>
    request<void>("/auth/change-password", { method: "POST", body: { current_password, new_password } }),
  deleteAccount: (password: string) => request<void>("/auth/me", { method: "DELETE", body: { password } }),

  // shared jobs
  jobs: (filters: JobFilters) => request<JobPage>(`/jobs${query(filters)}`),
  job: (id: string) => request<JobDetail>(`/jobs/${encodeURIComponent(id)}`),

  // my matches and their AI scores
  matches: () => request<Match[]>("/matches"),
  match: (id: number) => request<MatchDetail>(`/matches/${id}`),
  saveJob: (job_id: string) => request<MatchDetail>("/matches", { method: "POST", body: { job_id } }),
  setStatus: (id: number, status: MatchStatus) => request<MatchDetail>(`/matches/${id}`, { method: "PATCH", body: { status } }),
  removeMatch: (id: number) => request<void>(`/matches/${id}`, { method: "DELETE" }),
  rescore: (id: number) => request<MatchDetail>(`/matches/${id}/rescore`, { method: "POST" }),
  analyze: (id: number) => request<MatchDetail>(`/matches/${id}/analyze`, { method: "POST" }),
  scoringStatus: () => request<ScoringStatus>("/scoring/status"),

  // my profile (search settings)
  profile: () => request<Profile>("/profile"),
  saveProfile: (profile: Profile) => request<Profile>("/profile", { method: "PUT", body: profile }),
  previewProfile: (profile: Profile) => request<FilterPreview>("/profile/preview", { method: "POST", body: profile }),

  // my resumes
  resumes: () => request<Resume[]>("/resumes"),
  resume: (id: number) => request<ResumeDetail>(`/resumes/${id}`),
  uploadResume: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<ResumeDetail>("/resumes", { method: "POST", body: form });
  },
  activateResume: (id: number) => request<Resume>(`/resumes/${id}/activate`, { method: "POST" }),
  deleteResume: (id: number) => request<void>(`/resumes/${id}`, { method: "DELETE" }),
  /** A plain link: the browser downloads the file itself, sending the login cookie. */
  resumeFileUrl: (id: number) => `/api/resumes/${id}/file`,

  // tailored resumes
  tailor: (matchId: number, anyway = false) =>
    request<Tailoring>(`/matches/${matchId}/tailor`, { method: "POST", body: { anyway } }),
  tailorings: (matchId: number) => request<Tailoring[]>(`/matches/${matchId}/tailorings`),
  deleteTailoring: (id: number) => request<void>(`/tailorings/${id}`, { method: "DELETE" }),
  tailoringFileUrl: (id: number, kind: "file" | "pdf") => `/api/tailorings/${id}/download?kind=${kind}`,

  // apply kit
  applicant: () => request<Applicant>("/applicant"),
  saveApplicant: (a: Applicant) => request<Applicant>("/applicant", { method: "PUT", body: a }),
  kit: (matchId: number) => request<ApplyKit>(`/matches/${matchId}/kit`),
  requestDraft: (matchId: number, kind: Draft["kind"], question = "", max_words?: number) =>
    request<Draft>(`/matches/${matchId}/drafts`, { method: "POST", body: { kind, question, max_words } }),
  deleteDraft: (id: number) => request<void>(`/drafts/${id}`, { method: "DELETE" }),

  // plan and payments: checkout and portal return a Stripe page to send the browser to
  billing: () => request<Billing>("/billing"),
  checkout: () => request<{ url: string }>("/billing/checkout", { method: "POST" }),
  billingPortal: () => request<{ url: string }>("/billing/portal", { method: "POST" }),
};
