// Log in or create an account. One form, two modes.
import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router";

import { api, ApiError } from "../api";
import { useMe, useResetSession } from "../auth";
import { Button, Card, ErrorNote, TextField } from "../components/ui";

export default function LoginPage() {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const { data: user } = useMe();
  const reset = useResetSession();
  const navigate = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from ?? "/jobs";

  if (user) return <Navigate to={from} replace />; // already logged in

  async function submit(e: FormEvent) {
    e.preventDefault(); // stop the browser's own page reload; we send the form ourselves
    setError("");
    setBusy(true);
    try {
      await (mode === "login" ? api.login(email, password) : api.signup(email, password));
      await reset();
      navigate(from, { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Can't reach the server. Is it running?");
    } finally {
      setBusy(false);
    }
  }

  const signup = mode === "signup";
  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 text-center">
          <img src="/favicon.svg" alt="" className="mx-auto mb-3 h-11 w-11" />
          <h1 className="text-2xl font-semibold">{signup ? "Create your account" : "Welcome back"}</h1>
          <p className="mt-1 text-sm text-slate-500">Data and health-tech jobs, checked for fit.</p>
        </div>
        <Card className="p-6">
          <form onSubmit={submit} className="space-y-4">
            <TextField label="Email" type="email" autoComplete="email" required value={email}
                       onChange={(e) => setEmail(e.target.value)} />
            <TextField label="Password" type="password" required value={password}
                       autoComplete={signup ? "new-password" : "current-password"}
                       minLength={signup ? 10 : undefined} maxLength={128}
                       hint={signup ? "At least 10 characters. A short phrase works well." : undefined}
                       onChange={(e) => setPassword(e.target.value)} />
            <ErrorNote>{error}</ErrorNote>
            <Button type="submit" disabled={busy} className="w-full">
              {busy ? "Please wait…" : signup ? "Create account" : "Log in"}
            </Button>
          </form>
        </Card>
        <p className="mt-4 text-center text-sm text-slate-600">
          {signup ? "Already have an account?" : "New here?"}{" "}
          <button type="button" className="font-medium text-blue-700 hover:underline"
                  onClick={() => { setMode(signup ? "login" : "signup"); setError(""); }}>
            {signup ? "Log in" : "Create an account"}
          </button>
        </p>
        <p className="mt-2 text-center text-xs text-slate-500">
          {signup && "By creating an account you agree to how we handle your data. "}
          <Link to="/privacy" className="text-blue-700 hover:underline">Privacy</Link>
        </p>
      </div>
    </div>
  );
}
