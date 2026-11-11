// The user's saved jobs, grouped by tabs (All / New / Approved / Applied / Skipped), with a status menu on each.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { api, type MatchStatus } from "../api";
import { useMatches } from "../components/SaveButton";
import { Button, Card, ErrorNote, ago } from "../components/ui";

const STATUS_LABELS: Record<MatchStatus, string> = { new: "New", approved: "Approved", applied: "Applied", skipped: "Skipped" };
const STATUS_COLORS: Record<MatchStatus, string> = {
  new: "bg-slate-100 text-slate-700",
  approved: "bg-blue-50 text-blue-800",
  applied: "bg-emerald-50 text-emerald-800",
  skipped: "bg-amber-50 text-amber-800",
};

export default function SavedPage() {
  const client = useQueryClient();
  const matches = useMatches();
  const [tab, setTab] = useState<MatchStatus | "all">("all");
  const refresh = () => client.invalidateQueries({ queryKey: ["matches"] });
  const setStatus = useMutation({ mutationFn: (v: { id: number; status: MatchStatus }) => api.setStatus(v.id, v.status), onSuccess: refresh });
  const remove = useMutation({ mutationFn: (id: number) => api.removeMatch(id), onSuccess: refresh });

  const all = matches.data ?? [];
  const shown = tab === "all" ? all : all.filter((m) => m.status === tab);
  const count = (s: MatchStatus) => all.filter((m) => m.status === s).length;

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold">Saved jobs</h1>
        <p className="text-sm text-slate-500">Only you can see this list. Scores arrive in Stage 5.</p>
      </div>

      <div className="flex flex-wrap gap-1" role="tablist">
        {(["all", "new", "approved", "applied", "skipped"] as const).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
                  className={`rounded-lg px-3 py-1.5 text-sm font-medium ${tab === t ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-200"}`}>
            {t === "all" ? `All (${all.length})` : `${STATUS_LABELS[t]} (${count(t)})`}
          </button>
        ))}
      </div>

      {matches.isError && <ErrorNote>{(matches.error as Error).message}</ErrorNote>}
      {setStatus.isError && <ErrorNote>{(setStatus.error as Error).message}</ErrorNote>}
      {matches.isPending && <p className="text-slate-500">Loading…</p>}
      {matches.data && shown.length === 0 && (
        <Card className="p-8 text-center text-slate-600">
          {all.length === 0 ? <>Nothing saved yet. <Link to="/jobs" className="text-blue-700 hover:underline">Browse jobs</Link> and press Save.</>
            : "No jobs with this status."}
        </Card>
      )}

      <ul className="space-y-3">
        {shown.map((m) => (
          <li key={m.id}>
            <Card className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center">
              <div className="min-w-0 flex-1">
                <div className="flex items-start gap-2">
                  <span className={`mt-0.5 shrink-0 rounded px-1.5 py-0.5 text-xs font-medium ${STATUS_COLORS[m.status]}`}>{STATUS_LABELS[m.status]}</span>
                  <Link to={`/jobs/${encodeURIComponent(m.job.id)}`} className="font-medium hover:text-blue-700 hover:underline">{m.job.title}</Link>
                </div>
                <p className="mt-0.5 text-sm text-slate-600">{m.job.company} · {m.job.location || "Location not listed"}</p>
                <p className="mt-1 text-xs text-slate-500">
                  Saved {ago(m.created_at)}{m.applied_at && ` · applied ${ago(m.applied_at)}`}
                  {m.job.closed_at && " · posting closed"}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <label className="sr-only" htmlFor={`status-${m.id}`}>Status</label>
                <select id={`status-${m.id}`} value={m.status} disabled={setStatus.isPending}
                        onChange={(e) => setStatus.mutate({ id: m.id, status: e.target.value as MatchStatus })}
                        className="rounded-lg border border-slate-300 bg-white px-2 py-2 text-sm">
                  {Object.entries(STATUS_LABELS).map(([v, label]) => <option key={v} value={v}>{label}</option>)}
                </select>
                <Button variant="ghost" disabled={remove.isPending} onClick={() => remove.mutate(m.id)} aria-label={`Remove ${m.job.title}`}>
                  Remove
                </Button>
              </div>
            </Card>
          </li>
        ))}
      </ul>
    </div>
  );
}
