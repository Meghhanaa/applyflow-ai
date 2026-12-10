"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Download, KeyRound, Lock, Mail, ShieldCheck, Trash2 } from "lucide-react";
import AppShell from "@/components/AppShell";
import { apiFetch, setToken } from "@/lib/api";

export default function SecuritySettingsPage() {
  const router = useRouter();
  const [sec, setSec] = useState<any>(null);
  const [logs, setLogs] = useState<any[]>([]);
  const [llmProvider, setLlmProvider] = useState("builtin");
  const [llmModel, setLlmModel] = useState("deterministic-nlp-v1");
  const [llmApiKey, setLlmApiKey] = useState("");
  const [smtpEnabled, setSmtpEnabled] = useState(false);
  const [smtpHost, setSmtpHost] = useState("");
  const [smtpPort, setSmtpPort] = useState(587);
  const [smtpUser, setSmtpUser] = useState("");
  const [smtpPassword, setSmtpPassword] = useState("");
  const [smtpFrom, setSmtpFrom] = useState("");
  const [allowLiveExternal, setAllowLiveExternal] = useState(false);
  const [msg, setMsg] = useState("");

  async function load() {
    const [s, l] = await Promise.all([
      apiFetch("/security/settings"),
      apiFetch("/security/audit-logs"),
    ]);
    setSec(s);
    setLogs(l.logs || []);
    setLlmProvider(s.llm_provider);
    setLlmModel(s.llm_model);
    setSmtpEnabled(s.smtp_enabled);
    setSmtpHost(s.smtp_host || "");
    setSmtpPort(s.smtp_port || 587);
    setSmtpUser(s.smtp_user || "");
    setSmtpFrom(s.smtp_from || "");
    setAllowLiveExternal(s.allow_live_external_submit);
  }

  useEffect(() => {
    load().catch(() => {});
  }, []);

  async function saveIntegrations(e: React.FormEvent) {
    e.preventDefault();
    const updated = await apiFetch("/security/settings", {
      method: "PUT",
      body: JSON.stringify({
        llm_provider: llmProvider,
        llm_model: llmModel,
        llm_api_key: llmApiKey || null,
        smtp_enabled: smtpEnabled,
        smtp_host: smtpHost || null,
        smtp_port: Number(smtpPort),
        smtp_user: smtpUser || null,
        smtp_password: smtpPassword || null,
        smtp_from: smtpFrom || null,
        allow_live_external_submit: allowLiveExternal,
      }),
    });
    setSec(updated);
    setLlmApiKey("");
    setSmtpPassword("");
    setMsg("Encrypted security & integration settings saved.");
    await load();
  }

  async function exportAllData() {
    const data = await apiFetch("/security/export-data");
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "applyflow_user_export.json";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  async function deleteAccount() {
    if (!window.confirm("Permanently delete your account, encrypted profile, resumes, and application history?")) {
      return;
    }
    await apiFetch("/security/delete-account", { method: "DELETE" });
    setToken(null);
    router.replace("/");
  }

  return (
    <AppShell
      title="Settings, Integrations & Security"
      subtitle="Field-level encryption, AI provider keys, email SMTP, audit logs, data export, and account deletion."
    >
      <div className="space-y-6">
        {msg && <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm">{msg}</div>}

        {sec && (
          <section className="bg-white rounded-2xl border border-slate-200 p-6 space-y-2">
            <h2 className="font-bold text-slate-900 flex items-center gap-2">
              <ShieldCheck className="w-5 h-5 text-emerald-600" /> Data Encryption &amp; Privacy Guarantees
            </h2>
            <p className="text-xs text-slate-600">
              Algorithm: <strong>{sec.encryption_algorithm}</strong> · Encrypted fields:{" "}
              <span className="font-mono">{sec.encrypted_fields.join(", ")}</span> · Third-party job passwords stored:{" "}
              <strong>{sec.third_party_passwords_stored ? "Yes" : "Never"}</strong>
            </p>
          </section>
        )}

        <form onSubmit={saveIntegrations} className="bg-white rounded-2xl border border-slate-200 p-6 space-y-5">
          <h2 className="font-bold text-slate-900 flex items-center gap-2">
            <KeyRound className="w-4 h-4 text-indigo-600" /> AI Engine, Portal Safety &amp; Email SMTP
          </h2>

          <div className="grid sm:grid-cols-3 gap-4">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">AI Provider</label>
              <select value={llmProvider} onChange={(e) => setLlmProvider(e.target.value)} className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm bg-white">
                <option value="builtin">Built-in Deterministic NLP (Zero Key Required)</option>
                <option value="openai">OpenAI (Encrypted API Key)</option>
                <option value="gemini">Google Gemini (Encrypted API Key)</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">Model Name</label>
              <input value={llmModel} onChange={(e) => setLlmModel(e.target.value)} className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">
                API Key {sec?.has_llm_api_key ? "(Configured — enter to rotate)" : "(Optional)"}
              </label>
              <input type="password" value={llmApiKey} onChange={(e) => setLlmApiKey(e.target.value)} placeholder="sk-... or AIza..." className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm" />
            </div>
          </div>

          <div className="pt-4 border-t border-slate-100">
            <label className="flex items-center gap-2.5 text-sm font-medium text-slate-800 cursor-pointer">
              <input type="checkbox" checked={allowLiveExternal} onChange={(e) => setAllowLiveExternal(e.target.checked)} />
              Allow Mode 1 Full-Auto submission on live external career portals (Sandbox ATS is always permitted)
            </label>
          </div>

          <div className="pt-4 border-t border-slate-100 space-y-3">
            <label className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <input type="checkbox" checked={smtpEnabled} onChange={(e) => setSmtpEnabled(e.target.checked)} />
              <Mail className="w-4 h-4 text-indigo-600" /> Enable Real SMTP Email Notifications
            </label>
            <div className="grid sm:grid-cols-3 gap-3">
              <input placeholder="SMTP Host (e.g. smtp.gmail.com)" value={smtpHost} onChange={(e) => setSmtpHost(e.target.value)} className="px-3 py-2 border border-slate-300 rounded-lg text-sm" />
              <input type="number" placeholder="SMTP Port" value={smtpPort} onChange={(e) => setSmtpPort(Number(e.target.value))} className="px-3 py-2 border border-slate-300 rounded-lg text-sm" />
              <input placeholder="From Email" value={smtpFrom} onChange={(e) => setSmtpFrom(e.target.value)} className="px-3 py-2 border border-slate-300 rounded-lg text-sm" />
              <input placeholder="SMTP Username" value={smtpUser} onChange={(e) => setSmtpUser(e.target.value)} className="px-3 py-2 border border-slate-300 rounded-lg text-sm" />
              <input type="password" placeholder={sec?.has_smtp_password ? "SMTP Password (Encrypted)" : "SMTP Password / App Password"} value={smtpPassword} onChange={(e) => setSmtpPassword(e.target.value)} className="px-3 py-2 border border-slate-300 rounded-lg text-sm sm:col-span-2" />
            </div>
          </div>

          <button type="submit" className="px-5 py-2 rounded-xl bg-indigo-600 text-white text-sm font-semibold">
            Save Encrypted Settings
          </button>
        </form>

        {/* Data Export & Deletion */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="font-bold text-slate-900 flex items-center gap-2">
              <Lock className="w-4 h-4 text-slate-700" /> Account Data Sovereignty
            </h2>
            <p className="text-xs text-slate-500 mt-1">Export all profile, resume, and application records as JSON, or permanently delete your account.</p>
          </div>
          <div className="flex gap-3">
            <button onClick={exportAllData} className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl border border-slate-300 text-xs font-semibold hover:bg-slate-50">
              <Download className="w-4 h-4" /> Export All Data (JSON)
            </button>
            <button onClick={deleteAccount} className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold">
              <Trash2 className="w-4 h-4" /> Delete Account
            </button>
          </div>
        </section>

        {/* Audit Logs */}
        <section className="bg-white rounded-2xl border border-slate-200 p-6">
          <h2 className="font-bold text-slate-900 mb-3">Security &amp; Application Activity Audit Logs</h2>
          <div className="space-y-1.5 max-h-72 overflow-y-auto text-xs">
            {logs.map((l) => (
              <div key={l.id} className="p-2.5 rounded-lg bg-slate-50 border border-slate-200 flex flex-wrap justify-between gap-2">
                <div>
                  <span className="font-mono font-bold text-slate-900">{l.action}</span>{" "}
                  <span className="text-slate-500">({l.entity_type})</span>
                </div>
                <div className="text-slate-400">{new Date(l.created_at).toLocaleString()}</div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </AppShell>
  );
}

