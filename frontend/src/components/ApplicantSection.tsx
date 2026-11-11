// "Application details" on the Profile page: what you type into every application form, saved once and shown
// with copy buttons on each job's apply kit. Only you can see it; nothing is sent to employers by this site.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, type Applicant } from "../api";
import { Button, Card, ErrorNote, TextField } from "./ui";

const FIELDS: [keyof Applicant, string, string][] = [
  ["first_name", "First name", "given-name"], ["last_name", "Last name", "family-name"],
  ["email", "Email for applications", "email"], ["phone", "Phone", "tel"],
  ["location", "Location (city, state)", "address-level2"], ["linkedin", "LinkedIn", "url"],
  ["github", "GitHub", "url"], ["website", "Website or portfolio", "url"],
];

export default function ApplicantSection() {
  const applicant = useQuery({ queryKey: ["applicant"], queryFn: api.applicant });
  return (
    <Card className="space-y-4 p-6">
      <div>
        <h2 className="font-semibold">Application details</h2>
        <p className="text-sm text-slate-500">
          What you type into every application form. Each job's apply kit shows these with copy buttons, so you can
          paste them into the employer's form. Nothing is sent to employers by this site.
        </p>
      </div>
      {applicant.isError && <ErrorNote>{(applicant.error as Error).message}</ErrorNote>}
      {applicant.data && <ApplicantForm saved={applicant.data} />}
    </Card>
  );
}

function ApplicantForm({ saved }: { saved: Applicant }) {
  const client = useQueryClient();
  const [form, setForm] = useState<Applicant>(saved);
  const [justSaved, setJustSaved] = useState(false);
  const change = (f: Applicant) => { setForm(f); setJustSaved(false); };
  const save = useMutation({
    mutationFn: () => api.saveApplicant({ ...form, answers: form.answers.filter((a) => a.question.trim()) }),
    onSuccess: (data) => { client.setQueryData(["applicant"], data); setForm(data); setJustSaved(true); },
  });
  const submit = (e: FormEvent) => { e.preventDefault(); save.mutate(); };
  const setAnswer = (i: number, key: "question" | "answer", value: string) =>
    change({ ...form, answers: form.answers.map((a, j) => (j === i ? { ...a, [key]: value } : a)) });

  return (
    <form onSubmit={submit} className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2">
        {FIELDS.map(([key, label, auto]) => (
          <TextField key={key} label={label} autoComplete={auto} value={form[key] as string}
                     onChange={(e) => change({ ...form, [key]: e.target.value })} />
        ))}
      </div>

      <div>
        <h3 className="text-sm font-medium text-slate-700">Standard answers</h3>
        <p className="mb-2 text-sm text-slate-500">Questions most forms ask. Edit the questions too, or add your own.</p>
        <div className="space-y-2">
          {form.answers.map((a, i) => (
            <div key={i} className="flex flex-col gap-2 rounded-lg border border-slate-200 p-2 sm:flex-row sm:items-center">
              <input aria-label="Question" value={a.question} onChange={(e) => setAnswer(i, "question", e.target.value)}
                     className="min-w-0 flex-1 rounded-md border border-slate-300 px-2 py-1.5 text-sm" />
              <input aria-label={`Answer: ${a.question}`} value={a.answer} placeholder="Your answer"
                     onChange={(e) => setAnswer(i, "answer", e.target.value)}
                     className="min-w-0 flex-1 rounded-md border border-slate-300 px-2 py-1.5 text-sm" />
              <button type="button" onClick={() => change({ ...form, answers: form.answers.filter((_, j) => j !== i) })}
                      className="self-end text-sm text-red-700 hover:underline sm:self-auto" aria-label={`Remove ${a.question}`}>Remove</button>
            </div>
          ))}
        </div>
        <Button type="button" variant="ghost" className="mt-2"
                onClick={() => change({ ...form, answers: [...form.answers, { question: "", answer: "" }] })}>
          + Add a question
        </Button>
      </div>

      <ErrorNote>{save.error?.message}</ErrorNote>
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={save.isPending} className="shrink-0">Save details</Button>
        {justSaved && <span className="text-sm text-emerald-700">Saved.</span>}
      </div>
    </form>
  );
}
