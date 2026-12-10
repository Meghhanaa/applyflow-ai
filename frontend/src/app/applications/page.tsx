"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  Brain,
  CheckCircle2,
  Eye,
  ExternalLink,
  FileText,
  Send,
  Sparkles,
} from "lucide-react";
import AppShell from "@/components/AppShell";
import { apiFetch, downloadProtectedFile } from "@/lib/api";

const STATUS_COLORS: Record<string, string> = {
  SUBMITTED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  SHORTLISTED: "bg-teal-50 text-teal-700 border-teal-200",
  INTERVIEW: "bg-indigo-50 text-indigo-700 border-indigo-200",
  OFFER: "bg-green-100 text-green-800 border-green-300",
  PENDING_REVIEW: "bg-amber-50 text-amber-800 border-amber-200",
  NEEDS_USER_INPUT: "bg-orange-50 text-orange-800 border-orange-200",
  PAUSED_CAPTCHA: "bg-rose-50 text-rose-700 border-rose-200",
  SUBMISSION_UNCONFIRMED: "bg-yellow-50 text-yellow-800 border-yellow-300",
  FAILED: "bg-rose-50 text-rose-700 border-rose-200",
  REJECTED: "bg-slate-100 text-slate-600 border-slate-200",
  RESUME_READY: "bg-sky-50 text-sky-700 border-sky-200",
};

export default function ApplicationsDashboardPage() {
  const [summary, setSummary] = useState<any>(null);
  const [intel, setIntel] = useState<any>(null);
  const [apps, setApps] = useState<any[]>([]);
  const [filters, setFilters] = useState({ company: "", role: "", location: "", status: "" });
  const [inspectApp, setInspectApp] = useState<any>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [prepData, setPrepData] = useState<any>(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function loadAll() {
    const p = new URLSearchParams();
    if (filters.company) p.set("company", filters.company);
    if (filters.role) p.set("role", filters.role);
    if (filters.location) p.set("location", filters.location);
    if (filters.status) p.set("status", filters.status);

    const [sRes, iRes, aRes] = await Promise.all([
      apiFetch("/dashboard/summary"),
      apiFetch("/dashboard/intelligence"),
      apiFetch(`/applications?${p.toString()}`),
    ]);
    setSummary(sRes);
    setIntel(iRes);
    setApps(aRes.applications || []);
  }

  useEffect(() => {
    loadAll().catch(() => {});
  }, [filters.status]);

  async function handleApproveSubmit(appId: string) {
    setErr("");
    setMsg("");
    try {
      const updated = await apiFetch(`/applications/${appId}/approve-submit`, { method: "POST" });
      setMsg(`Application status: ${updated.status}${updated.confirmation_id ? ` (ID: ${updated.confirmation_id})` : ""}`);
      setInspectApp(null);
      await loadAll();
    } catch (e: any) {
      setErr(e.message);
    }
  }

  async function handleSaveAnswers(appId: string) {
    setErr("");
    try {
      const updated = await apiFetch(`/applications/${appId}/answer-questions`, {
        method: "POST",
        body: JSON.stringify({ answers, save_to_profile_qa: true, submit_after_save: false }),
      });
      setInspectApp(updated);
      setMsg("Answers saved securely to your Q&A bank & form updated.");
      await loadAll();
    } catch (e: any) {
      setErr(e.message);
    }
  }

  async function handleStatusChange(appId: string, status: string) {
    await apiFetch(`/applications/${appId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    });
    await loadAll();
  }

  async function openInterviewPrep(jobId: string) {
    const prep = await apiFetch(`/dashboard/interview-prep/${jobId}`, { method: "POST" });
    setPrepData(prep);
  }

  const kpis = summary
    ? [
        { label: "Jobs Discovered", value: summary.total_jobs_discovered },
        { label: "Matching Profile", value: summary.jobs_matching_profile },
        { label: "Submitted", value: summary.applications_submitted },
        { label: "Pending Review", value: summary.applications_pending_review },
        { label: "Failed", value: summary.applications_failed },
        { label: "Shortlisted", value: summary.shortlisted_applications },
        { label: "Interviews", value: summary.interview_invitations },
        { label: "Rejected", value: summary.rejected_applications },
        { label: "Duplicates Avoided", value: summary.duplicate_jobs_avoided },
      ]
    : [];

  return (
    <AppShell
      title="Application Tracking Dashboard & AI Intelligence"
      subtitle="Monitor submissions, approve pending applications, answer flagged screening questions, and track outcomes."
    >
      <div className="space-y-6">
        {msg && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm">{msg}</div>}
        {err && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">{err}</div>}

        {/* KPI Grid */}
        <section className="grid grid-cols-3 sm:grid-cols-5 lg:grid-cols-9 gap-3">
          {kpis.map((k) => (
            <div key={k.label} className="bg-white rounded-xl border border-slate-200 p-3">
              <div className="text-[11px] text-slate-500 leading-tight">{k.label}</div>
              <div className="text-xl font-bold text-slate-900 mt-1">{k.value}</div>
            </div>
          ))}
        </section>

        {/* Filters */}
        <section className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap gap-3 items-center">
          <input
            placeholder="Filter company..."
            value={filters.company}
            onChange={(e) => setFilters({ ...filters, company: e.target.value })}
            className="px-3 py-1.5 border border-slate-300 rounded-lg text-xs"
          />
          <input
            placeholder="Filter role..."
            value={filters.role}
            onChange={(e) => setFilters({ ...filters, role: e.target.value })}
            className="px-3 py-1.5 border border-slate-300 rounded-lg text-xs"
          />
          <input
            placeholder="Filter location..."
            value={filters.location}
            onChange={(e) => setFilters({ ...filters, location: e.target.value })}
            className="px-3 py-1.5 border border-slate-300 rounded-lg text-xs"
          />
          <select
            value={filters.status}
            onChange={(e) => setFilters({ ...filters, status: e.target.value })}
            className="px-3 py-1.5 border border-slate-300 rounded-lg text-xs bg-white"
          >
            <option value="">All Statuses</option>
            {["PENDING_REVIEW", "NEEDS_USER_INPUT", "PAUSED_CAPTCHA", "SUBMISSION_UNCONFIRMED", "SUBMITTED", "SHORTLISTED", "INTERVIEW", "REJECTED", "FAILED", "RESUME_READY"].map((s) => (
              <option key={s} value={s}>{s.replace(/_/g, " ")}</option>
            ))}
          </select>
          <button onClick={() => loadAll()} className="px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-semibold">
            Apply Filters
          </button>
        </section>

        {/* Application Tracking Table */}
        <section className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase">
                <tr>
                  <th className="py-3 px-4">Company &amp; Role</th>
                  <th className="py-3 px-3">Location</th>
                  <th className="py-3 px-3">Match</th>
                  <th className="py-3 px-3">Resume</th>
                  <th className="py-3 px-3">Platform</th>
                  <th className="py-3 px-3">Status</th>
                  <th className="py-3 px-3">Confirmation / Follow-Up</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {apps.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="py-10 text-center text-slate-500">
                      No tracked applications yet. Go to{" "}
                      <Link href="/jobs" className="text-indigo-600 font-semibold underline">
                        Job Discovery
                      </Link>{" "}
                      to discover jobs and prepare/submit applications.
                    </td>
                  </tr>
                ) : (
                  apps.map((a) => (
                    <tr key={a.id} className="hover:bg-slate-50/70">
                      <td className="py-3 px-4">
                        <div className="font-bold text-slate-900">{a.company}</div>
                        <Link href={`/jobs/${a.job_id}`} className="text-indigo-600 hover:underline font-medium">
                          {a.job_title}
                        </Link>
                        {a.salary_text && <div className="text-[11px] text-emerald-700">{a.salary_text}</div>}
                      </td>
                      <td className="py-3 px-3 text-slate-600">{a.location || "—"}</td>
                      <td className="py-3 px-3 font-bold text-slate-900">{a.match_score ?? 0}%</td>
                      <td className="py-3 px-3">
                        {a.resume_id ? (
                          <div className="flex items-center gap-1.5">
                            <Link href={`/resumes?resume_id=${a.resume_id}`} className="text-indigo-600 hover:underline font-medium">
                              ATS {a.ats_score}%
                            </Link>
                            <button
                              onClick={() => downloadProtectedFile(`/resumes/${a.resume_id}/download/pdf`, `resume_${a.company}.pdf`)}
                              title="Download Tailored PDF"
                              className="p-1 rounded hover:bg-slate-200"
                            >
                              <FileText className="w-3.5 h-3.5 text-slate-600" />
                            </button>
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="py-3 px-3">
                        <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700">{a.source_platform}</span>
                        {a.is_sandbox && <span className="ml-1 text-[10px] text-indigo-600 font-semibold">Sandbox</span>}
                      </td>
                      <td className="py-3 px-3">
                        <select
                          value={a.status}
                          onChange={(e) => handleStatusChange(a.id, e.target.value)}
                          className={`px-2 py-1 rounded-lg border text-[11px] font-semibold ${STATUS_COLORS[a.status] || "bg-slate-100"}`}
                        >
                          {[
                            "RESUME_READY", "NEEDS_USER_INPUT", "PENDING_REVIEW", "PAUSED_CAPTCHA", "SUBMISSION_UNCONFIRMED",
                            "SUBMITTED", "SHORTLISTED", "INTERVIEW", "OFFER", "REJECTED", "FAILED",
                          ].map((st) => (
                            <option key={st} value={st}>{st.replace(/_/g, " ")}</option>
                          ))}
                        </select>
                      </td>
                      <td className="py-3 px-3 text-[11px] text-slate-600">
                        {a.confirmation_id && <div className="font-mono font-semibold text-emerald-700">{a.confirmation_id}</div>}
                        {a.applied_at && <div>Applied: {new Date(a.applied_at).toLocaleDateString()}</div>}
                        {a.follow_up_date && <div>Follow-up: {new Date(a.follow_up_date).toLocaleDateString()}</div>}
                        {a.error_message && <div className="text-rose-600 truncate max-w-[180px]">{a.error_message}</div>}
                      </td>
                      <td className="py-3 px-4 text-right space-x-1.5 whitespace-nowrap">
                        <button
                          onClick={() => {
                            setInspectApp(a);
                            setAnswers({});
                          }}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 font-semibold hover:bg-slate-100"
                        >
                          <Eye className="w-3.5 h-3.5" /> Inspect
                        </button>
                        {(a.status === "PENDING_REVIEW" || a.status === "RESUME_READY") && (
                          <button
                            onClick={() => handleApproveSubmit(a.id)}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-indigo-600 text-white font-semibold hover:bg-indigo-700"
                          >
                            <Send className="w-3.5 h-3.5" /> Approve &amp; Submit
                          </button>
                        )}
                        {(a.status === "SHORTLISTED" || a.status === "INTERVIEW") && (
                          <button
                            onClick={() => openInterviewPrep(a.job_id)}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-emerald-600 text-white font-semibold"
                          >
                            <Sparkles className="w-3.5 h-3.5" /> Prep
                          </button>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>

        {/* AI Application Intelligence Panel */}
        {intel && (
          <section className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <h2 className="font-bold text-slate-900 flex items-center gap-2">
                <Brain className="w-5 h-5 text-indigo-600" /> AI Application Intelligence &amp; Market Learning
              </h2>
              <span className="text-xs px-2.5 py-1 rounded-full bg-slate-100 text-slate-600 font-medium">
                Advisory Only — Never modifies Master Profile without consent
              </span>
            </div>

            <div className="grid md:grid-cols-3 gap-4 text-xs">
              <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
                <div className="font-bold text-slate-800">Top Matching Categories</div>
                {intel.top_matching_categories?.length ? (
                  intel.top_matching_categories.map((c: any) => (
                    <div key={c.category} className="flex justify-between">
                      <span>{c.category} ({c.job_count})</span>
                      <strong className="text-indigo-600">{c.avg_match_score}% avg</strong>
                    </div>
                  ))
                ) : (
                  <p className="text-slate-500">Discover jobs to compute category affinity.</p>
                )}
              </div>

              <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
                <div className="font-bold text-slate-800">High-Demand Skills to Learn</div>
                {intel.skills_to_learn?.length ? (
                  <div className="flex flex-wrap gap-1.5">
                    {intel.skills_to_learn.map((s: any) => (
                      <span key={s.skill} className="px-2 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200">
                        {s.skill} ({s.demand_count} JDs)
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="text-slate-500">Your profile covers the top requested skills.</p>
                )}
              </div>

              <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-1.5">
                <div className="font-bold text-slate-800">Master Resume Recommendations</div>
                {intel.master_resume_recommendations?.map((tip: string, idx: number) => (
                  <div key={idx} className="text-slate-700">• {tip}</div>
                ))}
              </div>
            </div>
          </section>
        )}

        {/* Inspect / Review / Answer Modal */}
        {inspectApp && (
          <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
            <div className="bg-white rounded-2xl max-w-2xl w-full max-h-[90vh] overflow-y-auto p-6 space-y-4">
              <div className="flex items-start justify-between">
                <div>
                  <h3 className="font-bold text-lg">{inspectApp.job_title}</h3>
                  <p className="text-xs text-slate-500">
                    {inspectApp.company} · Status: <strong>{inspectApp.status}</strong>
                  </p>
                </div>
                <button onClick={() => setInspectApp(null)} className="text-sm text-slate-500 hover:text-slate-900">
                  Close ✕
                </button>
              </div>

              {inspectApp.unanswered_questions?.length > 0 && (
                <div className="p-4 rounded-xl bg-amber-50 border border-amber-200 space-y-3">
                  <div className="font-bold text-xs text-amber-900 flex items-center gap-1.5">
                    <AlertTriangle className="w-4 h-4" />
                    Clarification Required ({inspectApp.unanswered_questions.length} Questions)
                  </div>
                  {inspectApp.unanswered_questions.map((q: any) => (
                    <div key={q.field_name} className="space-y-1">
                      <label className="block text-xs font-semibold text-slate-800">{q.label}</label>
                      <div className="text-[11px] text-amber-800">{q.reason}</div>
                      <input
                        value={answers[q.field_name] || ""}
                        onChange={(e) => setAnswers({ ...answers, [q.field_name]: e.target.value })}
                        placeholder="Enter your verified answer..."
                        className="w-full px-3 py-1.5 border border-amber-300 rounded-lg text-xs bg-white"
                      />
                    </div>
                  ))}
                  <button
                    onClick={() => handleSaveAnswers(inspectApp.id)}
                    className="px-4 py-2 rounded-lg bg-amber-700 text-white text-xs font-semibold"
                  >
                    Save Answers to Profile Q&amp;A &amp; Re-Validate
                  </button>
                </div>
              )}

              <div>
                <div className="text-xs font-bold text-slate-700 mb-2">
                  Intelligent Form Field Mapping ({inspectApp.form_mapping?.length || 0} fields)
                </div>
                <div className="space-y-1.5 text-xs max-h-64 overflow-y-auto">
                  {(inspectApp.form_mapping || []).map((f: any, i: number) => (
                    <div key={i} className="p-2 rounded-lg bg-slate-50 border border-slate-200 flex justify-between gap-4">
                      <div>
                        <div className="font-semibold text-slate-800">{f.label}</div>
                        <div className="text-[10px] text-slate-500">
                          Key: {f.canonical_key || "custom"} · Source: {f.source || "missing"}
                        </div>
                      </div>
                      <div className="text-right font-mono text-[11px] text-slate-700 max-w-[260px] truncate">
                        {f.value ? String(f.value) : <span className="text-amber-700">Needs Input</span>}
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="flex flex-wrap justify-between items-center gap-2 pt-3 border-t border-slate-200">
                <a
                  href={inspectApp.apply_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-600 hover:underline"
                >
                  Open Portal URL <ExternalLink className="w-3.5 h-3.5" />
                </a>
                <div className="flex gap-2">
                  {inspectApp.status === "PENDING_REVIEW" && (
                    <button
                      onClick={() => handleApproveSubmit(inspectApp.id)}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-indigo-600 text-white text-xs font-semibold"
                    >
                      <CheckCircle2 className="w-4 h-4" /> Approve &amp; Submit Application
                    </button>
                  )}
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Interview Prep Modal */}
        {prepData && (
          <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
            <div className="bg-white rounded-2xl max-w-2xl w-full max-h-[85vh] overflow-y-auto p-6 space-y-4">
              <div className="flex justify-between items-start">
                <div>
                  <h3 className="font-bold text-lg">Interview Prep: {prepData.job_title}</h3>
                  <p className="text-xs text-slate-500">{prepData.company} · {prepData.ai_engine_used}</p>
                </div>
                <button onClick={() => setPrepData(null)} className="text-sm text-slate-500">Close ✕</button>
              </div>
              <div className="space-y-3 text-xs">
                <div>
                  <h4 className="font-bold text-slate-900 mb-1">Technical Topics</h4>
                  <ul className="list-disc list-inside space-y-1 text-slate-700">
                    {prepData.technical_topics?.map((t: string, i: number) => <li key={i}>{t}</li>)}
                  </ul>
                </div>
                <div>
                  <h4 className="font-bold text-slate-900 mb-1">Verified Project Talking Points</h4>
                  <ul className="list-disc list-inside space-y-1 text-slate-700">
                    {prepData.project_talking_points?.map((t: string, i: number) => <li key={i}>{t}</li>)}
                  </ul>
                </div>
                <div>
                  <h4 className="font-bold text-slate-900 mb-1">Behavioral STAR Prompts</h4>
                  <ul className="list-disc list-inside space-y-1 text-slate-700">
                    {prepData.behavioral_prompts?.map((t: string, i: number) => <li key={i}>{t}</li>)}
                  </ul>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </AppShell>
  );
}

