"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { useWorkspace, STAGES, targetName } from "@/components/workspace/WorkspaceContext";
import { Card, inputClass, buttonPrimary } from "@/components/ui";

export function LauncherView() {
  const router = useRouter();
  const { settings, updateSettings, scan, measure, improve, progress, recommendedStage } = useWorkspace();
  const [projectPath, setProjectPath] = useState(settings.projectPath);
  const [entryFile, setEntryFile] = useState(settings.filePath);

  useEffect(() => setProjectPath(settings.projectPath), [settings.projectPath]);
  useEffect(() => setEntryFile(settings.filePath), [settings.filePath]);

  function begin() {
    const root = projectPath.trim();
    if (!root) return;
    updateSettings({ projectPath: root, filePath: entryFile.trim(), language: settings.language || "auto" });
    router.push("/workspace/scan");
  }

  const next = STAGES.find((item) => item.id === recommendedStage) ?? STAGES[0];
  const target = targetName(settings.projectPath) || "No project selected";

  return (
    <div className="mx-auto max-w-4xl">
      <header className="mb-7">
        <p className="overline mb-2">Energy workflow</p>
        <h1 className="text-3xl font-semibold tracking-tight text-ink">One project. One evidence trail.</h1>
        <p className="mt-2 max-w-2xl text-sm leading-relaxed text-muted">
          Scan Python, C++, or JavaScript source, measure a real run, inspect verified optimization candidates, then record your decision.
        </p>
      </header>

      <Card className="mb-7">
        <div className="mb-5">
          <h2 className="text-base font-semibold text-ink">Choose your project</h2>
          <p className="mt-1 text-xs text-muted">Use a local path on the machine running the OASIS backend.</p>
        </div>
        <div className="grid gap-4 md:grid-cols-2">
          <label className="block">
            <span className="mb-1.5 block text-xs font-medium text-muted">Project folder</span>
            <input className={inputClass} value={projectPath} onChange={(event) => setProjectPath(event.target.value)}
              placeholder="C:/projects/my-python-app" onKeyDown={(event) => { if (event.key === "Enter") begin(); }} />
          </label>
          <label className="block">
            <span className="mb-1.5 block text-xs font-medium text-muted">Source entry file <span className="font-normal">(for optimization)</span></span>
            <input className={inputClass} value={entryFile} onChange={(event) => setEntryFile(event.target.value)}
              placeholder="C:/projects/my-app/main.py" />
          </label>
        </div>
        <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
          <p className="text-xs text-muted">Static scan checks supported Python, C++, and JavaScript files across the project.</p>
          <button type="button" className={buttonPrimary} disabled={!projectPath.trim()} onClick={begin}>
            {scan ? "Scan project again" : "Scan project"} <span aria-hidden>→</span>
          </button>
        </div>
      </Card>

      <div className="mb-3 flex items-center justify-between">
        <div>
          <p className="overline">Your workflow</p>
          <p className="mt-1 text-xs text-muted">Current project: <span className="font-medium text-ink">{target}</span></p>
        </div>
        {scan ? <Link href={next.href} className="text-xs font-medium text-accent hover:underline">Continue to {next.title} →</Link> : null}
      </div>
      <ol className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {STAGES.map((stage) => {
          const state = progress[stage.id];
          return (
            <li key={stage.id}>
              <Link href={stage.href} className="block h-full rounded-xl border border-line bg-surface p-4 transition hover:border-accent/50">
                <div className="mb-3 flex items-center justify-between">
                  <span className={`flex h-7 w-7 items-center justify-center rounded-full text-xs font-bold ${state.state === "done" ? "bg-accent text-canvas" : "bg-surface-3 text-muted"}`}>
                    {state.state === "done" ? "✓" : stage.number}
                  </span>
                  <span className="text-[10px] text-muted">{state.state === "done" ? "Complete" : state.state === "active" ? "Ready" : "Next"}</span>
                </div>
                <h3 className="text-sm font-semibold text-ink">{stage.title}</h3>
                <p className="mt-1 text-xs leading-relaxed text-muted">{stage.question}</p>
                <p className="mt-3 truncate border-t border-line pt-2 text-[10px] text-muted">{state.hint}</p>
              </Link>
            </li>
          );
        })}
      </ol>
      {measure || improve ? <p className="mt-5 text-xs text-muted">Results stay connected as you move between stages. Review measured energy before accepting a candidate.</p> : null}
    </div>
  );
}
