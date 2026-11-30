/**
 * 赛季范围下拉切换组件
 * 固定置于 PC 端页面右上角（与主题切换器并排对齐）：
 * 收起态为奖杯图标 + 当前赛季名 + 下拉箭头，点击展开 S1 / S2 / 全部赛季，支持点击外部与 Esc 关闭。
 */
import { Check, ChevronDown, Trophy } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { cn, formatSeasonLabel } from "../lib/format";
import type { SeasonsResponse } from "../types/stats";

type SeasonSwitcherProps = {
  season: string;
  seasonsMeta: SeasonsResponse | null;
  onChange: (season: string) => void;
  className?: string;
};

type SeasonItem = {
  code: string;
  label: string;
  description: string;
};

export function SeasonSwitcher({
  season,
  seasonsMeta,
  onChange,
  className,
}: SeasonSwitcherProps) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);

  const items: SeasonItem[] = seasonsMeta
    ? [
        ...seasonsMeta.seasons.map((s) => ({
          code: s.code,
          label: s.name || `${s.code} 赛季`,
          description:
            s.matches > 0
              ? `${s.matches} 场对局${s.is_current ? " · 当前默认" : ""}`
              : "待开赛 · 暂无对局",
        })),
        {
          code: "all",
          label: "全部赛季",
          description: `跨赛季生涯汇总 · ${seasonsMeta.total_matches} 场`,
        },
      ]
    : [
        { code: "S1", label: "S1 赛季", description: "当前默认赛季" },
        { code: "S2", label: "S2 赛季", description: "待开赛 · 暂无对局" },
        { code: "all", label: "全部赛季", description: "跨赛季生涯汇总" },
      ];

  const currentLabel =
    items.find((item) => item.code.toLowerCase() === season.toLowerCase())?.label ??
    formatSeasonLabel(season);

  useEffect(() => {
    if (!open) return;

    const handlePointerDown = (event: PointerEvent) => {
      if (!containerRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };

    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  return (
    <div ref={containerRef} className={cn("relative shrink-0", className)}>
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`切换赛季范围，当前为${currentLabel}`}
        title={`当前赛季范围：${currentLabel}（点击切换）`}
        className={cn(
          "inline-flex h-8 items-center gap-1.5 rounded-well border border-rule bg-paper-2 px-2.5 text-xs font-medium text-ink transition hover:bg-paper-3 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
          open && "border-accent bg-paper-3",
        )}
      >
        <Trophy className="h-3.5 w-3.5 shrink-0 text-accent" aria-hidden="true" />
        <span>{currentLabel}</span>
        <ChevronDown
          className={cn(
            "h-3.5 w-3.5 text-muted transition-transform",
            open && "rotate-180 text-ink",
          )}
          aria-hidden="true"
        />
      </button>

      {open && (
        <div
          role="listbox"
          aria-label="赛季范围列表"
          className="absolute right-0 top-full z-[300] mt-2 w-56 rounded-well border border-rule bg-paper-2 p-1.5 shadow-card"
        >
          <p className="px-2.5 pb-1.5 pt-1 text-xs font-medium text-muted">切换赛季范围</p>
          <div className="space-y-0.5">
            {items.map((item) => {
              const active = item.code.toLowerCase() === season.toLowerCase();
              return (
                <button
                  key={item.code}
                  type="button"
                  role="option"
                  aria-selected={active}
                  onClick={() => {
                    onChange(item.code);
                    setOpen(false);
                  }}
                  className={cn(
                    "flex w-full items-center justify-between gap-2.5 rounded-xl px-2.5 py-2 text-left transition",
                    active
                      ? "bg-paper-3 text-ink"
                      : "text-ink-2 hover:bg-paper-3 hover:text-ink",
                  )}
                >
                  <span className="min-w-0 flex-1">
                    <span className="block text-xs font-semibold leading-tight">{item.label}</span>
                    <span className="num mt-0.5 block truncate text-xs leading-tight text-muted">
                      {item.description}
                    </span>
                  </span>
                  {active && (
                    <Check className="h-3.5 w-3.5 shrink-0 text-accent" aria-hidden="true" />
                  )}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
