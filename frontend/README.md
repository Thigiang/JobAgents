# Frontend (React)

The part of the website that runs in the user's browser. It gets all its data from the backend (`../backend`)
through `/api/...` requests. Built in Stage 3; profile and resumes added in Stage 4; matches and AI scores in Stage 5.

Tools: React 19, React Router 7 (pages), TanStack Query 5 (loading and caching data), Tailwind CSS 4 (styling),
Vite 7 (dev server and build), TypeScript.

## Run it

The backend and database must be running first (see `../backend/README.md`). Then, from this folder:

```bash
npm install        # once, or after package.json changes
npm run dev        # http://localhost:5173, reloads as you edit
```

In the Claude app you can instead start the "backend" and "frontend" entries in `.claude/launch.json`.

Other commands:

```bash
npm run typecheck  # check types only
npm run build      # type check + production files in dist/
```

The dev server forwards `/api` to the backend at http://127.0.0.1:8000 (change with `BACKEND_URL`), so the browser
sees one address and the login cookie just works.

Note: macOS must allow `node` to read the Documents folder (System Settings → Privacy & Security → Files and
Folders), or the dev server hangs while preparing its files.

## Files

| File | What it does |
|---|---|
| `index.html` | The single HTML page; React fills in `<div id="root">` |
| `vite.config.ts` | Dev server address, the `/api` forward, React and Tailwind plugins |
| `src/main.tsx` | Starting point: the data cache and the list of pages (routes) |
| `src/api.ts` | Every backend call in one place, with its types and friendly error messages |
| `src/auth.tsx` | Who is logged in (`useMe`), and `RequireLogin`, which sends logged-out visitors to /login |
| `src/index.css` | Loads Tailwind and sets base colors and fonts |
| `src/components/ui.tsx` | Small shared pieces: Button, TextField, Card, ErrorNote, "2 days ago" dates |
| `src/components/Layout.tsx` | Top bar with tabs and Log out, around every logged-in page |
| `src/components/PhraseInput.tsx` | A list of phrases as removable chips (job titles, locations) |
| `src/components/ResumeSection.tsx` | Upload, switch, download and delete resumes; shows the text the AI will read |
| `src/components/Score.tsx` | Score badge, "Test score" / "Out of date" tags, and the scoring progress banner |
| `src/components/ScorePanel.tsx` | The AI's assessment on a job page; Full analysis and Score again |
| `src/components/SaveButton.tsx` | "Save" / "✓ Saved" on a job, and `useMatches` (the user's matches, refreshed while scores are coming) |
| `src/pages/LoginPage.tsx` | Log in, or create an account |
| `src/pages/JobsPage.tsx` | Search and filters (kept in the address bar), "fits my profile", job cards, pages of 20 |
| `src/pages/JobDetailPage.tsx` | One job's full description, as plain text, and a link to the real posting |
| `src/pages/MatchesPage.tsx` | My matches with AI scores, by status (to review, saved, applied, skipped) |
| `src/pages/ProfilePage.tsx` | Resume, search settings with a live count of matching jobs |
| `src/pages/AccountPage.tsx` | Change password; delete account |
