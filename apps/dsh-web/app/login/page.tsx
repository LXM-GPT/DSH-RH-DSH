"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import { Button, Card, Field, Input } from "@/components/ui";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [bootstrap, setBootstrap] = useState("");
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
        await api.register(displayName.trim(), password, bootstrap);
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
      <section className="relative hidden overflow-hidden bg-gradient-to-br from-emerald-600 via-emerald-500 to-teal-600 p-12 text-white lg:flex lg:flex-col lg:justify-between">
        <div>
          <p className="text-sm font-medium tracking-widest text-emerald-100">DSH-RH</p>
          <h1 className="mt-4 text-4xl font-semibold leading-tight">记忆基础设施</h1>
          <p className="mt-4 max-w-md text-sm text-emerald-50/90">
            身份、空间、记忆对象、权限、溯源、检索、删除与审计，统一在一套可验证的合同中运转。
          </p>
        </div>
        <div className="grid gap-3 text-sm text-emerald-50/90">
          {[
            "五类授权与 Data Egress 出站隔离",
            "对象版本不可变 + 来源溯源链",
            "四阶段删除与擦除验证",
            "向量与全文混合检索",
          ].map((item) => (
            <div key={item} className="flex items-center gap-2 rounded-lg bg-white/10 px-3 py-2 backdrop-blur">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-200" />
              {item}
            </div>
          ))}
        </div>
        <p className="text-xs text-emerald-100/70">DSH-RH · Memory Infrastructure · v0.1.0</p>
      </section>

      <section className="flex items-center justify-center px-6 py-16">
        <div className="w-full max-w-sm">
          <div className="mb-8">
            <p className="text-xs font-semibold tracking-[0.2em] text-primary-strong">DSH CONSOLE</p>
            <h2 className="mt-2 text-2xl font-semibold text-ink">
              {mode === "login" ? "登录你的记忆空间" : "创建人类主体"}
            </h2>
            <p className="mt-2 text-sm text-ink-soft">
              {mode === "login" ? "使用显示名或主体 ID 登录" : "首次注册需要引导口令"}
            </p>
          </div>

          <Card>
            <form className="space-y-4" onSubmit={submit}>
              {mode === "login" ? (
                <Field label="显示名 / Principal ID">
                  <Input value={identifier} onChange={(e) => setIdentifier(e.target.value)} placeholder="例如 rico" required />
                </Field>
              ) : (
                <>
                  <Field label="显示名">
                    <Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} placeholder="例如 rico" required />
                  </Field>
                  <Field label="引导口令" hint="部署时设置的 DSH_BOOTSTRAP_SECRET；本地开发默认 dsh_local_bootstrap">
                    <Input value={bootstrap} onChange={(e) => setBootstrap(e.target.value)} placeholder="部署环境变量 DSH_BOOTSTRAP_SECRET" required />
                  </Field>
                </>
              )}
              <Field label="口令">
                <Input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="至少 8 位"
                  required
                />
              </Field>

              {error ? <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}

              <Button type="submit" className="w-full" disabled={busy}>
                {busy ? "处理中…" : mode === "login" ? "登录" : "注册并进入"}
              </Button>
            </form>

            <button
              type="button"
              onClick={() => {
                setMode(mode === "login" ? "register" : "login");
                setError(null);
              }}
              className="mt-4 w-full text-center text-xs text-ink-soft hover:text-primary-strong"
            >
              {mode === "login" ? "没有账号？创建人类主体" : "已有账号？返回登录"}
            </button>
          </Card>

          <p className="mt-6 text-center text-xs text-ink-faint">
            后端 API：<span className="font-mono">{api.base || "同源代理"}</span>
            {" · "}
            <Link className="text-primary-strong hover:underline" href={`${api.base}/docs`} target="_blank">
              OpenAPI 文档
            </Link>
          </p>
        </div>
      </section>
    </main>
  );
}
