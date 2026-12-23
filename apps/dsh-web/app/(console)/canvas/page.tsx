"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { Badge, Button, Card, Empty, Field, Input, SectionTitle, Select, Textarea, cn } from "@/components/ui";

const COLORS = ["#0ea5e9", "#10b981", "#a855f7", "#f97316", "#e11d48", "#64748b"];

type DragState = { cardId: string; offsetX: number; offsetY: number } | null;

export default function CanvasPage() {
  const boards = useAsync(() => api.canvasBoards(), []);
  const [selectedId, setSelectedId] = useState("");
  const [boardForm, setBoardForm] = useState({ name: "", description: "" });
  const [cardForm, setCardForm] = useState({ objectId: "", text: "" });
  const [cards, setCards] = useState<any[]>([]);
  const [drag, setDrag] = useState<DragState>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const surfaceRef = useRef<HTMLDivElement | null>(null);

  const board = useAsync(
    () => (selectedId ? api.canvasBoard(selectedId) : Promise.resolve(null)),
    [selectedId],
  );
  const objects = useAsync(() => api.objects({ limit: 200 }), []);

  useEffect(() => {
    if (board.data?.cards) setCards(board.data.cards);
  }, [board.data]);

  useEffect(() => {
    if (!selectedId && boards.data?.items?.length) {
      setSelectedId(boards.data.items[0].board_id);
    }
  }, [boards.data, selectedId]);

  async function run(fn: () => Promise<unknown>, ok: string) {
    setMessage(null);
    setError(null);
    try {
      await fn();
      setMessage(ok);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message}（${err.code}）` : "操作失败");
    }
  }

  async function createBoard(event: React.FormEvent) {
    event.preventDefault();
    await run(async () => {
      const created = await api.createCanvasBoard({
        name: boardForm.name,
        description: boardForm.description || undefined,
      });
      setBoardForm({ name: "", description: "" });
      await boards.reload();
      setSelectedId(created.board_id);
    }, "画布已创建");
  }

  async function addObjectCard() {
    if (!selectedId || !cardForm.objectId) return;
    const index = cards.length;
    await run(async () => {
      await api.addCanvasCard(selectedId, {
        object_id: cardForm.objectId,
        x: 40 + (index % 4) * 260,
        y: 40 + Math.floor(index / 4) * 180,
        color: COLORS[index % COLORS.length],
      });
      setCardForm({ ...cardForm, objectId: "" });
      await Promise.all([board.reload(), boards.reload()]);
    }, "卡片已添加");
  }

  async function addTextCard() {
    if (!selectedId || !cardForm.text.trim()) return;
    const index = cards.length;
    await run(async () => {
      await api.addCanvasCard(selectedId, {
        text_note: cardForm.text,
        x: 40 + (index % 4) * 260,
        y: 40 + Math.floor(index / 4) * 180,
        width: 220,
        height: 140,
        color: COLORS[index % COLORS.length],
      });
      setCardForm({ ...cardForm, text: "" });
      await Promise.all([board.reload(), boards.reload()]);
    }, "便签已添加");
  }

  async function removeCard(cardId: string) {
    await run(async () => {
      await api.deleteCanvasCard(cardId);
      setCards((items) => items.filter((item) => item.card_id !== cardId));
      await boards.reload();
    }, "卡片已删除");
  }

  async function removeBoard() {
    if (!selectedId) return;
    await run(async () => {
      await api.deleteCanvasBoard(selectedId);
      setSelectedId("");
      setCards([]);
      await boards.reload();
    }, "画布已删除");
  }

  function onPointerDown(event: React.PointerEvent, card: any) {
    const rect = surfaceRef.current?.getBoundingClientRect();
    if (!rect) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    setDrag({
      cardId: card.card_id,
      offsetX: event.clientX - rect.left - card.x,
      offsetY: event.clientY - rect.top - card.y,
    });
  }

  function onPointerMove(event: React.PointerEvent) {
    if (!drag) return;
    const rect = surfaceRef.current?.getBoundingClientRect();
    if (!rect) return;
    const x = Math.max(0, event.clientX - rect.left - drag.offsetX);
    const y = Math.max(0, event.clientY - rect.top - drag.offsetY);
    setCards((items) =>
      items.map((item) => (item.card_id === drag.cardId ? { ...item, x, y } : item)),
    );
  }

  async function onPointerUp() {
    if (!drag) return;
    const current = cards.find((item) => item.card_id === drag.cardId);
    setDrag(null);
    if (!current) return;
    await run(
      () => api.updateCanvasCard(current.card_id, { x: current.x, y: current.y }),
      "布局已保存",
    );
  }

  const activeBoard = selectedId ? boards.data?.items.find((item: any) => item.board_id === selectedId) : null;

  return (
    <div className="space-y-5">
      <SectionTitle
        title="记忆画布"
        desc="把记忆和便签摆到二维画布上，拖动即保存布局（类似 Obsidian Canvas）"
        action={
          <Link href="/graph" className="text-xs text-ink-soft hover:text-primary-strong">
            去图谱看看 →
          </Link>
        }
      />

      {message ? <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">{message}</p> : null}
      {error ? <p className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}

      <div className="grid gap-5 xl:grid-cols-[320px_1fr]">
        <div className="space-y-4">
          <Card className="space-y-3">
            <SectionTitle title="新建画布" />
            <form className="space-y-3" onSubmit={createBoard}>
              <Field label="名称">
                <Input
                  value={boardForm.name}
                  onChange={(event) => setBoardForm({ ...boardForm, name: event.target.value })}
                  placeholder="例如：产品路线图"
                  required
                />
              </Field>
              <Field label="说明">
                <Input
                  value={boardForm.description}
                  onChange={(event) => setBoardForm({ ...boardForm, description: event.target.value })}
                  placeholder="可选"
                />
              </Field>
              <Button type="submit" disabled={!boardForm.name.trim()}>
                创建
              </Button>
            </form>
          </Card>

          <Card className="space-y-2">
            <SectionTitle title="我的画布" />
            {(boards.data?.items ?? []).length === 0 ? (
              <Empty title="还没有画布" hint="先创建一个画布，再把记忆拖上去" />
            ) : (
              <ul className="space-y-1">
                {(boards.data?.items ?? []).map((item: any) => (
                  <li key={item.board_id}>
                    <button
                      onClick={() => setSelectedId(item.board_id)}
                      className={cn(
                        "flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm transition",
                        selectedId === item.board_id
                          ? "bg-primary-soft font-medium text-primary-strong"
                          : "text-ink-soft hover:bg-slate-50",
                      )}
                    >
                      <span className="truncate">{item.name}</span>
                      <span className="text-[10px] text-ink-faint">{item.card_count} 张</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          {activeBoard ? (
            <Card className="space-y-3">
              <SectionTitle
                title={activeBoard.name}
                desc={activeBoard.description || undefined}
                action={
                  <Button variant="danger" size="sm" onClick={removeBoard}>
                    删除画布
                  </Button>
                }
              />
              <Field label="添加记忆卡片">
                <Select
                  value={cardForm.objectId}
                  onChange={(event) => setCardForm({ ...cardForm, objectId: event.target.value })}
                >
                  <option value="">选择一条记忆…</option>
                  {(objects.data?.items ?? []).map((item: any) => (
                    <option key={item.object_id} value={item.object_id}>
                      {item.title}（{item.object_type}）
                    </option>
                  ))}
                </Select>
              </Field>
              <Button size="sm" onClick={addObjectCard} disabled={!cardForm.objectId}>
                添加记忆卡片
              </Button>
              <Field label="添加纯文本便签">
                <Textarea
                  rows={3}
                  value={cardForm.text}
                  onChange={(event) => setCardForm({ ...cardForm, text: event.target.value })}
                  placeholder="写一句想法，直接放到画布上"
                />
              </Field>
              <Button variant="secondary" size="sm" onClick={addTextCard} disabled={!cardForm.text.trim()}>
                添加便签
              </Button>
            </Card>
          ) : null}
        </div>

        <Card className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-ink">{activeBoard ? activeBoard.name : "画布"}</h3>
            <span className="text-xs text-ink-faint">{cards.length} 张卡片 · 拖动保存位置</span>
          </div>
          {selectedId ? (
            <div
              ref={surfaceRef}
              onPointerMove={onPointerMove}
              onPointerUp={onPointerUp}
              onPointerLeave={onPointerUp}
              className="relative h-[560px] w-full overflow-auto rounded-xl border border-slate-200 bg-[radial-gradient(circle,#e2e8f0_1px,transparent_1px)] [background-size:20px_20px]"
            >
              {cards.length === 0 ? (
                <div className="absolute inset-0 grid place-items-center">
                  <Empty title="画布还是空的" hint="从左侧添加记忆卡片或便签" />
                </div>
              ) : (
                cards.map((card) => (
                  <div
                    key={card.card_id}
                    onPointerDown={(event) => onPointerDown(event, card)}
                    style={{
                      left: card.x,
                      top: card.y,
                      width: card.width,
                      height: card.height,
                      borderColor: card.color ?? "#e2e8f0",
                    }}
                    className={cn(
                      "absolute flex select-none flex-col gap-1 overflow-hidden rounded-xl border-2 bg-white p-3 shadow-sm",
                      drag?.cardId === card.card_id ? "cursor-grabbing shadow-lg" : "cursor-grab",
                    )}
                  >
                    <div className="flex items-start justify-between gap-1">
                      <p className="truncate text-xs font-semibold text-ink">
                        {card.object_title ?? "便签"}
                      </p>
                      <button
                        onClick={(event) => {
                          event.stopPropagation();
                          removeCard(card.card_id);
                        }}
                        className="shrink-0 text-[10px] text-ink-faint hover:text-rose-600"
                      >
                        删除
                      </button>
                    </div>
                    {card.object_id ? (
                      <>
                        <Badge tone="info">{card.object_type}</Badge>
                        <p className="line-clamp-4 whitespace-pre-wrap text-[11px] text-ink-soft">
                          {card.content_preview || "（无文本内容）"}
                        </p>
                        <Link
                          href={`/memories/${card.object_id}`}
                          onPointerDown={(event) => event.stopPropagation()}
                          className="mt-auto text-[10px] text-primary-strong hover:underline"
                        >
                          打开记忆 →
                        </Link>
                      </>
                    ) : (
                      <p className="whitespace-pre-wrap text-[11px] text-ink-soft">{card.text_note}</p>
                    )}
                  </div>
                ))
              )}
            </div>
          ) : (
            <Empty title="选择或创建一个画布" hint="画布布局会按卡片坐标持久化" />
          )}
        </Card>
      </div>
    </div>
  );
}
