// The AI's assessment of one job for this user, shown on the job page. Everything the AI wrote is shown as
// plain text (React never treats it as HTML), since it can quote the posting, which is untrusted.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type Match, type Verdict } from "../api";
import { ScoreBadge, ScoreTags } from "./Score";
import TailorPanel from "./TailorPanel";
import { useMatches } from "./SaveButton";
import { Button, Card, ErrorNote } from "./ui";

export default function ScorePanel({ jobId }: { jobId: string }) {
  const { data: matches } = useMatches();
  const match = matches?.find((m) => m.job.id === jobId);
  if (!matches) return null;
  if (!match) {
    return (
      <Card className="p-4 text-sm text-slate-600">
        This job isn't in your matches. Press <b>Save</b> to add it, and it will get an AI score.
      </Card>
    );
  }
  return (
    <>
      <MatchScore match={match} />
      <TailorPanel match={match} />
    </>
  );
}

function MatchScore({ match }: { match: Match }) {
  const client = useQueryClient();
  const working = match.scoring === "waiting" || match.analysis_pending;
  const detail = useQuery({
    queryKey: ["match", match.id, match.score, match.has_analysis],   // refetch when the list sees a change
    queryFn: () => api.match(match.id),
    refetchInterval: working ? 5000 : false,
  });
  const refresh = () => {
    client.invalidateQueries({ queryKey: ["matches"] });
    client.invalidateQueries({ queryKey: ["match", match.id] });
    client.invalidateQueries({ queryKey: ["scoring-status"] });
  };
  const analyze = useMutation({ mutationFn: () => api.analyze(match.id), onSuccess: refresh });
  const rescore = useMutation({ mutationFn: () => api.rescore(match.id), onSuccess: refresh });

  const d = detail.data ?? { ...match, verdict: null, analysis: null };
  const v = d.analysis ?? d.verdict;
  return (
    <Card className="space-y-4 p-6">
      <div className="flex items-start gap-3">
        <ScoreBadge match={d} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-semibold">{d.score !== null ? d.recommendation : d.scoring === "failed" ? "Couldn't be scored" : d.scoring === "off" ? "Not scored" : "Scoring…"}</h2>
            <ScoreTags match={d} />
          </div>
          {v && <p className="text-sm text-slate-700">{v.summary}</p>}
          {d.scoring === "waiting" && <p className="text-sm text-slate-500">The AI is comparing this job with your resume. This usually takes under a minute once it's this job's turn.</p>}
          {d.scoring === "off" && <p className="text-sm text-slate-500">AI scoring is turned off on this site for now.</p>}
          {d.scoring === "failed" && <p className="text-sm text-red-700">{d.score_error}</p>}
          {d.stale && <p className="text-sm text-amber-800">Scored with an older resume or settings.</p>}
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {(d.stale || d.scoring === "failed") && (
          <Button variant="secondary" disabled={rescore.isPending} onClick={() => rescore.mutate()}>Score again</Button>
        )}
        {d.score !== null && !d.has_analysis && !d.analysis_pending && (
          <Button variant="secondary" disabled={analyze.isPending} onClick={() => analyze.mutate()}
                  title="A longer, requirement-by-requirement analysis. Uses more AI credit than a score.">
            Full analysis
          </Button>
        )}
        {d.analysis_pending && <span className="animate-pulse self-center text-sm text-slate-500">Full analysis in progress…</span>}
      </div>
      <ErrorNote>{(analyze.error ?? rescore.error)?.message}</ErrorNote>

      {v && <Assessment v={v} />}
    </Card>
  );
}

function Assessment({ v }: { v: Verdict }) {
  return (
    <div className="space-y-4 text-sm">
      <div className="grid gap-4 sm:grid-cols-2">
        <List title="Strengths" items={v.top_strengths} />
        <List title="Gaps and open questions" items={v.top_gaps_or_uncertainties} />
      </div>

      {v.mandatory_issues.length > 0 && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
          <h3 className="font-medium text-amber-900">Must-have requirements: {v.mandatory_requirement_status}</h3>
          <ul className="mt-1 space-y-1 text-amber-900">
            {v.mandatory_issues.map((i) => <li key={i.requirement}><b>{i.requirement}</b> ({label(i.status)}): {i.explanation}</li>)}
          </ul>
        </div>
      )}

      {v.application_recommendation && (
        <div className="space-y-2 rounded-lg bg-slate-50 p-3">
          <h3 className="font-medium">Full analysis</h3>
          <p><b>Worth the time?</b> {v.application_recommendation.worth_the_time}</p>
          <p><b>Strengths to lead with:</b> {v.application_recommendation.most_relevant_strengths}</p>
          <p><b>Gaps: deal-breakers or learnable?</b> {v.application_recommendation.disqualifying_vs_learnable_gaps}</p>
          <p><b>What would change this:</b> {v.application_recommendation.what_would_change_assessment}</p>
        </div>
      )}

      {v.requirement_comparison && v.requirement_comparison.length > 0 && (
        <details>
          <summary className="cursor-pointer font-medium">Requirement by requirement ({v.requirement_comparison.length})</summary>
          <ul className="mt-2 space-y-2">
            {v.requirement_comparison.map((r, i) => (
              <li key={i} className="border-l-2 border-slate-200 pl-3">
                <p><b>{r.jd_requirement}</b> <span className="text-slate-500">({r.importance} · {r.match_classification})</span></p>
                <p className="text-slate-600">{r.resume_evidence}</p>
              </li>
            ))}
          </ul>
        </details>
      )}

      <details>
        <summary className="cursor-pointer font-medium">How the score was made</summary>
        <table className="mt-2 w-full text-left">
          <tbody>
            {v.score_breakdown.map((c) => (
              <tr key={c.category} className="border-t border-slate-100 align-top">
                <td className="py-1.5 pr-3">{c.category}<p className="text-xs text-slate-500">{c.explanation}</p></td>
                <td className="py-1.5 text-right whitespace-nowrap">{c.applicable ? `${c.points_awarded} / ${c.max_points}` : "n/a"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-2 text-xs text-slate-500">Confidence: {v.confidence}.{v.limitations.length > 0 && ` Not assessed: ${v.limitations.join("; ")}`}</p>
      </details>
    </div>
  );
}

function List({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <h3 className="font-medium">{title}</h3>
      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-slate-700">{items.map((t, i) => <li key={i}>{t}</li>)}</ul>
    </div>
  );
}

const label = (status: string) => ({ CONFIRMED_GAP: "missing", POTENTIAL_GAP: "possibly missing", UNVERIFIED: "not shown on resume" })[status] ?? status;
