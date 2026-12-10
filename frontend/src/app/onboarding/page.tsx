"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertTriangle, CheckCircle2, FileUp, Loader2, Sparkles } from "lucide-react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

export default function OnboardingPage() {
  const router = useRouter();
  const [profile, setProfile] = useState<any>(null);
  const [uploading, setUploading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [error, setError] = useState("");

  // Form states for one-time preferences, salary, and eligibility
  const [phone, setPhone] = useState("");
  const [location, setLocation] = useState("");
  const [linkedinUrl, setLinkedinUrl] = useState("");
  const [githubUrl, setGithubUrl] = useState("");
  const [preferredRoles, setPreferredRoles] = useState("");
  const [preferredLocations, setPreferredLocations] = useState("");
  const [workModes, setWorkModes] = useState<string[]>(["Remote", "Hybrid"]);
  const [noticePeriod, setNoticePeriod] = useState("30");
  const [willingRelocate, setWillingRelocate] = useState(true);
  const [currency, setCurrency] = useState("USD");
  const [currentSalary, setCurrentSalary] = useState("");
  const [expectedSalary, setExpectedSalary] = useState("");
  const [minSalary, setMinSalary] = useState("");
  const [workAuth, setWorkAuth] = useState("");
  const [visaSponsorship, setVisaSponsorship] = useState("no");

  async function loadProfile() {
    const p = await apiFetch("/profile");
    setProfile(p);
    setPhone(p.personal_info?.phone || "");
    setLocation(p.personal_info?.location || "");
    setLinkedinUrl(p.personal_info?.linkedin_url || "");
    setGithubUrl(p.personal_info?.github_url || "");
    setPreferredRoles((p.preferences?.preferred_roles || []).join(", "));
    setPreferredLocations((p.preferences?.preferred_locations || []).join(", "));
    setWorkModes(p.preferences?.work_modes || ["Remote", "Hybrid"]);
    setNoticePeriod(
      p.preferences?.notice_period_days !== null && p.preferences?.notice_period_days !== undefined
        ? String(p.preferences.notice_period_days)
        : "30"
    );
    setWillingRelocate(p.preferences?.willing_to_relocate ?? true);
    setCurrency(p.salary_info?.currency || "USD");
    setCurrentSalary(p.salary_info?.current_salary ? String(p.salary_info.current_salary) : "");
    setExpectedSalary(p.salary_info?.expected_salary ? String(p.salary_info.expected_salary) : "");
    setMinSalary(p.salary_info?.min_acceptable_salary ? String(p.salary_info.min_acceptable_salary) : "");
    setWorkAuth(p.eligibility_info?.work_authorization || "");
    if (p.eligibility_info?.visa_sponsorship_required === true) setVisaSponsorship("yes");
    if (p.eligibility_info?.visa_sponsorship_required === false) setVisaSponsorship("no");
  }

  useEffect(() => {
    loadProfile().catch(() => {});
  }, []);

  async function handleResumeUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setError("");
    setStatusMsg("");
    try {
      const formData = new FormData();
      formData.append("file", file);
      formData.append("apply_to_profile", "true");
      formData.append("replace_existing", "false");
      const res = await apiFetch("/profile/upload-resume", {
        method: "POST",
        body: formData,
      });
      setStatusMsg(
        `Extracted profile from "${file.name}" using ${res.parsed.ai_engine_used}. Review and verify every field below.`
      );
      await loadProfile();
    } catch (err: any) {
      setError(err.message || "Failed to parse resume");
    } finally {
      setUploading(false);
    }
  }

  function toggleWorkMode(mode: string) {
    setWorkModes((prev) => (prev.includes(mode) ? prev.filter((m) => m !== mode) : [...prev, mode]));
  }

  async function saveAllOnboarding(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError("");
    try {
      const updated = await apiFetch("/profile/core", {
        method: "PUT",
        body: JSON.stringify({
          personal_info: {
            phone: phone || null,
            location: location || null,
            linkedin_url: linkedinUrl || null,
            github_url: githubUrl || null,
          },
          preferences: {
            preferred_roles: preferredRoles
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean),
            preferred_locations: preferredLocations
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean),
            work_modes: workModes,
            notice_period_days: noticePeriod ? Number(noticePeriod) : null,
            willing_to_relocate: willingRelocate,
          },
          salary_info: {
            currency,
            current_salary: currentSalary ? Number(currentSalary) : null,
            expected_salary: expectedSalary ? Number(expectedSalary) : null,
            min_acceptable_salary: minSalary ? Number(minSalary) : null,
          },
          eligibility_info: {
            work_authorization: workAuth || null,
            visa_sponsorship_required: visaSponsorship === "yes",
          },
        }),
      });
      setProfile(updated);
      setStatusMsg("Profile saved and encrypted securely! Missing fields have been updated.");
    } catch (err: any) {
      setError(err.message || "Failed to save onboarding details");
    } finally {
      setSaving(false);
    }
  }

  return (
    <AppShell
      title="One-Time Initial Profile Setup"
      subtitle="Upload your resume once, verify extracted details, and configure compensation & work eligibility."
    >
      <div className="space-y-6">
        {statusMsg && (
          <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{statusMsg}</span>
          </div>
        )}
        {error && (
          <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">
            {error}
          </div>
        )}

        {/* Step 1: Resume Upload */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-indigo-600" />
                Step 1: Upload Existing Resume (PDF or DOCX)
              </h2>
              <p className="text-sm text-slate-500 mt-1">
                We automatically extract your education, work history, skills, and projects without inventing unstated facts.
              </p>
            </div>
            <label className="cursor-pointer inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold transition">
              {uploading ? <Loader2 className="w-4 h-4 animate-spin" /> : <FileUp className="w-4 h-4" />}
              {uploading ? "Extracting..." : "Upload Resume"}
              <input type="file" accept=".pdf,.docx,.txt" className="hidden" onChange={handleResumeUpload} />
            </label>
          </div>

          {profile && (
            <div className="mt-4 grid grid-cols-2 sm:grid-cols-4 gap-3 pt-4 border-t border-slate-100 text-sm">
              <div className="p-3 rounded-xl bg-slate-50">
                <div className="text-xs text-slate-500">Experiences</div>
                <div className="font-bold text-lg">{profile.experiences?.length || 0}</div>
              </div>
              <div className="p-3 rounded-xl bg-slate-50">
                <div className="text-xs text-slate-500">Education</div>
                <div className="font-bold text-lg">{profile.educations?.length || 0}</div>
              </div>
              <div className="p-3 rounded-xl bg-slate-50">
                <div className="text-xs text-slate-500">Verified/Extracted Skills</div>
                <div className="font-bold text-lg">{profile.skills?.length || 0}</div>
              </div>
              <div className="p-3 rounded-xl bg-slate-50">
                <div className="text-xs text-slate-500">Profile Completeness</div>
                <div className="font-bold text-lg text-indigo-600">{profile.completeness_score}%</div>
              </div>
            </div>
          )}
        </section>

        {/* Flagged Missing Fields */}
        {profile?.missing_fields?.length > 0 && (
          <section className="bg-amber-50 border border-amber-200 rounded-2xl p-5">
            <div className="font-semibold text-amber-900 flex items-center gap-2 text-sm mb-2">
              <AlertTriangle className="w-4 h-4" />
              Flagged Missing Information ({profile.missing_fields.length} items) — Never Fabricated
            </div>
            <div className="flex flex-wrap gap-2">
              {profile.missing_fields.map((m: any) => (
                <span key={m.field} className="px-2.5 py-1 rounded-lg bg-white border border-amber-200 text-xs text-amber-800">
                  {m.section}: {m.label}
                </span>
              ))}
            </div>
          </section>
        )}

        {/* Step 2: Essential Contact, Compensation & Eligibility */}
        <form onSubmit={saveAllOnboarding} className="bg-white rounded-2xl border border-slate-200 p-6 space-y-6">
          <h2 className="text-base font-bold text-slate-900">
            Step 2: Contact, Preferences, Compensation &amp; Work Authorization
          </h2>

          <div className="grid sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Phone Number</label>
              <input
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="+1-415-555-0192"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Current Location</label>
              <input
                value={location}
                onChange={(e) => setLocation(e.target.value)}
                placeholder="San Francisco, CA / Bengaluru, India"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">LinkedIn Profile URL</label>
              <input
                value={linkedinUrl}
                onChange={(e) => setLinkedinUrl(e.target.value)}
                placeholder="https://linkedin.com/in/yourhandle"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">GitHub URL</label>
              <input
                value={githubUrl}
                onChange={(e) => setGithubUrl(e.target.value)}
                placeholder="https://github.com/yourhandle"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
              />
            </div>
          </div>

          <div className="grid sm:grid-cols-2 gap-4 pt-4 border-t border-slate-100">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">
                Preferred Job Roles (comma-separated)
              </label>
              <input
                value={preferredRoles}
                onChange={(e) => setPreferredRoles(e.target.value)}
                placeholder="Python Backend Engineer, AI/ML Engineer"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">
                Preferred Locations (comma-separated)
              </label>
              <input
                value={preferredLocations}
                onChange={(e) => setPreferredLocations(e.target.value)}
                placeholder="Remote, Bengaluru, San Francisco"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Preferred Work Modes</label>
              <div className="flex gap-2 mt-1">
                {["Remote", "Hybrid", "Onsite"].map((m) => (
                  <button
                    type="button"
                    key={m}
                    onClick={() => toggleWorkMode(m)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold border ${
                      workModes.includes(m)
                        ? "bg-indigo-600 text-white border-indigo-600"
                        : "bg-white text-slate-600 border-slate-300"
                    }`}
                  >
                    {m}
                  </button>
                ))}
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-600 mb-1">Notice Period (Days)</label>
                <input
                  type="number"
                  value={noticePeriod}
                  onChange={(e) => setNoticePeriod(e.target.value)}
                  className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600 mb-1">Willing to Relocate?</label>
                <select
                  value={willingRelocate ? "yes" : "no"}
                  onChange={(e) => setWillingRelocate(e.target.value === "yes")}
                  className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm bg-white"
                >
                  <option value="yes">Yes</option>
                  <option value="no">No</option>
                </select>
              </div>
            </div>
          </div>

          <div className="grid sm:grid-cols-4 gap-4 pt-4 border-t border-slate-100">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Currency</label>
              <select
                value={currency}
                onChange={(e) => setCurrency(e.target.value)}
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm bg-white"
              >
                <option value="USD">USD</option>
                <option value="INR">INR</option>
                <option value="EUR">EUR</option>
                <option value="GBP">GBP</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Current Salary / CTC</label>
              <input
                type="number"
                value={currentSalary}
                onChange={(e) => setCurrentSalary(e.target.value)}
                placeholder="115000"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Expected Salary / CTC</label>
              <input
                type="number"
                value={expectedSalary}
                onChange={(e) => setExpectedSalary(e.target.value)}
                placeholder="145000"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Min Acceptable Salary</label>
              <input
                type="number"
                value={minSalary}
                onChange={(e) => setMinSalary(e.target.value)}
                placeholder="120000"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
              />
            </div>
          </div>

          <div className="grid sm:grid-cols-2 gap-4 pt-4 border-t border-slate-100">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Work Authorization Status</label>
              <input
                value={workAuth}
                onChange={(e) => setWorkAuth(e.target.value)}
                placeholder="e.g., US Citizen / Permanent Resident / Authorized in India"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">
                Require Visa Sponsorship?
              </label>
              <select
                value={visaSponsorship}
                onChange={(e) => setVisaSponsorship(e.target.value)}
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm bg-white"
              >
                <option value="no">No</option>
                <option value="yes">Yes</option>
              </select>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-4 border-t border-slate-100">
            <button
              type="button"
              onClick={() => router.push("/profile")}
              className="px-4 py-2.5 rounded-xl border border-slate-300 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              Manage Full Profile Details →
            </button>
            <div className="flex gap-3">
              <button
                type="submit"
                disabled={saving}
                className="px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold"
              >
                {saving ? "Saving..." : "Save & Encrypt Profile"}
              </button>
              <button
                type="button"
                onClick={() => router.push("/jobs")}
                className="px-5 py-2.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-sm font-semibold"
              >
                Go to Job Discovery →
              </button>
            </div>
          </div>
        </form>
      </div>
    </AppShell>
  );
}

