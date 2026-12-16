import { useEffect, useState } from "react";
import type { Media } from "../api";

function kindLabel(kind: string): string {
  if (kind === "video") return "视频";
  if (kind === "embed") return "嵌入视频";
  if (kind === "image") return "图片";
  if (kind === "audio") return "音频";
  return "媒体";
}

export default function MediaCarousel({
  media,
  compact = false,
}: {
  media: Media[];
  compact?: boolean;
}) {
  const items = (media ?? []).filter(
    (m) => m.kind === "image" || m.kind === "video" || m.kind === "embed" || m.kind === "audio",
  );
  const images = items.filter((m) => m.kind === "image");
  const [idx, setIdx] = useState(0);
  const [preview, setPreview] = useState<number | null>(null);

  useEffect(() => {
    if (idx >= items.length) setIdx(0);
  }, [items.length, idx]);

  useEffect(() => {
    if (preview === null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPreview(null);
      if (e.key === "ArrowLeft") setPreview((p) => (p === null ? p : (p - 1 + images.length) % images.length));
      if (e.key === "ArrowRight") setPreview((p) => (p === null ? p : (p + 1) % images.length));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [preview, images.length]);

  if (items.length === 0) return null;
  const active = items[Math.min(idx, items.length - 1)];
  const previewImage = preview !== null ? images[preview] : null;

  function step(delta: number) {
    setIdx((i) => (i + delta + items.length) % items.length);
  }

  function openImage(m: Media) {
    const pos = images.findIndex((x) => x.id === m.id);
    if (pos >= 0) setPreview(pos);
  }

  return (
    <div className={`media-carousel ${compact ? "compact" : ""}`}>
      <div className="media-stage">
        {active.kind === "image" ? (
          <button
            type="button"
            className="media-stage-image"
            onClick={() => openImage(active)}
            aria-label="查看大图"
          >
            <img src={active.url} alt={active.alt || active.caption || "新闻配图"} loading="eager" />
          </button>
        ) : active.kind === "video" ? (
          <video key={active.id} src={active.url} controls preload="metadata" playsInline />
        ) : active.kind === "embed" ? (
          <iframe
            key={active.id}
            src={active.url}
            title={active.caption || active.alt || "视频"}
            loading="lazy"
            allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
            allowFullScreen
          />
        ) : (
          <audio key={active.id} src={active.url} controls preload="metadata" />
        )}

        {items.length > 1 && (
          <>
            <button type="button" className="media-nav prev" onClick={() => step(-1)} aria-label="上一项">‹</button>
            <button type="button" className="media-nav next" onClick={() => step(1)} aria-label="下一项">›</button>
            <span className="media-counter">{items.length > 1 ? `${idx + 1} / ${items.length}` : ""}</span>
          </>
        )}
      </div>

      <div className="media-caption">
        <span className="media-kind">{kindLabel(active.kind)}</span>
        {(active.caption || active.alt) && <span>{active.caption || active.alt}</span>}
        {active.source_url && (
          <a href={active.source_url} target="_blank" rel="noreferrer">
            {active.source_name || "来源"}
          </a>
        )}
      </div>

      {items.length > 1 && (
        <div className="media-thumbs" aria-label="媒体缩略图">
          {items.map((m, i) => (
            <button
              key={m.id}
              type="button"
              className={i === idx ? "on" : ""}
              onClick={() => setIdx(i)}
              aria-label={`第 ${i + 1} 项 ${kindLabel(m.kind)}`}
              aria-current={i === idx ? "true" : undefined}
            >
              {m.kind === "image" ? (
                <img src={m.url} alt={m.alt || ""} loading="lazy" />
              ) : (
                <span>{kindLabel(m.kind)}</span>
              )}
            </button>
          ))}
        </div>
      )}

      {previewImage && (
        <div
          className="media-lightbox"
          role="dialog"
          aria-modal="true"
          aria-label="图片预览"
          onClick={() => setPreview(null)}
        >
          <div className="media-lightbox-inner" onClick={(e) => e.stopPropagation()}>
            <button type="button" className="media-lightbox-close" onClick={() => setPreview(null)} aria-label="关闭">
              ×
            </button>
            {images.length > 1 && (
              <>
                <button
                  type="button"
                  className="media-lightbox-nav prev"
                  onClick={() => setPreview((p) => (p === null ? p : (p - 1 + images.length) % images.length))}
                  aria-label="上一张"
                >
                  ‹
                </button>
                <button
                  type="button"
                  className="media-lightbox-nav next"
                  onClick={() => setPreview((p) => (p === null ? p : (p + 1) % images.length))}
                  aria-label="下一张"
                >
                  ›
                </button>
              </>
            )}
            <img src={previewImage.url} alt={previewImage.alt || previewImage.caption || "新闻配图"} />
            {(previewImage.caption || previewImage.alt) && (
              <p>{previewImage.caption || previewImage.alt}</p>
            )}
            {previewImage.source_url && (
              <a href={previewImage.source_url} target="_blank" rel="noreferrer">
                查看来源
              </a>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
