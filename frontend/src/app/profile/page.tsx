"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  Award,
  Briefcase,
  CheckCircle2,
  Code2,
  FolderGit2,
  GraduationCap,
  HelpCircle,
  History,
  Plus,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

export default function MasterProfilePage() {
  const [profile, setProfile] = useState<any>(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  // Core editable fields
  const [headline, setHeadline] = useState("");
  const [summary, setSummary] = useState("");
  const [fullName, setFullName] = useState("");
  const [address, setAddress] = useState("");
  const [portfolioUrl, setPortfolioUrl] = useState("");

  // Quick-add form states
  const [newSkill, setNewSkill] = useState({ name: "", category: "Programming Language", proficiency: "Advanced" });
  const [newEdu, setNewEdu] = useState({ institution: "", degree: "", field_of_study: "", start_year: "2018", end_year: "2022", cgpa: "" });
  const [newExp, setNewExp] = useState({ company: "", title: "", location: "", start_date: "", end_date: "", is_current: false, responsibilities: "", achievements: "", technologies: "" });
  const [newProj, setNewProj] = useState({ name: "", description: "", technologies: "", github_url: "", live_url: "", achievements: "" });
  const [newCert, setNewCert] = useState({ name: "", issuer: "", issue_year: "", kind: "certification" });
  const [newQA, setNewQA] = useState({ question_pattern: "", answer: "", is_sensitive: true });
  const [newVerName, setNewVerName] = useState("");

  async function refresh() {
    const p = await apiFetch("/profile");
    setProfile(p);
    setHeadline(p.headline || "");
    setSummary(p.summary || "");
    setFullName(p.personal_info?.full_name || "");
    setAddress(p.personal_info?.address || "");
    setPortfolioUrl(p.personal_info?.portfolio_url || "");
  }

  useEffect(() => {
    refresh().catch((e) => setErr(e.message));
  }, []);

  async function saveCore(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    try {
      await apiFetch("/profile/core", {
        method: "PUT",
        body: JSON.stringify({
          headline,
          summary,
          personal_info: { full_name: fullName, address, portfolio_url: portfolioUrl },
        }),
      });
      setMsg("Core master profile saved.");
      await refresh();
    } catch (e: any) {
      setErr(e.message);
    }
  }

  async function verifyAll() {
    await apiFetch("/profile/verify-all", { method: "POST" });
    setMsg("All extracted & saved profile entries marked as Verified.");
    await refresh();
  }

  async function addItem(endpoint: string, body: any, reset: () => void) {
    setErr("");
    try {
      await apiFetch(endpoint, { method: "POST", body: JSON.stringify(body) });
      reset();
      setMsg("Profile entry added.");
      await refresh();
    } catch (e: any) {
      setErr(e.message);
    }
  }

  async function deleteItem(endpoint: string) {
    setErr("");
    await apiFetch(endpoint, { method: "DELETE" });
    await refresh();
  }

  if (!profile) {
    return (
      <AppShell title="Master Profile Management" subtitle="Loading your centralized verified profile...">
        <div className="p-8 text-sm text-slate-500">Loading profile...</div>
      </AppShell>
    );
  }

  return (
    <AppShell
      title="Master Profile Management"
      subtitle="Single source of truth reused across every JD-specific resume and application form."
    >
      <div className="space-y-6">
        {msg && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm">{msg}</div>}
        {err && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">{err}</div>}

        {/* Completeness & Verify Banner */}
        <div className="bg-white rounded-2xl border border-slate-200 p-5 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <div className="h-12 w-12 rounded-xl bg-indigo-50 text-indigo-700 font-bold flex items-center justify-center">
              {profile.completeness_score}%
            </div>
            <div>
              <div className="font-bold text-slate-900">
                Computed Experience: {profile.computed?.total_experience_years || 0} years
              </div>
              <div className="text-xs text-slate-500">
                Current Role: {profile.computed?.current_title || "Not specified"} at{" "}
                {profile.computed?.current_company || "Not specified"}
              </div>
            </div>
          </div>
          <button
            onClick={verifyAll}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold"
          >
            <ShieldCheck className="w-4 h-4" /> Verify All Fields
          </button>
        </div>

        {profile.missing_fields?.length > 0 && (
          <div className="p-4 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 flex items-center gap-2 flex-wrap">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span className="font-semibold">Missing fields flagged:</span>
            {profile.missing_fields.map((m: any) => (
              <span key={m.field} className="px-2 py-0.5 rounded bg-white border border-amber-200">
                {m.label}
              </span>
            ))}
          </div>
        )}

        {/* Core Personal Info & Summary */}
        <form onSubmit={saveCore} className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
          <h2 className="font-bold text-slate-900">Personal Identity &amp; Summary</h2>
          <div className="grid sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Full Name</label>
              <input value={fullName} onChange={(e) => setFullName(e.target.value)} className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Headline</label>
              <input value={headline} onChange={(e) => setHeadline(e.target.value)} placeholder="Senior Backend & AI Engineer" className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Street Address (Encrypted at rest)</label>
              <input value={address} onChange={(e) => setAddress(e.target.value)} className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Portfolio / Website URL</label>
              <input value={portfolioUrl} onChange={(e) => setPortfolioUrl(e.target.value)} className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm" />
            </div>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Master Professional Summary</label>
            <textarea rows={3} value={summary} onChange={(e) => setSummary(e.target.value)} className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm" />
          </div>
          <button type="submit" className="px-4 py-2 rounded-lg bg-slate-900 text-white text-sm font-semibold">
            Save Personal &amp; Summary
          </button>
        </form>

        {/* Skills */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
          <h2 className="font-bold text-slate-900 flex items-center gap-2">
            <Code2 className="w-4 h-4 text-indigo-600" /> Technical Skills ({profile.skills.length})
          </h2>
          <div className="flex flex-wrap gap-2">
            {profile.skills.map((s: any) => (
              <span key={s.id} className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-slate-100 text-xs font-medium text-slate-800">
                {s.verified && <CheckCircle2 className="w-3 h-3 text-emerald-600" />}
                {s.name}
                <span className="text-slate-400">({s.category})</span>
                <button onClick={() => deleteItem(`/profile/skills/${s.id}`)} className="text-slate-400 hover:text-rose-600">
                  <Trash2 className="w-3 h-3" />
                </button>
              </span>
            ))}
          </div>
          <div className="flex flex-wrap gap-2 pt-2">
            <input placeholder="Skill name (e.g. Python)" value={newSkill.name} onChange={(e) => setNewSkill({ ...newSkill, name: e.target.value })} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
            <input placeholder="Category" value={newSkill.category} onChange={(e) => setNewSkill({ ...newSkill, category: e.target.value })} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
            <button
              onClick={() => addItem("/profile/skills", newSkill, () => setNewSkill({ name: "", category: "Technical", proficiency: "Advanced" }))}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-sm font-semibold"
            >
              <Plus className="w-4 h-4" /> Add Skill
            </button>
          </div>
        </section>

        {/* Professional Experience */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
          <h2 className="font-bold text-slate-900 flex items-center gap-2">
            <Briefcase className="w-4 h-4 text-indigo-600" /> Professional Experience ({profile.experiences.length})
          </h2>
          <div className="space-y-3">
            {profile.experiences.map((x: any) => (
              <div key={x.id} className="p-4 rounded-xl border border-slate-200 bg-slate-50/50 flex justify-between gap-4">
                <div>
                  <div className="font-semibold text-sm text-slate-900 flex items-center gap-2">
                    {x.title} — {x.company}
                    {x.verified ? (
                      <span className="text-[11px] px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 border border-emerald-200">Verified</span>
                    ) : (
                      <span className="text-[11px] px-2 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200">Needs Verification</span>
                    )}
                  </div>
                  <div className="text-xs text-slate-500 mt-0.5">
                    {x.start_date} – {x.is_current ? "Present" : x.end_date} {x.location ? `· ${x.location}` : ""}
                  </div>
                  <ul className="mt-2 list-disc list-inside text-xs text-slate-700 space-y-0.5">
                    {[...(x.achievements || []), ...(x.responsibilities || [])].map((b: string, i: number) => (
                      <li key={i}>{b}</li>
                    ))}
                  </ul>
                </div>
                <button onClick={() => deleteItem(`/profile/experiences/${x.id}`)} className="text-slate-400 hover:text-rose-600 self-start">
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            ))}
          </div>
          <div className="grid sm:grid-cols-3 gap-2 pt-3 border-t border-slate-100">
            <input placeholder="Company" value={newExp.company} onChange={(e) => setNewExp({ ...newExp, company: e.target.value })} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
            <input placeholder="Job Title" value={newExp.title} onChange={(e) => setNewExp({ ...newExp, title: e.target.value })} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
            <input placeholder="Start Date (YYYY-MM)" value={newExp.start_date} onChange={(e) => setNewExp({ ...newExp, start_date: e.target.value })} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
            <input placeholder="End Date (YYYY-MM or Present)" value={newExp.end_date} onChange={(e) => setNewExp({ ...newExp, end_date: e.target.value, is_current: e.target.value.toLowerCase() === "present" })} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
            <input placeholder="Technologies (comma-separated)" value={newExp.technologies} onChange={(e) => setNewExp({ ...newExp, technologies: e.target.value })} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm sm:col-span-2" />
            <textarea placeholder="Achievements (one per line)" rows={2} value={newExp.achievements} onChange={(e) => setNewExp({ ...newExp, achievements: e.target.value })} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm sm:col-span-3" />
            <button
              onClick={() =>
                addItem(
                  "/profile/experiences",
                  {
                    ...newExp,
                    technologies: newExp.technologies.split(",").map((s) => s.trim()).filter(Boolean),
                    achievements: newExp.achievements.split("\n").map((s) => s.trim()).filter(Boolean),
                    responsibilities: [],
                  },
                  () => setNewExp({ company: "", title: "", location: "", start_date: "", end_date: "", is_current: false, responsibilities: "", achievements: "", technologies: "" })
                )
              }
              className="inline-flex items-center justify-center gap-1 px-3 py-2 rounded-lg bg-indigo-600 text-white text-sm font-semibold"
            >
              <Plus className="w-4 h-4" /> Add Experience
            </button>
          </div>
        </section>

        {/* Projects & Education side by side */}
        <div className="grid lg:grid-cols-2 gap-6">
          <section className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
            <h2 className="font-bold text-slate-900 flex items-center gap-2">
              <FolderGit2 className="w-4 h-4 text-indigo-600" /> Projects ({profile.projects.length})
            </h2>
            <div className="space-y-2">
              {profile.projects.map((p: any) => (
                <div key={p.id} className="p-3 rounded-xl border border-slate-200 flex justify-between gap-2">
                  <div>
                    <div className="font-semibold text-sm">{p.name}</div>
                    <div className="text-xs text-slate-600">{p.description}</div>
                    <div className="text-[11px] text-indigo-600 mt-1">{(p.technologies || []).join(", ")}</div>
                  </div>
                  <button onClick={() => deleteItem(`/profile/projects/${p.id}`)} className="text-slate-400 hover:text-rose-600">
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              ))}
            </div>
            <div className="space-y-2 pt-2 border-t border-slate-100">
              <input placeholder="Project Name" value={newProj.name} onChange={(e) => setNewProj({ ...newProj, name: e.target.value })} className="w-full px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
              <input placeholder="Description & measurable impact" value={newProj.description} onChange={(e) => setNewProj({ ...newProj, description: e.target.value })} className="w-full px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
              <input placeholder="Technologies (comma-separated)" value={newProj.technologies} onChange={(e) => setNewProj({ ...newProj, technologies: e.target.value })} className="w-full px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
              <input placeholder="GitHub URL" value={newProj.github_url} onChange={(e) => setNewProj({ ...newProj, github_url: e.target.value })} className="w-full px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
              <button
                onClick={() =>
                  addItem(
                    "/profile/projects",
                    {
                      ...newProj,
                      technologies: newProj.technologies.split(",").map((s) => s.trim()).filter(Boolean),
                      achievements: [],
                    },
                    () => setNewProj({ name: "", description: "", technologies: "", github_url: "", live_url: "", achievements: "" })
                  )
                }
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-sm font-semibold"
              >
                <Plus className="w-4 h-4" /> Add Project
              </button>
            </div>
          </section>

          <section className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
            <h2 className="font-bold text-slate-900 flex items-center gap-2">
              <GraduationCap className="w-4 h-4 text-indigo-600" /> Education ({profile.educations.length})
            </h2>
            <div className="space-y-2">
              {profile.educations.map((ed: any) => (
                <div key={ed.id} className="p-3 rounded-xl border border-slate-200 flex justify-between gap-2">
                  <div>
                    <div className="font-semibold text-sm">{ed.degree} {ed.field_of_study ? `in ${ed.field_of_study}` : ""}</div>
                    <div className="text-xs text-slate-600">{ed.institution} ({ed.start_year || ""} – {ed.end_year || ""}) {ed.cgpa ? `· CGPA ${ed.cgpa}` : ""}</div>
                  </div>
                  <button onClick={() => deleteItem(`/profile/educations/${ed.id}`)} className="text-slate-400 hover:text-rose-600">
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              ))}
            </div>
            <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-100">
              <input placeholder="Institution" value={newEdu.institution} onChange={(e) => setNewEdu({ ...newEdu, institution: e.target.value })} className="col-span-2 px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
              <input placeholder="Degree (e.g. B.Tech)" value={newEdu.degree} onChange={(e) => setNewEdu({ ...newEdu, degree: e.target.value })} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
              <input placeholder="Field of Study" value={newEdu.field_of_study} onChange={(e) => setNewEdu({ ...newEdu, field_of_study: e.target.value })} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
              <input placeholder="End Year" value={newEdu.end_year} onChange={(e) => setNewEdu({ ...newEdu, end_year: e.target.value })} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
              <input placeholder="CGPA" value={newEdu.cgpa} onChange={(e) => setNewEdu({ ...newEdu, cgpa: e.target.value })} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
              <button
                onClick={() =>
                  addItem(
                    "/profile/educations",
                    {
                      ...newEdu,
                      start_year: newEdu.start_year ? Number(newEdu.start_year) : null,
                      end_year: newEdu.end_year ? Number(newEdu.end_year) : null,
                    },
                    () => setNewEdu({ institution: "", degree: "", field_of_study: "", start_year: "2018", end_year: "2022", cgpa: "" })
                  )
                }
                className="col-span-2 inline-flex items-center justify-center gap-1 px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-sm font-semibold"
              >
                <Plus className="w-4 h-4" /> Add Education
              </button>
            </div>
          </section>
        </div>

        {/* Certifications, Custom Q&A Bank, and Profile Versions */}
        <div className="grid lg:grid-cols-2 gap-6">
          <section className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
            <h2 className="font-bold text-slate-900 flex items-center gap-2">
              <Award className="w-4 h-4 text-indigo-600" /> Certifications, Internships &amp; Achievements
            </h2>
            <div className="space-y-2">
              {profile.certifications.map((c: any) => (
                <div key={c.id} className="p-2.5 rounded-lg border border-slate-200 flex justify-between text-sm">
                  <span>
                    <strong>{c.name}</strong> {c.issuer ? `— ${c.issuer}` : ""}{" "}
                    <span className="text-xs text-slate-400">({c.kind})</span>
                  </span>
                  <button onClick={() => deleteItem(`/profile/certifications/${c.id}`)} className="text-slate-400 hover:text-rose-600">
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              ))}
            </div>
            <div className="grid grid-cols-2 gap-2">
              <input placeholder="Title / Certification Name" value={newCert.name} onChange={(e) => setNewCert({ ...newCert, name: e.target.value })} className="col-span-2 px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
              <input placeholder="Issuer / Organization" value={newCert.issuer} onChange={(e) => setNewCert({ ...newCert, issuer: e.target.value })} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
              <select value={newCert.kind} onChange={(e) => setNewCert({ ...newCert, kind: e.target.value })} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm bg-white">
                <option value="certification">Certification</option>
                <option value="internship">Internship</option>
                <option value="achievement">Achievement</option>
                <option value="extracurricular">Extracurricular</option>
              </select>
              <button
                onClick={() => addItem("/profile/certifications", newCert, () => setNewCert({ name: "", issuer: "", issue_year: "", kind: "certification" }))}
                className="col-span-2 px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-sm font-semibold"
              >
                Add Entry
              </button>
            </div>
          </section>

          <section className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
            <h2 className="font-bold text-slate-900 flex items-center gap-2">
              <HelpCircle className="w-4 h-4 text-indigo-600" /> Saved Screening Q&amp;A Bank (Encrypted)
            </h2>
            <div className="space-y-2">
              {profile.custom_qa.map((q: any) => (
                <div key={q.id} className="p-2.5 rounded-lg border border-slate-200 flex justify-between gap-2 text-xs">
                  <div>
                    <div className="font-semibold text-slate-800">{q.question_pattern}</div>
                    <div className="text-slate-600 mt-0.5">{q.answer}</div>
                  </div>
                  <button onClick={() => deleteItem(`/profile/custom-qa/${q.id}`)} className="text-slate-400 hover:text-rose-600">
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              ))}
            </div>
            <div className="space-y-2">
              <input placeholder="Question pattern (e.g. Willing to pass background check?)" value={newQA.question_pattern} onChange={(e) => setNewQA({ ...newQA, question_pattern: e.target.value })} className="w-full px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
              <input placeholder="Verified Answer" value={newQA.answer} onChange={(e) => setNewQA({ ...newQA, answer: e.target.value })} className="w-full px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
              <button
                onClick={() => addItem("/profile/custom-qa", newQA, () => setNewQA({ question_pattern: "", answer: "", is_sensitive: true }))}
                className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-sm font-semibold"
              >
                Save Q&amp;A Answer
              </button>
            </div>
          </section>
        </div>

        {/* Profile / Resume Versions */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
          <h2 className="font-bold text-slate-900 flex items-center gap-2">
            <History className="w-4 h-4 text-indigo-600" /> Saved Master Profile &amp; Resume Versions
          </h2>
          <div className="flex flex-wrap gap-2">
            {profile.versions.map((v: any) => (
              <div key={v.id} className={`px-3 py-2 rounded-xl border text-xs flex items-center gap-2 ${v.is_active ? "bg-indigo-50 border-indigo-300 text-indigo-800" : "bg-slate-50 border-slate-200"}`}>
                <span className="font-semibold">{v.version_name}</span>
                {v.is_active ? (
                  <span className="px-1.5 py-0.5 rounded bg-indigo-600 text-white text-[10px]">Active</span>
                ) : (
                  <button
                    onClick={() => apiFetch(`/profile/versions/${v.id}/activate`, { method: "POST" }).then(refresh)}
                    className="text-indigo-600 hover:underline"
                  >
                    Activate
                  </button>
                )}
              </div>
            ))}
          </div>
          <div className="flex gap-2">
            <input placeholder="New snapshot name (e.g. Backend Focus v2)" value={newVerName} onChange={(e) => setNewVerName(e.target.value)} className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm" />
            <button
              onClick={() => addItem("/profile/versions", { version_name: newVerName || "Snapshot" }, () => setNewVerName(""))}
              className="px-3 py-1.5 rounded-lg bg-slate-900 text-white text-sm font-semibold"
            >
              Save Snapshot Version
            </button>
          </div>
        </section>
      </div>
    </AppShell>
  );
}

