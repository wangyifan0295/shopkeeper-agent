/**
 * 独立胜率预测视图
 * 面向王牌对决 6 人混战赛前模拟：
 * - 上半区：禁用阵营一键高对比切换 + 6 席位选手/棋手快速模糊搜索录入 + foxminer 实时名单（全量回填/仅拉阵容）+ 历史对局一键载入复盘
 * - 下半区：3 格核心局势摘要卡 + 通栏高对比排行表 + 左右对称清晰双图 + 按需 AI 赛前点评
 */
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  CloudDownload,
  History,
  RefreshCw,
  RotateCcw,
  ShieldBan,
  Sparkles,
  Swords,
  Target,
  TrendingUp,
  Trophy,
} from "lucide-react";
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { EChartBox } from "../components/EChartBox";
import { ErrorBanner } from "../components/ErrorBanner";
import { FilterSelect, type SelectOption } from "../components/FilterSelect";
import { LiveSessionTimer } from "../components/LiveSessionTimer";
import { LordAvatar } from "../components/LordAvatar";
import { LordPicker, type LordPickerOption } from "../components/LordPicker";
import { type ComboboxOption, SearchableCombobox } from "../components/SearchableCombobox";
import { WinRate } from "../components/WinRate";
import { liveSessionInfo } from "../lib/liveSchedule";
import {
  explainPrediction,
  fetchFoxminerLive,
  fetchPredictOptions,
  predictMatch,
} from "../lib/predictApi";
import type { ChartPalette, ECElementEvent, EChartsCoreOption } from "../lib/echarts";
import { cn, formatSeasonLabel } from "../lib/format";
import type {
  FoxminerLiveSnapshot,
  PredictMatchResponse,
  PredictOptionsResponse,
  PredictSeatInput,
  ReplayMatchOption,
} from "../types/predict";

type PredictViewProps = {
  season: string;
  onSelectPlayer: (player: string) => void;
  onSelectLord: (lord: string) => void;
  headerExtra?: ReactNode;
};

type DistributionMode = "tier" | "exact";

const PREDICT_DRAFT_KEY = "workbench-predict-draft-v1";

type PredictDraft = {
  season: string;
  bannedFaction: string;
  seats: PredictSeatInput[];
  replayMatchId: string;
  actualPlaces: Record<string, number> | null;
  liveNotice: string | null;
  lastLiveEventStart: string | null;
  result: PredictMatchResponse | null;
  commentary: string | null;
  distMode: DistributionMode;
};

function readPredictDraft(): PredictDraft | null {
  try {
    const raw = window.sessionStorage.getItem(PREDICT_DRAFT_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<PredictDraft> | null;
    if (!parsed || typeof parsed !== "object") return null;
    if (
      !Array.isArray(parsed.seats) ||
      parsed.seats.length !== 6 ||
      !parsed.seats.every(
        (s) =>
          s &&
          typeof s.seat === "number" &&
          typeof s.player === "string" &&
          typeof s.lord === "string",
      )
    ) {
      return null;
    }
    return {
      season: typeof parsed.season === "string" ? parsed.season : "",
      bannedFaction: typeof parsed.bannedFaction === "string" ? parsed.bannedFaction : "",
      seats: parsed.seats,
      replayMatchId: typeof parsed.replayMatchId === "string" ? parsed.replayMatchId : "",
      actualPlaces:
        parsed.actualPlaces && typeof parsed.actualPlaces === "object"
          ? parsed.actualPlaces
          : null,
      liveNotice: typeof parsed.liveNotice === "string" ? parsed.liveNotice : null,
      lastLiveEventStart:
        typeof parsed.lastLiveEventStart === "string" ? parsed.lastLiveEventStart : null,
      result: parsed.result && typeof parsed.result === "object" ? parsed.result : null,
      commentary: typeof parsed.commentary === "string" ? parsed.commentary : null,
      distMode: parsed.distMode === "exact" ? "exact" : "tier",
    };
  } catch {
    return null;
  }
}

function writePredictDraft(draft: PredictDraft): void {
  try {
    window.sessionStorage.setItem(PREDICT_DRAFT_KEY, JSON.stringify(draft));
  } catch {
    // 隐私模式或存储受限时静默降级，不影响正常使用
  }
}

function clearPredictDraft(): void {
  try {
    window.sessionStorage.removeItem(PREDICT_DRAFT_KEY);
  } catch {
    // 同上
  }
}

function createEmptySeats(): PredictSeatInput[] {
  return Array.from({ length: 6 }, (_, idx) => ({
    seat: idx + 1,
    player: "",
    lord: "",
  }));
}

/** 截断过长昵称，避免横向图 Y 轴标签挤压画布 */
function shortName(name: string, maxLen = 7): string {
  return name.length > maxLen ? `${name.slice(0, maxLen - 1)}…` : name;
}

/** 轻量渲染 AI 点评文本：支持 **加粗** 与按行分段 */
function renderCommentaryLines(text: string) {
  return text
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line, idx) => {
      const parts = line.split(/(\*\*[^*]+\*\*)/g);
      return (
        <p key={idx} className="text-sm leading-7 text-ink-2">
          {parts.map((part, pIdx) => {
            if (part.startsWith("**") && part.endsWith("**")) {
              return (
                <strong key={pIdx} className="font-semibold text-ink">
                  {part.slice(2, -2)}
                </strong>
              );
            }
            return <span key={pIdx}>{part}</span>;
          })}
        </p>
      );
    });
}

export function PredictView({
  season,
  onSelectPlayer,
  onSelectLord,
  headerExtra,
}: PredictViewProps) {
  const [initialDraft] = useState<PredictDraft | null>(() => readPredictDraft());
  const sameSeasonDraft = initialDraft?.season === season ? initialDraft : null;

  const [options, setOptions] = useState<PredictOptionsResponse | null>(null);
  const [loadingOptions, setLoadingOptions] = useState(true);
  const [optionsError, setOptionsError] = useState<string | null>(null);

  const [bannedFaction, setBannedFaction] = useState(() => initialDraft?.bannedFaction ?? "");
  const [seats, setSeats] = useState<PredictSeatInput[]>(
    () => initialDraft?.seats ?? createEmptySeats(),
  );
  const [replayMatchId, setReplayMatchId] = useState(() => sameSeasonDraft?.replayMatchId ?? "");
  const [actualPlaces, setActualPlaces] = useState<Record<string, number> | null>(
    () => sameSeasonDraft?.actualPlaces ?? null,
  );

  const [fetchingLive, setFetchingLive] = useState(false);
  const [liveNotice, setLiveNotice] = useState<string | null>(
    () => initialDraft?.liveNotice ?? null,
  );
  /** 上次成功拉取的场次起点（event_start），用于「仅拉阵容」跨场次误用提醒 */
  const [lastLiveEventStart, setLastLiveEventStart] = useState<string | null>(
    () => initialDraft?.lastLiveEventStart ?? null,
  );

  const [predicting, setPredicting] = useState(false);
  const [predictError, setPredictError] = useState<string | null>(null);
  const [result, setResult] = useState<PredictMatchResponse | null>(
    () => sameSeasonDraft?.result ?? null,
  );

  const [explaining, setExplaining] = useState(false);
  const [explainError, setExplainError] = useState<string | null>(null);
  const [commentary, setCommentary] = useState<string | null>(
    () => sameSeasonDraft?.commentary ?? null,
  );

  const [distMode, setDistMode] = useState<DistributionMode>(
    () => initialDraft?.distMode ?? "tier",
  );
  const [showModelDetails, setShowModelDetails] = useState(false);

  const prevSeasonRef = useRef(season);

  const loadOptions = useCallback(() => {
    setLoadingOptions(true);
    setOptionsError(null);
    fetchPredictOptions(season)
      .then((data) => {
        setOptions(data);
      })
      .catch((err) => {
        setOptionsError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        setLoadingOptions(false);
      });
  }, [season]);

  useEffect(() => {
    // 仅在真正切换赛季时清空旧赛季的预测结果与复盘态；首次挂载保留从 sessionStorage 恢复的快照
    if (prevSeasonRef.current !== season) {
      prevSeasonRef.current = season;
      setReplayMatchId("");
      setActualPlaces(null);
      setResult(null);
      setCommentary(null);
      setPredictError(null);
      setExplainError(null);
    }
    loadOptions();
  }, [season, loadOptions]);

  useEffect(() => {
    const isEmpty =
      !bannedFaction &&
      seats.every((s) => !s.player && !s.lord) &&
      !replayMatchId &&
      !actualPlaces &&
      !liveNotice &&
      !lastLiveEventStart &&
      !result &&
      !commentary &&
      distMode === "tier";
    if (isEmpty) {
      clearPredictDraft();
      return;
    }
    writePredictDraft({
      season,
      bannedFaction,
      seats,
      replayMatchId,
      actualPlaces,
      liveNotice,
      lastLiveEventStart,
      result,
      commentary,
      distMode,
    });
  }, [
    season,
    bannedFaction,
    seats,
    replayMatchId,
    actualPlaces,
    liveNotice,
    lastLiveEventStart,
    result,
    commentary,
    distMode,
  ]);

  const enabledFactions = useMemo(
    () => (options?.factions ?? []).filter((f) => f.is_enabled),
    [options],
  );

  const playerOptions = useMemo<ComboboxOption[]>(
    () =>
      (options?.players ?? []).map((p) => ({
        value: p.name,
        label: p.name,
        meta: `${p.matches}场 · ${p.wins ?? 0}鸡 · 均${p.avg_place.toFixed(1)}`,
      })),
    [options],
  );

  const playerMap = useMemo(
    () => new Map((options?.players ?? []).map((p) => [p.name, p])),
    [options],
  );

  const lordPickerOptions = useMemo<LordPickerOption[]>(
    () =>
      (options?.lords ?? [])
        .filter((l) => l.is_enabled)
        .map((l) => ({
          name: l.name,
          matches: l.matches,
          winRate: l.win_rate,
        })),
    [options],
  );

  const replayOptions = useMemo<SelectOption[]>(
    () =>
      (options?.recent_matches ?? []).map((m) => {
        const champion = m.players.find((p) => p.place === 1);
        const banLabel = m.banned_faction ? `禁${m.banned_faction}` : "无禁";
        return {
          value: m.match_id,
          label: `${m.match_date} ${String(m.slot_hour).padStart(2, "0")}时 · ${banLabel}${champion ? ` · 冠:${champion.player}` : ""}`,
        };
      }),
    [options],
  );

  const selectedPlayersSet = useMemo(
    () => new Set(seats.map((s) => s.player.trim()).filter(Boolean)),
    [seats],
  );

  const lordCountMap = useMemo(() => {
    const counts = new Map<string, number>();
    for (const s of seats) {
      const lord = s.lord.trim();
      if (lord) counts.set(lord, (counts.get(lord) ?? 0) + 1);
    }
    return counts;
  }, [seats]);

  const readySeatsCount = useMemo(
    () => seats.filter((s) => s.player.trim() && s.lord.trim()).length,
    [seats],
  );

  const hasDuplicatePlayers = useMemo(() => {
    const filled = seats.map((s) => s.player.trim()).filter(Boolean);
    return new Set(filled).size !== filled.length;
  }, [seats]);

  const canSubmit = readySeatsCount === 6 && !hasDuplicatePlayers && !predicting;

  const updateSeat = (index: number, patch: Partial<PredictSeatInput>) => {
    setSeats((prev) => prev.map((item, idx) => (idx === index ? { ...item, ...patch } : item)));
    setReplayMatchId("");
    setActualPlaces(null);
    setCommentary(null);
    setExplainError(null);
  };

  const runPredict = useCallback(
    async (
      targetFaction: string,
      targetSeats: PredictSeatInput[],
      keepActualPlaces: Record<string, number> | null = null,
      beforeMatchId: string | null = null,
    ) => {
      setPredicting(true);
      setPredictError(null);
      setCommentary(null);
      setExplainError(null);
      try {
        const res = await predictMatch({
          season,
          banned_faction: targetFaction,
          before_match_id: beforeMatchId,
          seats: targetSeats,
        });
        setResult(res);
        setActualPlaces(keepActualPlaces);
      } catch (err) {
        setPredictError(err instanceof Error ? err.message : String(err));
      } finally {
        setPredicting(false);
      }
    },
    [season],
  );

  const handleLoadReplayMatch = (matchId: string) => {
    setReplayMatchId(matchId);
    if (!matchId) {
      setActualPlaces(null);
      return;
    }
    const found: ReplayMatchOption | undefined = options?.recent_matches.find(
      (m) => m.match_id === matchId,
    );
    if (!found) return;

    const nextSeats: PredictSeatInput[] = found.players.map((p) => ({
      seat: p.seat,
      player: p.player,
      lord: p.lord,
    }));
    const placesMap: Record<string, number> = {};
    for (const p of found.players) {
      placesMap[p.player] = p.place;
    }

    setBannedFaction(found.banned_faction);
    setSeats(nextSeats);
    void runPredict(found.banned_faction, nextSeats, placesMap, found.match_id);
  };

  /** 实时快照公共前置：时间预判 + 拉取 + 时段/模式校验，异常落提示并返回 null */
  const loadLiveSnapshot = async (): Promise<FoxminerLiveSnapshot | null> => {
    // 赛程预判：非拉取窗口（含本场已过 5 分钟）不发起外部请求，本地直接提示
    const hint = liveSessionInfo().hint;
    if (hint) {
      setLiveNotice(hint);
      return null;
    }
    try {
      const snap = await fetchFoxminerLive();
      if (snap.status === "waiting" || snap.players.length === 0) {
        setLiveNotice("当前非比赛时段（比赛为每日 12:00–23:00 整点，名单约开赛 30 秒后可拉取）");
        return null;
      }
      if (snap.mode !== "万象大赛") {
        setLiveNotice(`当前直播为「${snap.mode ?? "未知模式"}」，本工具仅支持万象大赛名单`);
        return null;
      }
      return snap;
    } catch (err) {
      setLiveNotice(err instanceof Error ? err.message : String(err));
      return null;
    }
  };

  /** 拉取实时名单：全量覆盖 6 席选手名（含后端精准映射）+ 棋手 + 禁用阵营，只回填不预测 */
  const handleFetchLive = async () => {
    if (fetchingLive) return;
    setFetchingLive(true);
    try {
      const snap = await loadLiveSnapshot();
      if (!snap) return;
      // 与「导入历史对局复盘」同款回填：按座位号覆盖 6 席、带回禁用阵营、清掉复盘态
      const nextSeats = createEmptySeats();
      for (const row of snap.players) {
        if (row.seat >= 1 && row.seat <= 6) {
          nextSeats[row.seat - 1] = { seat: row.seat, player: row.name, lord: row.lord ?? "" };
        }
      }
      setSeats(nextSeats);
      setReplayMatchId("");
      setActualPlaces(null);
      setResult(null);
      setPredictError(null);
      setCommentary(null);
      if (snap.disabled_faction) {
        setBannedFaction(snap.disabled_faction);
      }
      setLastLiveEventStart(snap.event_start);
      const startLabel = snap.event_start ? snap.event_start.slice(11, 16) : "";
      const mappedCount = snap.players.filter((p) => p.mapped).length;
      const mappedNote = mappedCount > 0 ? `，已精准转换 ${mappedCount} 位曾用名` : "";
      if (snap.characters_ready) {
        setLiveNotice(`已回填${startLabel ? ` ${startLabel} ` : ""}万象大赛实时名单（含棋手与禁用阵营）${mappedNote}，可点击「开始预测胜率」`);
      } else {
        setLiveNotice(`已回填${startLabel ? ` ${startLabel} ` : ""}万象大赛选手名单${mappedNote}；棋手尚未识别（约开赛 2 分钟后），可点击「仅拉阵容」补全`);
      }
    } finally {
      setFetchingLive(false);
    }
  };

  /** 仅拉阵容：完全不动当前 6 席选手名，只按座位号刷新棋手与禁用阵营 */
  const handleFetchLineup = async () => {
    if (fetchingLive) return;
    // 时间预判优先：拉取窗口已过时先提示「预测时间已过」，其余提示让位
    const hint = liveSessionInfo().hint;
    if (hint) {
      setLiveNotice(hint);
      return;
    }
    if (seats.every((s) => !s.player.trim())) {
      setLiveNotice("当前表单没有选手名单，请先点击「拉取实时名单」");
      return;
    }
    setFetchingLive(true);
    try {
      const snap = await loadLiveSnapshot();
      if (!snap) return;
      const startLabel = snap.event_start ? snap.event_start.slice(11, 16) : "";
      const eventChanged = Boolean(
        lastLiveEventStart && snap.event_start && snap.event_start !== lastLiveEventStart,
      );
      setLastLiveEventStart(snap.event_start);
      const sessionChangedNote = eventChanged
        ? `；注意：直播已切换为 ${startLabel} 场次，如需更新选手名单请点击「拉取实时名单」`
        : "";
      // 禁用阵营：接口有返回就覆盖，未返回保持当前选择
      if (snap.disabled_faction) {
        setBannedFaction(snap.disabled_faction);
      }
      if (!snap.characters_ready) {
        setLiveNotice(`棋手尚未识别（约开赛 2 分钟后），当前棋手保持不变${sessionChangedNote}`);
        return;
      }
      // 棋手按座位号对位刷新；快照缺该席位或未识别时保留当前值
      const lordBySeat = new Map(snap.players.map((p) => [p.seat, p.lord]));
      const updatedCount = seats.filter((s) => lordBySeat.get(s.seat)).length;
      setSeats((prev) =>
        prev.map((s) => {
          const lord = lordBySeat.get(s.seat);
          return lord ? { ...s, lord } : s;
        }),
      );
      setLiveNotice(
        `已刷新${startLabel ? ` ${startLabel} ` : ""}场次 ${updatedCount} 席棋手${snap.disabled_faction ? "与禁用阵营" : ""}，当前选手名保持不变${sessionChangedNote}`,
      );
    } finally {
      setFetchingLive(false);
    }
  };

  const handleReset = () => {
    setBannedFaction("");
    setSeats(createEmptySeats());
    setReplayMatchId("");
    setActualPlaces(null);
    setLiveNotice(null);
    setLastLiveEventStart(null);
    setResult(null);
    setPredictError(null);
    setCommentary(null);
    setExplainError(null);
    clearPredictDraft();
  };

  const handleExplain = async () => {
    if (!canSubmit || explaining) return;
    setExplaining(true);
    setExplainError(null);
    try {
      const res = await explainPrediction({
        season,
        banned_faction: bannedFaction,
        before_match_id: replayMatchId || null,
        seats,
      });
      setCommentary(res.commentary);
      setResult(res.prediction);
    } catch (err) {
      setExplainError(err instanceof Error ? err.message : String(err));
    } finally {
      setExplaining(false);
    }
  };

  /** 左图：横向双条对比（全 12px 清晰字号 + 高对比色，按预测排名自上而下排布） */
  const buildRatesChartOption = useCallback(
    (palette: ChartPalette): EChartsCoreOption => {
      const rows = [...(result?.seats ?? [])].reverse();
      const maxRate = Math.max(
        60,
        Math.ceil(Math.max(...rows.map((r) => r.top3_prob), 50) / 10) * 10 + 12,
      );

      return {
        animationDuration: 360,
        grid: { top: 38, right: 56, bottom: 26, left: 92 },
        legend: {
          top: 2,
          right: 4,
          textStyle: { color: palette.ink, fontSize: 12, fontWeight: 500 },
          itemWidth: 12,
          itemHeight: 10,
          itemGap: 16,
        },
        tooltip: {
          trigger: "axis",
          axisPointer: { type: "shadow" },
          backgroundColor: palette.paper2,
          borderColor: palette.rule,
          borderWidth: 1,
          textStyle: { color: palette.ink, fontFamily: palette.fontBody, fontSize: 13 },
          formatter: (params: unknown) => {
            const list = Array.isArray(params) ? params : [params];
            const first = list[0] as { dataIndex?: number } | undefined;
            const seatRow = first?.dataIndex !== undefined ? rows[first.dataIndex] : undefined;
            if (!seatRow) return "";
            return [
              `<div style="font-weight:600;margin-bottom:4px;">#${seatRow.predicted_rank} ${seatRow.player}（${seatRow.lord}）</div>`,
              `<div>吃鸡率：<b>${seatRow.win_prob.toFixed(1)}%</b></div>`,
              `<div>前三率：<b>${seatRow.top3_prob.toFixed(1)}%</b></div>`,
              `<div>预期名次：<b>第 ${seatRow.expected_place.toFixed(2)} 名</b></div>`,
            ].join("");
          },
        },
        xAxis: {
          type: "value",
          max: Math.min(100, maxRate),
          axisLabel: {
            color: palette.ink2,
            fontFamily: palette.fontMono,
            fontSize: 12,
            formatter: "{value}%",
          },
          splitLine: { lineStyle: { color: palette.rule, type: "dashed" } },
        },
        yAxis: {
          type: "category",
          data: rows.map((r) => r.player),
          axisLabel: {
            color: palette.ink,
            fontFamily: palette.fontBody,
            fontSize: 13,
            fontWeight: 500,
            formatter: (val: string) => shortName(val, 7),
          },
          axisLine: { lineStyle: { color: palette.rule } },
          axisTick: { show: false },
        },
        series: [
          {
            name: "吃鸡率",
            type: "bar",
            barMaxWidth: 13,
            barGap: "30%",
            data: rows.map((r) => Number(r.win_prob.toFixed(1))),
            itemStyle: { color: palette.accent, borderRadius: [0, 6, 6, 0] },
            label: {
              show: true,
              position: "right",
              color: palette.ink,
              fontFamily: palette.fontMono,
              fontSize: 12,
              fontWeight: 600,
              formatter: "{c}%",
            },
          },
          {
            name: "前三率",
            type: "bar",
            barMaxWidth: 13,
            data: rows.map((r) => Number(r.top3_prob.toFixed(1))),
            itemStyle: { color: palette.success, borderRadius: [0, 6, 6, 0] },
            label: {
              show: true,
              position: "right",
              color: palette.ink2,
              fontFamily: palette.fontMono,
              fontSize: 12,
              fontWeight: 500,
              formatter: "{c}%",
            },
          },
        ],
      };
    },
    [result],
  );

  /** 右图：名次区间概率构成（三段高对比语义色 + 清晰 12px 内部数字） */
  const buildDistributionChartOption = useCallback(
    (palette: ChartPalette): EChartsCoreOption => {
      const rows = [...(result?.seats ?? [])].reverse();

      const series =
        distMode === "tier"
          ? [
              {
                name: "夺冠 (第1)",
                type: "bar",
                stack: "tier",
                barMaxWidth: 22,
                data: rows.map((r) => Number((r.place_probs[0] ?? 0).toFixed(1))),
                itemStyle: { color: palette.accent, borderRadius: [5, 0, 0, 5] },
                label: {
                  show: true,
                  position: "inside",
                  color: palette.accentInk,
                  fontFamily: palette.fontMono,
                  fontSize: 12,
                  fontWeight: 700,
                  formatter: (p: { value?: unknown }) => {
                    const v = Number(p.value ?? 0);
                    return v >= 14 ? `${v.toFixed(0)}%` : "";
                  },
                },
              },
              {
                name: "上分 (第2-3)",
                type: "bar",
                stack: "tier",
                barMaxWidth: 22,
                data: rows.map((r) =>
                  Number(((r.place_probs[1] ?? 0) + (r.place_probs[2] ?? 0)).toFixed(1)),
                ),
                itemStyle: { color: palette.success },
                label: {
                  show: true,
                  position: "inside",
                  color: palette.accentInk,
                  fontFamily: palette.fontMono,
                  fontSize: 12,
                  fontWeight: 700,
                  formatter: (p: { value?: unknown }) => {
                    const v = Number(p.value ?? 0);
                    return v >= 14 ? `${v.toFixed(0)}%` : "";
                  },
                },
              },
              {
                name: "下半区 (第4-6)",
                type: "bar",
                stack: "tier",
                barMaxWidth: 22,
                data: rows.map((r) =>
                  Number(
                    (
                      (r.place_probs[3] ?? 0) +
                      (r.place_probs[4] ?? 0) +
                      (r.place_probs[5] ?? 0)
                    ).toFixed(1),
                  ),
                ),
                itemStyle: { color: palette.paper3, borderRadius: [0, 5, 5, 0] },
                label: {
                  show: true,
                  position: "inside",
                  color: palette.ink,
                  fontFamily: palette.fontMono,
                  fontSize: 12,
                  fontWeight: 500,
                  formatter: (p: { value?: unknown }) => {
                    const v = Number(p.value ?? 0);
                    return v >= 16 ? `${v.toFixed(0)}%` : "";
                  },
                },
              },
            ]
          : [
              { name: "第1名", color: palette.accent },
              { name: "第2名", color: palette.success },
              { name: "第3名", color: palette.focus },
              { name: "第4名", color: palette.ink2 },
              { name: "第5名", color: palette.muted },
              { name: "第6名", color: palette.paper3 },
            ].map((meta, rankIdx) => ({
              name: meta.name,
              type: "bar",
              stack: "exact",
              barMaxWidth: 22,
              data: rows.map((r) => Number((r.place_probs[rankIdx] ?? 0).toFixed(1))),
              itemStyle: {
                color: meta.color,
                borderRadius:
                  rankIdx === 0 ? [5, 0, 0, 5] : rankIdx === 5 ? [0, 5, 5, 0] : [0, 0, 0, 0],
              },
            }));

      return {
        animationDuration: 360,
        grid: { top: 38, right: 20, bottom: 26, left: 92 },
        legend: {
          top: 2,
          right: 4,
          textStyle: { color: palette.ink, fontSize: 12, fontWeight: 500 },
          itemWidth: 12,
          itemHeight: 10,
          itemGap: 14,
        },
        tooltip: {
          trigger: "axis",
          axisPointer: { type: "shadow" },
          backgroundColor: palette.paper2,
          borderColor: palette.rule,
          borderWidth: 1,
          textStyle: { color: palette.ink, fontFamily: palette.fontBody, fontSize: 13 },
          formatter: (params: unknown) => {
            const list = Array.isArray(params) ? params : [params];
            const first = list[0] as { dataIndex?: number } | undefined;
            const seatRow = first?.dataIndex !== undefined ? rows[first.dataIndex] : undefined;
            if (!seatRow) return "";
            const p = seatRow.place_probs;
            return [
              `<div style="font-weight:600;margin-bottom:4px;">${seatRow.player}（${seatRow.lord}）</div>`,
              `<div>第1名：<b>${p[0]}%</b> ｜ 第2名：${p[1]}% ｜ 第3名：${p[2]}%</div>`,
              `<div>第4名：${p[3]}% ｜ 第5名：${p[4]}% ｜ 第6名：${p[5]}%</div>`,
            ].join("");
          },
        },
        xAxis: {
          type: "value",
          max: 100,
          axisLabel: {
            color: palette.ink2,
            fontFamily: palette.fontMono,
            fontSize: 12,
            formatter: "{value}%",
          },
          splitLine: { lineStyle: { color: palette.rule, type: "dashed" } },
        },
        yAxis: {
          type: "category",
          data: rows.map((r) => r.player),
          axisLabel: {
            color: palette.ink,
            fontFamily: palette.fontBody,
            fontSize: 13,
            fontWeight: 500,
            formatter: (val: string) => shortName(val, 7),
          },
          axisLine: { lineStyle: { color: palette.rule } },
          axisTick: { show: false },
        },
        series,
      };
    },
    [result, distMode],
  );

  const handleChartClick = useCallback(
    (params: ECElementEvent) => {
      const name = typeof params.name === "string" ? params.name : "";
      if (!name) return;
      const seatRow = result?.seats.find((s) => s.player === name);
      if (seatRow && !seatRow.context.is_new_player) {
        onSelectPlayer(name);
      }
    },
    [result, onSelectPlayer],
  );

  const modelSummary = result?.model_summary ?? options?.model_summary ?? null;
  const topCandidate = result?.seats[0] ?? null;

  return (
    <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
      <header className="flex h-14 shrink-0 items-center justify-between border-b border-rule bg-sidebar px-4 lg:px-6">
        <div className="flex items-baseline gap-3">
          <h1 className="font-display text-lg text-ink">AI 胜率预测</h1>
          <p className="label hidden sm:block">
            {formatSeasonLabel(season)} · 双头异构 Plackett-Luce · 禁阵营 BP 适配
          </p>
        </div>

        <div className="flex shrink-0 items-center gap-3">
          {modelSummary && (
            <div className="hidden items-center gap-2 rounded-pill border border-rule bg-paper-2 px-3 py-1 text-xs text-ink-2 md:flex">
              <Target className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
              <span>
                基于 <strong className="num text-ink">{modelSummary.total_matches}</strong> 场拟合
              </span>
              <span className="text-muted">·</span>
              <span>
                回测前2命中{" "}
                <strong className="num text-ink">
                  {modelSummary.backtest.top2_hit_rate.toFixed(1)}%
                </strong>
              </span>
            </div>
          )}
          {headerExtra}
        </div>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
        <div className="mx-auto max-w-6xl space-y-6 px-4 py-6 lg:px-8">
          {optionsError && (
            <ErrorBanner message={`加载选人数据失败：${optionsError}`} onRetry={loadOptions} />
          )}

          {/* 上半区：赛前 BP 与 6 席位录入 */}
          <section className="well p-5">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-rule pb-4">
              <div className="flex flex-wrap items-center gap-2">
                <span className="mr-1 inline-flex items-center gap-1.5 text-sm font-medium text-ink">
                  <ShieldBan className="h-4 w-4 text-muted" aria-hidden="true" />
                  禁用阵营
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setBannedFaction("");
                    setReplayMatchId("");
                    setActualPlaces(null);
                    setCommentary(null);
                  }}
                  className={cn(
                    "rounded-pill border px-3.5 py-1.5 text-xs font-medium transition",
                    bannedFaction === ""
                      ? "border-accent bg-accent font-semibold text-accent-ink"
                      : "border-rule bg-paper text-ink-2 hover:bg-paper-3 hover:text-ink",
                  )}
                >
                  无禁用
                </button>
                {enabledFactions.map((faction) => {
                  const active = bannedFaction === faction.name;
                  return (
                    <button
                      key={faction.name}
                      type="button"
                      onClick={() => {
                        setBannedFaction(faction.name);
                        setReplayMatchId("");
                        setActualPlaces(null);
                        setCommentary(null);
                      }}
                      className={cn(
                        "rounded-pill border px-3.5 py-1.5 text-xs font-medium transition",
                        active
                          ? "border-accent bg-accent font-semibold text-accent-ink"
                          : "border-rule bg-paper text-ink-2 hover:bg-paper-3 hover:text-ink",
                      )}
                    >
                      {faction.name}
                    </button>
                  );
                })}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {replayOptions.length > 0 && (
                  <FilterSelect
                    value={replayMatchId}
                    options={replayOptions}
                    placeholder="导入历史对局复盘"
                    icon={<History className="h-3.5 w-3.5" aria-hidden="true" />}
                    searchable
                    searchPlaceholder="按日期/冠军搜索历史局…"
                    ariaLabel="导入历史对局复盘"
                    onChange={handleLoadReplayMatch}
                  />
                )}
                <button
                  type="button"
                  onClick={handleFetchLive}
                  disabled={fetchingLive}
                  className="btn btn-quiet h-9 px-3.5 text-xs"
                >
                  <CloudDownload className="h-3.5 w-3.5" aria-hidden="true" />
                  {fetchingLive ? "正在拉取…" : "拉取实时名单"}
                </button>
                <button
                  type="button"
                  onClick={handleFetchLineup}
                  disabled={fetchingLive}
                  className={cn(
                    "btn h-9 px-3.5 text-xs",
                    // 已有选手名但棋手未齐：二阶段补全的典型场景，高亮引导
                    seats.some((s) => s.player.trim()) && seats.some((s) => !s.lord)
                      ? "btn-primary"
                      : "btn-quiet",
                  )}
                >
                  <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                  {fetchingLive ? "正在拉取…" : "仅拉阵容"}
                </button>
                <button
                  type="button"
                  onClick={handleReset}
                  className="btn btn-quiet h-9 px-3.5 text-xs"
                >
                  <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                  清空
                </button>
              </div>
            </div>

            {liveNotice ? (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5">
                <LiveSessionTimer />
                <p className="text-xs text-muted" role="status">
                  {liveNotice}
                </p>
              </div>
            ) : (
              <div className="mt-3">
                <LiveSessionTimer />
              </div>
            )}

            {loadingOptions ? (
              <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
                {Array.from({ length: 6 }).map((_, idx) => (
                  <div key={idx} className="skeleton h-20 w-full" />
                ))}
              </div>
            ) : (
              <div className="mt-4 grid grid-cols-1 gap-3.5 md:grid-cols-2">
                {seats.map((seatItem, idx) => {
                  const mirrorCount = seatItem.lord ? (lordCountMap.get(seatItem.lord) ?? 0) : 0;
                  const trimmedPlayer = seatItem.player.trim();
                  const matchedPlayer = trimmedPlayer ? playerMap.get(trimmedPlayer) : undefined;
                  const isKnownPlayer = Boolean(matchedPlayer);
                  const isHot = Boolean(
                    matchedPlayer &&
                      matchedPlayer.matches > 0 &&
                      matchedPlayer.recent_win_rate >= 25,
                  );
                  return (
                    <div
                      key={seatItem.seat}
                      className="flex flex-col gap-2.5 rounded-well border border-rule bg-paper p-3.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="num inline-flex h-6 w-6 items-center justify-center rounded-pill bg-paper-3 text-xs font-semibold text-ink">
                            {seatItem.seat}
                          </span>
                          <span className="text-xs font-medium text-ink-2">
                            {seatItem.seat} 号位
                          </span>
                          {trimmedPlayer && !isKnownPlayer && (
                            <span className="pill-tag">新选手 · 默认先验</span>
                          )}
                          {mirrorCount >= 2 && (
                            <span className="chip-accent">撞棋手 ×{mirrorCount}</span>
                          )}
                        </div>
                        {matchedPlayer && (
                          <div className="flex flex-wrap items-center gap-1.5 text-xs">
                            {matchedPlayer.matches > 0 ? (
                              <>
                                <span className="num text-muted">{matchedPlayer.matches}场</span>
                                <span className="num rounded-pill border border-rule bg-paper-2 px-1.5 py-0.5 font-medium text-ink">
                                  {matchedPlayer.wins ?? 0}鸡
                                </span>
                                <span
                                  className={cn(
                                    "num",
                                    matchedPlayer.win_rate >= 20
                                      ? "font-semibold text-accent"
                                      : "font-medium text-ink",
                                  )}
                                >
                                  {matchedPlayer.win_rate.toFixed(1)}%
                                </span>
                                <span className="num text-muted">
                                  均{matchedPlayer.avg_place.toFixed(1)}
                                </span>
                                {isHot && (
                                  <span
                                    className="rounded-pill bg-accent/15 px-1.5 py-0.5 text-[11px] font-medium text-accent"
                                    title={`近 8 场吃鸡率 ${matchedPlayer.recent_win_rate.toFixed(1)}%`}
                                  >
                                    近热
                                  </span>
                                )}
                              </>
                            ) : (
                              <span className="text-muted">本季0场</span>
                            )}
                            <button
                              type="button"
                              onClick={() => onSelectPlayer(matchedPlayer.name)}
                              className="inline-flex items-center gap-1 rounded-lg border border-rule bg-paper-2 px-2 py-0.5 text-xs font-medium text-accent transition hover:border-accent hover:bg-paper-3"
                              title={`查看 ${matchedPlayer.name} 的名次构成、近 8 场吃鸡走势与常用棋手`}
                            >
                              <TrendingUp className="h-3 w-3" aria-hidden="true" />
                              {matchedPlayer.matches > 0 ? "吃鸡图" : "档案"}
                            </button>
                          </div>
                        )}
                      </div>

                      <div className="grid grid-cols-1 items-center gap-2.5 sm:grid-cols-2">
                        <SearchableCombobox
                          value={seatItem.player}
                          options={playerOptions}
                          placeholder="搜索或输入选手名…"
                          ariaLabel={`${seatItem.seat}号位选手`}
                          disabledValues={selectedPlayersSet}
                          allowCustom
                          onChange={(val) => updateSeat(idx, { player: val })}
                        />
                        <LordPicker
                          value={seatItem.lord}
                          options={lordPickerOptions}
                          pickedCounts={lordCountMap}
                          ariaLabel={`${seatItem.seat}号位棋手`}
                          onChange={(val) => updateSeat(idx, { lord: val })}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-rule pt-4">
              <div className="text-sm text-ink-2">
                {hasDuplicatePlayers ? (
                  <span className="inline-flex items-center gap-1.5 font-medium text-error">
                    <AlertTriangle className="h-4 w-4" aria-hidden="true" />
                    存在重复选手，请确保 6 个席位为不同选手
                  </span>
                ) : readySeatsCount === 6 ? (
                  <span>
                    已就绪 <strong className="num font-semibold text-ink">6 / 6</strong>{" "}
                    席位 · 本地数学模型毫秒级出结果
                  </span>
                ) : (
                  <span>
                    已录入 <strong className="num font-semibold text-ink">{readySeatsCount} / 6</strong>{" "}
                    席位（支持打字秒搜库内选手，同局允许重复选棋手）
                  </span>
                )}
              </div>

              <button
                type="button"
                disabled={!canSubmit}
                onClick={() =>
                  void runPredict(
                    bannedFaction,
                    seats,
                    actualPlaces,
                    replayMatchId || null,
                  )
                }
                className="btn btn-primary px-6"
              >
                <Target className="h-4 w-4" aria-hidden="true" />
                {predicting ? "正在推演…" : "开始预测胜率"}
              </button>
            </div>
          </section>

          {predictError && <ErrorBanner message={predictError} />}

          {/* 下半区：3 格洞察摘要卡 + 通栏高对比排行表 + 左右对称双图 + 模型透明回测 */}
          {result && (
            <section className="space-y-6">
              {/* 1. 三格局势摘要卡 */}
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
                <div className="well-accent flex items-center gap-3.5 p-4">
                  {topCandidate ? (
                    <div className="relative shrink-0">
                      <LordAvatar
                        lord={topCandidate.lord}
                        size="lg"
                        className="border-accent/60"
                      />
                      <span
                        aria-hidden="true"
                        className="absolute -bottom-1 -right-1 inline-flex h-5 w-5 items-center justify-center rounded-pill bg-accent text-accent-ink shadow-sm"
                      >
                        <Trophy className="h-3 w-3" />
                      </span>
                    </div>
                  ) : (
                    <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-well bg-accent text-accent-ink">
                      <Trophy className="h-5 w-5" aria-hidden="true" />
                    </div>
                  )}
                  <div className="min-w-0">
                    <p className="text-xs font-medium text-ink-2">
                      头号夺冠热门
                      {result.replay_leak_free
                        ? " · 赛前无泄漏复盘"
                        : actualPlaces
                          ? " · 复盘模式"
                          : ""}
                    </p>
                    {topCandidate && (
                      <>
                        <p className="mt-0.5 truncate text-base font-semibold text-ink">
                          {topCandidate.player}
                          <span className="ml-1.5 text-sm font-normal text-ink-2">
                            ({topCandidate.lord})
                          </span>
                        </p>
                        <p className="mt-0.5 text-xs text-ink-2">
                          吃鸡{" "}
                          <strong className="num text-accent">
                            {topCandidate.win_prob.toFixed(1)}%
                          </strong>{" "}
                          · 前三{" "}
                          <strong className="num text-ink">
                            {topCandidate.top3_prob.toFixed(1)}%
                          </strong>{" "}
                          · 均名{" "}
                          <strong className="num text-ink">
                            {topCandidate.expected_place.toFixed(2)}
                          </strong>
                        </p>
                      </>
                    )}
                  </div>
                </div>

                <div className="well flex items-center gap-3.5 p-4">
                  <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-well bg-paper-3 text-ink">
                    <Swords className="h-5 w-5" aria-hidden="true" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-xs font-medium text-ink-2">本局环境与同行冲突</p>
                    <p className="mt-0.5 text-sm font-semibold text-ink">
                      {result.banned_faction ? `禁用阵营：${result.banned_faction}` : "本局无禁用阵营"}
                    </p>
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      {result.mirror_groups.length > 0 ? (
                        result.mirror_groups.map((g) => (
                          <span key={g.lord} className="chip-accent">
                            撞棋手：{g.lord} ×{g.count}
                          </span>
                        ))
                      ) : (
                        <span className="text-xs text-ink-2">6 家棋手互不重复，无同行内卷</span>
                      )}
                    </div>
                  </div>
                </div>

                <div className="well flex flex-col justify-between gap-2.5 p-4">
                  <div>
                    <p className="text-xs font-medium text-ink-2">大模型赛前解说（按需触发）</p>
                    <p className="mt-0.5 text-xs text-muted">
                      基于模型量化归因生成 3 段局势看点与黑马提示
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={explaining || !canSubmit}
                    onClick={() => void handleExplain()}
                    className="btn btn-quiet w-full justify-center text-xs"
                  >
                    <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
                    {explaining
                      ? "AI 点评生成中…"
                      : commentary
                        ? "重新生成 AI 赛前点评"
                        : "生成 AI 赛前点评"}
                  </button>
                </div>
              </div>

              {explainError && <ErrorBanner message={explainError} />}

              {commentary && (
                <div className="well-accent p-5">
                  <div className="mb-3 flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-sm font-semibold text-ink">
                      <Sparkles className="h-4 w-4 text-accent" aria-hidden="true" />
                      AI 赛前点评
                    </div>
                    <button
                      type="button"
                      onClick={() => setCommentary(null)}
                      className="text-xs font-medium text-ink-2 hover:text-ink"
                    >
                      收起
                    </button>
                  </div>
                  <div className="space-y-2">{renderCommentaryLines(commentary)}</div>
                </div>
              )}

              {/* 2. 通栏 6 人量化排行表（高对比排版） */}
              <div className="well overflow-hidden">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rule px-5 py-3.5">
                  <h2 className="font-display text-base text-ink">6 人胜率预测排行</h2>
                  <span className="text-xs text-ink-2">
                    点击选手或棋手可查看历史详情 · 吃鸡率之和 100% / 前三率之和 300%
                  </span>
                </div>

                <div className="overflow-x-auto">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th className="w-16 text-center">预测</th>
                        <th>选手 / 棋手</th>
                        <th className="text-center">吃鸡率</th>
                        <th className="text-center">前三率</th>
                        <th className="text-center">预期名次</th>
                        <th>核心归因（相对同桌均值）</th>
                        {actualPlaces && <th className="text-center">实际赛果</th>}
                      </tr>
                    </thead>
                    <tbody>
                      {result.seats.map((row) => {
                        const actualPlace = actualPlaces?.[row.player];
                        const significantFactors = [...row.factors]
                          .filter((f) => Math.abs(f.impact) >= 0.025)
                          .sort((a, b) => Math.abs(b.impact) - Math.abs(a.impact))
                          .slice(0, 3);

                        return (
                          <tr
                            key={`${row.seat}-${row.player}`}
                            className="transition hover:bg-paper-3"
                          >
                            <td className="cell-num">
                              <span
                                className={cn(
                                  "num inline-flex h-7 w-7 items-center justify-center rounded-pill text-xs font-bold",
                                  row.predicted_rank === 1
                                    ? "bg-accent text-accent-ink"
                                    : row.predicted_rank <= 3
                                      ? "bg-paper-3 text-ink"
                                      : "border border-rule bg-paper text-ink-2",
                                )}
                              >
                                {row.predicted_rank}
                              </span>
                            </td>

                            <td>
                              <div className="flex flex-wrap items-center gap-2">
                                {row.context.is_new_player ? (
                                  <span className="text-sm font-semibold text-ink">
                                    {row.player}
                                  </span>
                                ) : (
                                  <button
                                    type="button"
                                    onClick={() => onSelectPlayer(row.player)}
                                    className="text-sm font-semibold text-ink underline-offset-2 hover:text-accent hover:underline"
                                  >
                                    {row.player}
                                  </button>
                                )}
                                <button
                                  type="button"
                                  onClick={() => onSelectLord(row.lord)}
                                  className="pill-tag inline-flex items-center gap-1.5 pl-1 pr-2 font-medium text-ink hover:border-accent"
                                >
                                  <LordAvatar lord={row.lord} size="xs" />
                                  <span>{row.lord}</span>
                                </button>
                                <span className="text-xs text-ink-2">{row.seat}号位</span>
                                {row.context.is_new_player && (
                                  <span className="pill-tag">新选手</span>
                                )}
                              </div>
                              <p className="mt-1 text-xs text-ink-2">
                                {row.context.is_new_player
                                  ? "库中暂无历史对局，按默认实力先验估算"
                                  : `天梯 ${row.context.player_mu.toFixed(1)} · 历史 ${row.context.player_matches} 场（均第 ${row.context.player_avg_place ?? "-"} 名）${
                                      row.context.player_lord_matches > 0
                                        ? ` · 用${row.lord} ${row.context.player_lord_matches}场${row.context.player_lord_wins}鸡`
                                        : ""
                                    }${
                                      result.banned_faction &&
                                      row.context.lord_ban_matches > 0 &&
                                      row.context.lord_ban_win_rate !== null &&
                                      row.context.lord_ban_win_rate !== undefined
                                        ? ` · 禁${result.banned_faction} ${row.context.lord_ban_matches}场(${row.context.lord_ban_win_rate.toFixed(0)}%鸡)`
                                        : ""
                                    }`}
                              </p>
                            </td>

                            <td className="cell-num">
                              <WinRate value={row.win_prob} className="font-semibold" />
                            </td>

                            <td className="cell-num">
                              <span className="figure text-sm font-medium text-ink">
                                {row.top3_prob.toFixed(1)}%
                              </span>
                            </td>

                            <td className="cell-num">
                              <span className="figure text-sm text-ink-2">
                                第 {row.expected_place.toFixed(2)} 名
                              </span>
                            </td>

                            <td>
                              {significantFactors.length > 0 ? (
                                <div className="flex flex-wrap gap-1.5">
                                  {significantFactors.map((factor) => {
                                    const positive = factor.impact > 0;
                                    return (
                                      <span
                                        key={factor.key}
                                        className={cn(
                                          "num",
                                          positive ? "chip-positive" : "chip-negative",
                                        )}
                                      >
                                        {factor.label} {positive ? "+" : ""}
                                        {factor.impact.toFixed(2)}
                                      </span>
                                    );
                                  })}
                                </div>
                              ) : (
                                <span className="text-xs text-ink-2">各项接近本局均值</span>
                              )}
                            </td>

                            {actualPlaces && (
                              <td className="cell-num">
                                {actualPlace !== undefined ? (
                                  <span
                                    className={cn(
                                      "num",
                                      actualPlace === 1
                                        ? "chip-accent"
                                        : actualPlace <= 3
                                          ? "chip-positive"
                                          : "pill-tag",
                                    )}
                                  >
                                    第 {actualPlace} 名
                                  </span>
                                ) : (
                                  "—"
                                )}
                              </td>
                            )}
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* 3. 左右对称双图（与数据大盘风格完全统一） */}
              <div className="grid gap-6 lg:grid-cols-2">
                <section className="well space-y-3 p-5">
                  <div className="flex items-baseline justify-between gap-2">
                    <h2 className="font-display text-base text-ink">吃鸡率与前三率对比</h2>
                    <span className="text-xs text-ink-2">按预测名次排序 · 点击看选手档案</span>
                  </div>
                  <EChartBox
                    buildOption={buildRatesChartOption}
                    onItemClick={handleChartClick}
                    height={320}
                    ariaLabel="6 人吃鸡率与前三率横向对比图"
                  />
                </section>

                <section className="well space-y-3 p-5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 className="font-display text-base text-ink">名次区间概率构成</h2>
                    <div className="inline-flex rounded-pill border border-rule bg-paper p-0.5 text-xs">
                      <button
                        type="button"
                        onClick={() => setDistMode("tier")}
                        className={cn(
                          "rounded-pill px-3 py-1 font-medium transition",
                          distMode === "tier"
                            ? "bg-accent text-accent-ink"
                            : "text-ink-2 hover:text-ink",
                        )}
                      >
                        三段概览
                      </button>
                      <button
                        type="button"
                        onClick={() => setDistMode("exact")}
                        className={cn(
                          "rounded-pill px-3 py-1 font-medium transition",
                          distMode === "exact"
                            ? "bg-accent text-accent-ink"
                            : "text-ink-2 hover:text-ink",
                        )}
                      >
                        1~6名明细
                      </button>
                    </div>
                  </div>
                  <EChartBox
                    buildOption={buildDistributionChartOption}
                    onItemClick={handleChartClick}
                    height={320}
                    ariaLabel="6 人名次区间概率分布图"
                  />
                </section>
              </div>

              {/* 4. 底部模型透明与离线回测面板 */}
              {modelSummary && (
                <div className="well overflow-hidden">
                  <button
                    type="button"
                    onClick={() => setShowModelDetails((prev) => !prev)}
                    className="flex w-full items-center justify-between px-5 py-3.5 text-left text-xs text-ink-2 transition hover:bg-paper-3"
                  >
                    <span className="flex flex-wrap items-center gap-2">
                      <strong className="text-sm text-ink">模型透明与历史回测报告</strong>
                      <span className="text-ink-2">
                        最近 {modelSummary.backtest.eval_matches} 场样本外回测：吃鸡 LogLoss{" "}
                        <strong className="num text-ink">
                          {modelSummary.backtest.win_logloss}
                        </strong>
                        （随机基线 {modelSummary.backtest.baseline_logloss}，提升{" "}
                        <strong className="num text-success">
                          {modelSummary.backtest.logloss_gain_pct >= 0 ? "+" : ""}
                          {modelSummary.backtest.logloss_gain_pct}%
                        </strong>
                        ）
                      </span>
                    </span>
                    {showModelDetails ? (
                      <ChevronUp className="h-4 w-4 shrink-0 text-ink-2" aria-hidden="true" />
                    ) : (
                      <ChevronDown className="h-4 w-4 shrink-0 text-ink-2" aria-hidden="true" />
                    )}
                  </button>

                  {showModelDetails && (
                    <div className="space-y-4 border-t border-rule px-5 py-4">
                      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                        <div className="rounded-well border border-rule bg-paper p-3.5">
                          <div className="text-xs text-ink-2">样本外回测场次</div>
                          <div className="figure mt-1 text-lg text-ink">
                            {modelSummary.backtest.eval_matches} 场
                          </div>
                        </div>
                        <div className="rounded-well border border-rule bg-paper p-3.5">
                          <div className="text-xs text-ink-2">头号热门吃鸡命中</div>
                          <div className="figure mt-1 text-lg text-ink">
                            {modelSummary.backtest.top1_hit_rate.toFixed(1)}%
                          </div>
                          <div className="mt-0.5 text-xs text-muted">随机基线 16.7%</div>
                        </div>
                        <div className="rounded-well border border-rule bg-paper p-3.5">
                          <div className="text-xs text-ink-2">前二热门覆盖冠军</div>
                          <div className="figure mt-1 text-lg text-ink">
                            {modelSummary.backtest.top2_hit_rate.toFixed(1)}%
                          </div>
                          <div className="mt-0.5 text-xs text-muted">随机基线 33.3%</div>
                        </div>
                        <div className="rounded-well border border-rule bg-paper p-3.5">
                          <div className="text-xs text-ink-2">前三覆盖冠军</div>
                          <div className="figure mt-1 text-lg text-ink">
                            {(modelSummary.backtest.top3_cover_rate ?? 50).toFixed(1)}%
                          </div>
                          <div className="mt-0.5 text-xs text-muted">随机基线 50.0%</div>
                        </div>
                        <div className="rounded-well border border-rule bg-paper p-3.5">
                          <div className="text-xs text-ink-2">预测前三准确率</div>
                          <div className="figure mt-1 text-lg text-ink">
                            {(
                              modelSummary.backtest.top3_accuracy ??
                              (modelSummary.backtest.top3_avg_overlap / 3) * 100
                            ).toFixed(1)}
                            %
                          </div>
                          <div className="mt-0.5 text-xs text-muted">
                            场均 {modelSummary.backtest.top3_avg_overlap.toFixed(2)} / 3
                          </div>
                        </div>
                      </div>

                      <div className="space-y-3">
                        <div>
                          <p className="mb-2 text-xs font-medium text-ink-2">
                            夺冠吃鸡模型权重（聚焦第 1 名爆发力 · L2={modelSummary.best_l2}）
                          </p>
                          <div className="flex flex-wrap gap-2">
                            {modelSummary.feature_weights.map((item) => (
                              <span key={item.key} className="pill-tag num text-ink">
                                {item.label}：{item.weight >= 0 ? "+" : ""}
                                {item.weight.toFixed(3)}
                              </span>
                            ))}
                          </div>
                        </div>

                        {modelSummary.rank_weights && modelSummary.rank_weights.length > 0 && (
                          <div>
                            <p className="mb-2 text-xs font-medium text-ink-2">
                              保分排位模型权重（聚焦 2~6 名稳定性 · L2=
                              {modelSummary.best_l2_rank ?? 0.8}）
                            </p>
                            <div className="flex flex-wrap gap-2">
                              {modelSummary.rank_weights.map((item) => (
                                <span key={item.key} className="pill-tag num text-ink">
                                  {item.label}：{item.weight >= 0 ? "+" : ""}
                                  {item.weight.toFixed(3)}
                                </span>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </section>
          )}
        </div>
      </div>
    </main>
  );
}
