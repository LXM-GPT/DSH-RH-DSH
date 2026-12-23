"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { useAuth } from "@/lib/auth";
import { cn } from "@/components/ui";

const NAV = [
  { href: "/dashboard", label: "项目总览", icon: "M4 13h6V4H4v9Zm10 7h6V11h-6v9Z" },
  { href: "/projects", label: "项目空间", icon: "M4 6h16M4 12h16M4 18h10" },
  { href: "/agents", label: "Agent 与工具", icon: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Zm-9 4h3m12 0h3M12 3v3m0 12v3" },
];

export function Shell({ children }: { children: React.ReactNode }) {
  const { user, loading, signOut } = useAuth();
  const pathname = usePathname();
  const router = useRouter();

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  if (loading) {
    return <div className="flex min-h-screen items-center justify-center text-sm text-ink-soft">加载中…</div>;
  }
  if (!user) return null;

  return (
    <div className="flex min-h-screen">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-200 bg-white lg:flex">
        <div className="flex h-16 items-center gap-2 border-b border-slate-100 px-5">
          <span className="grid h-8 w-8 place-items-center rounded-lg bg-ink text-sm font-bold text-white">P</span>
          <div>
            <p className="text-sm font-semibold text-ink">Picko</p>
            <p className="text-[10px] text-ink-faint">Agent 项目协作</p>
          </div>
        </div>
        <nav className="flex-1 space-y-1 p-3">
          {NAV.map((item) => {
            const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition",
                  active ? "bg-primary-soft font-medium text-primary-strong" : "text-ink-soft hover:bg-slate-50",
                )}
              >
                <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.7">
                  <path d={item.icon} strokeLinecap="round" strokeLinejoin="round" />
                </svg>
                {item.label}
              </Link>
            );
          })}
        </nav>
        <div className="border-t border-slate-100 p-4">
          <p className="truncate text-sm font-medium text-ink">{user.display_name}</p>
          <p className="mt-0.5 truncate text-[10px] text-ink-faint">{user.email}</p>
          <button onClick={signOut} className="mt-3 text-xs text-ink-soft hover:text-rose-600">
            退出登录
          </button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 items-center justify-between border-b border-slate-200 bg-white px-6">
          <div className="flex items-center gap-2 text-xs text-ink-faint">
            <span className="h-1.5 w-1.5 rounded-full bg-primary" />
            已连接 {host()}
          </div>
          <span className="rounded-full bg-slate-100 px-3 py-1 text-xs text-ink-soft">{user.display_name}</span>
        </header>
        <main className="scroll-thin flex-1 overflow-y-auto px-6 py-6">{children}</main>
      </div>
    </div>
  );
}

function host() {
  try {
    return new URL(process.env.NEXT_PUBLIC_PICKO_API_BASE_URL ?? "http://localhost:8002").host;
  } catch {
    return "localhost:8002";
  }
}
