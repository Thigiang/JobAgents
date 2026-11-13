// Account settings: change password, and delete the account (asks for the password and a typed confirmation).
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router";

import { api, ApiError } from "../api";
import { useMe, useResetSession } from "../auth";
import PlanSection from "../components/PlanSection";
import { Button, Card, ErrorNote, TextField } from "../components/ui";

const message = (e: unknown) => (e instanceof ApiError ? e.message : "Can't reach the server. Is it running?");

export default function AccountPage() {
  const { data: user } = useMe();
  return (
    <div className="max-w-xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Account</h1>
        <p className="text-sm text-slate-500">
          {user?.email} · {user?.plan === "paid" ? "Pro plan" : "Free plan"} · member since{" "}
          {user && new Date(user.created_at).toLocaleDateString(undefined, { month: "long", year: "numeric" })}
        </p>
      </div>
      <PlanSection />
      <ChangePassword />
      <DeleteAccount />
    </div>
  );
}

function ChangePassword() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setDone(false);
    try {
      await api.changePassword(current, next);
      setDone(true);
      setCurrent("");
      setNext("");
    } catch (err) {
      setError(message(err));
    }
  }

  return (
    <Card className="p-6">
      <h2 className="font-semibold">Change password</h2>
      <p className="mb-4 text-sm text-slate-500">You stay logged in here; every other browser is logged out.</p>
      <form onSubmit={submit} className="space-y-4">
        <TextField label="Current password" type="password" autoComplete="current-password" required
                   value={current} onChange={(e) => setCurrent(e.target.value)} />
        <TextField label="New password" type="password" autoComplete="new-password" required minLength={10} maxLength={128}
                   hint="At least 10 characters." value={next} onChange={(e) => setNext(e.target.value)} />
        <ErrorNote>{error}</ErrorNote>
        {done && <p role="status" className="text-sm text-emerald-700">Password changed.</p>}
        <Button type="submit">Change password</Button>
      </form>
    </Card>
  );
}

function DeleteAccount() {
  const { data: user } = useMe();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const reset = useResetSession();
  const navigate = useNavigate();

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      await api.deleteAccount(password);
      await reset();
      navigate("/login", { replace: true });
    } catch (err) {
      setError(message(err));
    }
  }

  return (
    <Card className="border-red-200 p-6">
      <h2 className="font-semibold text-red-800">Delete account</h2>
      <p className="mb-4 text-sm text-slate-600">
        Permanently deletes your account, saved jobs and resumes. This can't be undone.
        {user?.plan === "paid" && " Your Pro subscription is cancelled first, so you aren't charged again."}
      </p>
      <form onSubmit={submit} className="space-y-4">
        <TextField label="Password" type="password" autoComplete="current-password" required
                   value={password} onChange={(e) => setPassword(e.target.value)} />
        <TextField label='Type "delete" to confirm' required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        <ErrorNote>{error}</ErrorNote>
        <Button type="submit" variant="danger" disabled={confirm.trim().toLowerCase() !== "delete"}>Delete my account</Button>
      </form>
    </Card>
  );
}
