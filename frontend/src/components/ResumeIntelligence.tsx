"use client";

import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, GitCompare, Loader2, RefreshCw, XCircle } from "lucide-react";
import { apiFetch } from "@/lib/api";

type Check = { id: string; label: string; status: "pass" | "warn" | "fail"; detail: string };
type Tab = "checks" | "keywords" | "bullets" | "versions";

const STATUS_STYLE: Record<string, string> = {
  pass: "text-emerald-700 bg-emerald-50 border-emerald-200",
  warn: "text-amber-800 bg-amber-50 border-amber-200",
  fail: "text-rose-700 bg-rose-50 border-rose-200",
};

const KEYWORD_STYLE: Record<string, { cls: string; label: string }> = {
  present: { cls: "bg-emerald-50 text-emerald-700", label: "On resume" },
  listed_only: { cls: "bg-sky-50 text-sky-700", label: "Skills list only" },
  available_in_profile: { cls: "bg-indigo-50 text-indigo-700", label: "In profile, not on resume" },
  gap: { cls: "bg-slate-100 text-slate-600", label: "Not in your profile" },
};

const BULLET_STYLE: Record<string, string> = {
  kept: "bg-emerald-50 text-emerald-700",
  modified: "bg-amber-50 text-amber-800",
  unsourced: "bg-rose-50 text-rose-700",
};

function StatusIcon({ status }: { status: string }) {
  if (status === "pass") return <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />;
  if (status === "warn") return <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />;
  return <XCircle className="w-4 h-4 text-rose-600 shrink-0" />;
}

export default function ResumeIntelligence({ resumeId }: { resumeId: string }) {
  const [report, setReport] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [tab, setTab] = useState<Tab>("checks");
  const [versions, setVersions] = useState<any[]>([]);
  const [compareWith, setCompareWith] = useState<string>("");
  const [comparison, setComparison] = useState<any>(null);

  async function load(rerun = false) {
    setLoading(true);
    setError(null);
    try {
      const data = rerun
        ? await apiFetch(`/resumes/${resumeId}/analyze`, { method: "POST" })
        : await apiFetch(`/resumes/${resumeId}/intelligence`);
      setReport(data);
      const v = await apiFetch(`/resumes/${resumeId}/versions`);
      setVersions(v.versions || []);
    } catch (e: any) {
      setError(e?.message || "Could not load the resume analysis.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    setReport(null);
    setComparison(null);
    setCompareWith("");
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resumeId]);

  async function runCompare(otherId: string) {
    setCompareWith(otherId);
    setComparison(null);
    if (!otherId) return;
    const current = versions.find((v) => v.id === resumeId);
    const other = versions.find((v) => v.id === otherId);
    const [older, newer] = (other?.version_number ?? 0) < (current?.version_number ?? 0) ? [otherId, resumeId] : [resumeId, otherId];
    try {
      setComparison(await apiFetch(`/resumes/compare?older_id=${older}&newer_id=${newer}`));
    } catch (e: any) {
      setError(e?.message || "Could not compare versions.");
    }
  }

  const summary = report?.summary;
  const tabs: { id: Tab; label: string }[] = [
    { id: "checks", label: "ATS checks" },
    { id: "keywords", label: "Keywords" },
    { id: "bullets", label: "Bullet changes" },
    { id: "versions", label: `Versions (${versions.length})` },
  ];
  const noContentChange =
    comparison &&
    comparison.summary_changes.length === 0 &&
    comparison.skills_added.length === 0 &&
    comparison.skills_removed.length === 0 &&
    comparison.roles.every((r: any) => !r.added.length && !r.removed.length && !r.order_changed);

  return (
    <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="text-sm font-bold text-slate-900">Resume Intelligence</div>
          <div className="text-xs text-slate-500">Your PDF and DOCX read back as plain text, the way an ATS sees them.</div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {summary && (
            <span className={`px-2.5 py-1 rounded-full border text-xs font-semibold ${summary.ready ? STATUS_STYLE.pass : STATUS_STYLE.fail}`}>
              {summary.ready ? "Ready to send" : "Needs fixes"} · {summary.pass} pass · {summary.warn} warn · {summary.fail} fail
            </span>
          )}
          <button
            onClick={() => load(true)}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />} Re-check
          </button>
        </div>
      </div>

      {error && <div className="text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-lg p-2">{error}</div>}
      {!report && loading && <div className="text-xs text-slate-500">Analysing resume files…</div>}

      {report && (
        <>
          <div className="flex gap-1 overflow-x-auto border-b border-slate-100">
            {tabs.map((t) => (
              <button
                key={t.id}
                onClick={() => setTab(t.id)}
                className={`px-3 py-2 text-xs font-semibold whitespace-nowrap border-b-2 -mb-px ${
                  tab === t.id ? "border-indigo-600 text-indigo-700" : "border-transparent text-slate-500 hover:text-slate-800"
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          {tab === "checks" && (
            <div className="space-y-2">
              {(report.checks as Check[]).map((c) => (
                <div key={c.id} className="flex gap-2 items-start text-xs">
                  <StatusIcon status={c.status} />
                  <div className="min-w-0">
                    <div className="font-semibold text-slate-900">{c.label}</div>
                    <div className="text-slate-600 break-words">{c.detail}</div>
                  </div>
                </div>
              ))}
              {report.factual_audit?.issues?.length > 0 && (
                <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 p-3 space-y-1">
                  <div className="text-xs font-bold text-rose-800">Claims not backed by your profile</div>
                  {report.factual_audit.issues.map((i: any, idx: number) => (
                    <div key={idx} className="text-xs text-rose-700 break-words">
                      [{i.area}] {i.message}
                    </div>
                  ))}
                </div>
              )}
              <p className="text-[11px] text-slate-500 pt-2">{report.disclaimer}</p>
            </div>
          )}

          {tab === "keywords" && (
            <div className="space-y-3">
              {report.keyword_coverage ? (
                (["mandatory", "preferred", "other"] as const).map((group) => {
                  const g = report.keyword_coverage[group];
                  if (!g?.total) return null;
                  return (
                    <div key={group}>
                      <div className="text-xs font-bold text-slate-700 mb-1">
                        {group.charAt(0).toUpperCase() + group.slice(1)} — {g.present}/{g.total} on resume
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {g.keywords.map((k: any) => (
                          <span key={k.keyword} className={`px-2 py-0.5 rounded text-[11px] ${KEYWORD_STYLE[k.status]?.cls}`}>
                            {k.keyword} · {KEYWORD_STYLE[k.status]?.label}
                          </span>
                        ))}
                      </div>
                    </div>
                  );
                })
              ) : (
                <div className="text-xs text-slate-500">No job keywords to compare against.</div>
              )}
              <p className="text-[11px] text-slate-500">
                Keywords marked “Not in your profile” are never added. Add them to your master profile only if they are true.
              </p>
            </div>
          )}

          {tab === "bullets" && (
            <div className="space-y-4">
              <div className="text-xs text-slate-600">
                {report.bullet_diff.totals.kept} kept · {report.bullet_diff.totals.modified} modified · {report.bullet_diff.totals.unsourced} without a source ·{" "}
                {report.bullet_diff.totals.reordered} reordered · {report.bullet_diff.totals.omitted} left out
              </div>
              {[...report.bullet_diff.experiences, ...report.bullet_diff.projects].map((block: any, idx: number) => (
                <div key={idx} className="space-y-1.5">
                  <div className="text-xs font-bold text-slate-900">{block.title ? `${block.title} — ${block.company}` : block.name}</div>
                  {block.bullets.length === 0 && block.omitted.length === 0 && <div className="text-[11px] text-slate-400">No bullets.</div>}
                  {block.bullets.map((b: any) => (
                    <div key={`t${b.position}`} className="text-xs border border-slate-100 rounded-lg p-2 space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className={`px-1.5 py-0.5 rounded text-[10px] font-semibold uppercase ${BULLET_STYLE[b.status]}`}>{b.status}</span>
                        {b.reordered && <span className="text-[10px] text-slate-500">moved from #{b.original_position + 1} to #{b.position + 1}</span>}
                        {b.new_numbers && <span className="text-[10px] text-rose-700">new figures: {b.new_numbers.join(", ")}</span>}
                      </div>
                      <div className="text-slate-800 break-words">{b.tailored}</div>
                      {b.status === "modified" && (
                        <div className="text-[11px] text-slate-500 break-words">
                          Original: {b.original}
                          {b.changes?.map((c: any, i: number) => (
                            <div key={i}>
                              <span className="line-through text-rose-600">{c.original}</span> → <span className="text-emerald-700">{c.tailored}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                  {block.omitted.map((o: any) => (
                    <div key={`o${o.original_position}`} className="text-[11px] text-slate-400 pl-2 break-words">
                      Left out ({o.reason}): {o.original}
                    </div>
                  ))}
                </div>
              ))}
            </div>
          )}

          {tab === "versions" && (
            <div className="space-y-3">
              <div className="space-y-1">
                {versions.map((v) => (
                  <div
                    key={v.id}
                    className={`flex flex-wrap items-center gap-2 text-xs p-2 rounded-lg border ${v.id === resumeId ? "border-indigo-300 bg-indigo-50" : "border-slate-100"}`}
                  >
                    <span className="font-semibold">v{v.version_number}</span>
                    <span className="text-slate-600">{v.template_category}</span>
                    <span className="text-slate-500">keyword score {v.ats_score}%</span>
                    {v.intelligence_summary && !v.intelligence_summary.error && (
                      <span className={v.intelligence_summary.ready ? "text-emerald-700" : "text-rose-700"}>
                        {v.intelligence_summary.ready ? "ready" : `${v.intelligence_summary.fail} failing check(s)`}
                      </span>
                    )}
                    <span className="text-slate-400 sm:ml-auto">{new Date(v.created_at).toLocaleString()}</span>
                  </div>
                ))}
              </div>
              {versions.length > 1 && (
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <GitCompare className="w-4 h-4 text-slate-500" />
                  <span>Compare this version with</span>
                  <select value={compareWith} onChange={(e) => runCompare(e.target.value)} className="px-2 py-1 border border-slate-300 rounded-lg">
                    <option value="">choose…</option>
                    {versions
                      .filter((v) => v.id !== resumeId)
                      .map((v) => (
                        <option key={v.id} value={v.id}>
                          v{v.version_number}
                        </option>
                      ))}
                  </select>
                </div>
              )}
              {comparison && (
                <div className="text-xs space-y-1.5 border border-slate-100 rounded-xl p-3">
                  <div className="font-semibold">
                    v{comparison.older.version} → v{comparison.newer.version}: keyword score {comparison.ats_score.older}% → {comparison.ats_score.newer}%
                  </div>
                  {comparison.template.older !== comparison.template.newer && (
                    <div>
                      Template: {comparison.template.older} → {comparison.template.newer}
                    </div>
                  )}
                  {comparison.keywords_gained.length > 0 && <div className="text-emerald-700">Keywords gained: {comparison.keywords_gained.join(", ")}</div>}
                  {comparison.keywords_lost.length > 0 && <div className="text-rose-700">Keywords lost: {comparison.keywords_lost.join(", ")}</div>}
                  {comparison.skills_added.length > 0 && <div>Skills added: {comparison.skills_added.join(", ")}</div>}
                  {comparison.skills_removed.length > 0 && <div>Skills removed: {comparison.skills_removed.join(", ")}</div>}
                  {comparison.roles
                    .filter((r: any) => r.added.length > 0 || r.removed.length > 0 || r.order_changed)
                    .map((r: any) => (
                      <div key={r.role}>
                        <span className="font-semibold">{r.role}:</span> {r.added.length} bullet(s) added, {r.removed.length} removed
                        {r.order_changed ? ", order changed" : ""}
                      </div>
                    ))}
                  {comparison.summary_changes.length > 0 && <div>Summary: {comparison.summary_changes.length} change(s)</div>}
                  {noContentChange && <div className="text-slate-500">No content differences besides the template.</div>}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
