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
  score: number | null;
  created_at: string;
  applied_at: string | null;
  job: JobSummary;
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

  // my saved jobs
  matches: () => request<Match[]>("/matches"),
  saveJob: (job_id: string) => request<Match>("/matches", { method: "POST", body: { job_id } }),
  setStatus: (id: number, status: MatchStatus) => request<Match>(`/matches/${id}`, { method: "PATCH", body: { status } }),
  removeMatch: (id: number) => request<void>(`/matches/${id}`, { method: "DELETE" }),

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
};
