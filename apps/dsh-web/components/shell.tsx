"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { useAuth } from "@/lib/auth";
import { cn } from "@/components/ui";

const NAV = [
  { href: "/dashboard", label: "总览", icon: "M4 13h6V4H4v9Zm10 7h6V11h-6v9Z" },
  { href: "/spaces", label: "记忆空间", icon: "M4 6h16M4 12h16M4 18h10" },
  { href: "/memories", label: "记忆对象", icon: "M6 4h9l5 5v11H6V4Z" },
  { href: "/daily", label: "每日笔记", icon: "M5 4h14v16H5V4Zm3 4h8M8 12h8M8 16h5" },
  { href: "/graph", label: "记忆图谱", icon: "M12 4a3 3 0 1 0 0 6 3 3 0 0 0 0-6ZM5 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6Zm14 0a3 3 0 1 0 0 6 3 3 0 0 0 0-6ZM11 9.5 6.5 14m6-4.5 4.5 4.5" },
  { href: "/collections", label: "集合", icon: "M4 6h6v6H4V6Zm10 0h6v6h-6V6ZM4 16h6v4H4v-4Zm10 0h6v4h-6v-4Z" },
  { href: "/canvas", label: "记忆画布", icon: "M4 5h16v14H4V5Zm4 3v8m8-8v8M8 8h8" },
  { href: "/search", label: "检索", icon: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14Zm9 16-4-4" },
  { href: "/ask", label: "记忆问答", icon: "M4 5h16v10H8l-4 4V5Zm4 4h8M8 12h5" },
  { href: "/permissions", label: "权限与出站", icon: "M12 3l8 4v6c0 5-3.4 7.4-8 8-4.6-.6-8-3-8-8V7l8-4Z" },
  { href: "/agents", label: "AI 记忆观察室", icon: "M12 3v3m0 12v3M3 12h3m12 0h3M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z" },
  { href: "/audit", label: "审计与维护", icon: "M4 4h16v4H4V4Zm0 6h16v10H4V10Z" },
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
          <span className="grid h-8 w-8 place-items-center rounded-lg bg-primary text-sm font-bold text-white">D</span>
          <div>
            <p className="text-sm font-semibold text-ink">DSH</p>
            <p className="text-[10px] text-ink-faint">记忆基础设施</p>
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
          <p className="mt-0.5 text-[10px] text-ink-faint">{user.principal_id}</p>
          <button onClick={signOut} className="mt-3 text-xs text-ink-soft hover:text-rose-600">
            退出登录
          </button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 items-center justify-between border-b border-slate-200 bg-white px-6">
          <div className="flex items-center gap-2 text-sm text-ink-soft lg:hidden">
            <span className="grid h-7 w-7 place-items-center rounded-md bg-primary text-xs font-bold text-white">D</span>
            DSH
          </div>
          <div className="hidden items-center gap-2 text-xs text-ink-faint lg:flex">
            <span className="h-1.5 w-1.5 rounded-full bg-primary" />
            已连接 {apiHost()}
          </div>
          <div className="flex items-center gap-3">
            <span className="rounded-full bg-primary-soft px-3 py-1 text-xs font-medium text-primary-strong">
              {user.principal_type}
            </span>
            <span className="hidden max-w-[180px] truncate text-xs text-ink-soft sm:block">{user.display_name}</span>
          </div>
        </header>
        <main className="scroll-thin flex-1 overflow-y-auto px-6 py-6">{children}</main>
      </div>
    </div>
  );
}

function apiHost() {
  const configured = process.env.NEXT_PUBLIC_DSH_API_BASE_URL;
  if (configured) {
    try {
      return new URL(configured).host;
    } catch {
      // 配置不是合法 URL 时退回同源显示。
    }
  }
  if (typeof window !== "undefined") return window.location.host;
  return "同源代理";
}
