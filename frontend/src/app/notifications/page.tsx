"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { Bell, CheckCheck, Mail } from "lucide-react";
import AppShell from "@/components/AppShell";
import { apiFetch } from "@/lib/api";

export default function NotificationsPage() {
  const [items, setItems] = useState<any[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);

  async function load() {
    const res = await apiFetch("/notifications");
    setItems(res.notifications || []);
    setUnreadCount(res.unread_count || 0);
  }

  useEffect(() => {
    load().catch(() => {});
  }, []);

  async function markRead(id: string) {
    await apiFetch(`/notifications/${id}/read`, { method: "POST" });
    await load();
  }

  async function markAllRead() {
    await apiFetch("/notifications/read-all", { method: "POST" });
    await load();
  }

  return (
    <AppShell
      title="Notification Center"
      subtitle="Real-time alerts for high-match jobs, submissions, CAPTCHA pauses, interviews, and email delivery logs."
    >
      <div className="space-y-4">
        <div className="flex items-center justify-between bg-white rounded-2xl border border-slate-200 p-4">
          <div className="text-sm font-semibold text-slate-700">
            Unread Notifications: <span className="text-indigo-600">{unreadCount}</span>
          </div>
          <button
            onClick={markAllRead}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-semibold"
          >
            <CheckCheck className="w-4 h-4" /> Mark All Read
          </button>
        </div>

        <div className="space-y-3">
          {items.length === 0 ? (
            <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center text-sm text-slate-500">
              No notifications yet.
            </div>
          ) : (
            items.map((n) => (
              <div
                key={n.id}
                className={`rounded-2xl border p-4 flex flex-wrap items-start justify-between gap-3 ${
                  n.is_read ? "bg-white border-slate-200" : "bg-indigo-50/40 border-indigo-200"
                }`}
              >
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <Bell className="w-4 h-4 text-indigo-600" />
                    <span className="font-bold text-sm text-slate-900">{n.title}</span>
                    <span className="px-2 py-0.5 rounded bg-slate-100 text-[10px] font-semibold text-slate-600">
                      {n.kind}
                    </span>
                  </div>
                  <p className="text-xs text-slate-600">{n.message}</p>
                  <div className="flex items-center gap-3 text-[11px] text-slate-400 pt-1">
                    <span>{new Date(n.created_at).toLocaleString()}</span>
                    <span className="inline-flex items-center gap-1">
                      <Mail className="w-3 h-3" /> Email: {n.email_status}
                    </span>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  {n.action_url && (
                    <Link
                      href={n.action_url}
                      className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-semibold"
                    >
                      Open
                    </Link>
                  )}
                  {!n.is_read && (
                    <button
                      onClick={() => markRead(n.id)}
                      className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700"
                    >
                      Mark Read
                    </button>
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

