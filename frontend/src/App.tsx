/**
 * 前端应用主组件
 * 多功能工作台外壳：左侧导航（含 S1 / S2 / 全部三段式全局赛季切换）
 * + 主区 5 个常驻视图（数据大盘 / 胜率预测 / 选手榜 / 棋手榜 / 对局记录）
 * + 互斥右侧抽屉（选手详情 / 棋手详情，切换赛季时原地无感刷新）。
 * 使用标准 URL 路径同步视图、赛季、筛选与抽屉参数，支持刷新保持与前进/后退。
 */
import { BarChart3, Crown, Swords, Target, Users } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { isAdminPath } from "./lib/router";
import { SeasonSwitcher } from "./components/SeasonSwitcher";
import { Sidebar } from "./components/Sidebar";
import { ThemeSwitcher } from "./components/ThemeSwitcher";
import { DashboardView } from "./views/DashboardView";
import { LordDetailDrawer } from "./views/LordDetailView";
import { LordsView } from "./views/LordsView";
import { MatchesView } from "./views/MatchesView";
import { PlayerDetailDrawer } from "./views/PlayerDetailView";
import { PlayersView } from "./views/PlayersView";
import { PredictView } from "./views/PredictView";
import { useTheme } from "./hooks/useTheme";
import { cn, normalizeSeason } from "./lib/format";
import { fetchOverview, fetchSeasons } from "./lib/statsApi";
import type { SeasonsResponse, StatsOverview } from "./types/stats";
import type { NavView } from "./types/view";

const SEASON_STORAGE_KEY = "workbench-season";

const NAV_ITEMS: Array<{ view: NavView; label: string; icon: typeof Users }> = [
  { view: "dashboard", label: "大盘", icon: BarChart3 },
  { view: "predict", label: "预测", icon: Target },
  { view: "players", label: "选手榜", icon: Users },
  { view: "lords", label: "棋手榜", icon: Crown },
  { view: "matches", label: "对局", icon: Swords },
];

type DrawerTarget =
  | { kind: "player"; name: string }
  | { kind: "lord"; name: string };

type RouteState = {
  view: NavView;
  season: string;
  hasExplicitSeason: boolean;
  drawer: DrawerTarget | null;
  matchesPresetPlayer: string | null;
  matchesPresetLord: string | null;
  matchesPresetFaction: string | null;
};

function readStoredSeason(): string | null {
  try {
    const saved = localStorage.getItem(SEASON_STORAGE_KEY);
    return saved ? normalizeSeason(saved) : null;
  } catch {
    return null;
  }
}

function saveStoredSeason(season: string): void {
  try {
    localStorage.setItem(SEASON_STORAGE_KEY, season);
  } catch {
    // 忽略隐私模式存储限制
  }
}

function parseLocation(pathname: string, search: string): RouteState {
  const pathPart = pathname.replace(/^\/+|\/+$/g, "");
  const params = new URLSearchParams(search);

  const rawSeasonParam = params.get("season")?.trim() || null;
  const storedSeason = readStoredSeason();
  const season = rawSeasonParam
    ? normalizeSeason(rawSeasonParam)
    : storedSeason ?? "S1";
  const hasExplicitSeason = Boolean(rawSeasonParam || storedSeason);

  const detailPlayer = params.get("detail")?.trim() || null;
  const detailLord = params.get("lordDetail")?.trim() || null;
  const drawer: DrawerTarget | null = detailPlayer
    ? { kind: "player", name: detailPlayer }
    : detailLord
      ? { kind: "lord", name: detailLord }
      : null;

  if (pathPart === "dashboard") {
    return {
      view: "dashboard",
      season,
      hasExplicitSeason,
      drawer,
      matchesPresetPlayer: null,
      matchesPresetLord: null,
      matchesPresetFaction: null,
    };
  }
  if (pathPart === "predict") {
    return {
      view: "predict",
      season,
      hasExplicitSeason,
      drawer,
      matchesPresetPlayer: null,
      matchesPresetLord: null,
      matchesPresetFaction: null,
    };
  }
  if (pathPart === "players") {
    return {
      view: "players",
      season,
      hasExplicitSeason,
      drawer,
      matchesPresetPlayer: null,
      matchesPresetLord: null,
      matchesPresetFaction: null,
    };
  }
  if (pathPart === "lords") {
    return {
      view: "lords",
      season,
      hasExplicitSeason,
      drawer,
      matchesPresetPlayer: null,
      matchesPresetLord: null,
      matchesPresetFaction: null,
    };
  }
  if (pathPart === "matches") {
    return {
      view: "matches",
      season,
      hasExplicitSeason,
      drawer,
      matchesPresetPlayer: params.get("player")?.trim() || null,
      matchesPresetLord: params.get("lord")?.trim() || null,
      matchesPresetFaction: params.get("faction")?.trim() || null,
    };
  }
  if (pathPart.startsWith("player/")) {
    const encoded = pathPart.slice("player/".length);
    try {
      const player = decodeURIComponent(encoded).trim();
      if (player) {
        return {
          view: "players",
          season,
          hasExplicitSeason,
          drawer: { kind: "player", name: player },
          matchesPresetPlayer: null,
          matchesPresetLord: null,
          matchesPresetFaction: null,
        };
      }
    } catch {
      // 非法编码回退到选手榜
    }
    return {
      view: "players",
      season,
      hasExplicitSeason,
      drawer: null,
      matchesPresetPlayer: null,
      matchesPresetLord: null,
      matchesPresetFaction: null,
    };
  }
  return {
    view: "dashboard",
    season,
    hasExplicitSeason,
    drawer,
    matchesPresetPlayer: null,
    matchesPresetLord: null,
    matchesPresetFaction: null,
  };
}

function buildPath(
  state: Omit<RouteState, "hasExplicitSeason">,
  defaultSeason?: string | null,
): string {
  const params = new URLSearchParams();
  if (
    state.season &&
    defaultSeason &&
    state.season !== normalizeSeason(defaultSeason)
  ) {
    params.set("season", state.season);
  }
  if (state.view === "matches") {
    if (state.matchesPresetPlayer) params.set("player", state.matchesPresetPlayer);
    if (state.matchesPresetLord) params.set("lord", state.matchesPresetLord);
    if (state.matchesPresetFaction) params.set("faction", state.matchesPresetFaction);
  }
  if (state.drawer?.kind === "player") {
    params.set("detail", state.drawer.name);
  } else if (state.drawer?.kind === "lord") {
    params.set("lordDetail", state.drawer.name);
  }
  const basePath = state.view === "dashboard" ? "/" : `/${state.view}`;
  const query = params.toString();
  return query ? `${basePath}?${query}` : basePath;
}

export default function App() {
  const initialRoute = parseLocation(
    window.location.pathname,
    window.location.search,
  );
  const [view, setView] = useState<NavView>(initialRoute.view);
  const [season, setSeason] = useState<string>(initialRoute.season);
  const [seasonsMeta, setSeasonsMeta] = useState<SeasonsResponse | null>(null);
  const [drawer, setDrawer] = useState<DrawerTarget | null>(initialRoute.drawer);
  const [matchesPresetPlayer, setMatchesPresetPlayer] = useState<string | null>(
    initialRoute.matchesPresetPlayer,
  );
  const [matchesPresetLord, setMatchesPresetLord] = useState<string | null>(
    initialRoute.matchesPresetLord,
  );
  const [matchesPresetFaction, setMatchesPresetFaction] = useState<string | null>(
    initialRoute.matchesPresetFaction,
  );
  const [overview, setOverview] = useState<StatsOverview | null>(null);
  const { theme, setTheme } = useTheme();

  // 拉取赛季列表与默认当前赛季
  useEffect(() => {
    let cancelled = false;
    fetchSeasons()
      .then((res) => {
        if (cancelled) return;
        setSeasonsMeta(res);
        if (!initialRoute.hasExplicitSeason && res.current) {
          setSeason(normalizeSeason(res.current));
        }
      })
      .catch(() => {
        // 接口未达时保留本地默认 S1/S2/全部
      });
    return () => {
      cancelled = true;
    };
  }, [initialRoute.hasExplicitSeason]);

  // 随当前赛季联动刷新侧栏概况
  useEffect(() => {
    let cancelled = false;
    fetchOverview(season)
      .then((result) => {
        if (!cancelled) setOverview(result);
      })
      .catch(() => {
        // 概况区属于辅助信息，接口不可达时静默保持
      });
    return () => {
      cancelled = true;
    };
  }, [season]);

  const applyRoute = useCallback(
    (next: Omit<RouteState, "hasExplicitSeason">, pushHistory = true) => {
      setView(next.view);
      setSeason(next.season);
      setDrawer(next.drawer);
      setMatchesPresetPlayer(next.matchesPresetPlayer);
      setMatchesPresetLord(next.matchesPresetLord);
      setMatchesPresetFaction(next.matchesPresetFaction);
      if (pushHistory) {
        const targetPath = buildPath(next, seasonsMeta?.current ?? null);
        const currentPath = `${window.location.pathname}${window.location.search}`;
        if (currentPath !== targetPath) {
          window.history.pushState(null, "", targetPath);
        }
      }
    },
    [seasonsMeta?.current],
  );

  useEffect(() => {
    const onPopState = () => {
      if (isAdminPath(window.location.pathname)) return;
      const next = parseLocation(
        window.location.pathname,
        window.location.search,
      );
      applyRoute(next, false);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [applyRoute]);

  const changeSeason = (nextSeasonRaw: string) => {
    const normalized = normalizeSeason(nextSeasonRaw);
    saveStoredSeason(normalized);
    applyRoute({
      view,
      season: normalized,
      drawer,
      matchesPresetPlayer,
      matchesPresetLord,
      matchesPresetFaction,
    });
  };

  const navigate = (next: NavView) => {
    applyRoute({
      view: next,
      season,
      drawer: null,
      matchesPresetPlayer: null,
      matchesPresetLord: null,
      matchesPresetFaction: null,
    });
  };

  const openPlayerDetail = (player: string) => {
    applyRoute({
      view,
      season,
      drawer: { kind: "player", name: player },
      matchesPresetPlayer,
      matchesPresetLord,
      matchesPresetFaction,
    });
  };

  const openLordDetail = (lord: string) => {
    applyRoute({
      view,
      season,
      drawer: { kind: "lord", name: lord },
      matchesPresetPlayer,
      matchesPresetLord,
      matchesPresetFaction,
    });
  };

  const closeDrawer = () => {
    applyRoute({
      view,
      season,
      drawer: null,
      matchesPresetPlayer,
      matchesPresetLord,
      matchesPresetFaction,
    });
  };

  const openMatchesForPlayer = (player: string) => {
    applyRoute({
      view: "matches",
      season,
      drawer: null,
      matchesPresetPlayer: player,
      matchesPresetLord: null,
      matchesPresetFaction: null,
    });
  };

  const openMatchesForLord = (lord: string) => {
    applyRoute({
      view: "matches",
      season,
      drawer: null,
      matchesPresetPlayer: null,
      matchesPresetLord: lord,
      matchesPresetFaction: null,
    });
  };

  const openMatchesForFaction = (faction: string) => {
    applyRoute({
      view: "matches",
      season,
      drawer: null,
      matchesPresetPlayer: null,
      matchesPresetLord: null,
      matchesPresetFaction: faction,
    });
  };

  const desktopHeaderControls = (
    <div className="hidden items-center gap-2 lg:flex">
      <SeasonSwitcher
        season={season}
        seasonsMeta={seasonsMeta}
        onChange={changeSeason}
      />
      <ThemeSwitcher theme={theme} onChange={setTheme} />
    </div>
  );

  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-paper text-ink lg:grid lg:grid-cols-[300px_minmax(0,1fr)]">
      {/* 窄屏顶部导航兜底 */}
      <nav
        aria-label="窄屏视图导航"
        className="flex shrink-0 items-center gap-1 border-b border-rule bg-sidebar px-2 py-2 lg:hidden"
      >
        <div className="flex min-w-0 items-center gap-1 overflow-x-auto">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = view === item.view;
            return (
              <button
                key={item.view}
                type="button"
                onClick={() => navigate(item.view)}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "relative flex h-9 shrink-0 items-center gap-1.5 rounded-pill px-2.5 text-sm transition",
                  active
                    ? "bg-paper-3 font-semibold text-ink"
                    : "font-medium text-ink-2 hover:bg-paper-3 hover:text-ink",
                )}
              >
                {active && (
                  <span
                    aria-hidden="true"
                    className="absolute bottom-1 left-2 right-2 h-[2px] rounded-pill bg-accent"
                  />
                )}
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                {item.label}
              </button>
            );
          })}
        </div>
        <div className="ml-auto flex shrink-0 items-center gap-1.5 pl-2">
          <SeasonSwitcher
            season={season}
            seasonsMeta={seasonsMeta}
            onChange={changeSeason}
          />
          <ThemeSwitcher theme={theme} onChange={setTheme} />
        </div>
      </nav>

      <Sidebar
        view={view}
        season={season}
        onNavigate={navigate}
        overview={overview}
      />

      <div className="theme-atmosphere flex min-h-0 min-w-0 flex-col">
        {view === "dashboard" && (
          <DashboardView
            season={season}
            onSwitchSeason={changeSeason}
            onSelectPlayer={openPlayerDetail}
            onSelectLord={openLordDetail}
            onBrowseFactionMatches={openMatchesForFaction}
            headerExtra={desktopHeaderControls}
          />
        )}
        {view === "predict" && (
          <PredictView
            season={season}
            onSelectPlayer={openPlayerDetail}
            onSelectLord={openLordDetail}
            headerExtra={desktopHeaderControls}
          />
        )}
        {view === "players" && (
          <PlayersView
            season={season}
            onSelectPlayer={openPlayerDetail}
            headerExtra={desktopHeaderControls}
          />
        )}
        {view === "lords" && (
          <LordsView
            season={season}
            onSelectLord={openLordDetail}
            headerExtra={desktopHeaderControls}
          />
        )}
        {view === "matches" && (
          <MatchesView
            season={season}
            presetSearch={matchesPresetPlayer ?? undefined}
            presetLord={matchesPresetLord ?? undefined}
            presetFaction={matchesPresetFaction ?? undefined}
            onSelectPlayer={openPlayerDetail}
            onSelectLord={openLordDetail}
            headerExtra={desktopHeaderControls}
          />
        )}
      </div>

      {drawer?.kind === "player" && (
        <PlayerDetailDrawer
          player={drawer.name}
          season={season}
          onClose={closeDrawer}
          onSelectLord={openLordDetail}
          onBrowseMatches={openMatchesForPlayer}
        />
      )}

      {drawer?.kind === "lord" && (
        <LordDetailDrawer
          lord={drawer.name}
          season={season}
          onClose={closeDrawer}
          onSelectPlayer={openPlayerDetail}
          onBrowseMatches={openMatchesForLord}
        />
      )}
    </div>
  );
}
