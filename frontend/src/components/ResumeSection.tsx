// Upload resumes, choose which one is used, download or delete them, and see the text the AI will read.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { api, type Resume } from "../api";
import { Button, Card, ErrorNote, ago } from "./ui";

const MAX_RESUMES = 5;
const MAX_BYTES = 2 * 1024 * 1024;

export default function ResumeSection() {
  const client = useQueryClient();
  const resumes = useQuery({ queryKey: ["resumes"], queryFn: api.resumes });
  const [error, setError] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);
  const refresh = () => client.invalidateQueries({ queryKey: ["resumes"] });
  const onError = (e: Error) => setError(e.message);

  const upload = useMutation({ mutationFn: api.uploadResume, onSuccess: refresh, onError });
  const activate = useMutation({ mutationFn: api.activateResume, onSuccess: refresh, onError });
  const remove = useMutation({ mutationFn: api.deleteResume, onSuccess: refresh, onError });

  function pick(file: File | undefined) {
    setError("");
    if (fileInput.current) fileInput.current.value = ""; // lets the same file be picked again after a fix
    if (!file) return;
    // Quick checks here save a wasted upload; the server checks everything again, more thoroughly.
    if (file.size > MAX_BYTES) return setError("This file is over 2 MB. Resumes are usually under 200 KB; try removing images.");
    upload.mutate(file);
  }

  const list = resumes.data ?? [];
  const active = list.find((r) => r.is_active);
  return (
    <Card className="p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-semibold">Resume</h2>
          <p className="text-sm text-slate-500">
            Word (.docx) or LaTeX (.tex), up to 2 MB. PDFs aren't accepted, because tailoring edits your own file.
          </p>
        </div>
        <input ref={fileInput} type="file" accept=".docx,.tex" className="hidden" aria-label="Choose a resume file"
               onChange={(e) => pick(e.target.files?.[0])} />
        <Button onClick={() => fileInput.current?.click()} disabled={upload.isPending || list.length >= MAX_RESUMES}
                variant={list.length ? "secondary" : "primary"}>
          {upload.isPending ? "Uploading…" : list.length ? "Upload another" : "Upload resume"}
        </Button>
      </div>
      {list.length >= MAX_RESUMES && <p className="mt-2 text-xs text-slate-500">You can keep up to {MAX_RESUMES}. Delete one to upload another.</p>}

      <div className="mt-4 space-y-3">
        <ErrorNote>{error}</ErrorNote>
        {resumes.isPending && <p className="text-sm text-slate-500">Loading…</p>}
        {resumes.data && list.length === 0 && (
          <p className="rounded-lg border border-dashed border-slate-300 p-6 text-center text-sm text-slate-600">
            No resume yet. Scoring (coming next) compares each job against it.
          </p>
        )}
        <ul className="divide-y divide-slate-100">
          {list.map((r) => (
            <ResumeRow key={r.id} resume={r} busy={activate.isPending || remove.isPending}
                       onActivate={() => { setError(""); activate.mutate(r.id); }}
                       onDelete={() => { setError(""); remove.mutate(r.id); }} />
          ))}
        </ul>
        {active && <ResumeText id={active.id} />}
      </div>
    </Card>
  );
}

function ResumeRow({ resume, busy, onActivate, onDelete }:
  { resume: Resume; busy: boolean; onActivate: () => void; onDelete: () => void }) {
  const [confirming, setConfirming] = useState(false);
  return (
    <li className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="break-all font-medium">{resume.filename}</span>
          {resume.is_active && <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-xs font-medium text-emerald-800">In use</span>}
        </div>
        <p className="text-xs text-slate-500">
          {resume.format === "docx" ? "Word" : "LaTeX"} · {Math.max(1, Math.round(resume.size_bytes / 1024))} KB · uploaded {ago(resume.uploaded_at)}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-1">
        {confirming ? (
          <>
            <span className="text-sm text-red-800">Delete this file?</span>
            <Button variant="danger" disabled={busy} onClick={onDelete}>Delete</Button>
            <Button variant="ghost" onClick={() => setConfirming(false)}>Cancel</Button>
          </>
        ) : (
          <>
            {!resume.is_active && <Button variant="secondary" disabled={busy} onClick={onActivate}>Use this one</Button>}
            {/* A plain link: the browser downloads the file, with the login cookie. */}
            <a href={api.resumeFileUrl(resume.id)} download
               className="rounded-lg px-3.5 py-2 text-sm font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-900">Download</a>
            <Button variant="ghost" onClick={() => setConfirming(true)} aria-label={`Delete ${resume.filename}`}>Delete</Button>
          </>
        )}
      </div>
    </li>
  );
}

/** The text read from the file, shown as plain text, so the user can check nothing important went missing. */
function ResumeText({ id }: { id: number }) {
  const detail = useQuery({ queryKey: ["resume", id], queryFn: () => api.resume(id) });
  return (
    <details className="rounded-lg border border-slate-200 bg-slate-50">
      <summary className="cursor-pointer px-3 py-2 text-sm font-medium text-slate-700">
        What the AI will read from your resume
      </summary>
      <div className="border-t border-slate-200 px-3 py-2">
        <p className="mb-2 text-xs text-slate-500">
          This is the text we found in the file in use. If something important is missing (often text inside
          images or text boxes), move it into normal text and upload again.
        </p>
        {detail.isPending && <p className="text-sm text-slate-500">Loading…</p>}
        {detail.data && <pre className="max-h-96 overflow-auto font-sans text-sm leading-relaxed whitespace-pre-wrap text-slate-800">{detail.data.text}</pre>}
      </div>
    </details>
  );
}
