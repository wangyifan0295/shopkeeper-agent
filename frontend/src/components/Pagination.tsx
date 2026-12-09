/**
 * 共享分页器组件
 * 经典数字页码轨道：首页 / 上一页 / 智能折叠数字页码（恒定格数防抖）/ 下一页 / 末页
 */
import {
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  MoreHorizontal,
} from "lucide-react";
import { cn } from "../lib/format";

type PaginationProps = {
  page: number;
  totalPages: number;
  disabled?: boolean;
  onChange: (page: number) => void;
};

type PageItem = number | "ellipsis-left" | "ellipsis-right";

/** 生成最多 7 格的页码序列，翻页时总格数恒定不晃动 */
function buildPageItems(page: number, totalPages: number): PageItem[] {
  if (totalPages <= 7) {
    return Array.from({ length: totalPages }, (_, idx) => idx + 1);
  }
  if (page <= 4) {
    return [1, 2, 3, 4, 5, "ellipsis-right", totalPages];
  }
  if (page >= totalPages - 3) {
    return [
      1,
      "ellipsis-left",
      totalPages - 4,
      totalPages - 3,
      totalPages - 2,
      totalPages - 1,
      totalPages,
    ];
  }
  return [1, "ellipsis-left", page - 1, page, page + 1, "ellipsis-right", totalPages];
}

export function Pagination({ page, totalPages, disabled = false, onChange }: PaginationProps) {
  const safeTotal = Math.max(1, totalPages);
  const safePage = Math.max(1, Math.min(safeTotal, page));
  const items = buildPageItems(safePage, safeTotal);

  const isFirst = safePage <= 1;
  const isLast = safePage >= safeTotal;

  const navBtnClass =
    "inline-flex h-8 items-center justify-center gap-1 rounded-pill text-xs font-medium text-ink-2 transition duration-150 hover:bg-paper-2 hover:text-ink active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-35 disabled:hover:bg-transparent disabled:hover:text-ink-2 disabled:active:scale-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus";

  return (
    <nav
      aria-label="分页导航"
      className="inline-flex max-w-full items-center gap-0.5 rounded-pill border border-rule bg-paper p-1"
    >
      <button
        type="button"
        onClick={() => onChange(1)}
        disabled={isFirst || disabled}
        className={cn(navBtnClass, "px-2 sm:px-2.5")}
        title="首页"
        aria-label="回到首页"
      >
        <ChevronsLeft className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span className="hidden sm:inline">首页</span>
      </button>

      <button
        type="button"
        onClick={() => onChange(Math.max(1, safePage - 1))}
        disabled={isFirst || disabled}
        className={cn(navBtnClass, "w-8")}
        title="上一页"
        aria-label="上一页"
      >
        <ChevronLeft className="h-4 w-4" aria-hidden="true" />
      </button>

      <span className="mx-0.5 h-4 w-px bg-rule" aria-hidden="true" />

      {/* 桌面端：经典数字页码 */}
      <div className="hidden items-center gap-0.5 sm:flex">
        {items.map((item) => {
          if (typeof item !== "number") {
            return (
              <span
                key={item}
                aria-hidden="true"
                className="inline-flex h-8 w-7 select-none items-center justify-center text-muted"
              >
                <MoreHorizontal className="h-3.5 w-3.5" />
              </span>
            );
          }
          const active = item === safePage;
          return (
            <button
              key={item}
              type="button"
              disabled={disabled}
              aria-current={active ? "page" : undefined}
              onClick={() => {
                if (!active) onChange(item);
              }}
              className={cn(
                "num inline-flex h-8 min-w-8 items-center justify-center rounded-pill px-2 text-xs transition duration-150 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
                active
                  ? "bg-accent font-semibold text-accent-ink shadow-sm"
                  : "font-medium text-ink-2 hover:bg-paper-2 hover:text-ink active:scale-[0.97]",
                disabled && !active && "cursor-not-allowed opacity-40",
              )}
            >
              {item}
            </button>
          );
        })}
      </div>

      {/* 移动端：紧凑当前页指示 */}
      <span className="num flex items-center px-2.5 text-xs text-muted sm:hidden">
        <strong className="font-semibold text-ink">{safePage}</strong>
        <span className="mx-1">/</span>
        <span>{safeTotal}</span>
      </span>

      <span className="mx-0.5 h-4 w-px bg-rule" aria-hidden="true" />

      <button
        type="button"
        onClick={() => onChange(Math.min(safeTotal, safePage + 1))}
        disabled={isLast || disabled}
        className={cn(navBtnClass, "w-8")}
        title="下一页"
        aria-label="下一页"
      >
        <ChevronRight className="h-4 w-4" aria-hidden="true" />
      </button>

      <button
        type="button"
        onClick={() => onChange(safeTotal)}
        disabled={isLast || disabled}
        className={cn(navBtnClass, "px-2 sm:px-2.5")}
        title="末页"
        aria-label="前往末页"
      >
        <span className="hidden sm:inline">末页</span>
        <ChevronsRight className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      </button>
    </nav>
  );
}
