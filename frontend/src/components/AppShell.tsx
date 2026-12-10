"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Bell,
  Bot,
  Briefcase,
  CheckCircle2,
  FileText,
  LayoutDashboard,
  LogOut,
  Menu,
  Radar,
  ShieldCheck,
  Sparkles,
  UserCheck,
  X,
} from "lucide-react";
import { apiFetch, setToken } from "@/lib/api";

const NAV_ITEMS = [
  { href: "/agent", label: "Agent Control Center", icon: Radar },
  { href: "/applications", label: "Tracking & Insights", icon: LayoutDashboard },
  { href: "/jobs", label: "Job Discovery", icon: Briefcase },
  { href: "/resumes", label: "ATS Resumes", icon: FileText },
  { href: "/profile", label: "Master Profile", icon: UserCheck },
  { href: "/onboarding", label: "Profile Setup", icon: Sparkles },
  { href: "/automation", label: "Automation Mode", icon: Bot },
  { href: "/notifications", label: "Notifications", icon: Bell },
  { href: "/settings", label: "Security & Data", icon: ShieldCheck },
];

export default function AppShell({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle?: string;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const [user, setUser] = useState<{
    full_name: string;
    email: string;
    completeness_score: number;
  } | null>(null);
  const [unreadCount, setUnreadCount] = useState(0);
  const [mode, setMode] = useState<string>("REVIEW_BEFORE_APPLY");
  const [mobileOpen, setMobileOpen] = useState(false);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [me, notifs, autoCfg] = await Promise.all([
          apiFetch("/auth/me"),
          apiFetch("/notifications?unread_only=true"),
          apiFetch("/automation/config"),
        ]);
        if (!active) return;
        setUser(me);
        setUnreadCount(notifs.unread_count || 0);
        setMode(autoCfg.mode || "REVIEW_BEFORE_APPLY");
      } catch {
        router.replace("/auth");
      }
    })();
    return () => {
      active = false;
    };
  }, [pathname, router]);

  async function handleLogout() {
    try {
      await apiFetch("/auth/logout", { method: "POST" });
    } catch {
      // ignore
    }
    setToken(null);
    router.replace("/auth");
  }

  const modeBadge: Record<string, { label: string; cls: string }> = {
    FULL_AUTO: { label: "Mode 1: Full Auto", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
    REVIEW_BEFORE_APPLY: { label: "Mode 2: Review First", cls: "bg-indigo-50 text-indigo-700 border-indigo-200" },
    DISCOVERY_ONLY: { label: "Mode 3: Discovery Only", cls: "bg-amber-50 text-amber-700 border-amber-200" },
  };
  const currentMode = modeBadge[mode] || modeBadge.REVIEW_BEFORE_APPLY;

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:flex lg:w-64 lg:flex-col bg-slate-950 text-slate-100 border-r border-slate-800">
        <div className="p-5 border-b border-slate-800 flex items-center gap-2.5">
          <div className="h-9 w-9 rounded-xl bg-indigo-600 flex items-center justify-center font-bold text-white shadow">
            K
          </div>
          <div>
            <div className="font-semibold tracking-tight text-white">Karyntra</div>
            <div className="text-xs text-slate-400">Auto-Apply Job Platform</div>
          </div>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href || pathname.startsWith(item.href + "/");
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center justify-between px-3 py-2.5 rounded-lg text-sm font-medium transition ${
                  active
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-slate-300 hover:bg-slate-900 hover:text-white"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="w-4 h-4" />
                  {item.label}
                </span>
                {item.href === "/notifications" && unreadCount > 0 && (
                  <span className="px-1.5 py-0.5 text-xs rounded-full bg-rose-500 text-white font-semibold">
                    {unreadCount}
                  </span>
                )}
              </Link>
            );
          })}
        </nav>

        {user && (
          <div className="p-4 border-t border-slate-800 space-y-3">
            <div className="bg-slate-900 rounded-lg p-3">
              <div className="flex items-center justify-between text-xs text-slate-400 mb-1">
                <span>Profile Readiness</span>
                <span className="font-semibold text-indigo-400">{user.completeness_score}%</span>
              </div>
              <div className="w-full h-1.5 bg-slate-800 rounded-full overflow-hidden">
                <div
                  className="h-full bg-indigo-500 rounded-full transition-all"
                  style={{ width: `${user.completeness_score}%` }}
                />
              </div>
            </div>
            <div className="flex items-center justify-between">
              <div className="truncate">
                <div className="text-sm font-medium text-white truncate">{user.full_name}</div>
                <div className="text-xs text-slate-400 truncate">{user.email}</div>
              </div>
              <button
                onClick={handleLogout}
                title="Sign out"
                className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-slate-900"
              >
                <LogOut className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-black/50" onClick={() => setMobileOpen(false)} />
          <div className="relative w-64 bg-slate-950 text-white p-4 flex flex-col z-10">
            <div className="flex items-center justify-between mb-6">
              <span className="font-bold">Karyntra</span>
              <button onClick={() => setMobileOpen(false)}>
                <X className="w-5 h-5" />
              </button>
            </div>
            <nav className="space-y-1 flex-1">
              {NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={() => setMobileOpen(false)}
                    className="flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-sm text-slate-200 hover:bg-slate-900"
                  >
                    <Icon className="w-4 h-4" />
                    {item.label}
                  </Link>
                );
              })}
            </nav>
          </div>
        </div>
      )}

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="bg-white border-b border-slate-200 px-4 sm:px-8 py-4 flex items-center justify-between gap-4 sticky top-0 z-20">
          <div className="flex items-center gap-3 min-w-0">
            <button
              onClick={() => setMobileOpen(true)}
              className="lg:hidden p-2 rounded-lg border border-slate-200 text-slate-600"
            >
              <Menu className="w-5 h-5" />
            </button>
            <div className="min-w-0">
              <h1 className="text-lg sm:text-xl font-bold text-slate-900 truncate">{title}</h1>
              {subtitle && <p className="text-xs sm:text-sm text-slate-500 truncate">{subtitle}</p>}
            </div>
          </div>
          <div className="flex items-center gap-3 shrink-0">
            <Link
              href="/automation"
              className={`hidden sm:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold border ${currentMode.cls}`}
            >
              <CheckCircle2 className="w-3.5 h-3.5" />
              {currentMode.label}
            </Link>
            <Link
              href="/notifications"
              className="relative p-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50"
            >
              <Bell className="w-4 h-4" />
              {unreadCount > 0 && (
                <span className="absolute -top-1 -right-1 h-4 min-w-4 px-1 rounded-full bg-rose-500 text-white text-[10px] font-bold flex items-center justify-center">
                  {unreadCount}
                </span>
              )}
            </Link>
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-8 max-w-7xl w-full mx-auto">{children}</main>
      </div>
    </div>
  );
}

