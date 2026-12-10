"use client";

import React, { useEffect, useState } from "react";
import { Bot, CheckCircle2, Play, RefreshCw, ShieldAlert } from "lucide-react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

const MODES = [
  {
    id: "FULL_AUTO",
    title: "Mode 1: Fully Automatic",
    desc: "Discovers jobs, matches eligibility, generates tailored ATS PDF/DOCX, fills forms via Playwright, and submits automatically where permitted (pauses immediately on CAPTCHA or missing/sensitive questions).",
  },
  {
    id: "REVIEW_BEFORE_APPLY",
    title: "Mode 2: Review Before Applying",
    desc: "Generates customized resumes and pre-fills application forms with your verified answers, then holds in Pending Review until you approve submission.",
  },
  {
    id: "DISCOVERY_ONLY",
    title: "Mode 3: Job Discovery Only",
    desc: "Continuously discovers, deduplicates, scores jobs, and prepares tailored resumes without touching external application portals.",
  },
];

export default function AutomationPage() {
  const [config, setConfig] = useState<any>(null);
  const [tasks, setTasks] = useState<any[]>([]);
  const [connectors, setConnectors] = useState<any[]>([]);
  const [msg, setMsg] = useState("");
  const [keywordsText, setKeywordsText] = useState("");
  const [companiesText, setCompaniesText] = useState("");

  async function load() {
    const [cfg, tRes, cRes] = await Promise.all([
      apiFetch("/automation/config"),
      apiFetch("/automation/tasks"),
      apiFetch("/jobs/connectors"),
    ]);
    setConfig(cfg);
    setTasks(tRes.tasks || []);
    setConnectors(cRes.connectors || []);
    setKeywordsText((cfg.search_keywords || []).join(", "));
    setCompaniesText((cfg.target_companies || []).join(", "));
  }

  useEffect(() => {
    load().catch(() => {});
  }, []);

  async function saveConfig(patch: any) {
    const updated = await apiFetch("/automation/config", {
      method: "PUT",
      body: JSON.stringify(patch),
    });
    setConfig(updated);
    setMsg(`Automation settings saved (Mode: ${updated.mode}).`);
  }

  async function triggerCycle() {
    const res = await apiFetch("/automation/run-cycle", { method: "POST", body: JSON.stringify({}) });
    setMsg(`Background automation cycle queued (Task ${res.task_id.slice(0, 8)}). Resumable worker is processing.`);
    setTimeout(() => load(), 1200);
  }

  if (!config) {
    return (
      <AppShell title="Application Automation Settings">
        <div className="p-8 text-sm text-slate-500">Loading automation configuration...</div>
      </AppShell>
    );
  }

  return (
    <AppShell
      title="Application Automation Modes & Worker Queue"
      subtitle="Switch between Full Auto, Review Before Applying, or Discovery Only at any time."
    >
      <div className="space-y-6">
        {msg && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm">{msg}</div>}

        {/* Mode Selector */}
        <section className="grid md:grid-cols-3 gap-4">
          {MODES.map((m) => {
            const active = config.mode === m.id;
            return (
              <button
                key={m.id}
                onClick={() => saveConfig({ mode: m.id })}
                className={`text-left p-5 rounded-2xl border transition ${
                  active
                    ? "bg-indigo-50 border-indigo-500 ring-2 ring-indigo-500/20"
                    : "bg-white border-slate-200 hover:border-slate-300"
                }`}
              >
                <div className="flex items-center justify-between mb-2">
                  <span className="font-bold text-sm text-slate-900">{m.title}</span>
                  {active && <CheckCircle2 className="w-4 h-4 text-indigo-600" />}
                </div>
                <p className="text-xs text-slate-600 leading-relaxed">{m.desc}</p>
              </button>
            );
          })}
        </section>

        {/* Thresholds & Cycle Trigger */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="font-bold text-slate-900 flex items-center gap-2">
              <Bot className="w-4 h-4 text-indigo-600" /> Matching Thresholds &amp; Background Agent
            </h2>
            <button
              onClick={triggerCycle}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold"
            >
              <Play className="w-4 h-4" /> Run Background Discovery &amp; Apply Cycle
            </button>
          </div>

          <div className="grid sm:grid-cols-3 gap-4">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Minimum Match Score (%)</label>
              <input
                type="number"
                min={0}
                max={100}
                value={config.min_match_score}
                onChange={(e) => setConfig({ ...config, min_match_score: Number(e.target.value) })}
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Max Daily Applications</label>
              <input
                type="number"
                min={1}
                max={100}
                value={config.max_daily_applications}
                onChange={(e) => setConfig({ ...config, max_daily_applications: Number(e.target.value) })}
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Target Keywords</label>
              <input
                value={keywordsText}
                onChange={(e) => setKeywordsText(e.target.value)}
                placeholder="Python, Backend, AI"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="block text-xs font-semibold text-slate-600 mb-1">Target Company Slugs (Greenhouse/Lever)</label>
              <input
                value={companiesText}
                onChange={(e) => setCompaniesText(e.target.value)}
                placeholder="figma, discord, stripe"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
              />
            </div>
            <div className="flex items-end">
              <button
                onClick={() =>
                  saveConfig({
                    min_match_score: config.min_match_score,
                    max_daily_applications: config.max_daily_applications,
                    search_keywords: keywordsText.split(",").map((s) => s.trim()).filter(Boolean),
                    target_companies: companiesText.split(",").map((s) => s.trim()).filter(Boolean),
                  })
                }
                className="w-full py-2 px-4 rounded-lg bg-slate-900 text-white text-sm font-semibold"
              >
                Save Thresholds
              </button>
            </div>
          </div>
        </section>

        {/* Platform Connector Compliance Status */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6">
          <h2 className="font-bold text-slate-900 mb-3 flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 text-amber-600" /> Platform Integration &amp; Terms Compliance
          </h2>
          <div className="grid md:grid-cols-2 gap-3 text-xs">
            {connectors.map((c) => (
              <div key={c.id} className="p-3 rounded-xl border border-slate-200 bg-slate-50/50">
                <div className="flex items-center justify-between font-semibold text-slate-900">
                  <span>{c.name}</span>
                  <span
                    className={`px-2 py-0.5 rounded text-[10px] ${
                      c.status === "ACTIVE_PUBLIC_API" || c.status === "BUILTIN_SANDBOX"
                        ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                        : "bg-amber-50 text-amber-800 border border-amber-200"
                    }`}
                  >
                    {c.status.replace(/_/g, " ")}
                  </span>
                </div>
                <p className="text-slate-600 mt-1">{c.description}</p>
              </div>
            ))}
          </div>
        </section>

        {/* Resumable Task Queue */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6">
          <div className="flex items-center justify-between mb-3">
            <h2 className="font-bold text-slate-900">Resumable Background Task Queue</h2>
            <button onClick={() => load()} className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-600">
              <RefreshCw className="w-3.5 h-3.5" /> Refresh
            </button>
          </div>
          {tasks.length === 0 ? (
            <p className="text-xs text-slate-500">No background tasks queued yet.</p>
          ) : (
            <div className="space-y-2 text-xs">
              {tasks.map((t) => (
                <div key={t.id} className="p-3 rounded-xl border border-slate-200 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="font-bold text-slate-900">{t.task_type}</span> ·{" "}
                    <span className="text-slate-500">Step: {t.current_step}</span> ·{" "}
                    <span className="text-slate-500">Attempts: {t.attempts}/{t.max_attempts}</span>
                    {t.error_message && <div className="text-rose-600 mt-0.5">{t.error_message}</div>}
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="px-2 py-0.5 rounded bg-slate-100 font-semibold">{t.status}</span>
                    {t.status === "FAILED" && (
                      <button
                        onClick={() => apiFetch(`/automation/tasks/${t.id}/retry`, { method: "POST" }).then(load)}
                        className="px-2 py-0.5 rounded bg-indigo-600 text-white font-semibold"
                      >
                        Retry
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </AppShell>
  );
}

