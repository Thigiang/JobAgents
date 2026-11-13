// Score pieces shared by the Matches page and the job page: the score badge, and the banner that says how
// AI scoring is going (credit used, jobs waiting, or why it's paused).
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { Link } from "react-router";

import { api, type Match } from "../api";

/** Same bands as the CLI: 85+ strong, 70+ worth applying, 55+ stretch, below that low priority. */
export function scoreColor(score: number): string {
  if (score >= 85) return "bg-emerald-600 text-white";
  if (score >= 70) return "bg-emerald-100 text-emerald-900";
  if (score >= 55) return "bg-amber-100 text-amber-900";
  return "bg-slate-200 text-slate-700";
}

export function ScoreBadge({ match }: { match: Match }) {
  if (match.score !== null) {
    return (
      <span title={match.recommendation ?? undefined}
            className={`inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-base font-semibold ${scoreColor(match.score)}`}>
        {match.score}
      </span>
    );
  }
  const label = match.scoring === "failed" ? "!" : match.scoring === "waiting" ? "…" : "–";
  const title = match.scoring === "failed" ? "Couldn't be scored" : match.scoring === "waiting" ? "Waiting for a score" : "Not scored";
  return (
    <span title={title} aria-label={title}
          className={`inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full border-2 border-dashed text-base ${match.scoring === "failed" ? "border-red-300 text-red-700" : "border-slate-300 text-slate-400"} ${match.scoring === "waiting" ? "animate-pulse" : ""}`}>
      {label}
    </span>
  );
}

/** Small labels next to a score: test score, out of date. */
export function ScoreTags({ match }: { match: Match }) {
  return (
    <>
      {match.test_only && <span className="rounded bg-violet-50 px-1.5 py-0.5 text-xs font-medium text-violet-800" title="Made without AI, for testing the website">Test score</span>}
      {match.stale && <span className="rounded bg-amber-50 px-1.5 py-0.5 text-xs font-medium text-amber-800" title="Scored with an older resume or settings">Out of date</span>}
    </>
  );
}

/** Checks every 5 seconds while the worker has something to do for this user (matching or scoring). */
export function useScoringStatus() {
  return useQuery({
    queryKey: ["scoring-status"],
    queryFn: api.scoringStatus,
    refetchInterval: (query) => {
      const s = query.state.data;
      return s && !s.paused && (s.matching || s.waiting > 0) ? 5000 : false;
    },
  });
}

const money = (n: number) => `$${n.toFixed(2)}`;

export function ScoringBanner() {
  const { data: s } = useScoringStatus();
  const client = useQueryClient();
  // When the worker's progress changes, reload the list so new matches and scores appear.
  const progress = s && `${s.matching}|${s.waiting}|${s.scored}`;
  useEffect(() => {
    if (progress) client.invalidateQueries({ queryKey: ["matches"] });
  }, [progress, client]);
  if (!s) return null;
  const resets = new Date(`${s.resets_on}T12:00:00`).toLocaleDateString(undefined, { month: "long", day: "numeric" });
  const used = Math.min(100, (s.spent_usd / s.limit_usd) * 100);

  let message;
  if (s.paused === "off") message = "AI scoring is turned off on this site for now. Your matches are saved and will be scored once it's on.";
  else if (s.paused === "no_resume") message = <><Link to="/profile" className="font-medium underline">Upload a resume</Link> to get AI scores for your matches.</>;
  else if (s.paused === "limit") message = s.plan === "paid" || !s.payments_enabled
    ? `You've used this month's AI credit. Scoring continues on ${resets}.`
    : <>You've used this month's free AI credit. Scoring continues on {resets}, or <Link to="/account" className="font-medium underline">upgrade to Pro</Link> for more.</>;
  else if (s.paused === "site_limit") message = "The site has reached today's AI limit. Scoring continues tomorrow.";
  else if (s.matching) message = "Finding jobs that fit your settings…";
  else if (s.waiting > 0) message = `Scoring ${s.waiting} job${s.waiting === 1 ? "" : "s"}… scores appear here as they're ready.`;
  else if (!s.has_profile) message = <><Link to="/profile" className="font-medium underline">Set your search settings</Link> so jobs that fit you show up here.</>;
  else message = s.scored ? "All your matches are scored." : "No matches yet. New jobs are checked against your settings after each fetch.";

  return (
    <div className={`rounded-lg border px-4 py-3 text-sm ${s.paused ? "border-amber-200 bg-amber-50 text-amber-900" : "border-blue-100 bg-blue-50 text-blue-900"}`}
         role="status">
      <p>{message}</p>
      {s.mode !== "off" && (
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
          <span>AI credit this month: {money(s.spent_usd)} of {money(s.limit_usd)}</span>
          <span className="h-1.5 w-32 overflow-hidden rounded-full bg-white/70" aria-hidden>
            <span className="block h-full rounded-full bg-current opacity-60" style={{ width: `${used}%` }} />
          </span>
          {s.stale > 0 && <span>{s.stale} score{s.stale === 1 ? " is" : "s are"} out of date (your resume or settings changed).</span>}
          {s.mode === "fake" && <span className="font-medium">Test mode: scores are made up, no AI is used.</span>}
        </div>
      )}
    </div>
  );
}
