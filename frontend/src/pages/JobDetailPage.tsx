// One job, with its full description and a link to the employer's own posting.
// The description is shown as plain text (never as HTML), so text inside a posting can't run code on this page.
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router";

import { api } from "../api";
import SaveButton, { useMatches } from "../components/SaveButton";
import ScorePanel from "../components/ScorePanel";
import { Card, ErrorNote, SOURCE_NAMES, ago } from "../components/ui";

export default function JobDetailPage() {
  const { jobId = "" } = useParams();
  const navigate = useNavigate();
  const job = useQuery({ queryKey: ["job", jobId], queryFn: () => api.job(jobId) });
  const match = useMatches().data?.find((m) => m.job.id === jobId);

  return (
    <div className="space-y-4">
      <button onClick={() => navigate(-1)} className="text-sm text-blue-700 hover:underline">← Back</button>
      {job.isPending && <p className="text-slate-500">Loading…</p>}
      {job.isError && <ErrorNote>{(job.error as Error).message}. <Link to="/jobs" className="underline">Back to jobs</Link></ErrorNote>}
      {job.data && (
        <Card className="p-6">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
            <div className="flex-1">
              <h1 className="text-xl font-semibold">{job.data.title}</h1>
              <p className="mt-1 text-slate-600">{job.data.company} · {job.data.location || "Location not listed"}</p>
              <p className="mt-1 text-sm text-slate-500">
                Posted {ago(job.data.posted_at ?? job.data.first_seen)} · {SOURCE_NAMES[job.data.source] ?? job.data.source}
                {job.data.closed_at && " · This posting has closed"}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <SaveButton jobId={job.data.id} />
              {match && (
                <Link to={`/matches/${match.id}/apply`}
                      className="inline-flex items-center whitespace-nowrap rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-800 hover:bg-slate-100">
                  Apply kit
                </Link>
              )}
              <a href={job.data.url} target="_blank" rel="noopener noreferrer"
                 className="inline-flex items-center whitespace-nowrap rounded-lg bg-blue-700 px-3.5 py-2 text-sm font-medium text-white hover:bg-blue-800">
                View posting ↗
              </a>
            </div>
          </div>
        </Card>
      )}
      {/* Order: what the job is, then how well it fits you, then the full posting. */}
      {job.data && <ScorePanel jobId={job.data.id} />}
      {job.data && (
        <Card className="p-6">
          <h2 className="mb-3 font-semibold">The posting</h2>
          <div className="whitespace-pre-line text-sm leading-relaxed text-slate-800">
            {job.data.description || "The board didn't include a description. Use “View posting” to read it on the employer's site."}
          </div>
        </Card>
      )}
    </div>
  );
}
