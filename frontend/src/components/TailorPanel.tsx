// "Tailored resume" on the job page: ask Claude to tailor your resume to this job, follow its progress, see
// every change next to your original wording, and download the result. Everything the AI wrote is shown as
// plain text (React never treats it as HTML).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";

import { api, type Match, type Tailoring, type TailoringEdit } from "../api";
import { Button, Card, ErrorNote, ago } from "./ui";

const FORMAT = { latex: { name: "LaTeX", ext: ".tex" }, docx: { name: "Word", ext: ".docx" } };

export default function TailorPanel({ match }: { match: Match }) {
  const client = useQueryClient();
  const list = useQuery({
    queryKey: ["tailorings", match.id],
    queryFn: () => api.tailorings(match.id),
    // Keep checking while one is waiting or being worked on.
    refetchInterval: (q) => (q.state.data?.some((t) => t.status === "queued" || t.status === "running") ? 5000 : false),
  });
  const refresh = () => {
    client.invalidateQueries({ queryKey: ["tailorings", match.id] });
    client.invalidateQueries({ queryKey: ["scoring-status"] });
    client.invalidateQueries({ queryKey: ["matches"] });
  };
  const tailor = useMutation({ mutationFn: (anyway: boolean) => api.tailor(match.id, anyway), onSuccess: refresh });
  const remove = useMutation({ mutationFn: (id: number) => api.deleteTailoring(id), onSuccess: refresh });

  if (!list.data) return null;
  const [latest, ...older] = list.data;
  const busy = latest && (latest.status === "queued" || latest.status === "running");

  return (
    <Card className="space-y-4 p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <h2 className="font-semibold">Tailored resume</h2>
          {!latest && (
            <p className="mt-1 text-sm text-slate-600">
              Claude rewords, reorders and trims your resume's bullets for this job, using only what's in your resume
              and your <Link to="/profile" className="underline">facts</Link>. Every change is checked automatically and
              reviewed by a second AI, and your file keeps its own design. Uses about $0.60 of AI credit
              {match.has_analysis ? "" : ", plus about $0.20 for the job's full analysis, which comes first"}.
            </p>
          )}
        </div>
        {!busy && (
          <Button variant={latest ? "secondary" : "primary"} disabled={tailor.isPending} onClick={() => tailor.mutate(false)}
                  className="shrink-0">
            {latest ? "Tailor again" : "Tailor my resume"}
          </Button>
        )}
      </div>
      <ErrorNote>{(tailor.error ?? remove.error)?.message}</ErrorNote>

      {latest && <Latest t={latest} onAnyway={() => tailor.mutate(true)} onDelete={() => remove.mutate(latest.id)}
                         pending={tailor.isPending || remove.isPending} />}

      {older.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer text-slate-600">Earlier versions ({older.length})</summary>
          <ul className="mt-2 divide-y divide-slate-100">
            {older.map((t) => (
              <li key={t.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                <span className="text-slate-500">{ago(t.requested_at)}</span>
                <span>{t.status === "done" ? "Tailored" : t.status === "skipped" ? "Not tailored" : "Failed"}</span>
                <Downloads t={t} small />
                <button onClick={() => remove.mutate(t.id)} className="text-red-700 hover:underline" aria-label="Delete this version">Delete</button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </Card>
  );
}

function Latest({ t, onAnyway, onDelete, pending }: { t: Tailoring; onAnyway: () => void; onDelete: () => void; pending: boolean }) {
  if (t.status === "queued" || t.status === "running") {
    const why = {
      analysis: "Doing the job's full analysis first…",
      limit: "Paused: you've used this month's AI credit.",
      site_limit: "Paused: the site has reached today's AI limit. It continues tomorrow.",
      off: "Paused: AI is turned off on this site for now.",
    };
    const message = t.status === "running" ? "Tailoring your resume… this takes a minute or two."
      : t.waiting_for ? why[t.waiting_for] : "Waiting for its turn…";
    return <p className={`text-sm ${t.waiting_for && t.waiting_for !== "analysis" ? "text-amber-800" : "animate-pulse text-slate-600"}`}
              role="status">{message}</p>;
  }
  if (t.status === "failed") {
    return <p className="text-sm text-red-700">{t.error ?? "Tailoring failed."}</p>;
  }
  const r = t.report!;
  if (t.status === "skipped") {
    return (
      <div className="space-y-2 text-sm">
        <p><b>Not tailored.</b> {r.result.decision_reason}</p>
        <p className="text-slate-600">
          If you want to apply anyway, Claude can still tailor it truthfully, without hiding the gap.
        </p>
        <Button variant="secondary" disabled={pending} onClick={onAnyway}>Tailor anyway</Button>
      </div>
    );
  }

  const edits = r.applied_edits ?? [];
  return (
    <div className="space-y-4 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium text-emerald-800">
          Ready{t.pages ? `: ${t.pages} page${t.pages === 1 ? "" : "s"}` : ""}, {edits.length} change{edits.length === 1 ? "" : "s"}
        </span>
        {t.test_only && <span className="rounded bg-violet-50 px-1.5 py-0.5 text-xs font-medium text-violet-800">Test: made without AI</span>}
        <span className="text-slate-500">{ago(t.finished_at)}</span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Downloads t={t} />
        <Button variant="ghost" disabled={pending} onClick={onDelete}>Delete</Button>
      </div>
      {t.error && <p className="text-amber-800">{t.error}</p>}
      <p className="text-slate-600">
        Read it before you send it: you know your experience best. Changes are in your own file, so you can edit it further.
      </p>

      {edits.length > 0 && (
        <section>
          <h3 className="mb-2 font-medium">What changed</h3>
          <ol className="space-y-3">
            {edits.map((e, i) => <Change key={i} e={e} original={r.originals?.[e.target_id] ?? ""} />)}
          </ol>
        </section>
      )}
      {r.result.strategy.length > 0 && <Bullets title="Why these changes" items={r.result.strategy} />}
      {r.audit && (
        <section>
          <h3 className="mb-1 font-medium">Independent review</h3>
          <p className="text-slate-700">{r.audit.overall_verdict}</p>
          {(r.audit_actions ?? []).length > 0 && (
            <ul className="mt-1 list-disc space-y-0.5 pl-5 text-slate-600">{r.audit_actions!.map((a, i) => <li key={i}>{a}</li>)}</ul>
          )}
        </section>
      )}
      {r.result.questions.length > 0 && (
        <section className="rounded-lg border border-blue-100 bg-blue-50 p-3">
          <h3 className="mb-1 font-medium text-blue-900">Questions for you</h3>
          <p className="mb-2 text-blue-900">
            If the answer is yes, add it to your <Link to="/profile" className="underline">facts</Link> and tailor again.
            Claude only uses what you've confirmed.
          </p>
          <ul className="list-disc space-y-1 pl-5 text-blue-950">
            {r.result.questions.map((q, i) => <li key={i}>{q.question} <span className="text-blue-800">({q.why_it_matters})</span></li>)}
          </ul>
        </section>
      )}
      {r.result.remaining_gaps.length > 0 && <Bullets title="Gaps tailoring can't fix" items={r.result.remaining_gaps} />}
    </div>
  );
}

function Change({ e, original }: { e: TailoringEdit; original: string }) {
  let body;
  if (e.op === "rewrite") {
    body = (
      <>
        <p className="text-slate-500 line-through decoration-slate-300">{original}</p>
        <p className="text-slate-900">{e.new_text}</p>
      </>
    );
  } else if (e.op === "add") {
    body = <p className="text-slate-900"><span className="font-medium text-emerald-800">Added: </span>{e.new_text}</p>;
  } else if (e.op === "remove") {
    body = <p className="text-slate-500"><span className="font-medium text-red-800">Removed: </span>{original}</p>;
  } else {
    body = <p className="text-slate-900"><span className="font-medium text-blue-800">Moved {e.position === "before" ? "up" : "down"}: </span>{original}</p>;
  }
  return (
    <li className="rounded-lg border border-slate-200 p-3">
      {body}
      <p className="mt-1 text-xs text-slate-500">{e.reason}</p>
    </li>
  );
}

function Bullets({ title, items }: { title: string; items: string[] }) {
  return (
    <section>
      <h3 className="mb-1 font-medium">{title}</h3>
      <ul className="list-disc space-y-0.5 pl-5 text-slate-700">{items.map((s, i) => <li key={i}>{s}</li>)}</ul>
    </section>
  );
}

export function Downloads({ t, small = false }: { t: Tailoring; small?: boolean }) {
  const style = small ? "text-blue-700 hover:underline"
    : "inline-flex items-center rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-800 hover:bg-slate-100";
  return (
    <>
      {t.has_file && (
        <a href={api.tailoringFileUrl(t.id, "file")} download className={style}>
          {FORMAT[t.format].name} ({FORMAT[t.format].ext})
        </a>
      )}
      {t.has_pdf && <a href={api.tailoringFileUrl(t.id, "pdf")} download className={style}>PDF</a>}
    </>
  );
}
