// The user's profile: their resume, the search settings, and their application details that decide which jobs they see and which get scored.
// While editing, a live count shows how many open jobs the settings let through (nothing is saved until "Save").
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router";

import { api, type Profile } from "../api";
import ApplicantSection from "../components/ApplicantSection";
import PhraseInput from "../components/PhraseInput";
import ResumeSection from "../components/ResumeSection";
import { Button, Card, ErrorNote } from "../components/ui";

const EMPTY: Profile = {
  title_include: [], title_exclude: [], locations: [], location_exclude: [], us_only: false,
  max_years_required: null, exclude_phd_required: false, preferences: "", facts: "",
};

// "Start from an example": early-career data roles, the kind this site focuses on. Everything is editable.
const EXAMPLE: Profile = {
  ...EMPTY,
  title_include: ["data analyst", "data scientist", "analytics", "machine learning", "statistician", "biostatistic",
                  "business intelligence", "health data", "bioinformatic"],
  title_exclude: ["senior", "sr", "staff", "principal", "lead", "director", "manager", "head of", "vp", "intern"],
  locations: ["remote", "san francisco", "bay area", "san jose", "oakland"],
  us_only: true,
  max_years_required: 3,
  exclude_phd_required: true,
  preferences: "- Target roles: data analyst or data scientist at health tech companies.\n- Entry-level to early-career.\n- Bay Area or remote (open to someone in California).",
};

export default function ProfilePage() {
  const profile = useQuery({ queryKey: ["profile"], queryFn: api.profile });
  return (
    <div className="max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Profile</h1>
        <p className="text-sm text-slate-500">Your resume and what you're looking for. Only you can see this page.</p>
      </div>
      <ResumeSection />
      {profile.isError && <ErrorNote>{(profile.error as Error).message}</ErrorNote>}
      {profile.isPending && <p className="text-slate-500">Loading…</p>}
      {/* The form starts from what the server has, once it has loaded; after that it keeps its own copy. */}
      {profile.data && <SearchSettings saved={{ ...EMPTY, ...profile.data }} />}
      <ApplicantSection />
    </div>
  );
}

function SearchSettings({ saved }: { saved: Profile }) {
  const client = useQueryClient();
  const [form, setForm] = useState<Profile>(saved);
  const [justSaved, setJustSaved] = useState(false);
  const set = <K extends keyof Profile>(key: K, value: Profile[K]) => { setForm((f) => ({ ...f, [key]: value })); setJustSaved(false); };

  const save = useMutation({
    mutationFn: () => api.saveProfile(strip(form)),
    onSuccess: (data) => { client.setQueryData(["profile"], data); setJustSaved(true); },
  });
  const changed = JSON.stringify(strip(form)) !== JSON.stringify(strip(saved));
  const isEmpty = JSON.stringify(strip(form)) === JSON.stringify(strip(EMPTY));

  // Ask the server for a fresh count 0.6 s after the last change, not on every keystroke.
  const settled = useSettled(strip(form), 600);
  const preview = useQuery({
    queryKey: ["profile-preview", settled],
    queryFn: () => api.previewProfile(settled),
    placeholderData: keepPreviousData,
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }

  return (
    <Card className="p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-semibold">Search settings</h2>
          <p className="text-sm text-slate-500">Free filters that decide which jobs are yours. Only jobs that pass get scored by AI.</p>
        </div>
        {isEmpty && <Button variant="secondary" onClick={() => setForm(EXAMPLE)}>Start from an example</Button>}
      </div>

      <form onSubmit={submit} className="mt-5 space-y-5">
        <fieldset className="grid gap-4 sm:grid-cols-2">
          <legend className="sr-only">Job titles</legend>
          <PhraseInput label="Job titles to include" placeholder="e.g. data analyst" value={form.title_include}
                       onChange={(v) => set("title_include", v)} hint="A title must contain at least one. Empty: any title." />
          <PhraseInput label="Words to leave out of titles" placeholder="e.g. senior" value={form.title_exclude}
                       onChange={(v) => set("title_exclude", v)} hint='Whole words: "lead" skips "Lead Analyst", not "Leadership".' />
        </fieldset>

        <fieldset className="grid gap-4 sm:grid-cols-2">
          <legend className="sr-only">Locations</legend>
          <PhraseInput label="Locations" placeholder="e.g. remote, san jose" value={form.locations}
                       onChange={(v) => set("locations", v)} hint="The location must contain one. Empty: anywhere." />
          <PhraseInput label="Locations to leave out" placeholder="e.g. new york" value={form.location_exclude}
                       onChange={(v) => set("location_exclude", v)} hint="Whole words." />
        </fieldset>

        <fieldset className="space-y-3">
          <legend className="sr-only">Requirements</legend>
          <Check checked={form.us_only} onChange={(v) => set("us_only", v)}
                 label="US only" hint='Leaves out jobs in other countries, including "Remote - Canada" and similar.' />
          <Check checked={form.exclude_phd_required} onChange={(v) => set("exclude_phd_required", v)}
                 label="Skip jobs that require a PhD" hint="Jobs that also accept a Master's or Bachelor's stay in." />
          <label className="flex flex-wrap items-center gap-2 text-sm text-slate-700">
            Skip jobs asking for more than
            <input type="number" min={0} max={30} inputMode="numeric" aria-label="Maximum years of experience"
                   value={form.max_years_required ?? ""} placeholder="any"
                   onChange={(e) => set("max_years_required", e.target.value === "" ? null : Math.min(30, Math.max(0, Number(e.target.value))))}
                   className="w-20 rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm" />
            years of experience
          </label>
        </fieldset>

        <Preview data={preview.data} loading={preview.isFetching} error={preview.error as Error | null} noTitles={form.title_include.length === 0} />

        <label className="block">
          <span className="mb-1 block text-sm font-medium text-slate-700">What you're looking for</span>
          <textarea rows={4} maxLength={4000} value={form.preferences} onChange={(e) => set("preferences", e.target.value)}
                    placeholder="Target roles, seniority, industries, location needs…" className={TEXTAREA} />
          <span className="mt-1 block text-xs text-slate-500">In your own words. The AI weighs this when scoring each job.</span>
        </label>

        <label className="block">
          <span className="mb-1 block text-sm font-medium text-slate-700">Facts not on your resume (optional)</span>
          <textarea rows={4} maxLength={20000} value={form.facts} onChange={(e) => set("facts", e.target.value)}
                    placeholder="e.g. Used Tableau daily in my last role. Comfortable presenting to clinicians." className={TEXTAREA} />
          <span className="mt-1 block text-xs text-slate-500">
            True things you'd be glad to put on a resume. Tailoring may use them; it never invents experience.
          </span>
        </label>

        <ErrorNote>{save.error?.message}</ErrorNote>
        <div className="flex items-center gap-3">
          <Button type="submit" disabled={save.isPending || !changed} className="shrink-0">{save.isPending ? "Saving…" : "Save settings"}</Button>
          {changed && <span className="text-sm text-amber-700">Unsaved changes</span>}
          {justSaved && !changed && <span role="status" className="text-sm text-emerald-700">Saved. <Link to="/jobs?fits=1" className="underline">See matching jobs</Link></span>}
        </div>
      </form>
    </Card>
  );
}

function Preview({ data, loading, error, noTitles }: { data?: { open_jobs: number; matching: number; blocked: number; examples: { id: string; title: string; company: string }[] }; loading: boolean; error: Error | null; noTitles: boolean }) {
  if (error) return <ErrorNote>{error.message}</ErrorNote>;
  if (!data) return null;
  return (
    <div className={`rounded-lg border border-blue-100 bg-blue-50 px-4 py-3 text-sm ${loading ? "opacity-60" : ""}`} aria-live="polite">
      <p className="font-medium text-blue-900">
        {data.matching.toLocaleString()} of {data.open_jobs.toLocaleString()} open jobs fit these settings
      </p>
      {noTitles && <p className="text-blue-800">Add at least one job title above: without one, no jobs are matched or scored.</p>}
      {data.blocked > 0 && (
        <p className="text-blue-800">
          {data.blocked} more {data.blocked === 1 ? "was" : "were"} left out for asking too many years or a PhD.
        </p>
      )}
      {data.examples.length > 0 && (
        <ul className="mt-2 space-y-0.5 text-blue-900">
          {data.examples.map((j) => (
            <li key={j.id} className="truncate">· <Link to={`/jobs/${encodeURIComponent(j.id)}`} className="hover:underline">{j.title}</Link> <span className="text-blue-700">({j.company})</span></li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Check({ checked, onChange, label, hint }: { checked: boolean; onChange: (v: boolean) => void; label: string; hint: string }) {
  return (
    <label className="flex items-start gap-2 text-sm">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-0.5 h-4 w-4 accent-blue-700" />
      <span><span className="font-medium text-slate-700">{label}</span> <span className="text-slate-500">{hint}</span></span>
    </label>
  );
}

/** The settings without the server's timestamp, for comparing and previewing. */
function strip({ updated_at: _, ...rest }: Profile): Profile {
  return rest;
}

/** The value, once it has stopped changing for `ms` milliseconds. */
function useSettled<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value);
  const json = JSON.stringify(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(JSON.parse(json)), ms);
    return () => clearTimeout(timer);
  }, [json, ms]);
  return settled;
}

const TEXTAREA = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm shadow-sm placeholder:text-slate-400 focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 focus:outline-none";
