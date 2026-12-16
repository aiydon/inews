import { useEffect, useState } from "react";
import type { Media } from "../api";

const MEDIA_KINDS: Record<string, true> = {
  image: true,
  video: true,
  embed: true,
  audio: true,
};

function kindLabel(kind: string): string {
  if (kind === "video") return "视频";
  if (kind === "embed") return "嵌入视频";
  if (kind === "image") return "图片";
  if (kind === "audio") return "音频";
  return "媒体";
}

export function mediaSrc(m: Media): string {
  return String(m?.url || m?.original_url || "").trim();
}

export function usableMedia(media?: Media[] | null): Media[] {
  return (media ?? []).filter(
    (m) =>
      !!m &&
      MEDIA_KINDS[m.kind] === true &&
      m.status !== "rejected" &&
      mediaSrc(m).length > 0,
  );
}

export function summarizeMedia(media?: Media[] | null): {
  items: Media[];
  total: number;
  images: number;
  videos: number;
} {
  const items = usableMedia(media);
  let images = 0;
  let videos = 0;
  for (const m of items) {
    if (m.kind === "image") images += 1;
    else if (m.kind === "video" || m.kind === "embed") videos += 1;
  }
  return { items, total: items.length, images, videos };
}

function externalHref(value: string | null | undefined): string {
  const v = String(value ?? "").trim();
  if (!v) return "";
  if (v.startsWith("/") || /^https?:\/\//i.test(v)) return v;
  return "";
}

function optionalNumber(m: Media, key: "duration" | "quality_score"): number | null {
  const value = (m as unknown as Record<string, unknown>)[key];
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? value : null;
}

function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export default function MediaCarousel({
  media,
  compact = false,
}: {
  media?: Media[] | null;
  compact?: boolean;
}) {
  const items = usableMedia(media);
  const images = items.filter((m) => m.kind === "image");
  const [idx, setIdx] = useState(0);
  const [preview, setPreview] = useState<number | null>(null);
  const itemsKey = items.map((m, i) => `${m.id ?? "media"}-${i}:${m.kind}:${mediaSrc(m)}`).join("|");

  useEffect(() => {
    setIdx(0);
    setPreview(null);
  }, [itemsKey]);

  useEffect(() => {
    if (idx >= items.length) setIdx(0);
  }, [items.length, idx]);

  useEffect(() => {
    if (preview === null) return;
    if (images.length === 0) {
      setPreview(null);
    } else if (preview >= images.length) {
      setPreview(0);
    }
  }, [preview, images.length]);

  useEffect(() => {
    if (preview === null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setPreview(null);
        return;
      }
      if (images.length <= 1) return;
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        setPreview((p) => (p === null ? p : (p - 1 + images.length) % images.length));
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        setPreview((p) => (p === null ? p : (p + 1) % images.length));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [preview, images.length]);

  if (items.length === 0) return null;
  const safeIdx = Math.min(Math.max(idx, 0), items.length - 1);
  const active = items[safeIdx];
  const activeSrc = mediaSrc(active);
  const activeCaption = active.caption || active.alt || "";
  const activeDuration = optionalNumber(active, "duration");
  const sourceHref = externalHref(active.source_url);
  const originalHref = externalHref(active.original_url);
  const showOriginalLink = Boolean(
    originalHref && originalHref !== activeSrc && originalHref !== sourceHref,
  );
  const previewImage =
    preview !== null && preview >= 0 && preview < images.length ? images[preview] : null;

  function step(delta: number) {
    setIdx((i) => {
      const base = Math.min(Math.max(i, 0), items.length - 1);
      return (base + delta + items.length) % items.length;
    });
  }

  function openActiveImage() {
    const pos = items.slice(0, safeIdx).filter((m) => m.kind === "image").length;
    if (pos >= 0 && pos < images.length) setPreview(pos);
  }

  function movePreview(delta: number) {
    if (images.length <= 1) return;
    setPreview((p) => {
      if (p === null) return p;
      return (p + delta + images.length) % images.length;
    });
  }

  return (
    <div className={`media-carousel ${compact ? "compact" : ""}`}>
      <div className="media-stage">
        {active.kind === "image" ? (
          <button
            type="button"
            className="media-stage-image"
            onClick={openActiveImage}
            aria-label={activeCaption ? `查看大图：${activeCaption}` : "查看大图"}
          >
            <img src={activeSrc} alt={active.alt || active.caption || "新闻配图"} loading="eager" />
          </button>
        ) : active.kind === "video" ? (
          <video
            key={`${active.id}-${activeSrc}`}
            src={activeSrc}
            controls
            preload="metadata"
            playsInline
            aria-label={activeCaption || "视频"}
            title={activeCaption || undefined}
          >
            您的浏览器不支持视频播放。
          </video>
        ) : active.kind === "embed" ? (
          <iframe
            key={`${active.id}-${activeSrc}`}
            src={activeSrc}
            title={activeCaption || "嵌入视频"}
            loading="lazy"
            allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
            allowFullScreen
          />
        ) : (
          <audio
            key={`${active.id}-${activeSrc}`}
            src={activeSrc}
            controls
            preload="metadata"
            aria-label={activeCaption || "音频"}
            title={activeCaption || undefined}
          />
        )}

        {items.length > 1 && (
          <>
            <button type="button" className="media-nav prev" onClick={() => step(-1)} aria-label="上一项">‹</button>
            <button type="button" className="media-nav next" onClick={() => step(1)} aria-label="下一项">›</button>
            <span className="media-counter">{`${safeIdx + 1} / ${items.length}`}</span>
          </>
        )}
      </div>

      <div className="media-caption">
        <span className="media-kind">
          {kindLabel(active.kind)}
          {activeDuration ? ` · ${formatDuration(activeDuration)}` : ""}
        </span>
        {activeCaption && <span>{activeCaption}</span>}
        {sourceHref && (
          <a href={sourceHref} target="_blank" rel="noreferrer">
            {active.source_name || "来源"}
          </a>
        )}
        {showOriginalLink && (
          <a href={originalHref} target="_blank" rel="noreferrer">
            {active.local ? "原始地址" : "原链接"}
          </a>
        )}
      </div>

      {items.length > 1 && (
        <div className="media-thumbs" aria-label="媒体缩略图">
          {items.map((m, i) => {
            const caption = m.caption || m.alt || "";
            return (
              <button
                key={`${m.id ?? "media"}-${i}`}
                type="button"
                className={i === safeIdx ? "on" : ""}
                onClick={() => setIdx(i)}
                aria-label={`第 ${i + 1} 项 ${kindLabel(m.kind)}${caption ? `：${caption}` : ""}`}
                aria-current={i === safeIdx ? "true" : undefined}
                title={caption || kindLabel(m.kind)}
              >
                {m.kind === "image" ? (
                  <img src={mediaSrc(m)} alt={m.alt || m.caption || `${kindLabel(m.kind)}缩略图`} loading="lazy" />
                ) : (
                  <span>{kindLabel(m.kind)}</span>
                )}
              </button>
            );
          })}
        </div>
      )}

      {previewImage && (() => {
        const previewCaption = previewImage.caption || previewImage.alt || "";
        const previewSrc = mediaSrc(previewImage);
        const previewSourceHref = externalHref(previewImage.source_url);
        const previewOriginalHref = externalHref(previewImage.original_url);
        const showPreviewOriginal = Boolean(
          previewOriginalHref &&
          previewOriginalHref !== previewSrc &&
          previewOriginalHref !== previewSourceHref,
        );
        return (
          <div
            className="media-lightbox"
            role="dialog"
            aria-modal="true"
            aria-label={previewCaption ? `图片预览：${previewCaption}` : "图片预览"}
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
                    onClick={() => movePreview(-1)}
                    aria-label="上一张"
                  >
                    ‹
                  </button>
                  <button
                    type="button"
                    className="media-lightbox-nav next"
                    onClick={() => movePreview(1)}
                    aria-label="下一张"
                  >
                    ›
                  </button>
                </>
              )}
              <img src={previewSrc} alt={previewImage.alt || previewImage.caption || "新闻配图"} />
              {previewCaption && <p>{previewCaption}</p>}
              {previewSourceHref && (
                <a href={previewSourceHref} target="_blank" rel="noreferrer">
                  查看来源
                </a>
              )}
              {showPreviewOriginal && (
                <a href={previewOriginalHref} target="_blank" rel="noreferrer">
                  {previewImage.local ? "查看原图" : "原链接"}
                </a>
              )}
            </div>
          </div>
        );
      })()}
    </div>
  );
}
