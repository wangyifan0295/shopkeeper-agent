/**
 * 数据统计接口封装
 * 对接后端 /api/stats/* 只读聚合接口；支持通过 season 参数按赛季（S1 / S2 / all）隔离查询
 */
import type {
  DashboardData,
  LordDetail,
  LordMatchesPage,
  LordStatRow,
  MatchesPage,
  PlayerDetail,
  PlayerMatchesPage,
  PlayerMatchPlaceFilter,
  PlayersPage,
  PlayerSortBy,
  SeasonsResponse,
  SortOrder,
  StatsOverview,
} from "../types/stats";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") ?? "";
const BASE_URL = `${API_BASE_URL}/api/stats`;

async function requestJson<T>(url: string): Promise<T> {
  const response = await fetch(url);
  if (!response.ok) {
    const message = await response.text().catch(() => "");
    throw new Error(`请求失败（${response.status}）${message ? `：${message}` : ""}`);
  }
  return (await response.json()) as T;
}

function withSeason(path: string, season?: string): string {
  if (!season) return path;
  const sep = path.includes("?") ? "&" : "?";
  return `${path}${sep}season=${encodeURIComponent(season)}`;
}

/** 拉取赛季列表、各赛季场次规模及默认当前赛季 */
export function fetchSeasons(): Promise<SeasonsResponse> {
  return requestJson(`${BASE_URL}/seasons`);
}

export type PlayersPageParams = {
  season?: string;
  search: string;
  minMatches: number;
  sortBy: PlayerSortBy;
  order: SortOrder;
  page: number;
  pageSize: number;
};

/** 拉取选手榜一页：赛季、筛选、排序、分页参数全部转成查询串交给服务端 */
export function fetchPlayersPage(params: PlayersPageParams): Promise<PlayersPage> {
  const query = new URLSearchParams();
  if (params.season) query.set("season", params.season);
  if (params.search) query.set("search", params.search);
  if (params.minMatches > 0) query.set("min_matches", String(params.minMatches));
  query.set("sort_by", params.sortBy);
  query.set("order", params.order);
  query.set("page", String(params.page));
  query.set("page_size", String(params.pageSize));
  return requestJson(`${BASE_URL}/players?${query.toString()}`);
}

/** 拉取单个选手在指定赛季的总指标和分棋手胜率明细 */
export function fetchPlayerDetail(player: string, season?: string): Promise<PlayerDetail> {
  return requestJson(withSeason(`${BASE_URL}/players/${encodeURIComponent(player)}`, season));
}

export type PlayerMatchesParams = {
  player: string;
  season?: string;
  placeFilter?: PlayerMatchPlaceFilter;
  page?: number;
  pageSize?: number;
};

/** 分页拉取单个选手的历史对局及同局 6 人阵容 */
export function fetchPlayerMatches(params: PlayerMatchesParams): Promise<PlayerMatchesPage> {
  const query = new URLSearchParams();
  if (params.season) query.set("season", params.season);
  if (params.placeFilter && params.placeFilter !== "all") {
    query.set("place_filter", params.placeFilter);
  }
  query.set("page", String(params.page ?? 1));
  query.set("page_size", String(params.pageSize ?? 15));
  return requestJson(
    `${BASE_URL}/players/${encodeURIComponent(params.player)}/matches?${query.toString()}`,
  );
}

/** 拉取棋手榜全量列表（按吃鸡率降序） */
export function fetchLords(season?: string): Promise<{ rows: LordStatRow[] }> {
  return requestJson(withSeason(`${BASE_URL}/lords`, season));
}

/** 拉取单个棋手的总指标和各选手使用明细 */
export function fetchLordDetail(lord: string, season?: string): Promise<LordDetail> {
  return requestJson(withSeason(`${BASE_URL}/lords/${encodeURIComponent(lord)}`, season));
}

export type LordMatchesParams = {
  lord: string;
  season?: string;
  placeFilter?: PlayerMatchPlaceFilter;
  page?: number;
  pageSize?: number;
};

/** 分页拉取单个棋手的历史出场对局及同局 6 人阵容 */
export function fetchLordMatches(params: LordMatchesParams): Promise<LordMatchesPage> {
  const query = new URLSearchParams();
  if (params.season) query.set("season", params.season);
  if (params.placeFilter && params.placeFilter !== "all") {
    query.set("place_filter", params.placeFilter);
  }
  query.set("page", String(params.page ?? 1));
  query.set("page_size", String(params.pageSize ?? 15));
  return requestJson(
    `${BASE_URL}/lords/${encodeURIComponent(params.lord)}/matches?${query.toString()}`,
  );
}

/** 拉取指定赛季或全赛季概况 */
export function fetchOverview(season?: string): Promise<StatsOverview> {
  return requestJson(withSeason(`${BASE_URL}/overview`, season));
}

/** 拉取指定赛季或全赛季数据大盘聚合数据 */
export function fetchDashboard(season?: string): Promise<DashboardData> {
  return requestJson(withSeason(`${BASE_URL}/dashboard`, season));
}

export type MatchesPageParams = {
  season?: string;
  search: string;
  faction: string;
  lord: string;
  slotHour?: number | null;
  matchDate?: string;
  daysOffset?: number;
  daysLimit?: number;
};

/** 按完整比赛日分批拉取对局记录：保证同一天不跨页拆断 */
export function fetchMatchesPage(params: MatchesPageParams): Promise<MatchesPage> {
  const query = new URLSearchParams();
  if (params.season) query.set("season", params.season);
  if (params.search) query.set("search", params.search);
  if (params.faction) query.set("faction", params.faction);
  if (params.lord) query.set("lord", params.lord);
  if (params.slotHour !== null && params.slotHour !== undefined) {
    query.set("slot_hour", String(params.slotHour));
  }
  if (params.matchDate) query.set("match_date", params.matchDate);
  if (params.daysOffset !== undefined) query.set("days_offset", String(params.daysOffset));
  if (params.daysLimit !== undefined) query.set("days_limit", String(params.daysLimit));
  return requestJson(`${BASE_URL}/matches?${query.toString()}`);
}
