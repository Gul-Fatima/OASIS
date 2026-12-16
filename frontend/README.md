# OASIS Frontend

Next.js (App Router, TypeScript, Tailwind CSS v4) dashboard for the OASIS energy
optimization backend. It replaces the earlier static `index.html` / `analysis.html`
pages.

## Running

The backend and this UI are two processes. Start the backend from `OASIS/` first.

```bash
# terminal 1 — from OASIS/
uvicorn backend.main:app --port 8000 --reload

# terminal 2 — from OASIS/frontend/
npm install
npm run dev        # http://localhost:3000
```

The UI talks to `http://127.0.0.1:8000` by default. To point it elsewhere, copy
`.env.example` to `.env.local` and set `NEXT_PUBLIC_API_BASE_URL`.

## Platform administration

Sign in with an administrator account and open `/admin`. The first administrator
can be provisioned once through the existing sign-up flow; configure these
server-only values in `backend/.env` first:

- `AUTH_SECRET`: a randomly generated secret with at least 32 varied characters.
- `OASIS_ADMIN_CODE`: a separate bootstrap code with at least 24 varied characters.

After the first administrator is created, public admin registration closes.
Additional administrator roles can only be granted by an existing administrator
through User Management. Never put these values in frontend environment files or
commit them.

The admin API uses the existing FastAPI database connection and PostgreSQL
tables. Its first authorized request adds the status, strategy-evidence, and
audit-log fields it needs, then enables row-level security on the platform
tables. The frontend does not connect to Supabase directly; backend access is
server-side, and project monitoring omits source files and snippets.

## Individual projects

Individual accounts see the data-backed dashboard at `/home` and manage
projects at `/projects`. Project records, analysis runs, findings, generated
candidates, decisions, and benchmark history use the existing PostgreSQL
tables; no sample rows are inserted. Canonical taxonomy entries are added to
the existing category tables as findings are recorded.

The personal project APIs require the same strong, server-only `AUTH_SECRET`
described above. Uploaded files are stored outside the web root under
`%USERPROFILE%\.oasis\uploads` by default on Windows (or `~/.oasis/uploads` on
other systems). Set the optional server-side `OASIS_UPLOAD_DIR` to choose a
different private location. Uploads are limited to 20 MiB per file, ZIP archives
to 300 files and 80 MiB expanded content. Each request is restricted to the
signed-in individual account's own projects and files.

The current static energy-smell detector processes Python files; other uploaded
files remain visible but are reported as unsupported by this analyzer. The
dashboard does not execute uploaded source code. It shows benchmark rows already
stored for the project, while the existing local measurement workflow remains
available only for trusted code: project commands run on the backend host.
Common package-manager install commands are blocked until an isolated runner is
configured. Do not run untrusted source or dependency setup through the local
measurement workflow.

Opening a project from the list goes straight to its source-analysis controls.
Analysis, findings, candidate generation, and accept/reject decisions stay
project-scoped and use the authenticated project APIs; uploaded files are not
passed to the local-path scanner. Local CodeCarbon results are stored separately
under `results/runs/<run_id>/` as `emissions.csv` and `measurement.json`. They
are not inserted into `benchmark_runs`, so they do not appear in persisted
project analytics.

Set `AI_PROVIDER=openai`, `OPENAI_API_KEY`, and `OPENAI_MODEL` in
`backend/.env` to enable candidate generation. The variable names are listed in
`backend/.env.example`; add them without replacing existing database settings.
The frontend `.env.example` is only for the public API base URL.

## Scripts

| Script | Purpose |
|---|---|
| `npm run dev` | Development server with hot reload |
| `npm run build` | Production build (also runs the TypeScript check) |
| `npm start` | Serve the production build |

## Routes

| Route | What it does |
|---|---|
| `/` | Public landing page (group `(public)` — no sidebar) |
| `/home` | Individual data dashboard; company accounts retain the workspace launcher |
| `/projects` | Create, search, update, and delete individual projects |
| `/projects/[projectId]` | Upload files/ZIPs, analyze Python, review findings and candidates, export project reports |
| `/workspace/scan` | **Stage 1** — static energy smell detection with a filterable findings list |
| `/workspace/measure` | **Stage 2** — live CodeCarbon board (energy, power, CO₂, sparkline) |
| `/workspace/improve` | **Stage 3** — streamed pipeline, candidate list + detail |
| `/workspace/decide` | **Stage 4** — measured comparison and accept/reject recording |
| `/detect`, `/energy`, `/candidates` | Redirect to the corresponding stage |
| `/analyze` | Project structure: parse a file/folder, optionally measure |
| `/optimize` | Prompt lab: review issues and copy an LLM prompt |
| `/taxonomy` | The 12-category energy smell taxonomy |
| `/history` | Recorded optimization decisions |
| `/settings` | Backend, LLM and language configuration |

Individual sidebar navigation omits Taxonomy, Decision History, and Settings.
The existing routes and backend behavior remain available for other internal
workflows; the individual project list links directly to the project-backed
scan and analysis view.

## Design rules this UI follows

1. **Summary first.** Every dashboard opens with headline metric cards. Deep
   tables live inside a collapsed `Disclosure` (`<details>` based, so it works
   without JavaScript). The combined analysis page in particular must never open
   onto a wall of raw per-file numbers.
2. **Predicted and measured are never mixed.** Predicted impact is rendered in a
   distinct style from measured energy, and the candidate cards show both side by
   side rather than a single blended score.
3. **Failures stay visible.** Neutral, regressed and failed candidates are shown
   with the same prominence as improvements.
4. **No business logic in components.** Energy, verification and decision logic
   lives in the backend modules; the UI only renders what the API returns.
5. **One workflow, four stages.** Scan → Measure → Improve → Decide, with the
   current step, its result and the single next action shown on every screen.
   Each stage remains directly reachable, so the flow guides without locking
   anyone in. Results and paths live in `WorkspaceContext`, not in each page.

## Structure

```
app/
  layout.tsx                root <html>/<body> + metadata (dark theme)
  (public)/layout.tsx       bare fragment — no shell
  (public)/page.tsx         landing page at "/" with its own inline header
  (public)/home/            light project dashboard, no sidebar/footer
  (app)/layout.tsx          mounts AppShell for every route below
  (app)/optimize/ analyze/ energy/ detect/ candidates/ taxonomy/ history/ settings/
components/
  AppShell.tsx              workflow rail + tools + mobile header + backend health probe
  Disclosure.tsx            collapsible sections
  ui.tsx                    shared primitives (cards, badges, tables, inputs)
  workspace/
    WorkspaceContext.tsx    shared settings + per-stage results + stage progress
    StageChrome.tsx         stage header, step strip, guidance bar, workspace bar
    Sparkline.tsx           zero-dependency live chart
    FindingsExplorer.tsx    filter/sort/search/expand findings list
    ScanView.tsx MeasureView.tsx ImproveView.tsx DecideView.tsx
    LauncherView.tsx        the /home workspace launcher
  analyze/ optimize/        secondary tools
lib/
  api.ts                    typed fetch client + SSE stream reader
  types.ts                  backend response contracts
  format.ts                 energy / duration / percentage formatting
```

**Where the sidebar and header live.** The sidebar, the mobile `☰ Menu` bar, the
"backend offline" banner and the footer are all rendered by
`components/AppShell.tsx`, which `app/(app)/layout.tsx` wraps around every route
in that group. The four workflow stages come from `STAGES` in
`components/workspace/WorkspaceContext.tsx`; utility links live in `UTILITY_NAV`
in `AppShell.tsx`. Individual pages never render navigation themselves. The
public landing page is the exception — it has its own `<header>` inline in
`app/(public)/page.tsx`.

**The workspace.** `WorkspaceProvider` (mounted by `app/(app)/layout.tsx`) is the
single source of truth for the file path, project path, language and execution
command (persisted to `localStorage` under `oasis-workspace`) and for the result
of each stage. Because the layout does not remount between routes, Scan →
Measure → Improve → Decide keep their results as you move; a hard refresh keeps
the settings but clears the results. Every stage reads and writes the same
state, so nothing is retyped.

**Themes.** `globals.css` defines the dark palette in `@theme`; a second
`:root[data-theme="light"]` block redefines the same token names with light
values. The toggle in the AppShell sidebar flips `data-theme` on `<html>` and
stores it in `localStorage` under `oasis-theme`; an inline script in
`app/layout.tsx` reapplies it before first paint so there is no flash. Both
themes work everywhere in `(app)/` because views use the tokens only — a new
component just uses `bg-surface`, `text-ink`, `text-muted`, `border-line`,
`bg-accent-soft`, … and needs no theme-specific code. Cards use
`shadow-[var(--elevation)]` for the same reason. Anything with a hard-coded hex
will ignore the toggle.

**Two palettes, two groups.** The shell group is dark: `globals.css` sets
`--color-canvas: #080c11` and `--color-ink: #e8eef6`, `app/layout.tsx` puts
`bg-canvas text-ink` on `<body>`, and views there use the tokens (`bg-surface`,
`text-ink`, `border-line`, `text-muted`). The public pages are light regardless of the toggle:
`(public)/page.tsx` and `(public)/home/page.tsx` hard-code `#F7F7FC` /
`#20252C`. Don't cross the two — a light page inside `(app)/` only paints the
part of the viewport it covers and leaves the dark canvas visible around it.
Long-running endpoints stream Server-Sent Events over POST, so `EventSource`
cannot be used (it only supports GET). `lib/api.ts#streamPost` reads the response
body with a streaming reader and parses `data:` frames itself.
