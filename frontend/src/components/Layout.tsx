// The frame around every logged-in page: top bar with navigation, then the page itself (<Outlet />).
import { NavLink, Outlet, useNavigate } from "react-router";

import { api } from "../api";
import { useMe, useResetSession } from "../auth";
import { Button } from "./ui";

const tab = ({ isActive }: { isActive: boolean }) =>
  `rounded-lg px-2.5 py-1.5 text-sm font-medium sm:px-3 ${isActive ? "bg-blue-50 text-blue-800" : "text-slate-600 hover:text-slate-900"}`;

export default function Layout() {
  const { data: user } = useMe();
  const reset = useResetSession();
  const navigate = useNavigate();

  async function logout() {
    await api.logout();
    await reset();
    navigate("/login");
  }

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-10 border-b border-slate-200 bg-white/90 backdrop-blur">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
          <NavLink to="/jobs" className="flex items-center gap-2 font-semibold text-slate-900">
            <img src="/favicon.svg" alt="" className="h-7 w-7" />
            JobAgents
          </NavLink>
          {/* On phones the tabs drop to their own row below the logo and "Log out"; on wider screens they sit in between. */}
          <nav className="order-last -mx-2.5 flex w-full gap-0.5 sm:order-none sm:mx-0 sm:w-auto sm:gap-1">
            <NavLink to="/jobs" className={tab}>Jobs</NavLink>
            <NavLink to="/matches" className={tab}>Matches</NavLink>
            <NavLink to="/profile" className={tab}>Profile</NavLink>
            <NavLink to="/account" className={tab}>Account</NavLink>
          </nav>
          <div className="ml-auto flex items-center gap-3">
            <span className="hidden text-sm text-slate-500 sm:inline">{user?.email}</span>
            <Button variant="secondary" onClick={logout}>Log out</Button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-5xl px-4 py-6">
        <Outlet />
      </main>
      <footer className="mx-auto max-w-5xl px-4 pb-8 text-xs text-slate-500">
        <NavLink to="/privacy" className="hover:text-slate-800 hover:underline">Privacy</NavLink>
      </footer>
    </div>
  );
}
