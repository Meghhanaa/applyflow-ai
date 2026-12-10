"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { CheckCircle2, Download, FileText, ShieldCheck, Sparkles } from "lucide-react";
import AppShell from "@/components/AppShell";
import { apiFetch, downloadProtectedFile } from "@/lib/api";

function ResumesInner() {
  const params = useSearchParams();
  const initialId = params.get("resume_id");
  const [resumes, setResumes] = useState<any[]>([]);
  const [jobs, setJobs] = useState<any[]>([]);
  const [templates, setTemplates] = useState<any[]>([]);
  const [selectedResume, setSelectedResume] = useState<any>(null);
  const [selectedJobId, setSelectedJobId] = useState("");
  const [templateOverride, setTemplateOverride] = useState("");
  const [generating, setGenerating] = useState(false);

  async function loadAll() {
    const [rRes, jRes, tRes] = await Promise.all([
      apiFetch("/resumes"),
      apiFetch("/jobs"),
      apiFetch("/resumes/templates"),
    ]);
    const list = rRes.resumes || [];
    setResumes(list);
    setJobs(jRes.jobs || []);
    setTemplates(tRes.templates || []);
    if (jRes.jobs?.length && !selectedJobId) setSelectedJobId(jRes.jobs[0].id);
    if (initialId) {
      const found = list.find((item: any) => item.id === initialId);
      if (found) setSelectedResume(found);
    } else if (list.length > 0 && !selectedResume) {
      setSelectedResume(list[0]);
    }
  }

  useEffect(() => {
    loadAll().catch(() => {});
  }, []);

  async function handleGenerate() {
    if (!selectedJobId) return;
    setGenerating(true);
    try {
      const created = await apiFetch("/resumes/generate", {
        method: "POST",
        body: JSON.stringify({
          job_id: selectedJobId,
          template_override: templateOverride || null,
        }),
      });
      setSelectedResume(created);
      await loadAll();
    } finally {
      setGenerating(false);
    }
  }

  return (
    <AppShell
      title="JD-Specific ATS Resume Generator & Preview"
      subtitle="Every job receives a custom, single-column ATS PDF & DOCX grounded strictly in your verified Master Profile."
    >
      <div className="space-y-6">
        {/* Generator Controls */}
        <div className="bg-white rounded-2xl border border-slate-200 p-5 flex flex-wrap items-end gap-3">
          <div className="flex-1 min-w-[220px]">
            <label className="block text-xs font-semibold text-slate-600 mb-1">Target Job</label>
            <select
              value={selectedJobId}
              onChange={(e) => setSelectedJobId(e.target.value)}
              className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm bg-white"
            >
              {jobs.map((j) => (
                <option key={j.id} value={j.id}>
                  {j.title} — {j.company} ({j.match?.overall_score ?? 0}%)
                </option>
              ))}
            </select>
          </div>
          <div className="min-w-[220px]">
            <label className="block text-xs font-semibold text-slate-600 mb-1">Role Template (Auto or Manual)</label>
            <select
              value={templateOverride}
              onChange={(e) => setTemplateOverride(e.target.value)}
              className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm bg-white"
            >
              <option value="">Auto-select from JD</option>
              {templates.map((t) => (
                <option key={t.name} value={t.name}>{t.name}</option>
              ))}
            </select>
          </div>
          <button
            onClick={handleGenerate}
            disabled={generating || !selectedJobId}
            className="px-5 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold flex items-center gap-2 disabled:opacity-50"
          >
            <Sparkles className="w-4 h-4" />
            {generating ? "Generating..." : "Generate Tailored Resume"}
          </button>
        </div>

        <div className="grid lg:grid-cols-3 gap-6">
          {/* Generated Resume List */}
          <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-2 h-fit">
            <h2 className="font-bold text-sm text-slate-900 px-2 pb-2 border-b border-slate-100">
              Tailored Resumes ({resumes.length})
            </h2>
            {resumes.length === 0 ? (
              <p className="text-xs text-slate-500 p-2">No resumes generated yet. Select a job above and click Generate.</p>
            ) : (
              resumes.map((r) => (
                <button
                  key={r.id}
                  onClick={() => setSelectedResume(r)}
                  className={`w-full text-left p-3 rounded-xl border transition ${
                    selectedResume?.id === r.id
                      ? "bg-indigo-50 border-indigo-300"
                      : "bg-slate-50/50 border-slate-200 hover:bg-slate-50"
                  }`}
                >
                  <div className="font-semibold text-xs text-slate-900 truncate">{r.job_title}</div>
                  <div className="text-[11px] text-slate-500 truncate">{r.company} · v{r.version_number}</div>
                  <div className="mt-1 flex items-center justify-between text-[11px]">
                    <span className="text-indigo-700 font-medium">{r.template_category}</span>
                    <span className="font-bold text-emerald-700">ATS {r.ats_score}%</span>
                  </div>
                </button>
              ))
            )}
          </div>

          {/* Resume Preview & Audit */}
          <div className="lg:col-span-2 space-y-4">
            {selectedResume ? (
              <>
                <div className="bg-white rounded-2xl border border-slate-200 p-5 flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <div className="text-sm font-bold text-slate-900">
                      {selectedResume.job_title} — {selectedResume.company}
                    </div>
                    <div className="text-xs text-slate-500 flex items-center gap-3 mt-1">
                      <span>Template: <strong>{selectedResume.template_category}</strong></span>
                      <span>ATS Score: <strong className="text-emerald-700">{selectedResume.ats_score}%</strong></span>
                      <span className="inline-flex items-center gap-1 text-emerald-700">
                        <ShieldCheck className="w-3.5 h-3.5" />
                        {selectedResume.factual_audit_passed ? "Factual Audit Passed" : "Review Notes"}
                      </span>
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <button
                      onClick={() => downloadProtectedFile(`/resumes/${selectedResume.id}/download/pdf`, `resume_${selectedResume.id.slice(0, 6)}.pdf`)}
                      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold"
                    >
                      <Download className="w-3.5 h-3.5" /> PDF
                    </button>
                    <button
                      onClick={() => downloadProtectedFile(`/resumes/${selectedResume.id}/download/docx`, `resume_${selectedResume.id.slice(0, 6)}.docx`)}
                      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 text-slate-700 text-xs font-semibold hover:bg-slate-50"
                    >
                      <FileText className="w-3.5 h-3.5" /> DOCX
                    </button>
                  </div>
                </div>

                {/* Keyword Coverage */}
                <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-2">
                  <div className="text-xs font-bold text-slate-700">ATS Keyword Coverage</div>
                  <div className="flex flex-wrap gap-1.5">
                    {(selectedResume.matched_keywords || []).map((k: string) => (
                      <span key={k} className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 text-[11px] inline-flex items-center gap-1">
                        <CheckCircle2 className="w-3 h-3" /> {k}
                      </span>
                    ))}
                    {(selectedResume.missing_keywords || []).map((k: string) => (
                      <span key={k} className="px-2 py-0.5 rounded bg-amber-50 text-amber-800 text-[11px]">
                        Not in profile: {k}
                      </span>
                    ))}
                  </div>
                </div>

                {/* Single-Column ATS Paper Preview */}
                <div className="bg-white rounded-2xl border border-slate-200 p-8 shadow-sm space-y-5">
                  <div className="border-b border-slate-200 pb-4">
                    <h2 className="text-2xl font-bold text-slate-900">
                      {selectedResume.tailored_content?.header?.full_name}
                    </h2>
                    <p className="text-xs text-slate-600 mt-1">
                      {[
                        selectedResume.tailored_content?.header?.location,
                        selectedResume.tailored_content?.header?.email,
                        selectedResume.tailored_content?.header?.phone,
                        selectedResume.tailored_content?.header?.linkedin_url,
                        selectedResume.tailored_content?.header?.github_url,
                      ]
                        .filter(Boolean)
                        .join(" | ")}
                    </p>
                  </div>

                  <div>
                    <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800 border-b border-slate-200 pb-1 mb-2">
                      Professional Summary
                    </h3>
                    <p className="text-sm text-slate-700 leading-relaxed">{selectedResume.tailored_summary}</p>
                  </div>

                  {selectedResume.tailored_content?.skills_by_category && (
                    <div>
                      <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800 border-b border-slate-200 pb-1 mb-2">
                        Technical Skills
                      </h3>
                      <div className="space-y-1 text-xs text-slate-700">
                        {Object.entries(selectedResume.tailored_content.skills_by_category).map(([cat, sks]: any) => (
                          <div key={cat}>
                            <strong>{cat}:</strong> {(sks || []).join(", ")}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {selectedResume.tailored_content?.experiences?.length > 0 && (
                    <div>
                      <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800 border-b border-slate-200 pb-1 mb-2">
                        Professional Experience
                      </h3>
                      <div className="space-y-3">
                        {selectedResume.tailored_content.experiences.map((exp: any, idx: number) => (
                          <div key={idx}>
                            <div className="text-sm font-bold text-slate-900">
                              {exp.title} — {exp.company}{" "}
                              <span className="font-normal text-xs text-slate-500">
                                ({exp.start_date} – {exp.end_date})
                              </span>
                            </div>
                            <ul className="list-disc list-inside text-xs text-slate-700 mt-1 space-y-0.5">
                              {(exp.bullets || []).map((b: string, i: number) => <li key={i}>{b}</li>)}
                            </ul>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {selectedResume.tailored_content?.projects?.length > 0 && (
                    <div>
                      <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800 border-b border-slate-200 pb-1 mb-2">
                        Key Projects
                      </h3>
                      <div className="space-y-2">
                        {selectedResume.tailored_content.projects.map((p: any, idx: number) => (
                          <div key={idx} className="text-xs text-slate-700">
                            <div className="font-bold text-slate-900">
                              {p.name} {p.technologies?.length ? `[${p.technologies.join(", ")}]` : ""}
                            </div>
                            {p.description && <p className="mt-0.5">{p.description}</p>}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {selectedResume.cover_letter_text && (
                    <div className="pt-4 border-t border-slate-200">
                      <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800 mb-2">
                        Tailored Cover Letter
                      </h3>
                      <pre className="whitespace-pre-wrap font-sans text-xs text-slate-700 bg-slate-50 p-4 rounded-xl">
                        {selectedResume.cover_letter_text}
                      </pre>
                    </div>
                  )}
                </div>
              </>
            ) : (
              <div className="bg-white rounded-2xl border border-slate-200 p-12 text-center text-sm text-slate-500">
                Select or generate a tailored resume to preview and download PDF/DOCX.
              </div>
            )}
          </div>
        </div>
      </div>
    </AppShell>
  );
}

export default function ResumesPage() {
  return (
    <Suspense fallback={<div className="p-8 text-sm">Loading...</div>}>
      <ResumesInner />
    </Suspense>
  );
}

