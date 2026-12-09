/**
 * 选手历史对局原地弹窗
 * 从选手详情抽屉点击「查看对局」打开，不跳转菜单、不打断当前页面状态：
 * - 支持按「全部 / 仅吃鸡 / 前三」快速筛选与分页加载更多
 * - 点击任意对局行在行内展开同局 1–6 名选手与棋手（带头像），高亮当前选手
 */
import { ChevronDown, Crown, LoaderCircle, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { fetchPlayerMatches } from "../lib/statsApi";
import { cn, formatSeasonLabel } from "../lib/format";
import type { PlayerMatchPlaceFilter, PlayerMatchRow } from "../types/stats";
import { ErrorBanner } from "./ErrorBanner";
import { LordAvatar } from "./LordAvatar";

const PAGE_SIZE = 15;

const FILTER_TABS: Array<{ key: PlayerMatchPlaceFilter; label: string }> = [
  { key: "all", label: "全部" },
  { key: "win", label: "仅吃鸡" },
  { key: "top3", label: "前三" },
];

function extractMode(matchId: string): string {
  const parts = matchId.split("-");
  return parts.length >= 4 ? parts.slice(3).join("-") : "万象大赛";
}

function formatHour(hour: number): string {
  return `${String(hour).padStart(2, "0")}:00`;
}

function placeTone(place: number): string {
  if (place === 1) return "text-accent font-semibold";
  if (place <= 3) return "text-success font-medium";
  return "text-muted";
}

type PlayerMatchesModalProps = {
  player: string;
  season: string;
  initialFilter?: PlayerMatchPlaceFilter;
  onClose: () => void;
};

export function PlayerMatchesModal({
  player,
  season,
  initialFilter = "all",
  onClose,
}: PlayerMatchesModalProps) {
  const [filter, setFilter] = useState<PlayerMatchPlaceFilter>(initialFilter);
  const [rows, setRows] = useState<PlayerMatchRow[]>([]);
  const [total, setTotal] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [switching, setSwitching] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const seqRef = useRef(0);
  const listScrollRef = useRef<HTMLDivElement | null>(null);
  const cacheRef = useRef<
    Partial<
      Record<
        PlayerMatchPlaceFilter,
        { rows: PlayerMatchRow[]; total: number; hasMore: boolean; page: number }
      >
    >
  >({});

  useEffect(() => {
    cacheRef.current = {};
  }, [player, season]);

  const loadPage = useCallback(
    async (
      nextPage: number,
      append: boolean,
      targetFilter: PlayerMatchPlaceFilter,
    ) => {
      const seq = ++seqRef.current;
      if (append) {
        setLoadingMore(true);
      } else {
        const cached = cacheRef.current[targetFilter];
        if (cached) {
          setRows(cached.rows);
          setTotal(cached.total);
          setHasMore(cached.hasMore);
          setPage(cached.page);
          setExpandedId(null);
          setLoading(false);
          setSwitching(false);
          setError(null);
          if (listScrollRef.current) listScrollRef.current.scrollTop = 0;
          return;
        }
        // 首次打开无数据时展示骨架屏；切换 Tab 时原地保留旧内容轻淡化，防闪烁跳动
        if (Object.keys(cacheRef.current).length === 0) {
          setLoading(true);
        } else {
          setSwitching(true);
        }
      }
      setError(null);
      try {
        const res = await fetchPlayerMatches({
          player,
          season,
          placeFilter: targetFilter,
          page: nextPage,
          pageSize: PAGE_SIZE,
        });
        if (seq !== seqRef.current) return;
        setTotal(res.total);
        setHasMore(res.has_more);
        setPage(nextPage);
        if (append) {
          setRows((prev) => {
            const seen = new Set(prev.map((item) => item.match_id));
            const merged = [
              ...prev,
              ...res.rows.filter((item) => !seen.has(item.match_id)),
            ];
            cacheRef.current[targetFilter] = {
              rows: merged,
              total: res.total,
              hasMore: res.has_more,
              page: nextPage,
            };
            return merged;
          });
        } else {
          cacheRef.current[targetFilter] = {
            rows: res.rows,
            total: res.total,
            hasMore: res.has_more,
            page: nextPage,
          };
          setRows(res.rows);
          setExpandedId(null);
          if (listScrollRef.current) listScrollRef.current.scrollTop = 0;
        }
      } catch (err) {
        if (seq !== seqRef.current) return;
        setError(err instanceof Error ? err.message : String(err));
      } finally {
        if (seq === seqRef.current) {
          setLoading(false);
          setSwitching(false);
          setLoadingMore(false);
        }
      }
    },
    [player, season],
  );

  useEffect(() => {
    void loadPage(1, false, filter);
  }, [loadPage, filter]);

  // Esc 优先关闭弹窗，阻止触发外层抽屉关闭
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.stopImmediatePropagation();
        onClose();
      }
    };
    document.addEventListener("keydown", handleKeyDown, true);
    return () => document.removeEventListener("keydown", handleKeyDown, true);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-[450] flex items-center justify-center bg-black/60 p-3 sm:p-5"
      onClick={onClose}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-label={`${player} 的历史对局`}
        onClick={(event) => event.stopPropagation()}
        className="flex h-[min(78dvh,640px)] w-full max-w-2xl flex-col overflow-hidden rounded-card border border-rule bg-paper text-ink shadow-card"
      >
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-rule bg-sidebar px-4 py-3.5 sm:px-5">
          <div className="min-w-0">
            <h3 className="truncate font-display text-base text-ink">
              {player} · 历史对局
            </h3>
            <p className="num mt-0.5 text-xs text-muted">
              {formatSeasonLabel(season)} · 共 {total} 场 · 点击任意一场展开 6 人阵容
            </p>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <div className="inline-flex rounded-well border border-rule bg-paper-2 p-0.5 text-xs">
              {FILTER_TABS.map((tab) => {
                const active = filter === tab.key;
                return (
                  <button
                    key={tab.key}
                    type="button"
                    onClick={() => setFilter(tab.key)}
                    className={cn(
                      "rounded-lg px-2.5 py-1 transition",
                      active
                        ? "bg-accent font-semibold text-accent-ink"
                        : "text-ink-2 hover:text-ink",
                    )}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>

            <button
              type="button"
              onClick={onClose}
              className="icon-btn"
              title="关闭（Esc）"
              aria-label="关闭历史对局弹窗"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </header>

        <div
          ref={listScrollRef}
          className={cn(
            "min-h-0 flex-1 overflow-y-auto overscroll-contain p-4 transition-opacity",
            switching && "opacity-60 pointer-events-none",
          )}
        >
          {error ? (
            <ErrorBanner
              message={error}
              onRetry={() => void loadPage(1, false, filter)}
            />
          ) : loading ? (
            <div className="space-y-2" aria-label="加载中">
              {Array.from({ length: 6 }).map((_, idx) => (
                <div key={idx} className="skeleton h-12 w-full rounded-well" />
              ))}
            </div>
          ) : rows.length === 0 ? (
            <div className="well py-14 text-center">
              <p className="text-sm text-ink-2">当前筛选下暂无历史对局</p>
              {filter !== "all" && (
                <button
                  type="button"
                  onClick={() => setFilter("all")}
                  className="btn btn-quiet mt-4 text-xs"
                >
                  查看全部场次
                </button>
              )}
            </div>
          ) : (
            <div className="space-y-2">
              {rows.map((row) => {
                const isOpen = expandedId === row.match_id;
                const showSeason = season.toLowerCase() === "all" && row.season;
                return (
                  <div
                    key={row.match_id}
                    className={cn(
                      "overflow-hidden rounded-well border transition-colors",
                      isOpen
                        ? "border-accent bg-paper-2"
                        : "border-rule bg-paper-2 hover:border-muted",
                    )}
                  >
                    <button
                      type="button"
                      aria-expanded={isOpen}
                      onClick={() =>
                        setExpandedId((prev) =>
                          prev === row.match_id ? null : row.match_id,
                        )
                      }
                      className="flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left text-xs sm:px-4"
                    >
                      <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                        <span className="num font-medium text-ink">
                          {row.match_date} {formatHour(row.slot_hour)}
                        </span>
                        <span className="text-muted">· {extractMode(row.match_id)}</span>
                        {showSeason && <span className="chip-accent">{row.season}</span>}
                        {row.banned_faction ? (
                          <span className="pill-tag">禁{row.banned_faction}</span>
                        ) : null}
                      </div>

                      <div className="flex shrink-0 items-center gap-2">
                        <span className={cn("num inline-flex items-center gap-1", placeTone(row.place))}>
                          {row.place === 1 && (
                            <Crown className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
                          )}
                          第 {row.place} 名
                        </span>
                        <span className="text-muted">·</span>
                        <span className="inline-flex items-center gap-1.5 font-medium text-ink">
                          <LordAvatar lord={row.lord} size="xs" />
                          <span>{row.lord}</span>
                        </span>
                        <ChevronDown
                          className={cn(
                            "ml-0.5 h-4 w-4 text-muted transition-transform",
                            isOpen && "rotate-180 text-ink",
                          )}
                          aria-hidden="true"
                        />
                      </div>
                    </button>

                    {isOpen && (
                      <div className="border-t border-rule bg-paper/70 p-3">
                        <div className="mb-2 flex items-center justify-between text-xs text-muted">
                          <span>本局 6 人完整战绩</span>
                          <span className="num font-mono">{row.match_id}</span>
                        </div>
                        <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                          {row.players.map((seat) => {
                            const isSelf = seat.player === player;
                            return (
                              <div
                                key={`${row.match_id}-${seat.place}-${seat.player}`}
                                className={cn(
                                  "flex items-center justify-between gap-2 rounded-xl border px-3 py-2 text-xs",
                                  isSelf
                                    ? "border-accent bg-[color-mix(in_oklab,var(--color-accent)_12%,transparent)] text-ink"
                                    : "border-rule bg-paper-2 text-ink-2",
                                )}
                              >
                                <span className="flex min-w-0 items-center gap-2">
                                  <span
                                    className={cn(
                                      "num inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-pill text-[11px]",
                                      seat.place === 1
                                        ? "bg-accent font-bold text-accent-ink"
                                        : seat.place <= 3
                                          ? "bg-paper-3 font-semibold text-ink"
                                          : "bg-paper text-muted",
                                    )}
                                  >
                                    {seat.place}
                                  </span>
                                  <span
                                    className={cn(
                                      "truncate",
                                      isSelf ? "font-semibold text-ink" : "text-ink",
                                    )}
                                  >
                                    {seat.player}
                                  </span>
                                  {isSelf && (
                                    <span className="shrink-0 font-medium text-accent">
                                      当前
                                    </span>
                                  )}
                                </span>
                                <span className="inline-flex shrink-0 items-center gap-1.5 text-ink-2">
                                  <LordAvatar lord={seat.lord} size="xs" />
                                  <span>{seat.lord}</span>
                                </span>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <footer className="flex h-12 shrink-0 items-center justify-between border-t border-rule bg-paper-2 px-4 text-xs text-muted sm:px-5">
          <span className="num">
            {loading
              ? "正在加载对局…"
              : switching
                ? "正在切换筛选…"
                : `已显示 ${rows.length} / ${total} 场`}
          </span>
          {total > 0 && hasMore ? (
            <button
              type="button"
              disabled={loadingMore || switching}
              onClick={() => void loadPage(page + 1, true, filter)}
              className="btn btn-quiet h-8 min-h-0 px-3 text-xs"
            >
              {loadingMore ? (
                <>
                  <LoaderCircle className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  加载中…
                </>
              ) : (
                "加载更多"
              )}
            </button>
          ) : (
            <span>{loading ? "" : total > 0 ? "已显示全部场次" : "暂无记录"}</span>
          )}
        </footer>
      </section>
    </div>
  );
}
