import Link from "next/link";
import {
  ArrowRight,
  Bot,
  Briefcase,
  CheckCircle2,
  FileCheck2,
  Lock,
  Sparkles,
} from "lucide-react";

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-slate-950 text-white">
      <header className="border-b border-slate-800/80">
        <div className="max-w-7xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-xl bg-indigo-600 flex items-center justify-center font-bold">
              AF
            </div>
            <span className="font-semibold text-lg tracking-tight">ApplyFlow AI</span>
          </div>
          <div className="flex items-center gap-3">
            <Link
              href="/auth"
              className="px-4 py-2 text-sm text-slate-300 hover:text-white font-medium"
            >
              Sign In
            </Link>
            <Link
              href="/auth?mode=signup"
              className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-sm font-semibold transition"
            >
              Get Started
            </Link>
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-6 py-20">
        <div className="max-w-3xl">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-indigo-500/10 border border-indigo-500/30 text-indigo-300 text-xs font-medium mb-6">
            <Sparkles className="w-3.5 h-3.5" />
            Autonomous Job Hunting &amp; JD-Specific ATS Resume Agent
          </div>
          <h1 className="text-4xl sm:text-6xl font-bold tracking-tight leading-tight">
            Enter your profile once.{" "}
            <span className="text-indigo-400">Tailor &amp; apply everywhere.</span>
          </h1>
          <p className="mt-6 text-lg text-slate-300 leading-relaxed">
            Upload your existing resume once to build a verified, encrypted Master Profile. ApplyFlow AI
            continuously discovers matched roles, analyzes every Job Description, generates a custom
            single-column ATS PDF &amp; DOCX resume per role without fabricating facts, and automates
            form filling with strict CAPTCHA and eligibility guardrails.
          </p>
          <div className="mt-8 flex flex-wrap gap-4">
            <Link
              href="/auth?mode=signup"
              className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-indigo-600 hover:bg-indigo-500 font-semibold transition shadow-lg shadow-indigo-600/25"
            >
              Create Your Agent <ArrowRight className="w-4 h-4" />
            </Link>
            <Link
              href="/applications"
              className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-700 font-semibold transition"
            >
              Open Dashboard
            </Link>
          </div>
        </div>

        <div className="grid md:grid-cols-3 gap-6 mt-20">
          <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800">
            <Briefcase className="w-6 h-6 text-indigo-400 mb-4" />
            <h3 className="font-semibold text-lg mb-2">Smart Discovery &amp; Deduplication</h3>
            <p className="text-sm text-slate-400">
              Pulls live roles from Greenhouse, Lever, Remotive, Arbeitnow, direct JD URLs, and our built-in
              ATS sandbox while filtering expired, duplicate, and suspicious postings.
            </p>
          </div>
          <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800">
            <FileCheck2 className="w-6 h-6 text-emerald-400 mb-4" />
            <h3 className="font-semibold text-lg mb-2">Per-JD ATS Resume Engine</h3>
            <p className="text-sm text-slate-400">
              Every job receives a freshly tailored PDF &amp; DOCX resume with role-specific templates,
              ATS keyword audit, and strict factual grounding against your verified Master Profile.
            </p>
          </div>
          <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800">
            <Bot className="w-6 h-6 text-amber-400 mb-4" />
            <h3 className="font-semibold text-lg mb-2">3 Flexible Automation Modes</h3>
            <p className="text-sm text-slate-400">
              Switch between Full Auto, Review Before Applying, or Discovery Only. Playwright form-filling
              pauses immediately on CAPTCHAs or sensitive questions that need your approval.
            </p>
          </div>
        </div>

        <div className="mt-12 p-6 rounded-2xl bg-slate-900/50 border border-slate-800 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Lock className="w-5 h-5 text-emerald-400" />
            <span className="text-sm text-slate-300">
              Sensitive PII, salary, and API keys are encrypted at rest with Fernet (AES-128-CBC + HMAC).
              Zero third-party job passwords stored.
            </span>
          </div>
          <div className="flex items-center gap-2 text-xs text-emerald-400 font-medium">
            <CheckCircle2 className="w-4 h-4" /> Full JSON Data Export &amp; Deletion Included
          </div>
        </div>
      </main>
    </div>
  );
}

