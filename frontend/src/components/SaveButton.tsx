// "Save" on a job, or "✓ Saved" once it's saved. Shared by the job list and the job page.
// A job can already be in the list without being saved (picked by the filters, or skipped): then Save
// just changes its status to saved.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api";
import { Button } from "./ui";

/** The user's matches, loaded once and shared by every component that asks. While any score is still
 *  being worked on, it checks again every 5 seconds so new scores appear on their own. */
export function useMatches() {
  return useQuery({
    queryKey: ["matches"],
    queryFn: api.matches,
    refetchInterval: (query) => (query.state.data?.some((m) => m.scoring === "waiting") ? 5000 : false),
  });
}

export default function SaveButton({ jobId }: { jobId: string }) {
  const client = useQueryClient();
  const { data: matches } = useMatches();
  const match = matches?.find((m) => m.job.id === jobId);
  const save = useMutation({
    mutationFn: () => (match ? api.setStatus(match.id, "approved") : api.saveJob(jobId)),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["matches"] }); // reload the list so "Saved" shows
      client.invalidateQueries({ queryKey: ["scoring-status"] });
    },
  });

  if (match && (match.status === "approved" || match.status === "applied")) {
    return (
      <span className="inline-flex items-center gap-1 whitespace-nowrap rounded-lg bg-emerald-50 px-3 py-2 text-sm font-medium text-emerald-800">
        ✓ {match.status === "applied" ? "Applied" : "Saved"}
      </span>
    );
  }
  return (
    <Button variant="secondary" disabled={save.isPending || !matches} onClick={() => save.mutate()}>
      {save.isPending ? "Saving…" : "Save"}
    </Button>
  );
}
