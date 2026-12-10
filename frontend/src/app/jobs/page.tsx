"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  Bot,
  Briefcase,
  CheckCircle2,
  ExternalLink,
  FileText,
  Globe,
  Link2,
  Loader2,
  Plus,
  Search,
  Sparkles,
} from "lucide-react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

export default function JobDiscoveryPage() {
  const [jobs, setJobs] = useState<any[]>([]);
  const [connectors, setConnectors] = useState<any[]>([]);
  const [platforms, setPlatforms] = useState<string[]>(["remotive", "arbeitnow", "sandbox_ats"]);
  const [keywords, setKeywords] = useState("Python, FastAPI, AI");
  const [targetCompanies, setTargetCompanies] = useState("figma, discord");
  const [discovering, setDiscovering] = useState(false);
  const [discoverResult, setDiscoverResult] = useState<any>(null);
  const [classificationFilter, setClassificationFilter] = useState("");
  const [searchText, setSearchText] = useState("");
  const [hideFlagged, setHideFlagged] = useState(true);

  // Import modals
  const [showImport, setShowImport] = useState(false);
  const [importUrl, setImportUrl] = useState("");
  const [manualJob, setManualJob] = useState({ company: "", title: "", location: "", salary_text: "", apply_url: "", description: "" });
  const [actionMsg, setActionMsg] = useState("");
  const [error, setError] = useState("");

  async function loadJobs() {
    const params = new URLSearchParams();
    if (classificationFilter) params.set("classification", classificationFilter);
    if (searchText) params.set("search", searchText);
    if (hideFlagged) params.set("hide_expired_or_suspicious", "true");
    const [jRes, cRes] = await Promise.all([
      apiFetch(`/jobs?${params.toString()}`),
      apiFetch("/jobs/connectors"),
    ]);
    setJobs(jRes.jobs || []);
    setConnectors(cRes.connectors || []);
  }

  useEffect(() => {
    loadJobs().catch(() => {});
  }, [classificationFilter, hideFlagged]);

  function togglePlatform(id: string) {
    setPlatforms((prev) => (prev.includes(id) ? prev.filter((p) => p !== id) : [...prev, id]));
  }

  async function runDiscovery() {
    setDiscovering(true);
    setError("");
    setDiscoverResult(null);
    try {
      const res = await apiFetch("/jobs/discover", {
        method: "POST",
        body: JSON.stringify({
          platforms,
          keywords: keywords.split(",").map((s) => s.trim()).filter(Boolean),
          target_companies: targetCompanies.split(",").map((s) => s.trim()).filter(Boolean),
          limit_per_source: 10,
        }),
      });
      setDiscoverResult(res);
      await loadJobs();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setDiscovering(false);
    }
  }

  async function handleImportUrl(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const res = await apiFetch("/jobs/import-url", {
        method: "POST",
        body: JSON.stringify({ url: importUrl }),
      });
      setActionMsg(`Imported "${res.job.title}" (${res.status}).`);
      setImportUrl("");
      setShowImport(false);
      await loadJobs();
    } catch (e: any) {
      setError(e.message);
    }
  }

  async function handleImportManual(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const res = await apiFetch("/jobs/import-manual", {
        method: "POST",
        body: JSON.stringify(manualJob),
      });
      setActionMsg(`Analyzed & saved "${res.job.title}" (${res.job.match?.overall_score}% match).`);
      setManualJob({ company: "", title: "", location: "", salary_text: "", apply_url: "", description: "" });
      setShowImport(false);
      await loadJobs();
    } catch (e: any) {
      setError(e.message);
    }
  }

  async function quickApplyPipeline(jobId: string) {
    setActionMsg("");
    setError("");
    try {
      const app = await apiFetch("/applications/process", {
        method: "POST",
        body: JSON.stringify({ job_id: jobId }),
      });
      setActionMsg(`Pipeline complete for job — status: ${app.status}`);
    } catch (e: any) {
      setError(e.message);
    }
  }

  const classBadge: Record<string, string> = {
    EXCELLENT_MATCH: "bg-emerald-50 text-emerald-700 border-emerald-200",
    GOOD_MATCH: "bg-indigo-50 text-indigo-700 border-indigo-200",
    POOR_MATCH: "bg-slate-100 text-slate-600 border-slate-200",
  };

  return (
    <AppShell
      title="AI Job Discovery Engine"
      subtitle="Search live public job feeds, deduplicate listings, and score compatibility against your verified Master Profile."
    >
      <div className="space-y-6">
        {actionMsg && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm">{actionMsg}</div>}
        {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">{error}</div>}

        {/* Discovery Controls */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="font-bold text-slate-900 flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-indigo-600" /> Discover Jobs Across Platforms
            </h2>
            <button
              onClick={() => setShowImport(!showImport)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <Plus className="w-3.5 h-3.5" /> Import JD URL / Text
            </button>
          </div>

          <div className="flex flex-wrap gap-2">
            {connectors
              .filter((c) => c.status === "ACTIVE_PUBLIC_API" || c.status === "BUILTIN_SANDBOX")
              .map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => togglePlatform(c.id)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition ${
                    platforms.includes(c.id)
                      ? "bg-indigo-600 text-white border-indigo-600"
                      : "bg-slate-50 text-slate-700 border-slate-200"
                  }`}
                >
                  {c.name}
                </button>
              ))}
          </div>

          <div className="grid sm:grid-cols-3 gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Role / Skill Keywords</label>
              <input value={keywords} onChange={(e) => setKeywords(e.target.value)} className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Greenhouse / Lever Company Slugs</label>
              <input value={targetCompanies} onChange={(e) => setTargetCompanies(e.target.value)} placeholder="figma, discord, stripe" className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm" />
            </div>
            <div className="flex items-end">
              <button
                onClick={runDiscovery}
                disabled={discovering}
                className="w-full py-2 px-4 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold flex items-center justify-center gap-2 disabled:opacity-60"
              >
                {discovering ? <Loader2 className="w-4 h-4 animate-spin" /> : <Globe className="w-4 h-4" />}
                {discovering ? "Discovering & Analyzing..." : "Run Discovery Now"}
              </button>
            </div>
          </div>

          {discoverResult && (
            <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs flex flex-wrap gap-4">
              <span>Fetched: <strong>{discoverResult.discovered_count}</strong></span>
              <span className="text-emerald-700">New Analyzed: <strong>{discoverResult.created_count}</strong></span>
              <span className="text-indigo-700">Duplicates Avoided: <strong>{discoverResult.duplicates_avoided}</strong></span>
              {discoverResult.source_errors?.length > 0 && (
                <span className="text-amber-700">
                  Source notices: {discoverResult.source_errors.map((e: any) => `${e.source}: ${e.error}`).join("; ")}
                </span>
              )}
            </div>
          )}

          {showImport && (
            <div className="grid lg:grid-cols-2 gap-4 pt-4 border-t border-slate-200">
              <form onSubmit={handleImportUrl} className="p-4 rounded-xl bg-slate-50 space-y-2">
                <div className="font-semibold text-xs text-slate-700 flex items-center gap-1.5">
                  <Link2 className="w-3.5 h-3.5" /> Import from Career Page / Job URL
                </div>
                <input required type="url" placeholder="https://boards.greenhouse.io/..." value={importUrl} onChange={(e) => setImportUrl(e.target.value)} className="w-full px-3 py-1.5 border border-slate-300 rounded-lg text-sm bg-white" />
                <button type="submit" className="px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-semibold">
                  Fetch &amp; Analyze URL
                </button>
              </form>

              <form onSubmit={handleImportManual} className="p-4 rounded-xl bg-slate-50 space-y-2">
                <div className="font-semibold text-xs text-slate-700">Or Paste Any JD (LinkedIn / Naukri / Indeed / Wellfound)</div>
                <div className="grid grid-cols-2 gap-2">
                  <input required placeholder="Company" value={manualJob.company} onChange={(e) => setManualJob({ ...manualJob, company: e.target.value })} className="px-2.5 py-1.5 border border-slate-300 rounded-lg text-xs bg-white" />
                  <input required placeholder="Job Title" value={manualJob.title} onChange={(e) => setManualJob({ ...manualJob, title: e.target.value })} className="px-2.5 py-1.5 border border-slate-300 rounded-lg text-xs bg-white" />
                  <input placeholder="Location" value={manualJob.location} onChange={(e) => setManualJob({ ...manualJob, location: e.target.value })} className="px-2.5 py-1.5 border border-slate-300 rounded-lg text-xs bg-white" />
                  <input placeholder="Salary (e.g. $130k-$160k)" value={manualJob.salary_text} onChange={(e) => setManualJob({ ...manualJob, salary_text: e.target.value })} className="px-2.5 py-1.5 border border-slate-300 rounded-lg text-xs bg-white" />
                </div>
                <textarea required rows={3} placeholder="Paste complete Job Description text..." value={manualJob.description} onChange={(e) => setManualJob({ ...manualJob, description: e.target.value })} className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg text-xs bg-white" />
                <button type="submit" className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-semibold">
                  Analyze &amp; Match JD
                </button>
              </form>
            </div>
          )}
        </section>

        {/* Filter Bar */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            {["", "EXCELLENT_MATCH", "GOOD_MATCH", "POOR_MATCH"].map((cls) => (
              <button
                key={cls || "ALL"}
                onClick={() => setClassificationFilter(cls)}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold border ${
                  classificationFilter === cls ? "bg-slate-900 text-white border-slate-900" : "bg-white text-slate-600 border-slate-200"
                }`}
              >
                {cls ? cls.replace("_", " ") : "All Matches"}
              </button>
            ))}
            <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 ml-2">
              <input type="checkbox" checked={hideFlagged} onChange={(e) => setHideFlagged(e.target.checked)} />
              Hide expired/suspicious
            </label>
          </div>
          <div className="flex items-center gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
              <input
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && loadJobs()}
                placeholder="Search title, company..."
                className="pl-8 pr-3 py-1.5 border border-slate-300 rounded-lg text-xs bg-white"
              />
            </div>
            <button onClick={() => loadJobs()} className="px-3 py-1.5 rounded-lg bg-white border border-slate-300 text-xs font-semibold">
              Filter
            </button>
          </div>
        </div>

        {/* Job Cards */}
        <div className="grid gap-4">
          {jobs.length === 0 ? (
            <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center text-sm text-slate-500">
              No discovered jobs yet. Click <strong>Run Discovery Now</strong> above (try including <em>Local Verification ATS Portal</em> or <em>Remotive</em>).
            </div>
          ) : (
            jobs.map((job) => (
              <div key={job.id} className="bg-white rounded-2xl border border-slate-200 p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <Link href={`/jobs/${job.id}`} className="text-base font-bold text-slate-900 hover:text-indigo-600">
                      {job.title}
                    </Link>
                    {job.match && (
                      <span className={`px-2.5 py-0.5 rounded-full text-xs font-bold border ${classBadge[job.match.classification] || ""}`}>
                        {job.match.overall_score}% · {job.match.classification.replace("_", " ")}
                      </span>
                    )}
                    <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-600 text-[11px] font-medium">
                      {job.source_platform}
                    </span>
                    {job.is_suspicious && (
                      <span className="px-2 py-0.5 rounded bg-rose-50 text-rose-700 border border-rose-200 text-[11px] font-semibold inline-flex items-center gap-1">
                        <AlertTriangle className="w-3 h-3" /> Suspicious
                      </span>
                    )}
                  </div>
                  <div className="text-sm text-slate-600 flex flex-wrap items-center gap-3">
                    <span className="font-medium text-slate-800">{job.company}</span>
                    <span>{job.location || "Location unspecified"}</span>
                    <span>{job.work_mode}</span>
                    {job.salary_text && <span className="text-emerald-700 font-medium">{job.salary_text}</span>}
                  </div>
                  {job.match && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {(job.match.matched_skills || []).slice(0, 6).map((s: string) => (
                        <span key={s} className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 text-[11px] inline-flex items-center gap-1">
                          <CheckCircle2 className="w-3 h-3" /> {s}
                        </span>
                      ))}
                      {(job.match.missing_skills || []).slice(0, 4).map((s: string) => (
                        <span key={s} className="px-2 py-0.5 rounded bg-amber-50 text-amber-800 text-[11px]">
                          Missing: {s}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2 shrink-0">
                  <Link href={`/jobs/${job.id}`} className="px-3 py-2 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50">
                    Match Analysis
                  </Link>
                  <button
                    onClick={() => quickApplyPipeline(job.id)}
                    disabled={job.is_expired || job.is_suspicious}
                    className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold disabled:opacity-50"
                  >
                    <Bot className="w-3.5 h-3.5" /> Prepare / Apply
                  </button>
                  {job.apply_url && (
                    <a href={job.apply_url} target="_blank" rel="noreferrer" className="p-2 rounded-lg border border-slate-200 text-slate-500 hover:text-slate-800">
                      <ExternalLink className="w-3.5 h-3.5" />
                    </a>
                  )}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </AppShell>
  );
}

