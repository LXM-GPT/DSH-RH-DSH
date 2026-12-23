"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Button, Card, Empty, Field, Input, SectionTitle, Select } from "@/components/ui";

export default function PermissionsPage() {
  const grants = useAsync(() => api.grants(), []);
  const objects = useAsync(() => api.objects({ limit: 50 }), []);
  const principals = useAsync(() => api.principals(), []);
  const [form, setForm] = useState({
    resource_kind: "OBJECT",
    resource_id: "",
    grantee_principal_id: "",
    permissions: ["READ"] as string[],
  });
  const [decision, setDecision] = useState<any>(null);
  const [test, setTest] = useState({ resource_kind: "OBJECT", resource_id: "", operation: "READ" });
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const togglePermission = (value: string) => {
    setForm((prev) => ({
      ...prev,
      permissions: prev.permissions.includes(value)
        ? prev.permissions.filter((item) => item !== value)
        : [...prev.permissions, value],
    }));
  };

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setMessage(null);
    try {
      await api.createGrant({
        resource_kind: form.resource_kind,
        resource_id: form.resource_id.trim(),
        grantee_principal_id: form.grantee_principal_id.trim(),
        permissions: form.permissions,
      });
      setMessage("授权已创建");
      grants.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "授权失败");
    }
  }

  async function evaluate(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      setDecision(
        await api.decide({
          resource_kind: test.resource_kind,
          resource_id: test.resource_id.trim(),
          operation: test.operation,
        }),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "判定失败");
    }
  }

  return (
    <div className="space-y-6">
      <SectionTitle title="权限与数据出站" desc="授权、撤销与访问决策全部留痕；撤销在交付事务重新校验" />

      {message ? <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">{message}</p> : null}
      {error ? <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}

      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <SectionTitle title="创建授权" />
          <form className="mt-4 space-y-3" onSubmit={create}>
            <Field label="资源类型">
              <Select
                value={form.resource_kind}
                onChange={(e) => setForm({ ...form, resource_kind: e.target.value })}
              >
                <option value="OBJECT">OBJECT · 记忆对象</option>
                <option value="SPACE">SPACE · 记忆空间</option>
              </Select>
            </Field>
            <Field label="资源 ID">
              <Select value={form.resource_id} onChange={(e) => setForm({ ...form, resource_id: e.target.value })}>
                <option value="">选择记忆对象</option>
                {objects.data?.items.map((item) => (
                  <option key={item.object_id} value={item.object_id}>
                    {item.title}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="受让主体">
              <Select
                value={form.grantee_principal_id}
                onChange={(e) => setForm({ ...form, grantee_principal_id: e.target.value })}
              >
                <option value="">选择主体</option>
                {principals.data?.items.map((item) => (
                  <option key={item.principal_id} value={item.principal_id}>
                    {item.display_name}（{item.principal_type}）
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="权限集合">
              <div className="flex flex-wrap gap-2">
                {["READ", "WRITE", "DELETE", "ADMIN"].map((permission) => (
                  <label
                    key={permission}
                    className={`cursor-pointer rounded-lg border px-3 py-1.5 text-xs ${
                      form.permissions.includes(permission)
                        ? "border-primary bg-primary-soft text-primary-strong"
                        : "border-slate-200 text-ink-soft"
                    }`}
                  >
                    <input
                      type="checkbox"
                      className="hidden"
                      checked={form.permissions.includes(permission)}
                      onChange={() => togglePermission(permission)}
                    />
                    {permission}
                  </label>
                ))}
              </div>
            </Field>
            <Button type="submit" disabled={!form.resource_id || !form.grantee_principal_id}>
              创建授权
            </Button>
          </form>
        </Card>

        <Card>
          <SectionTitle title="访问决策测试" desc="返回 ALLOW / DENY 与可解释因子" />
          <form className="mt-4 space-y-3" onSubmit={evaluate}>
            <Field label="操作">
              <Select value={test.operation} onChange={(e) => setTest({ ...test, operation: e.target.value })}>
                <option value="READ">READ</option>
                <option value="WRITE">WRITE</option>
                <option value="DELETE">DELETE</option>
                <option value="ADMIN">ADMIN</option>
                <option value="EGRESS">EGRESS</option>
              </Select>
            </Field>
            <Field label="资源">
              <Select value={test.resource_id} onChange={(e) => setTest({ ...test, resource_id: e.target.value })}>
                <option value="">选择记忆对象</option>
                {objects.data?.items.map((item) => (
                  <option key={item.object_id} value={item.object_id}>
                    {item.title}
                  </option>
                ))}
              </Select>
            </Field>
            <Button type="submit" variant="secondary" disabled={!test.resource_id}>
              执行判定
            </Button>
          </form>
          {decision ? (
            <div className="mt-4 rounded-lg bg-slate-50 p-3 text-xs">
              <div className="flex items-center gap-2">
                <Badge tone={decision.decision === "ALLOW" ? "success" : "danger"}>{decision.decision}</Badge>
                <span className="text-ink-soft">{decision.reason}</span>
              </div>
              <pre className="scroll-thin mt-2 max-h-40 overflow-auto text-[10px] text-ink-faint">
                {JSON.stringify(decision.factors, null, 2)}
              </pre>
            </div>
          ) : null}
        </Card>
      </div>

      <Card>
        <SectionTitle title="授权列表" desc="仅展示当前主体可见的授权" />
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-ink-faint">
              <tr>
                <th className="py-2">资源</th>
                <th className="py-2">受让方</th>
                <th className="py-2">权限</th>
                <th className="py-2">状态</th>
                <th className="py-2">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {grants.data?.items.map((grant) => (
                <tr key={grant.grant_id}>
                  <td className="py-2">
                    <Badge>{grant.resource_kind}</Badge>
                    <span className="ml-2 font-mono text-[10px] text-ink-faint">
                      {String(grant.resource_id).slice(0, 8)}…
                    </span>
                  </td>
                  <td className="py-2 font-mono text-[10px] text-ink-soft">
                    {String(grant.grantee_principal_id).slice(0, 8)}…
                  </td>
                  <td className="py-2 text-ink-soft">{grant.permissions.join(", ")}</td>
                  <td className="py-2">
                    <Badge tone={grant.status === "ACTIVE" ? "success" : "warning"}>{grant.status}</Badge>
                  </td>
                  <td className="py-2">
                    {grant.status === "ACTIVE" ? (
                      <button
                        className="text-xs text-rose-600 hover:underline"
                        onClick={async () => {
                          await api.revokeGrant(grant.grant_id, "控制台撤销");
                          grants.reload();
                        }}
                      >
                        撤销
                      </button>
                    ) : (
                      <span className="text-ink-faint">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {grants.data?.items.length === 0 ? <Empty title="还没有授权记录" /> : null}
        </div>
      </Card>
    </div>
  );
}
