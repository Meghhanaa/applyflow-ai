"use client";

import React, { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft, Bot, CheckCircle2, FileText, ShieldAlert, Sparkles } from "lucide-react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

export default function JobDetailPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [job, setJob] = useState<any>(null);
  const [resumes, setResumes] = useState<any[]>([]);
  const [prep, setPrep] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function load() {
    const [j, r] = await Promise.all([
      apiFetch(`/jobs/${id}`),
      apiFetch(`/resumes?job_id=${id}`),
    ]);
    setJob(j);
    setResumes(r.resumes || []);
  }

  useEffect(() => {
    if (id) load().catch((e) => setErr(e.message));
  }, [id]);

  async function generateResume() {
    setBusy(true);
    setErr("");
    try {
      const r = await apiFetch("/resumes/generate", {
        method: "POST",
        body: JSON.stringify({ job_id: id }),
      });
      setMsg(`Generated tailored ATS resume (${r.template_category}, ATS Score: ${r.ats_score}%).`);
      await load();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function runApplication() {
    setBusy(true);
    setErr("");
    try {
      const app = await apiFetch("/applications/process", {
        method: "POST",
        body: JSON.stringify({ job_id: id }),
      });
      setMsg(`Application pipeline finished with status: ${app.status}`);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function loadInterviewPrep() {
    setBusy(true);
    try {
      const data = await apiFetch(`/dashboard/interview-prep/${id}`, { method: "POST" });
      setPrep(data);
    } finally {
      setBusy(false);
    }
  }

  if (!job) {
    return (
      <AppShell title="Job Details & AI Match Analysis">
        <div className="p-8 text-sm text-slate-500">Loading job analysis...</div>
      </AppShell>
    );
  }

  const m = job.match || {};
  const jd = job.jd_analysis || {};

  return (
    <AppShell title={job.title} subtitle={`${job.company} · ${job.location || "Remote"} · ${job.source_platform}`}>
      <div className="space-y-6">
        <button onClick={() => router.push("/jobs")} className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-slate-900">
          <ArrowLeft className="w-3.5 h-3.5" /> Back to Job Discovery
        </button>

        {msg && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm">{msg}</div>}
        {err && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">{err}</div>}

        {/* Match Overview */}
        <div className="bg-white rounded-2xl border border-slate-200 p-6 grid lg:grid-cols-3 gap-6">
          <div>
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-500">Compatibility Score</div>
            <div className="text-4xl font-bold text-indigo-600 mt-1">{m.overall_score ?? 0}%</div>
            <div className="text-sm font-semibold text-slate-800 mt-1">{(m.classification || "").replace("_", " ")}</div>
            <div className="text-xs text-slate-500 mt-2">
              Recommended Template: <strong>{m.recommended_template}</strong>
            </div>
          </div>

          <div className="space-y-2 text-xs">
            <div className="font-semibold text-slate-700">Score Breakdown</div>
            {Object.entries(m.breakdown || {}).map(([k, v]: any) => (
              <div key={k} className="flex items-center justify-between gap-3">
                <span className="capitalize text-slate-600">{k.replace("_", " ")}</span>
                <div className="flex items-center gap-2 w-40">
                  <div className="flex-1 h-1.5 bg-slate-100 rounded-full overflow-hidden">
                    <div className="h-full bg-indigo-600 rounded-full" style={{ width: `${v}%` }} />
                  </div>
                  <span className="font-semibold w-8 text-right">{v}%</span>
                </div>
              </div>
            ))}
          </div>

          <div className="flex flex-col justify-center gap-2.5">
            <button
              onClick={generateResume}
              disabled={busy}
              className="w-full py-2.5 px-4 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-sm font-semibold flex items-center justify-center gap-2"
            >
              <FileText className="w-4 h-4" /> Generate Tailored ATS Resume
            </button>
            <button
              onClick={runApplication}
              disabled={busy || job.is_expired || job.is_suspicious}
              className="w-full py-2.5 px-4 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold flex items-center justify-center gap-2 disabled:opacity-50"
            >
              <Bot className="w-4 h-4" /> Run Application Workflow
            </button>
            <button
              onClick={loadInterviewPrep}
              disabled={busy}
              className="w-full py-2 px-4 rounded-xl border border-slate-300 text-slate-700 text-xs font-semibold flex items-center justify-center gap-2 hover:bg-slate-50"
            >
              <Sparkles className="w-3.5 h-3.5" /> Generate Interview Prep Pack
            </button>
          </div>
        </div>

        {/* Eligibility & Skills */}
        <div className="grid md:grid-cols-2 gap-6">
          <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-3">
            <h3 className="font-bold text-sm text-slate-900">Matched Skills ({(m.matched_skills || []).length})</h3>
            <div className="flex flex-wrap gap-1.5">
              {(m.matched_skills || []).map((s: string) => (
                <span key={s} className="px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-700 text-xs font-medium inline-flex items-center gap-1">
                  <CheckCircle2 className="w-3 h-3" /> {s}
                </span>
              ))}
            </div>
            <h3 className="font-bold text-sm text-slate-900 pt-2">Missing / Gap Skills ({(m.missing_skills || []).length})</h3>
            <div className="flex flex-wrap gap-1.5">
              {(m.missing_skills || []).map((s: string) => (
                <span key={s} className="px-2.5 py-1 rounded-full bg-amber-50 text-amber-800 text-xs font-medium">
                  {s}
                </span>
              ))}
            </div>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-3">
            <h3 className="font-bold text-sm text-slate-900">Eligibility &amp; Extracted JD Requirements</h3>
            <div className="text-xs text-slate-600 space-y-1">
              <div>Min Experience Required: <strong>{jd.min_experience_years ?? "Not specified"} yrs</strong></div>
              <div>Work Mode: <strong>{jd.work_mode || job.work_mode}</strong></div>
              <div>Education: <strong>{(jd.education_requirements || []).join(", ") || "Not specified"}</strong></div>
              <div>AI Analyzer: <strong>{jd.ai_engine_used}</strong></div>
            </div>
            {(m.eligibility_gaps || []).length > 0 && (
              <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 space-y-1">
                <div className="font-semibold flex items-center gap-1"><ShieldAlert className="w-4 h-4" /> Eligibility Gaps</div>
                {m.eligibility_gaps.map((g: string, i: number) => <div key={i}>• {g}</div>)}
              </div>
            )}
          </div>
        </div>

        {/* Tailored Resumes for this Job */}
        {resumes.length > 0 && (
          <div className="bg-white rounded-2xl border border-slate-200 p-6">
            <h3 className="font-bold text-sm text-slate-900 mb-3">Generated Resumes for this Job ({resumes.length})</h3>
            <div className="space-y-2">
              {resumes.map((r) => (
                <div key={r.id} className="p-3 rounded-xl bg-slate-50 border border-slate-200 flex items-center justify-between">
                  <div className="text-xs">
                    <strong>v{r.version_number} · {r.template_category}</strong> — ATS Score: <strong>{r.ats_score}%</strong>
                  </div>
                  <button onClick={() => router.push(`/resumes?resume_id=${r.id}`)} className="text-xs font-semibold text-indigo-600 hover:underline">
                    Preview &amp; Download →
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Interview Prep */}
        {prep && (
          <div className="bg-indigo-50/70 rounded-2xl border border-indigo-200 p-6 space-y-3">
            <h3 className="font-bold text-slate-900">AI Interview Preparation Pack ({prep.ai_engine_used})</h3>
            <div className="grid md:grid-cols-2 gap-4 text-xs">
              <div>
                <div className="font-semibold text-indigo-950 mb-1">Technical Deep-Dive Topics</div>
                <ul className="list-disc list-inside space-y-1 text-slate-700">
                  {prep.technical_topics?.map((t: string, i: number) => <li key={i}>{t}</li>)}
                </ul>
              </div>
              <div>
                <div className="font-semibold text-indigo-950 mb-1">Project Talking Points (Verified)</div>
                <ul className="list-disc list-inside space-y-1 text-slate-700">
                  {prep.project_talking_points?.map((t: string, i: number) => <li key={i}>{t}</li>)}
                </ul>
              </div>
            </div>
          </div>
        )}

        {/* Full JD */}
        <div className="bg-white rounded-2xl border border-slate-200 p-6">
          <h3 className="font-bold text-sm text-slate-900 mb-3">Complete Job Description</h3>
          <pre className="whitespace-pre-wrap font-sans text-sm text-slate-700 leading-relaxed">{job.description_clean}</pre>
        </div>
      </div>
    </AppShell>
  );
}

