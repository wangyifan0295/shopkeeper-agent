/**
 * 预测页专用图文选将选择器
 * 解决纯文本下拉选将辨识度低的问题：
 * - 收起态：左侧直接呈现高清棋手头像 + 清晰棋手名 + 精简胜率摘要，6 席位阵容一眼可辨
 * - 展开态：顶部搜索框 + 3 列棋手头像卡片网格，支持打字秒搜与看图直点
 */
import { Check, ChevronDown, Crown, Search, X } from "lucide-react";
import { type KeyboardEvent, useEffect, useMemo, useRef, useState } from "react";
import { cn } from "../lib/format";
import { LordAvatar } from "./LordAvatar";

export type LordPickerOption = {
  name: string;
  matches: number;
  winRate: number;
};

type LordPickerProps = {
  value: string;
  options: LordPickerOption[];
  /** 同局已选棋手计数，用于在网格中轻提示撞棋手 */
  pickedCounts?: Map<string, number>;
  ariaLabel: string;
  onChange: (lord: string) => void;
  className?: string;
};

export function LordPicker({
  value,
  options,
  pickedCounts,
  ariaLabel,
  onChange,
  className,
}: LordPickerProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const containerRef = useRef<HTMLDivElement | null>(null);
  const searchRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    requestAnimationFrame(() => searchRef.current?.focus());

    const handlePointerDown = (event: PointerEvent) => {
      if (!containerRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", handlePointerDown);
    return () => document.removeEventListener("pointerdown", handlePointerDown);
  }, [open]);

  const selectedOption = useMemo(
    () => options.find((item) => item.name === value) ?? null,
    [options, value],
  );

  const filtered = useMemo(() => {
    const keyword = query.trim().toLowerCase();
    if (!keyword) return options;
    return options.filter((item) => item.name.toLowerCase().includes(keyword));
  }, [options, query]);

  const handleSelect = (name: string) => {
    onChange(name);
    setOpen(false);
  };

  const handleSearchKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Escape") {
      setOpen(false);
      return;
    }
    if (event.key === "Enter" && filtered.length > 0) {
      event.preventDefault();
      handleSelect(filtered[0].name);
    }
  };

  return (
    <div ref={containerRef} className={cn("relative min-w-0", className)}>
      <div
        className={cn(
          "flex h-12 items-center gap-2 rounded-well border bg-paper-2 pl-1.5 pr-1 transition",
          open
            ? "border-accent shadow-[0_0_0_2px_color-mix(in_oklab,var(--color-focus)_30%,transparent)]"
            : value
              ? "border-rule hover:border-accent/60"
              : "border-dashed border-rule hover:border-muted",
        )}
      >
        <button
          type="button"
          aria-label={ariaLabel}
          aria-expanded={open}
          onClick={() => setOpen((prev) => !prev)}
          className="flex min-w-0 flex-1 items-center gap-2.5 text-left outline-none"
        >
          {value ? (
            <>
              <LordAvatar lord={value} size="md" className="border-accent/45" />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-semibold leading-tight text-ink">
                  {value}
                </span>
                {selectedOption && (
                  <span className="num block truncate text-[11px] leading-tight text-muted">
                    {selectedOption.matches > 0
                      ? `${selectedOption.matches}场 · ${selectedOption.winRate.toFixed(0)}%鸡`
                      : "暂无场次"}
                  </span>
                )}
              </span>
            </>
          ) : (
            <>
              <span
                aria-hidden="true"
                className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-dashed border-rule bg-paper text-muted"
              >
                <Crown className="h-4 w-4" />
              </span>
              <span className="truncate text-sm text-muted">选择棋手…</span>
            </>
          )}
        </button>

        {value ? (
          <button
            type="button"
            tabIndex={-1}
            aria-label={`清空${ariaLabel}`}
            onClick={() => {
              onChange("");
              setOpen(true);
            }}
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-pill text-muted transition hover:bg-paper-3 hover:text-ink"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        ) : (
          <button
            type="button"
            tabIndex={-1}
            aria-label={`展开${ariaLabel}`}
            onClick={() => setOpen((prev) => !prev)}
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-pill text-muted transition hover:text-ink"
          >
            <ChevronDown
              className={cn("h-4 w-4 transition-transform", open && "rotate-180 text-ink")}
              aria-hidden="true"
            />
          </button>
        )}
      </div>

      {open && (
        <div
          role="dialog"
          aria-label={ariaLabel}
          className="absolute right-0 top-full z-[340] mt-1.5 w-[min(92vw,390px)] rounded-well border border-rule bg-paper-2 p-3 shadow-card sm:w-[410px]"
        >
          <div className="mb-2.5 flex items-center gap-2 rounded-xl border border-rule bg-paper px-2.5 py-2 focus-within:border-accent">
            <Search className="h-3.5 w-3.5 shrink-0 text-muted" aria-hidden="true" />
            <input
              ref={searchRef}
              type="text"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={handleSearchKeyDown}
              placeholder="输入棋手名快速筛选…"
              className="w-full min-w-0 bg-transparent text-xs text-ink outline-none placeholder:text-muted"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery("")}
                className="text-muted hover:text-ink"
                aria-label="清空搜索"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            )}
          </div>

          {filtered.length === 0 ? (
            <p className="py-6 text-center text-xs text-muted">没有匹配的棋手</p>
          ) : (
            <div className="grid max-h-96 grid-cols-3 gap-2 overflow-y-auto overscroll-contain pr-0.5">
              {filtered.map((item) => {
                const isSelected = item.name === value;
                const pickedCount = pickedCounts?.get(item.name) ?? 0;
                const otherPicked = isSelected ? pickedCount - 1 : pickedCount;

                return (
                  <button
                    key={item.name}
                    type="button"
                    onClick={() => handleSelect(item.name)}
                    className={cn(
                      "group relative flex flex-col items-center gap-1.5 rounded-xl border px-2 py-2.5 text-center transition",
                      isSelected
                        ? "border-accent bg-accent/12 text-ink shadow-[0_0_0_1px_color-mix(in_oklab,var(--color-accent)_40%,transparent)]"
                        : "border-rule/70 bg-paper text-ink-2 hover:border-accent/60 hover:bg-paper-3 hover:text-ink",
                    )}
                  >
                    {isSelected && (
                      <span
                        aria-hidden="true"
                        className="absolute right-1.5 top-1.5 inline-flex h-4 w-4 items-center justify-center rounded-pill bg-accent text-accent-ink"
                      >
                        <Check className="h-2.5 w-2.5" />
                      </span>
                    )}
                    {!isSelected && otherPicked > 0 && (
                      <span className="num absolute right-1.5 top-1.5 rounded-pill bg-paper-3 px-1.5 text-[10px] font-medium text-accent">
                        ×{otherPicked}
                      </span>
                    )}
                    <LordAvatar
                      lord={item.name}
                      size="lg"
                      className={cn(
                        "transition-transform group-hover:scale-[1.06]",
                        isSelected && "border-accent",
                      )}
                    />
                    <span
                      className={cn(
                        "w-full truncate text-xs leading-tight",
                        isSelected ? "font-semibold text-ink" : "font-medium text-ink",
                      )}
                    >
                      {item.name}
                    </span>
                    <span className="num w-full truncate text-[11px] leading-tight text-muted">
                      {item.matches > 0 ? `${item.winRate.toFixed(0)}%鸡 · ${item.matches}场` : "暂无场次"}
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
