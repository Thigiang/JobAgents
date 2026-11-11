// My matches: jobs my filters picked plus jobs I saved, each with its AI score, best first.
// Tabs by status: To review (new), Saved (approved), Applied, Skipped.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { api, type Match, type MatchStatus } from "../api";
import { ScoreBadge, ScoreTags, ScoringBanner } from "../components/Score";
import { useMatches } from "../components/SaveButton";
import { Button, Card, ErrorNote, ago } from "../components/ui";

const TABS: { status: MatchStatus; label: string; empty: string }[] = [
  { status: "new", label: "To review", empty: "Nothing new to review." },
  { status: "approved", label: "Saved", empty: "Nothing saved yet. Press Save on a job you want to come back to." },
  { status: "applied", label: "Applied", empty: "No applications marked yet." },
  { status: "skipped", label: "Skipped", empty: "Nothing skipped." },
];
const STATUS_LABELS: Record<MatchStatus, string> = { new: "To review", approved: "Saved", applied: "Applied", skipped: "Skipped" };

export default function MatchesPage() {
  const client = useQueryClient();
  const matches = useMatches();
  const [tab, setTab] = useState<MatchStatus>("new");
  const refresh = () => {
    client.invalidateQueries({ queryKey: ["matches"] });
    client.invalidateQueries({ queryKey: ["scoring-status"] });
  };
  const setStatus = useMutation({ mutationFn: (v: { id: number; status: MatchStatus }) => api.setStatus(v.id, v.status), onSuccess: refresh });
  const remove = useMutation({ mutationFn: (id: number) => api.removeMatch(id), onSuccess: refresh });
  const rescore = useMutation({ mutationFn: (id: number) => api.rescore(id), onSuccess: refresh });

  const all = matches.data ?? [];
  const shown = all.filter((m) => m.status === tab);
  const error = [matches.error, setStatus.error, remove.error, rescore.error].find(Boolean) as Error | undefined;

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold">Matches</h1>
        <p className="text-sm text-slate-500">Jobs that fit your <Link to="/profile" className="text-blue-700 hover:underline">profile</Link>, and jobs you saved, scored by AI against your resume. Only you can see this list.</p>
      </div>

      <ScoringBanner />

      <div className="flex flex-wrap gap-1" role="tablist">
        {TABS.map((t) => (
          <button key={t.status} role="tab" aria-selected={tab === t.status} onClick={() => setTab(t.status)}
                  className={`rounded-lg px-3 py-1.5 text-sm font-medium ${tab === t.status ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-200"}`}>
            {t.label} ({all.filter((m) => m.status === t.status).length})
          </button>
        ))}
      </div>

      {error && <ErrorNote>{error.message}</ErrorNote>}
      {matches.isPending && <p className="text-slate-500">Loading…</p>}
      {matches.data && shown.length === 0 && (
        <Card className="p-8 text-center text-slate-600">{TABS.find((t) => t.status === tab)!.empty}</Card>
      )}

      <ul className="space-y-3">
        {shown.map((m) => (
          <li key={m.id}>
            <MatchCard match={m} busy={setStatus.isPending || remove.isPending || rescore.isPending}
                       onStatus={(status) => setStatus.mutate({ id: m.id, status })}
                       onRemove={() => remove.mutate(m.id)} onRescore={() => rescore.mutate(m.id)} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function MatchCard({ match: m, busy, onStatus, onRemove, onRescore }:
  { match: Match; busy: boolean; onStatus: (s: MatchStatus) => void; onRemove: () => void; onRescore: () => void }) {
  return (
    <Card className="flex gap-3 p-4">
      <ScoreBadge match={m} />
      <div className="min-w-0 flex-1 space-y-2">
        <div>
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <Link to={`/jobs/${encodeURIComponent(m.job.id)}`} className="font-medium hover:text-blue-700 hover:underline">{m.job.title}</Link>
            <ScoreTags match={m} />
          </div>
          <p className="text-sm text-slate-600">{m.job.company} · {m.job.location || "Location not listed"}</p>
        </div>
        {m.score !== null && (
          <p className="text-sm text-slate-700"><span className="font-medium">{m.recommendation}.</span> {m.summary}</p>
        )}
        {m.scoring === "failed" && <p className="text-sm text-red-700">{m.score_error}</p>}
        <p className="text-xs text-slate-500">
          {m.origin === "saved" ? "Saved" : "Matched"} {ago(m.created_at)}
          {m.applied_at && ` · applied ${ago(m.applied_at)}`}
          {m.job.closed_at && " · posting closed"}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <label className="sr-only" htmlFor={`status-${m.id}`}>Status</label>
          <select id={`status-${m.id}`} value={m.status} disabled={busy} onChange={(e) => onStatus(e.target.value as MatchStatus)}
                  className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm">
            {Object.entries(STATUS_LABELS).map(([v, label]) => <option key={v} value={v}>{label}</option>)}
          </select>
          {(m.status === "approved" || m.status === "applied") && (
            <Link to={`/matches/${m.id}/apply`} aria-label={`Apply kit for ${m.job.title}`}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-800 hover:bg-slate-100">
              Apply kit
            </Link>
          )}
          {(m.stale || m.scoring === "failed") && (
            <Button variant="secondary" disabled={busy} onClick={onRescore}>Score again</Button>
          )}
          {!(m.origin === "auto" && m.status === "skipped") && (
            <Button variant="ghost" disabled={busy} onClick={onRemove} aria-label={`${m.origin === "auto" ? "Skip" : "Remove"} ${m.job.title}`}>
              {m.origin === "auto" ? "Skip" : "Remove"}
            </Button>
          )}
        </div>
      </div>
    </Card>
  );
}
