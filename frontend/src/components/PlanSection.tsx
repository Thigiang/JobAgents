// "Your plan" on the Account page: Free or Pro, the AI credit each includes, and the buttons that go to Stripe.
// Payment happens entirely on Stripe's own pages; this site never sees card numbers.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useSearchParams } from "react-router";

import { api } from "../api";
import { Button, Card, ErrorNote } from "./ui";

const money = (n: number) => `$${n.toFixed(n % 1 ? 2 : 0)}`;
const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString(undefined, { month: "long", day: "numeric" }) : "");

/** Only Stripe's own pages are followed, never any other address. */
const isStripe = (url: string) => /^https:\/\/(checkout|billing)\.stripe\.com\//.test(url);

export default function PlanSection() {
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const returned = params.get("billing");   // "success" or "cancelled", when coming back from Stripe
  const billing = useQuery({
    queryKey: ["billing"],
    queryFn: api.billing,
    // Stripe tells our server about the payment a few seconds after the user is back: keep checking until then.
    refetchInterval: (q) => (returned === "success" && q.state.data?.plan !== "paid" ? 2000 : false),
  });
  useEffect(() => {
    if (billing.data?.plan === "paid" && returned === "success") {
      client.invalidateQueries({ queryKey: ["me"] });
      client.invalidateQueries({ queryKey: ["scoring-status"] });
    }
  }, [billing.data?.plan, returned, client]);
  const go = useMutation({
    mutationFn: (to: "checkout" | "portal") => (to === "checkout" ? api.checkout() : api.billingPortal()),
    onSuccess: ({ url }) => { if (isStripe(url)) window.location.assign(url); },
  });

  const b = billing.data;
  if (!b) return billing.isError ? <ErrorNote>{(billing.error as Error).message}</ErrorNote> : null;
  const pro = b.plan === "paid";
  // The beta: everything is free, so there's no plan to choose. Just say what each person gets.
  if (!b.payments_enabled && !pro) {
    return (
      <Card className="space-y-2 p-6">
        <h2 className="font-semibold">Your plan: Free beta</h2>
        <p className="text-sm text-slate-700">
          Everything is free while the site is in beta. You get {money(b.free_credit_usd)} of AI credit every month, which
          resets on the 1st.
        </p>
        <p className="text-xs text-slate-500">
          AI credit pays for scoring (about $0.04 a job), full analyses (about $0.20), tailored resumes (about $0.45) and
          written answers (about $0.30). Job search, filters, saved jobs and apply kits don't use credit.
        </p>
      </Card>
    );
  }
  return (
    <Card className="space-y-4 p-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold">Your plan: {pro ? "Pro" : "Free"}</h2>
        {pro && b.renews_at && (
          <span className="text-sm text-slate-500">
            {b.cancel_at_period_end ? `Cancelled: Pro until ${day(b.renews_at)}` : `Renews ${day(b.renews_at)}`}
          </span>
        )}
      </div>
      {returned === "success" && !pro && <p className="animate-pulse text-sm text-slate-600" role="status">Payment received by Stripe, updating your plan…</p>}
      {returned === "success" && pro && <p className="text-sm text-emerald-700">Welcome to Pro! Your AI credit is now {money(b.pro_credit_usd)} a month.</p>}
      {returned === "cancelled" && <p className="text-sm text-slate-600">No payment was made.</p>}
      {b.status === "past_due" && (
        <p className="text-sm text-amber-800">Your last payment didn't go through. Stripe will try again; update your card to keep Pro.</p>
      )}

      <div className="grid gap-3 sm:grid-cols-2">
        <Tier name="Free" price="$0" current={!pro}
              points={[`${money(b.free_credit_usd)} of AI credit every month`, "Job search, filters, saved jobs, apply kits"]} />
        <Tier name="Pro" price={b.pro_price} current={pro}
              points={[`${money(b.pro_credit_usd)} of AI credit every month`, "About 300 job scores, or 30 tailored resumes",
                       "Cancel anytime"]} />
      </div>
      <p className="text-xs text-slate-500">
        AI credit pays for scoring (about $0.04 a job), full analyses (about $0.20), tailored resumes (about $0.45) and
        written answers (about $0.30). It resets on the 1st of each month.
      </p>

      <ErrorNote>{go.error?.message}</ErrorNote>
      {!b.payments_enabled ? (
        <p className="text-sm text-slate-600">Upgrading isn't available yet.</p>
      ) : (
        <div className="flex flex-wrap gap-2">
          {!pro && <Button disabled={go.isPending} onClick={() => go.mutate("checkout")}>Upgrade to Pro</Button>}
          {b.can_manage && (
            <Button variant="secondary" disabled={go.isPending} onClick={() => go.mutate("portal")}>
              {pro ? "Manage subscription" : "Billing history"}
            </Button>
          )}
        </div>
      )}
      {returned && <button className="text-xs text-slate-500 underline" onClick={() => setParams({})}>Dismiss</button>}
    </Card>
  );
}

function Tier({ name, price, points, current }: { name: string; price: string; points: string[]; current: boolean }) {
  return (
    <div className={`rounded-lg border p-4 ${current ? "border-blue-600 bg-blue-50/50" : "border-slate-200"}`}>
      <div className="flex items-baseline justify-between">
        <h3 className="font-semibold">{name}</h3>
        <span className="text-sm font-medium">{price}</span>
      </div>
      <ul className="mt-2 list-disc space-y-0.5 pl-5 text-sm text-slate-700">{points.map((p) => <li key={p}>{p}</li>)}</ul>
      {current && <p className="mt-2 text-xs font-medium text-blue-800">Your plan</p>}
    </div>
  );
}
