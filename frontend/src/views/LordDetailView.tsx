/**
 * 棋手详情右侧抽屉组件
 * 展示单个棋手的总体表现（大字绝对战绩行，点击直达对应筛选对局弹窗 + 吃鸡率/前三率/平均名次基线对照）
 * 与「选手使用表现」：点击任意选手名可直接穿透切换至选手详情抽屉。
 */
import {
  ArrowDown,
  ArrowLeftRight,
  ArrowUp,
  ArrowUpRight,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ErrorBanner } from "../components/ErrorBanner";
import { LordAvatar } from "../components/LordAvatar";
import { PlayerMatchesModal } from "../components/PlayerMatchesModal";
import { WIN_RATE_BASELINE, WinRate } from "../components/WinRate";
import { fetchLordDetail } from "../lib/statsApi";
import { cn, formatSeasonLabel } from "../lib/format";
import type { LordDetail, PlayerMatchPlaceFilter, SortOrder } from "../types/stats";

const TOP3_BASELINE = 50;
const AVG_PLACE_BASELINE = 3.5;

type LordPlayerSortBy = "matches" | "win_rate" | "top3_rate" | "avg_place";

const PLAYER_SORT_COLUMNS: Array<{
  key: LordPlayerSortBy;
  label: string;
  titleLabel?: string;
  defaultOrder: SortOrder;
}> = [
  { key: "matches", label: "场次", defaultOrder: "desc" },
  { key: "win_rate", label: "吃鸡率", defaultOrder: "desc" },
  { key: "top3_rate", label: "前三率", defaultOrder: "desc" },
  { key: "avg_place", label: "均名", titleLabel: "平均名次", defaultOrder: "asc" },
];

type LordDetailDrawerProps = {
  lord: string;
  season: string;
  onClose: () => void;
  onSelectPlayer: (player: string) => void;
};

export function LordDetailDrawer({
  lord,
  season,
  onClose,
  onSelectPlayer,
}: LordDetailDrawerProps) {
  const [detail, setDetail] = useState<LordDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshKey, setRefreshKey] = useState(0);
  const [sortBy, setSortBy] = useState<LordPlayerSortBy>("matches");
  const [order, setOrder] = useState<SortOrder>("desc");
  const [matchesFilter, setMatchesFilter] = useState<PlayerMatchPlaceFilter | null>(null);

  useEffect(() => {
    setMatchesFilter(null);
  }, [lord, season]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setDetail(null);
    setError(null);
    setSortBy("matches");
    setOrder("desc");

    fetchLordDetail(lord, season)
      .then((result) => {
        if (!cancelled) setDetail(result);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [lord, season, refreshKey]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  const toggleSort = (column: LordPlayerSortBy, defaultOrder: SortOrder) => {
    if (sortBy === column) {
      setOrder((current) => (current === "desc" ? "asc" : "desc"));
    } else {
      setSortBy(column);
      setOrder(defaultOrder);
    }
  };

  const sortedPlayers = useMemo(() => {
    if (!detail) return [];
    return [...detail.player_stats].sort((a, b) => {
      const diff = a[sortBy] - b[sortBy];
      if (diff !== 0) return order === "desc" ? -diff : diff;
      return b.matches - a.matches;
    });
  }, [detail, sortBy, order]);

  // 绝对场次统计：总场次 / 吃鸡数 / 进前三场次（含 2–3 名拆分）
  const top3Count = detail ? Math.round((detail.matches * detail.top3_rate) / 100) : 0;
  const top23Count = detail ? Math.max(0, top3Count - detail.wins) : 0;

  const winDelta = detail ? detail.win_rate - WIN_RATE_BASELINE : 0;
  const top3Delta = detail ? detail.top3_rate - TOP3_BASELINE : 0;
  const placeDelta = detail ? AVG_PLACE_BASELINE - detail.avg_place : 0;

  const activeSortColumn = PLAYER_SORT_COLUMNS.find((col) => col.key === sortBy);
  const activeSortLabel = activeSortColumn?.titleLabel ?? activeSortColumn?.label ?? "场次";
  const sortDirectionLabel = order === "desc" ? "从高到低" : "从低到高";

  const renderSortHeader = (column: (typeof PLAYER_SORT_COLUMNS)[number]) => {
    const active = sortBy === column.key;
    return (
      <button
        type="button"
        onClick={() => toggleSort(column.key, column.defaultOrder)}
        className={cn(
          "inline-flex items-center gap-1 transition hover:text-ink-2",
          active ? "text-ink" : "text-muted",
        )}
        title={`按${column.titleLabel ?? column.label}排序`}
      >
        {column.label}
        {active ? (
          order === "desc" ? (
            <ArrowDown className="h-3 w-3 text-accent" aria-hidden="true" />
          ) : (
            <ArrowUp className="h-3 w-3 text-accent" aria-hidden="true" />
          )
        ) : (
          <ArrowLeftRight className="h-3 w-3 opacity-50" aria-hidden="true" />
        )}
      </button>
    );
  };

  return (
    <>
      <div
        className="drawer-backdrop fixed inset-0 z-[400] flex justify-end bg-black/55"
        onClick={onClose}
      >
        <section
          role="dialog"
          aria-modal="true"
          aria-label={`${lord} 的棋手详情`}
          onClick={(event) => event.stopPropagation()}
          className="drawer-panel flex h-dvh w-full max-w-[620px] flex-col border-l border-rule bg-paper text-ink shadow-card"
        >
          <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-rule bg-sidebar px-5">
            <div className="flex min-w-0 items-center gap-3">
              <LordAvatar lord={lord} size="md" />
              <div className="min-w-0">
                <h2 className="truncate font-display text-lg text-ink">{lord}</h2>
                {detail && (
                  <p className="num truncate text-xs text-muted">
                    {formatSeasonLabel(season)} · 共 {detail.matches} 场 · {detail.wins} 鸡 ·{" "}
                    {detail.player_stats.length} 位选手选用
                  </p>
                )}
              </div>
            </div>
            <button
              type="button"
              onClick={onClose}
              className="icon-btn shrink-0"
              title="关闭（Esc）"
              aria-label="关闭棋手详情"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </header>

          <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 py-6">
            {error ? (
              <ErrorBanner
                message={error.includes("404") ? "未找到该棋手，可能数据已更新。" : error}
                onRetry={() => setRefreshKey((key) => key + 1)}
              />
            ) : loading || detail === null ? (
              <div className="space-y-6" aria-label="加载中">
                <div className="well space-y-5 p-5">
                  <div className="grid grid-cols-3 gap-4">
                    {Array.from({ length: 3 }).map((_, index) => (
                      <div key={index} className="space-y-2.5">
                        <span className="skeleton block h-3 w-12" />
                        <span className="skeleton block h-8 w-16" />
                        <span className="skeleton block h-3 w-20" />
                      </div>
                    ))}
                  </div>
                  <div className="grid grid-cols-3 gap-4 border-t border-rule pt-4">
                    {Array.from({ length: 3 }).map((_, index) => (
                      <div key={index} className="space-y-2">
                        <span className="skeleton block h-3 w-12" />
                        <span className="skeleton block h-7 w-20" />
                        <span className="skeleton block h-3 w-16" />
                      </div>
                    ))}
                  </div>
                </div>
                <div className="space-y-3">
                  {Array.from({ length: 6 }).map((_, index) => (
                    <div key={index} className="flex items-center justify-between gap-4">
                      <span className="skeleton h-4 w-28" />
                      <span className="skeleton h-4 w-12" />
                      <span className="skeleton h-4 w-14" />
                      <span className="skeleton h-4 w-14" />
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <div className="space-y-7">
                {/* 棋手概览井：上行大字绝对战绩（可点击直达对局筛选）+ 下行效率与均线对比 */}
                <section className="well space-y-4 p-5">
                  <div className="grid grid-cols-3 gap-3 sm:gap-4">
                    <button
                      type="button"
                      disabled={detail.matches === 0}
                      onClick={() => setMatchesFilter("all")}
                      className="group -mx-2 -my-1.5 rounded-md px-2 py-1.5 text-left transition hover:bg-paper-3 disabled:cursor-default disabled:hover:bg-transparent focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
                      title={
                        detail.matches > 0
                          ? `查看 ${lord} 的全部 ${detail.matches} 场出场对局`
                          : "暂无出场记录"
                      }
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span className="label">总场次</span>
                        {detail.matches > 0 && (
                          <span className="inline-flex items-center gap-0.5 text-xs text-muted opacity-70 transition group-hover:text-accent group-hover:opacity-100">
                            全部
                            <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                          </span>
                        )}
                      </div>
                      <div className="mt-1.5 flex items-baseline gap-1">
                        <span className="figure text-3xl text-ink">{detail.matches}</span>
                        <span className="text-xs font-medium text-muted">场</span>
                      </div>
                      <p className="num mt-1 truncate text-xs text-muted">
                        共 {detail.player_stats.length} 位选手选用
                      </p>
                    </button>

                    <div className="border-l border-rule pl-3 sm:pl-4">
                      <button
                        type="button"
                        disabled={detail.matches === 0}
                        onClick={() => setMatchesFilter("win")}
                        className="group -mx-2 -my-1.5 block w-[calc(100%+1rem)] rounded-md px-2 py-1.5 text-left transition hover:bg-paper-3 disabled:cursor-default disabled:hover:bg-transparent focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
                        title={
                          detail.matches > 0
                            ? `查看 ${lord} 的 ${detail.wins} 场吃鸡对局`
                            : "暂无出场记录"
                        }
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span className="label">吃鸡数</span>
                          {detail.matches > 0 && (
                            <span className="inline-flex items-center gap-0.5 text-xs text-muted opacity-70 transition group-hover:text-accent group-hover:opacity-100">
                              仅吃鸡
                              <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                            </span>
                          )}
                        </div>
                        <div className="mt-1.5 flex items-baseline gap-1">
                          <span
                            className={cn(
                              "figure text-3xl",
                              detail.wins > 0 ? "text-accent" : "text-ink",
                            )}
                          >
                            {detail.wins}
                          </span>
                          <span
                            className={cn(
                              "text-xs font-medium",
                              detail.wins > 0 ? "text-accent" : "text-muted",
                            )}
                          >
                            鸡
                          </span>
                        </div>
                        <p className="num mt-1 truncate text-xs text-muted">第 1 名场次</p>
                      </button>
                    </div>

                    <div className="border-l border-rule pl-3 sm:pl-4">
                      <button
                        type="button"
                        disabled={detail.matches === 0}
                        onClick={() => setMatchesFilter("top3")}
                        className="group -mx-2 -my-1.5 block w-[calc(100%+1rem)] rounded-md px-2 py-1.5 text-left transition hover:bg-paper-3 disabled:cursor-default disabled:hover:bg-transparent focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
                        title={
                          detail.matches > 0
                            ? `查看 ${lord} 的 ${top3Count} 场前三对局`
                            : "暂无出场记录"
                        }
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span className="label">进前三</span>
                          {detail.matches > 0 && (
                            <span className="inline-flex items-center gap-0.5 text-xs text-muted opacity-70 transition group-hover:text-accent group-hover:opacity-100">
                              前三
                              <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                            </span>
                          )}
                        </div>
                        <div className="mt-1.5 flex items-baseline gap-1">
                          <span
                            className={cn(
                              "figure text-3xl",
                              top3Count > 0 ? "text-success" : "text-ink",
                            )}
                          >
                            {top3Count}
                          </span>
                          <span className="text-xs font-medium text-muted">场</span>
                        </div>
                        <p className="num mt-1 truncate text-xs text-muted">
                          含 {detail.wins} 鸡 · {top23Count} 次 2–3 名
                        </p>
                      </button>
                    </div>
                  </div>

                  <dl className="grid grid-cols-3 gap-3 border-t border-rule pt-4 sm:gap-4">
                    <div>
                      <dt className="label">吃鸡率</dt>
                      <dd
                        className={cn(
                          "figure mt-1.5 text-xl sm:text-2xl",
                          detail.win_rate >= 25 ? "text-accent" : "text-ink",
                        )}
                      >
                        {detail.win_rate.toFixed(2)}%
                      </dd>
                      <p
                        className={cn(
                          "num mt-1 text-xs",
                          detail.matches > 0 && winDelta >= 0 ? "text-success" : "text-muted",
                        )}
                      >
                        {detail.matches === 0
                          ? "暂无出场"
                          : winDelta >= 0
                            ? `高于基线 +${winDelta.toFixed(1)}%`
                            : `低于基线 ${winDelta.toFixed(1)}%`}
                      </p>
                    </div>

                    <div className="border-l border-rule pl-3 sm:pl-4">
                      <dt className="label">前三率</dt>
                      <dd className="figure mt-1.5 text-xl text-ink sm:text-2xl">
                        {detail.top3_rate.toFixed(2)}%
                      </dd>
                      <p
                        className={cn(
                          "num mt-1 text-xs",
                          detail.matches > 0 && top3Delta >= 0 ? "text-success" : "text-muted",
                        )}
                      >
                        {detail.matches === 0
                          ? "暂无出场"
                          : top3Delta >= 0
                            ? `高于均线 +${top3Delta.toFixed(1)}%`
                            : `低于均线 ${top3Delta.toFixed(1)}%`}
                      </p>
                    </div>

                    <div className="border-l border-rule pl-3 sm:pl-4">
                      <dt className="label">平均名次</dt>
                      <dd className="figure mt-1.5 text-xl text-ink sm:text-2xl">
                        {detail.matches > 0 ? detail.avg_place.toFixed(2) : "—"}
                      </dd>
                      <p
                        className={cn(
                          "num mt-1 text-xs",
                          detail.matches > 0 && placeDelta >= 0 ? "text-success" : "text-muted",
                        )}
                      >
                        {detail.matches === 0
                          ? "暂无出场"
                          : placeDelta >= 0
                            ? `优于均线 ${placeDelta.toFixed(2)}`
                            : `弱于均线 ${Math.abs(placeDelta).toFixed(2)}`}
                      </p>
                    </div>
                  </dl>
                </section>

                {/* 擅长选手排行：紧凑内边距 + 选手名截断，保证 6 列完整贴合抽屉宽度无横向滚动条 */}
                <section>
                  <div className="mb-3 flex items-baseline justify-between gap-2">
                    <h3 className="font-display text-base text-ink">选手使用表现</h3>
                    <p className="label num text-xs">
                      {detail.player_stats.length} 位选手 · 按{activeSortLabel}
                      {sortDirectionLabel}
                    </p>
                  </div>

                  {sortedPlayers.length === 0 ? (
                    <p className="well px-4 py-8 text-center text-sm text-muted">
                      暂无选手使用过该棋手的记录
                    </p>
                  ) : (
                    <div className="well px-1.5 py-1 max-sm:overflow-x-auto">
                      <table className="data-table [&_td]:px-2 [&_th]:px-2">
                        <thead>
                          <tr>
                            <th scope="col">选手</th>
                            <th scope="col" className="cell-num">
                              {renderSortHeader(PLAYER_SORT_COLUMNS[0])}
                            </th>
                            <th scope="col" className="cell-num">吃鸡</th>
                            <th scope="col" className="cell-num">
                              {renderSortHeader(PLAYER_SORT_COLUMNS[1])}
                            </th>
                            <th scope="col" className="cell-num">
                              {renderSortHeader(PLAYER_SORT_COLUMNS[2])}
                            </th>
                            <th scope="col" className="cell-num">
                              {renderSortHeader(PLAYER_SORT_COLUMNS[3])}
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {sortedPlayers.map((row) => (
                            <tr key={row.player} className="transition hover:bg-paper-3">
                              <td className="font-medium text-ink">
                                <button
                                  type="button"
                                  onClick={() => onSelectPlayer(row.player)}
                                  className="block max-w-[126px] truncate text-left underline-offset-4 transition hover:text-accent hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-focus"
                                  title={`${row.player} · 点击切换至该选手详情`}
                                >
                                  {row.player}
                                </button>
                              </td>
                              <td className="cell-num text-ink">{row.matches}</td>
                              <td className="cell-num text-ink">{row.wins}</td>
                              <td className="cell-num">
                                <WinRate value={row.win_rate} />
                              </td>
                              <td className="cell-num text-ink-2">{row.top3_rate.toFixed(2)}%</td>
                              <td className="cell-num text-ink-2">{row.avg_place.toFixed(2)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>

                <p className="label text-xs leading-5">
                  6 人局基准：吃鸡率 16.7% / 前三率 50.0% / 平均名次 3.50；点击任意选手名可直接切换查看该选手档案。
                </p>
              </div>
            )}
          </div>
        </section>
      </div>

      {matchesFilter && (
        <PlayerMatchesModal
          lord={lord}
          season={season}
          placeFilter={matchesFilter}
          onClose={() => setMatchesFilter(null)}
        />
      )}
    </>
  );
}
