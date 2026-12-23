"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { Button, Card, Field, Input } from "@/components/ui";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [email, setEmail] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [bootstrap, setBootstrap] = useState("picko_local_bootstrap");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "login") {
        await api.login(identifier.trim(), password);
      } else {
        await api.register(email.trim(), displayName.trim(), password, bootstrap);
      }
      router.replace("/dashboard");
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message}（${err.code}）` : "登录失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="grid min-h-screen lg:grid-cols-[1.1fr_1fr]">
      <section className="relative hidden flex-col justify-between overflow-hidden bg-gradient-to-br from-slate-900 via-slate-800 to-emerald-900 p-12 text-white lg:flex">
        <div>
          <p className="text-sm font-medium tracking-widest text-emerald-200">PICKO</p>
          <h1 className="mt-4 text-4xl font-semibold leading-tight">让一群 Agent<br />按项目协作交付</h1>
          <p className="mt-4 max-w-md text-sm text-slate-300">
            项目目标、任务拆解、Leader 治理、成果审核与执行监控，围绕同一份项目合同运转。
          </p>
        </div>
        <div className="grid gap-3 text-sm text-slate-200">
          {["Provider 与运行时解耦", "Leader 决策按风险分级审批", "任务依赖与派发编排", "成果审核闭环"].map((item) => (
            <div key={item} className="flex items-center gap-2 rounded-lg bg-white/10 px-3 py-2 backdrop-blur">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-300" />
              {item}
            </div>
          ))}
        </div>
        <p className="text-xs text-slate-400">Picko · AI Agent 项目协作平台 · v0.1.0</p>
      </section>

      <section className="flex items-center justify-center px-6 py-16">
        <div className="w-full max-w-sm">
          <p className="text-xs font-semibold tracking-[0.2em] text-primary-strong">PICKO CONSOLE</p>
          <h2 className="mt-2 text-2xl font-semibold text-ink">
            {mode === "login" ? "登录项目工作台" : "注册新用户"}
          </h2>

          <Card className="mt-6">
            <form className="space-y-4" onSubmit={submit}>
              {mode === "login" ? (
                <Field label="邮箱 / 显示名">
                  <Input value={identifier} onChange={(e) => setIdentifier(e.target.value)} required />
                </Field>
              ) : (
                <>
                  <Field label="邮箱">
                    <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
                  </Field>
                  <Field label="显示名">
                    <Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} required />
                  </Field>
                  <Field label="引导口令" hint="默认 picko_local_bootstrap">
                    <Input value={bootstrap} onChange={(e) => setBootstrap(e.target.value)} required />
                  </Field>
                </>
              )}
              <Field label="口令">
                <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
              </Field>

              {error ? <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}

              <Button type="submit" className="w-full" disabled={busy}>
                {busy ? "处理中…" : mode === "login" ? "登录" : "注册并进入"}
              </Button>
            </form>

            <button
              type="button"
              onClick={() => setMode(mode === "login" ? "register" : "login")}
              className="mt-4 w-full text-center text-xs text-ink-soft hover:text-primary-strong"
            >
              {mode === "login" ? "没有账号？注册" : "已有账号？返回登录"}
            </button>
          </Card>

          <p className="mt-6 text-center text-xs text-ink-faint">
            后端 API：<span className="font-mono">{api.base}</span>
          </p>
        </div>
      </section>
    </main>
  );
}
