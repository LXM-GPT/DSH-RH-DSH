"use client";

import { useEffect, useState } from "react";
import { downloadAsset } from "@/lib/api";

const IMAGE = /^image\//i;
const TEXT = /^(text\/|application\/(json|xml|x-yaml|yaml)|application\/markdown)/i;

/** 附件内联预览：图片走 ObjectURL，文本/JSON 直接展示片段，其他类型保持下载。 */
export function AssetPreview({
  assetId,
  mimeType,
  filename,
}: {
  assetId: string;
  mimeType: string | null;
  filename: string;
}) {
  const isImage = Boolean(mimeType && IMAGE.test(mimeType));
  const isText = Boolean(mimeType && TEXT.test(mimeType) && !IMAGE.test(mimeType));
  const [url, setUrl] = useState<string | null>(null);
  const [text, setText] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!isImage && !isText) return;
    let active = true;
    let objectUrl: string | null = null;
    downloadAsset(assetId)
      .then(async (blob) => {
        if (!active) return;
        if (isImage) {
          objectUrl = URL.createObjectURL(blob);
          setUrl(objectUrl);
        } else {
          setText((await blob.text()).slice(0, 4000));
        }
      })
      .catch(() => {
        if (active) setFailed(true);
      });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [assetId, isImage, isText]);

  if (failed) return <p className="mt-2 text-[10px] text-ink-faint">预览不可用，请下载后查看</p>;
  if (isImage) {
    return url ? (
      <a href={url} target="_blank" rel="noreferrer" className="mt-2 block">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={url}
          alt={filename}
          className="max-h-56 rounded-lg border border-slate-100 object-contain"
        />
      </a>
    ) : (
      <p className="mt-2 text-[10px] text-ink-faint">图片预览加载中…</p>
    );
  }
  if (isText) {
    return text === null ? (
      <p className="mt-2 text-[10px] text-ink-faint">文本预览加载中…</p>
    ) : (
      <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap rounded-lg bg-slate-50 p-2 text-[10px] leading-relaxed text-ink-soft">
        {text}
      </pre>
    );
  }
  return null;
}
