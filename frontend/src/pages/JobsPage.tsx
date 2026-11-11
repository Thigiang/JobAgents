// The job list: search and filters at the top, one card per job, pages of 20.
// Filters live in the address bar (?q=data&location=remote), so Back, refresh and shared links keep them.
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";

import { api, type JobFilters } from "../api";
import SaveButton from "../components/SaveButton";
import { Button, Card, ErrorNote, SOURCE_NAMES, ago } from "../components/ui";

const PAGE_SIZE = 20;

export default function JobsPage() {
  const [params, setParams] = useSearchParams();
  const filters: JobFilters = {
    q: params.get("q") ?? "",
    location: params.get("location") ?? "",
    source: params.get("source") ?? "",
    max_age_days: Number(params.get("days")) || 21,
    include_closed: params.get("closed") === "1",
    fits_profile: params.get("fits") === "1",
    limit: PAGE_SIZE,
    offset: Number(params.get("offset")) || 0,
  };
  const jobs = useQuery({
    queryKey: ["jobs", filters],
    queryFn: () => api.jobs(filters),
    placeholderData: keepPreviousData, // keep showing the old page while the next one loads
  });

  // The form keeps its own copy while typing; the search runs on "Search" (or Enter).
  const [q, setQ] = useState(filters.q);
  const [location, setLocation] = useState(filters.location);

  function update(changes: Record<string, string>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    if (!("offset" in changes)) next.delete("offset"); // a new search starts on page 1
    else window.scrollTo({ top: 0 }); // a new page starts at its first job
    setParams(next);
  }

  function search(e: FormEvent) {
    e.preventDefault();
    update({ q: q!.trim(), location: location!.trim() });
  }

  const page = jobs.data;
  const offset = filters.offset!;
  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold">Jobs</h1>
        <p className="text-sm text-slate-500">Postings from {Object.keys(SOURCE_NAMES).length} kinds of company job boards, refreshed by the shared fetch.</p>
      </div>

      <Card className="p-4">
        <form onSubmit={search} className="grid gap-3 sm:grid-cols-[2fr_1.4fr_auto]">
          <input aria-label="Keywords" placeholder="Title or company, e.g. data analyst" value={q}
                 onChange={(e) => setQ(e.target.value)} className={INPUT} />
          <input aria-label="Location" placeholder="Location, e.g. remote or san francisco" value={location}
                 onChange={(e) => setLocation(e.target.value)} className={INPUT} />
          <Button type="submit">Search</Button>
        </form>
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-slate-700">
          <label className="flex items-center gap-2">
            Posted within
            <select value={String(filters.max_age_days)} onChange={(e) => update({ days: e.target.value === "21" ? "" : e.target.value })}
                    className={SELECT}>
              {[3, 7, 14, 21, 60].map((d) => <option key={d} value={d}>{d} days</option>)}
            </select>
          </label>
          <label className="flex items-center gap-2">
            Board
            <select value={filters.source} onChange={(e) => update({ source: e.target.value })} className={SELECT}>
              <option value="">All</option>
              {Object.entries(SOURCE_NAMES).map(([k, name]) => <option key={k} value={k}>{name}</option>)}
            </select>
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={filters.include_closed} className="h-4 w-4 accent-blue-700"
                   onChange={(e) => update({ closed: e.target.checked ? "1" : "" })} />
            Include closed postings
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={filters.fits_profile} className="h-4 w-4 accent-blue-700"
                   onChange={(e) => update({ fits: e.target.checked ? "1" : "" })} />
            Only jobs that fit my <Link to="/profile" className="text-blue-700 hover:underline">profile</Link>
          </label>
        </div>
      </Card>

      {jobs.isError && <ErrorNote>{(jobs.error as Error).message}</ErrorNote>}
      {page && (
        <p className="text-sm text-slate-600" aria-live="polite">
          {page.total === 0 ? "No jobs match. Try fewer words or a longer time window."
            : `${page.total.toLocaleString()} job${page.total === 1 ? "" : "s"} · showing ${offset + 1}–${offset + page.items.length}`}
        </p>
      )}

      <ul className={`space-y-3 ${jobs.isFetching ? "opacity-60" : ""}`}>
        {jobs.isPending && <li className="text-slate-500">Loading jobs…</li>}
        {page?.items.map((job) => (
          <li key={job.id}>
            <Card className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center">
              <div className="min-w-0 flex-1">
                <Link to={`/jobs/${encodeURIComponent(job.id)}`} className="font-medium text-slate-900 hover:text-blue-700 hover:underline">
                  {job.title}
                </Link>
                <p className="mt-0.5 text-sm text-slate-600">{job.company} · {job.location || "Location not listed"}</p>
                <p className="mt-1 text-xs text-slate-500">
                  Posted {ago(job.posted_at ?? job.first_seen)} · {SOURCE_NAMES[job.source] ?? job.source}
                  {job.closed_at && <span className="ml-2 rounded bg-slate-200 px-1.5 py-0.5 text-slate-700">Closed</span>}
                </p>
              </div>
              <SaveButton jobId={job.id} />
            </Card>
          </li>
        ))}
      </ul>

      {page && page.total > PAGE_SIZE && (
        <div className="flex items-center justify-between">
          <Button variant="secondary" disabled={offset === 0}
                  onClick={() => update({ offset: offset - PAGE_SIZE > 0 ? String(offset - PAGE_SIZE) : "" })}>← Previous</Button>
          <span className="text-sm text-slate-500">Page {offset / PAGE_SIZE + 1} of {Math.ceil(page.total / PAGE_SIZE)}</span>
          <Button variant="secondary" disabled={offset + PAGE_SIZE >= page.total}
                  onClick={() => update({ offset: String(offset + PAGE_SIZE) })}>Next →</Button>
        </div>
      )}
    </div>
  );
}

const INPUT = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm placeholder:text-slate-400 focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20 focus:outline-none";
const SELECT = "rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm";
