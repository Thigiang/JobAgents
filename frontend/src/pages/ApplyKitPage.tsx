// The apply kit: everything needed to apply to one job, in the order you'll need it. You open the employer's
// form and submit it yourself; this page only gives you what to paste and attach. Everything the AI wrote and
// everything from the posting is shown as plain text (React never treats it as HTML).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useParams } from "react-router";

import { api, type ApplyKit, type Draft } from "../api";
import { Downloads } from "../components/TailorPanel";
import { Button, Card, ErrorNote, ago } from "../components/ui";

const LABELS: [keyof ApplyKit["applicant"], string][] = [
  ["first_name", "First name"], ["last_name", "Last name"], ["email", "Email"], ["phone", "Phone"],
  ["location", "Location"], ["linkedin", "LinkedIn"], ["github", "GitHub"], ["website", "Website"],
];

/** Only real web addresses become links (never "javascript:" or similar). */
const safeUrl = (url: string) => (/^https?:\/\//i.test(url) ? url : null);

export default function ApplyKitPage() {
  const matchId = Number(useParams().matchId);
  const kit = useQuery({
    queryKey: ["kit", matchId],
    queryFn: () => api.kit(matchId),
    refetchInterval: (q) => (q.state.data?.drafts.some((d) => d.status === "queued" || d.status === "running") ? 5000 : false),
  });
  if (kit.isPending) return <p className="text-slate-500">Loading…</p>;
  if (kit.isError) return <ErrorNote>{(kit.error as Error).message}. <Link to="/matches" className="underline">Back to matches</Link></ErrorNote>;
  const k = kit.data;
  const url = safeUrl(k.apply_url);

  return (
    <div className="max-w-3xl space-y-4">
      <Link to={`/jobs/${encodeURIComponent(k.job.id)}`} className="text-sm text-blue-700 hover:underline">← Back to the job</Link>
      <div>
        <h1 className="text-2xl font-semibold">Apply kit</h1>
        <p className="text-slate-600">{k.job.title} · {k.job.company}</p>
        <p className="mt-1 text-sm text-slate-500">Everything to apply, in order. You fill in and submit the employer's form yourself.</p>
      </div>

      <Step n={1} title="Open the application form">
        {url ? (
          <a href={url} target="_blank" rel="noopener noreferrer"
             className="inline-flex items-center rounded-lg bg-blue-700 px-3.5 py-2 text-sm font-medium text-white hover:bg-blue-800">
            Open {k.job.company}'s form ↗
          </a>
        ) : <p className="text-sm text-slate-600">This job has no link. Find it on the employer's careers page.</p>}
        {k.job.closed_at && <p className="mt-2 text-sm text-amber-800">This posting looks closed: it was missing at the last check.</p>}
      </Step>

      <Step n={2} title="Attach your resume">
        {k.tailoring ? (
          <div className="space-y-2 text-sm">
            <p>Your resume tailored for this job{k.tailoring.test_only ? " (a test version, made without AI)" : ""}, {ago(k.tailoring.finished_at)}.
              Most forms take a PDF.</p>
            <div className="flex flex-wrap gap-2"><Downloads t={k.tailoring} /></div>
          </div>
        ) : k.resume ? (
          <div className="space-y-2 text-sm">
            <p>Not tailored for this job yet. <Link to={`/jobs/${encodeURIComponent(k.job.id)}`} className="underline">Tailor it on the job page</Link>,
              or send your current resume:</p>
            <a href={api.resumeFileUrl(k.resume.id)} download className="text-blue-700 hover:underline">{k.resume.filename}</a>
          </div>
        ) : <p className="text-sm"><Link to="/profile" className="underline">Upload a resume</Link> first.</p>}
      </Step>

      <Step n={3} title="Paste your details">
        <CopyList rows={LABELS.map(([key, label]) => [label, k.applicant[key] as string])}
                  empty={<>No details saved yet. <Link to="/profile" className="underline">Add them on your Profile</Link>.</>} />
        {k.applicant.answers.length > 0 && (
          <>
            <h3 className="mt-4 mb-1 text-sm font-medium text-slate-700">Standard answers</h3>
            <CopyList rows={k.applicant.answers.map((a) => [a.question, a.answer])} empty={null} />
          </>
        )}
        <p className="mt-3 text-sm"><Link to="/profile" className="text-blue-700 hover:underline">Edit details on your Profile</Link></p>
      </Step>

      <Step n={4} title="Written answers (optional)">
        <Drafts kit={k} />
      </Step>

      <Step n={5} title="Submit on their site">
        <Applied kit={k} />
      </Step>
    </div>
  );
}

function Step({ n, title, children }: { n: number; title: string; children: ReactNode }) {
  return (
    <Card className="p-5">
      <h2 className="mb-3 flex items-center gap-2 font-semibold">
        <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-blue-700 text-xs text-white">{n}</span>
        {title}
      </h2>
      {children}
    </Card>
  );
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch { /* the browser refused; the text is on screen to select by hand */ }
  };
  return (
    <button type="button" onClick={copy} aria-label={`Copy ${label}`}
            className="shrink-0 rounded-md border border-slate-300 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100">
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

function CopyList({ rows, empty }: { rows: [string, string][]; empty: ReactNode }) {
  const filled = rows.filter(([, v]) => v);
  if (!filled.length) return <p className="text-sm text-slate-600">{empty}</p>;
  return (
    <dl className="divide-y divide-slate-100 text-sm">
      {filled.map(([label, value]) => (
        <div key={label} className="flex items-center gap-3 py-1.5">
          <dt className="w-24 shrink-0 text-slate-500 sm:w-48">{label}</dt>
          <dd className="min-w-0 flex-1 break-all sm:break-words">{value}</dd>
          <CopyButton text={value} label={label} />
        </div>
      ))}
    </dl>
  );
}

// ---------------------------------------------------------------- AI drafts

function Drafts({ kit }: { kit: ApplyKit }) {
  const client = useQueryClient();
  const [question, setQuestion] = useState("");
  const [words, setWords] = useState(150);
  const refresh = () => {
    client.invalidateQueries({ queryKey: ["kit", kit.match_id] });
    client.invalidateQueries({ queryKey: ["scoring-status"] });
  };
  const ask = useMutation({
    mutationFn: (v: { kind: Draft["kind"]; question?: string; words?: number }) =>
      api.requestDraft(kit.match_id, v.kind, v.question, v.words),
    onSuccess: (_, v) => { if (v.kind === "question") setQuestion(""); refresh(); },
  });
  const remove = useMutation({ mutationFn: api.deleteDraft, onSuccess: refresh });
  const submit = (e: FormEvent) => { e.preventDefault(); ask.mutate({ kind: "question", question, words }); };

  if (kit.ai_mode === "off") return <p className="text-sm text-slate-600">AI drafts are turned off on this site for now.</p>;
  return (
    <div className="space-y-4 text-sm">
      <p className="text-slate-600">
        Claude drafts from your resume and <Link to="/profile" className="underline">facts</Link> only, then a second AI reviews it.
        Where only you know the answer (like why this company), it leaves a <mark className="rounded bg-amber-100 px-1">[highlighted gap]</mark> for
        you to fill. About $0.30 of AI credit each.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" disabled={ask.isPending} onClick={() => ask.mutate({ kind: "cover_letter" })}>Draft a cover letter</Button>
      </div>
      <form onSubmit={submit} className="space-y-2 rounded-lg border border-slate-200 p-3">
        <label className="block">
          <span className="mb-1 block font-medium text-slate-700">Or answer a question from the form</span>
          <textarea rows={2} value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={2000}
                    placeholder="Paste the question, e.g. “Why are you interested in this role?”"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 shadow-sm" />
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-slate-600">Up to
            <select value={words} onChange={(e) => setWords(Number(e.target.value))}
                    className="mx-1 rounded-md border border-slate-300 px-1.5 py-1">
              {[75, 150, 250, 400].map((w) => <option key={w} value={w}>{w}</option>)}
            </select>
            words
          </label>
          <Button type="submit" variant="secondary" disabled={ask.isPending || question.trim().length < 5}>Draft an answer</Button>
        </div>
      </form>
      <ErrorNote>{(ask.error ?? remove.error)?.message}</ErrorNote>
      {kit.drafts.map((d) => <DraftCard key={d.id} d={d} onDelete={() => remove.mutate(d.id)} />)}
    </div>
  );
}

function DraftCard({ d, onDelete }: { d: Draft; onDelete: () => void }) {
  const title = d.kind === "cover_letter" ? "Cover letter" : d.question;
  let body;
  if (d.status === "queued" || d.status === "running") {
    const paused = { limit: "Paused: you've used this month's AI credit.", site_limit: "Paused: the site has reached today's AI limit.",
                     off: "Paused: AI is turned off on this site for now." };
    body = <p className={d.waiting_for ? "text-amber-800" : "animate-pulse text-slate-500"} role="status">
      {d.waiting_for ? paused[d.waiting_for] : d.status === "running" ? "Writing and checking…" : "Waiting for its turn…"}</p>;
  } else if (d.status === "failed") {
    body = <p className="text-red-700">{d.error}</p>;
  } else {
    const r = d.report!;
    body = (
      <div className="space-y-2">
        <div className="whitespace-pre-line rounded-md bg-slate-50 p-3 leading-relaxed text-slate-900"><WithGaps text={d.text ?? ""} /></div>
        <div className="flex flex-wrap items-center gap-2">
          <CopyButton text={d.text ?? ""} label="draft" />
          <span className="text-xs text-slate-500">{r.words} words</span>
          {d.test_only && <span className="rounded bg-violet-50 px-1.5 py-0.5 text-xs font-medium text-violet-800">Test: made without AI</span>}
        </div>
        {r.placeholders.length > 0 && (
          <div className="text-amber-900">
            <b>Fill in before sending:</b>
            <ul className="list-disc pl-5">{r.placeholders.map((p, i) => <li key={i}>{p.placeholder}{p.what_to_write && `: ${p.what_to_write}`}</li>)}</ul>
          </div>
        )}
        {r.review.action !== "revised" && r.review.findings.some((f) => f.severity !== "LOW") && (
          <div className="text-red-800">
            <b>The reviewer flagged (not fixed automatically):</b>
            <ul className="list-disc pl-5">
              {r.review.findings.filter((f) => f.severity !== "LOW").map((f, i) => <li key={i}>{f.issue}</li>)}
            </ul>
          </div>
        )}
        {r.unresolved.length > 0 && (
          <p className="text-red-800"><b>Check this:</b> {r.unresolved.join("; ")}.</p>
        )}
        <details>
          <summary className="cursor-pointer text-slate-600">Review and sources</summary>
          <div className="mt-2 space-y-2 text-slate-700">
            <p><b>Independent review:</b> {r.review.verdict}{r.review.action === "revised" && " Its corrections were applied."}</p>
            {r.review.findings.length > 0 && <ul className="list-disc pl-5">{r.review.findings.map((f, i) => <li key={i}>[{f.severity}] {f.issue}</li>)}</ul>}
            {r.claims.length > 0 && (
              <>
                <b>Where each statement comes from:</b>
                <ul className="list-disc pl-5">{r.claims.map((c, i) => <li key={i}>{c.claim} <span className="text-slate-500">({c.evidence})</span></li>)}</ul>
              </>
            )}
            {r.limitations.length > 0 && <ul className="list-disc pl-5 text-slate-500">{r.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul>}
          </div>
        </details>
      </div>
    );
  }
  return (
    <div className="rounded-lg border border-slate-200 p-3">
      <div className="mb-2 flex items-start justify-between gap-3">
        <h3 className="min-w-0 font-medium">{title}</h3>
        {d.status !== "running" && (
          <button onClick={onDelete} className="shrink-0 text-xs text-red-700 hover:underline" aria-label={`Delete draft: ${title}`}>Delete</button>
        )}
      </div>
      {body}
    </div>
  );
}

/** The draft with its [placeholders] highlighted. Split into plain text pieces, never HTML. */
function WithGaps({ text }: { text: string }) {
  return <>{text.split(/(\[[^\]\n]+\])/).map((part, i) =>
    /^\[[^\]\n]+\]$/.test(part) ? <mark key={i} className="rounded bg-amber-100 px-0.5">{part}</mark> : part)}</>;
}

// ---------------------------------------------------------------- applied

function Applied({ kit }: { kit: ApplyKit }) {
  const client = useQueryClient();
  const set = useMutation({
    mutationFn: (applied: boolean) => api.setStatus(kit.match_id, applied ? "applied" : "approved"),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["kit", kit.match_id] });
      client.invalidateQueries({ queryKey: ["matches"] });
    },
  });
  if (kit.status === "applied") {
    return (
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="font-medium text-emerald-800">✓ You applied {ago(kit.applied_at)}.</span>
        <Button variant="ghost" disabled={set.isPending} onClick={() => set.mutate(false)}>Undo</Button>
      </div>
    );
  }
  return (
    <div className="space-y-2 text-sm">
      <p className="text-slate-600">Check the whole form, then press their Submit button yourself. Afterwards, mark it here so it moves to your Applied list.</p>
      <Button disabled={set.isPending} onClick={() => set.mutate(true)}>I've applied</Button>
      <ErrorNote>{set.error?.message}</ErrorNote>
    </div>
  );
}
