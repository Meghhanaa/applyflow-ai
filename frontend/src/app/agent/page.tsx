"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Activity, Link2, Pause, Play, Plus, Radar, Square, Trash2 } from "lucide-react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

const SOURCE_KINDS = [
  { id: "greenhouse", label: "Greenhouse board", hint: "company slug, e.g. stripe" },
  { id: "lever", label: "Lever board", hint: "company slug, e.g. netflix" },
  { id: "ashby", label: "Ashby board", hint: "board name, e.g. openai" },
  { id: "smartrecruiters", label: "SmartRecruiters", hint: "company id, e.g. BoschGroup" },
  { id: "workable", label: "Workable", hint: "account, e.g. huggingface" },
  { id: "career_page", label: "Career page URL", hint: "https://company.com/careers" },
  { id: "rss", label: "RSS / Atom feed", hint: "https://…/jobs.rss" },
];
const LEVELS = ["intern", "entry", "mid", "senior", "lead", "executive"];
const STATE_STYLE: Record<string, string> = {
  RUNNING: "bg-emerald-50 text-emerald-700 border-emerald-200",
  PAUSED: "bg-amber-50 text-amber-800 border-amber-200",
  STOPPED: "bg-rose-50 text-rose-700 border-rose-200",
};
const LEVEL_DOT: Record<string, string> = { INFO: "bg-indigo-500", WARN: "bg-amber-500", ERROR: "bg-rose-500" };

export default function AgentControlCenter() {
  const [status, setStatus] = useState<any>(null);
  const [activity, setActivity] = useState<any[]>([]);
  const [sources, setSources] = useState<any[]>([]);
  const [interval, setIntervalMin] = useState(0);
  const [filters, setFilters] = useState<any>({});
  const [newKind, setNewKind] = useState("greenhouse");
  const [newIdent, setNewIdent] = useState("");
  const [url, setUrl] = useState("");
  const [urlResult, setUrlResult] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  const load = useCallback(async () => {
    const [s, a, src] = await Promise.all([
      apiFetch("/agent/status"),
      apiFetch("/agent/activity?limit=60"),
      apiFetch("/agent/sources"),
    ]);
    setStatus(s);
    setActivity(a.activities || []);
    setSources(src.sources || []);
    setIntervalMin(s.discovery_interval_minutes || 0);
    setFilters(s.filters || {});
  }, []);

  useEffect(() => {
    load().catch((e) => setMsg(e.message));
    const t = setInterval(() => load().catch(() => {}), 10000);
    return () => clearInterval(t);
  }, [load]);

  async function act(fn: () => Promise<any>, ok: string) {
    setBusy(true);
    setMsg("");
    try {
      await fn();
      setMsg(ok);
      await load();
    } catch (e: any) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  }

  const control = (action: "pause" | "resume" | "stop") =>
    act(() => apiFetch(`/agent/${action}`, { method: "POST" }), `Agent ${action === "resume" ? "resumed" : action === "stop" ? "stopped" : "paused"}.`);

  const saveSchedule = () =>
    act(
      () => apiFetch("/agent/schedule", { method: "PUT", body: JSON.stringify({ discovery_interval_minutes: interval, filters }) }),
      "Schedule and filters saved."
    );

  const addSource = () =>
    act(async () => {
      await apiFetch("/agent/sources", { method: "POST", body: JSON.stringify({ kind: newKind, identifier: newIdent }) });
      setNewIdent("");
    }, "Source added. It will be checked on the next discovery cycle.");

  async function analyzeUrl(ingest: boolean) {
    setBusy(true);
    setMsg("");
    try {
      const r = await apiFetch("/jobs/url-intelligence", { method: "POST", body: JSON.stringify({ url, ingest }) });
      setUrlResult(r);
      if (ingest && r.job_id) setMsg(`Job ${r.ingest_status === "created" ? "imported" : "already tracked"}.`);
      await load();
    } catch (e: any) {
      setMsg(e.message);
    } finally {
      setBusy(false);
    }
  }

  if (!status) {
    return (
      <AppShell title="Agent Control Center">
        <div className="text-sm text-slate-500">{msg || "Loading agent…"}</div>
      </AppShell>
    );
  }

  const queued = Object.values(status.queue?.QUEUED || {}).reduce((a: number, b: any) => a + Number(b), 0);
  const kindHint = SOURCE_KINDS.find((k) => k.id === newKind)?.hint;

  return (
    <AppShell title="Agent Control Center" subtitle="What your career agent is doing, and the controls to steer it.">
      <div className="space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-700">
            <Radar className="w-4 h-4 text-indigo-600" /> Agent state
          </div>
          <div className="flex items-center gap-2">
            <span className={`px-3 py-1 rounded-full border text-xs font-bold ${STATE_STYLE[status.agent_state] || ""}`}>
              {status.agent_state}
            </span>
            {status.agent_state !== "RUNNING" ? (
              <button disabled={busy} onClick={() => control("resume")} className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold">
                <Play className="w-4 h-4" /> Resume
              </button>
            ) : (
              <button disabled={busy} onClick={() => control("pause")} className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-amber-500 hover:bg-amber-600 text-white text-sm font-semibold">
                <Pause className="w-4 h-4" /> Pause
              </button>
            )}
            <button disabled={busy || status.agent_state === "STOPPED"} onClick={() => control("stop")} className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-rose-300 text-rose-700 hover:bg-rose-50 text-sm font-semibold disabled:opacity-40">
              <Square className="w-4 h-4" /> Stop
            </button>
          </div>
        </header>

        {msg && <div className="text-sm px-4 py-2 rounded-xl bg-slate-100 text-slate-700">{msg}</div>}

        <section className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          {[
            ["Mode", status.mode.replaceAll("_", " ")],
            ["Current task", status.current_task ? `${status.current_task.task_type} · ${status.current_task.current_step}` : "Idle"],
            ["Queued tasks", String(queued)],
            ["Last discovery", status.last_discovery_at ? new Date(status.last_discovery_at).toLocaleString() : "Never"],
          ].map(([k, v]) => (
            <div key={k} className="bg-white rounded-2xl border border-slate-200 p-4">
              <div className="text-xs text-slate-500">{k}</div>
              <div className="text-sm font-semibold text-slate-900 mt-1 break-words">{v}</div>
            </div>
          ))}
        </section>

        <div className="grid lg:grid-cols-5 gap-6">
          <div className="lg:col-span-3 space-y-6">
            <section className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4">
              <h2 className="font-bold text-slate-900">Schedule &amp; discovery filters</h2>
              <div className="grid sm:grid-cols-2 gap-4">
                <label className="text-xs font-semibold text-slate-600">
                  Discover every (minutes, 0 = off, min 15)
                  <input type="number" min={0} value={interval} onChange={(e) => setIntervalMin(Number(e.target.value))} className="mt-1 w-full px-3 py-2 border border-slate-300 rounded-lg text-sm font-normal" />
                </label>
                <label className="text-xs font-semibold text-slate-600">
                  Minimum annual salary
                  <input type="number" min={0} value={filters.min_salary ?? ""} onChange={(e) => setFilters({ ...filters, min_salary: e.target.value === "" ? null : Number(e.target.value) })} className="mt-1 w-full px-3 py-2 border border-slate-300 rounded-lg text-sm font-normal" />
                </label>
                <label className="text-xs font-semibold text-slate-600">
                  Salary currency
                  <input value={filters.salary_currency ?? ""} placeholder="USD" onChange={(e) => setFilters({ ...filters, salary_currency: e.target.value || null })} className="mt-1 w-full px-3 py-2 border border-slate-300 rounded-lg text-sm font-normal" />
                </label>
                <label className="text-xs font-semibold text-slate-600">
                  Preferred locations (comma separated)
                  <input value={(filters.locations || []).join(", ")} onChange={(e) => setFilters({ ...filters, locations: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })} className="mt-1 w-full px-3 py-2 border border-slate-300 rounded-lg text-sm font-normal" />
                </label>
                <label className="text-xs font-semibold text-slate-600">
                  Max job age (days)
                  <input type="number" min={0} value={filters.max_job_age_days ?? ""} onChange={(e) => setFilters({ ...filters, max_job_age_days: e.target.value === "" ? null : Number(e.target.value) })} className="mt-1 w-full px-3 py-2 border border-slate-300 rounded-lg text-sm font-normal" />
                </label>
                <label className="text-xs font-semibold text-slate-600">
                  Exclude title keywords
                  <input value={(filters.exclude_title_keywords || []).join(", ")} onChange={(e) => setFilters({ ...filters, exclude_title_keywords: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })} className="mt-1 w-full px-3 py-2 border border-slate-300 rounded-lg text-sm font-normal" />
                </label>
              </div>
              <label className="flex items-center gap-2 text-sm text-slate-700">
                <input type="checkbox" checked={!!filters.remote_only} onChange={(e) => setFilters({ ...filters, remote_only: e.target.checked })} /> Remote only
              </label>
              <div>
                <div className="text-xs font-semibold text-slate-600 mb-1">Experience levels (none selected = all)</div>
                <div className="flex flex-wrap gap-2">
                  {LEVELS.map((lvl) => {
                    const on = (filters.experience_levels || []).includes(lvl);
                    return (
                      <button key={lvl} onClick={() => setFilters({ ...filters, experience_levels: on ? filters.experience_levels.filter((x: string) => x !== lvl) : [...(filters.experience_levels || []), lvl] })}
                        className={`px-3 py-1 rounded-full border text-xs font-semibold ${on ? "bg-indigo-600 text-white border-indigo-600" : "border-slate-300 text-slate-600"}`}>
                        {lvl}
                      </button>
                    );
                  })}
                </div>
              </div>
              <button disabled={busy} onClick={saveSchedule} className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold">Save schedule &amp; filters</button>
            </section>

            <section className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4">
              <h2 className="font-bold text-slate-900">Monitored sources</h2>
              <div className="flex flex-col sm:flex-row sm:items-stretch gap-2">
                <select value={newKind} onChange={(e) => setNewKind(e.target.value)} className="px-3 py-2 border border-slate-300 rounded-lg text-sm">
                  {SOURCE_KINDS.map((k) => <option key={k.id} value={k.id}>{k.label}</option>)}
                </select>
                <input value={newIdent} onChange={(e) => setNewIdent(e.target.value)} placeholder={kindHint} className="flex-1 min-w-0 px-3 py-2 border border-slate-300 rounded-lg text-sm" />
                <button disabled={busy || !newIdent.trim()} onClick={addSource} className="shrink-0 inline-flex items-center justify-center gap-1 px-3 py-2 rounded-xl bg-slate-900 text-white text-sm font-semibold disabled:opacity-40">
                  <Plus className="w-4 h-4" /> Add
                </button>
              </div>
              {sources.length === 0 ? (
                <p className="text-sm text-slate-500">No sources yet. Add the company boards and career pages you want watched.</p>
              ) : (
                <ul className="divide-y divide-slate-100">
                  {sources.map((s) => (
                    <li key={s.id} className="py-2 flex items-center justify-between gap-3">
                      <div className="min-w-0">
                        <div className="text-sm font-semibold text-slate-900 truncate">{s.label || s.identifier}</div>
                        <div className="text-xs text-slate-500">
                          {s.kind} · {s.last_checked_at ? `${s.last_status} · ${s.last_found_count} found · ${new Date(s.last_checked_at).toLocaleString()}` : "not checked yet"}
                          {s.last_status === "ERROR" && s.last_error ? ` · ${s.last_error.slice(0, 80)}` : ""}
                        </div>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <label className="text-xs text-slate-600 flex items-center gap-1">
                          <input type="checkbox" checked={s.enabled} onChange={(e) => act(() => apiFetch(`/agent/sources/${s.id}`, { method: "PATCH", body: JSON.stringify({ enabled: e.target.checked }) }), "Source updated.")} /> on
                        </label>
                        <button aria-label="Remove source" onClick={() => act(() => apiFetch(`/agent/sources/${s.id}`, { method: "DELETE" }), "Source removed.")} className="p-1.5 rounded-lg hover:bg-rose-50 text-rose-600">
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="bg-white rounded-2xl border border-slate-200 p-5 space-y-3">
              <h2 className="font-bold text-slate-900 flex items-center gap-2"><Link2 className="w-4 h-4 text-indigo-600" /> Job URL intelligence</h2>
              <div className="flex flex-col sm:flex-row gap-2">
                <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="Paste any job URL" className="flex-1 min-w-0 px-3 py-2 border border-slate-300 rounded-lg text-sm" />
                <button disabled={busy || !url} onClick={() => analyzeUrl(false)} className="shrink-0 whitespace-nowrap px-3 py-2 rounded-xl border border-slate-300 text-sm font-semibold">Analyze</button>
                <button disabled={busy || !url} onClick={() => analyzeUrl(true)} className="shrink-0 whitespace-nowrap px-3 py-2 rounded-xl bg-indigo-600 text-white text-sm font-semibold">Analyze &amp; import</button>
              </div>
              {urlResult && (
                <div className="text-sm space-y-1 bg-slate-50 rounded-xl p-3">
                  <div><b>Source:</b> {urlResult.provider.provider} ({urlResult.provider.category}) · <b>Workflow:</b> {urlResult.workflow.replaceAll("_", " ")}</div>
                  {urlResult.job && <div><b>{urlResult.job.title}</b> at {urlResult.job.company} · {urlResult.job.location || "location n/a"} · {urlResult.job.description_chars} chars via {urlResult.extraction_method}</div>}
                  {urlResult.application_endpoint && <div className="break-all"><b>Apply at:</b> {urlResult.application_endpoint}</div>}
                  {urlResult.warnings?.map((w: string, i: number) => <div key={i} className="text-amber-700">{w}</div>)}
                </div>
              )}
            </section>
          </div>

          <section className="lg:col-span-2 bg-white rounded-2xl border border-slate-200 p-5">
            <h2 className="font-bold text-slate-900 flex items-center gap-2 mb-3"><Activity className="w-4 h-4 text-indigo-600" /> Activity</h2>
            {activity.length === 0 ? (
              <p className="text-sm text-slate-500">No agent activity yet.</p>
            ) : (
              <ol className="space-y-3 max-h-[70vh] overflow-y-auto pr-1">
                {activity.map((a) => (
                  <li key={a.id} className="flex gap-3">
                    <span className={`mt-1.5 w-2 h-2 rounded-full shrink-0 ${LEVEL_DOT[a.level] || "bg-slate-400"}`} />
                    <div className="min-w-0">
                      <div className="text-sm text-slate-800 break-words">{a.message}</div>
                      <div className="text-xs text-slate-500">{a.category.replaceAll("_", " ").toLowerCase()} · {new Date(a.created_at).toLocaleString()}</div>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </div>
      </div>
    </AppShell>
  );
}
