// "Save" on a job, or "Saved" if it's already in the user's list. Shared by the job list and job page.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api";
import { Button } from "./ui";

/** The user's saved jobs, loaded once and shared by every component that asks. */
export function useMatches() {
  return useQuery({ queryKey: ["matches"], queryFn: api.matches });
}

export default function SaveButton({ jobId }: { jobId: string }) {
  const client = useQueryClient();
  const { data: matches } = useMatches();
  const save = useMutation({
    mutationFn: () => api.saveJob(jobId),
    onSuccess: () => client.invalidateQueries({ queryKey: ["matches"] }), // reload the list so "Saved" shows
  });
  const saved = matches?.some((m) => m.job.id === jobId);

  if (saved) {
    return <span className="inline-flex items-center gap-1 whitespace-nowrap rounded-lg bg-emerald-50 px-3 py-2 text-sm font-medium text-emerald-800">✓ Saved</span>;
  }
  return (
    <Button variant="secondary" disabled={save.isPending || !matches} onClick={() => save.mutate()}>
      {save.isPending ? "Saving…" : "Save"}
    </Button>
  );
}
