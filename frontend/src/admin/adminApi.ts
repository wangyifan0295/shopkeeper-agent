/**
 * 管理端统一请求客户端
 * - Cookie 会话：credentials=include，HttpOnly admin_session 自动随行
 * - CSRF：非 GET 请求自动携带内存中保存的 X-CSRF-Token
 * - 401 统一回调：会话过期时通知 AdminApp 切回登录页
 * - 错误规整：FastAPI {detail} 提取为可读中文消息
 */
import type {
  AdminAuditPage,
  AdminFaction,
  AdminLord,
  AdminMatch,
  AdminMatchPage,
  AdminPlayerPage,
  AdminSeason,
  MatchPayload,
  MergePreview,
  PlayerAlias,
  PlayerRenamePreview,
  PlayerRenameResult,
  PublicPlayerOption,
  PublicSeasonOption,
  SeasonPayload,
  StagingPage,
} from "./types";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** 内存中的 CSRF 令牌：登录或 /auth/me 成功后刷新 */
let csrfToken = "";

export function setCsrfToken(token: string): void {
  csrfToken = token;
}

/** 会话过期（401）回调：由 AdminApp 注册，触发回登录页 */
type AuthExpiredHandler = () => void;
let authExpiredHandler: AuthExpiredHandler | null = null;

export function setAuthExpiredHandler(handler: AuthExpiredHandler | null): void {
  authExpiredHandler = handler;
}

/** 从 FastAPI 错误响应体提取可读消息 */
async function extractError(resp: Response): Promise<ApiError> {
  let message = `请求失败（${resp.status}）`;
  try {
    const data = await resp.json();
    if (typeof data?.detail === "string") {
      message = data.detail;
    } else if (Array.isArray(data?.detail) && data.detail.length > 0) {
      // Pydantic 校验错误数组：取第一条的定位与提示
      const first = data.detail[0];
      const loc = Array.isArray(first?.loc) ? first.loc.join(".") : "";
      message = `${loc ? `${loc}：` : ""}${first?.msg ?? "参数不合法"}`;
    }
  } catch {
    // 非 JSON 响应体时保留默认消息
  }
  return new ApiError(resp.status, message);
}

/** 管理端接口统一入口：/api/admin 前缀 + Cookie + CSRF */
export async function adminFetch<T>(
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE",
  path: string,
  body?: unknown,
): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrfToken) headers["X-CSRF-Token"] = csrfToken;

  const resp = await fetch(`/api/admin${path}`, {
    method,
    headers,
    credentials: "include",
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (resp.status === 401) {
    authExpiredHandler?.();
    throw await extractError(resp);
  }
  if (!resp.ok) {
    throw await extractError(resp);
  }
  return (await resp.json()) as T;
}

// ==================== 认证会话 ====================

/** 登录：成功后保存 csrf_token 到内存 */
export async function adminLogin(
  username: string,
  password: string,
): Promise<{ username: string; expire_at: number }> {
  const resp = await fetch("/api/admin/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify({ username, password }),
  });
  if (!resp.ok) {
    throw await extractError(resp);
  }
  const data = (await resp.json()) as { username: string; csrf_token: string; expire_at: number };
  setCsrfToken(data.csrf_token);
  return data;
}

/** 登出：无论成功与否都清空本地令牌 */
export async function adminLogout(): Promise<void> {
  try {
    await adminFetch("POST", "/auth/logout");
  } catch {
    // 登出失败不阻塞前端清理
  } finally {
    setCsrfToken("");
  }
}

/** 启动会话自检：已登录则刷新 csrf_token 并返回管理员用户名，未登录返回 null */
export async function adminCheckSession(): Promise<string | null> {
  try {
    const me = await adminFetch<{ username: string; csrf_token: string }>("GET", "/auth/me");
    setCsrfToken(me.csrf_token);
    return me.username;
  } catch {
    return null;
  }
}

// ==================== 维表 ====================

export async function fetchSeasons(): Promise<AdminSeason[]> {
  const data = await adminFetch<{ seasons: AdminSeason[] }>("GET", "/seasons");
  return data.seasons;
}

export async function createSeason(payload: SeasonPayload): Promise<AdminSeason> {
  return adminFetch<AdminSeason>("POST", "/seasons", payload);
}

export async function updateSeason(
  code: string,
  payload: Omit<SeasonPayload, "season_code">,
): Promise<AdminSeason> {
  return adminFetch<AdminSeason>("PUT", `/seasons/${encodeURIComponent(code)}`, payload);
}

export async function setCurrentSeason(code: string): Promise<AdminSeason> {
  return adminFetch<AdminSeason>(
    "POST",
    `/seasons/${encodeURIComponent(code)}/set-current`,
  );
}

export async function deleteSeason(code: string): Promise<void> {
  await adminFetch("DELETE", `/seasons/${encodeURIComponent(code)}`);
}

export async function fetchLords(): Promise<AdminLord[]> {
  const data = await adminFetch<{ lords: AdminLord[] }>("GET", "/lords");
  return data.lords;
}

export async function createLord(name: string): Promise<AdminLord> {
  return adminFetch<AdminLord>("POST", "/lords", { name });
}

export async function setLordEnabled(name: string, isEnabled: boolean): Promise<AdminLord> {
  return adminFetch<AdminLord>("PATCH", `/lords/${encodeURIComponent(name)}`, {
    is_enabled: isEnabled,
  });
}

export async function deleteLord(name: string): Promise<void> {
  await adminFetch("DELETE", `/lords/${encodeURIComponent(name)}`);
}

export async function fetchFactions(): Promise<AdminFaction[]> {
  const data = await adminFetch<{ factions: AdminFaction[] }>("GET", "/factions");
  return data.factions;
}

export async function createFaction(name: string): Promise<AdminFaction> {
  return adminFetch<AdminFaction>("POST", "/factions", { name });
}

export async function setFactionEnabled(
  name: string,
  isEnabled: boolean,
): Promise<AdminFaction> {
  return adminFetch<AdminFaction>("PATCH", `/factions/${encodeURIComponent(name)}`, {
    is_enabled: isEnabled,
  });
}

export async function deleteFaction(name: string): Promise<void> {
  await adminFetch("DELETE", `/factions/${encodeURIComponent(name)}`);
}

// ==================== 对局 ====================

export type MatchQuery = {
  season?: string;
  dateFrom?: string;
  dateTo?: string;
  faction?: string;
  search?: string;
  page: number;
  pageSize: number;
};

export async function fetchMatches(query: MatchQuery): Promise<AdminMatchPage> {
  const params = new URLSearchParams();
  if (query.season) params.set("season", query.season);
  if (query.dateFrom) params.set("date_from", query.dateFrom);
  if (query.dateTo) params.set("date_to", query.dateTo);
  if (query.faction) params.set("faction", query.faction);
  if (query.search) params.set("search", query.search);
  params.set("page", String(query.page));
  params.set("page_size", String(query.pageSize));
  return adminFetch<AdminMatchPage>("GET", `/matches?${params.toString()}`);
}

export async function fetchMatch(matchId: string): Promise<AdminMatch> {
  return adminFetch<AdminMatch>("GET", `/matches/${encodeURIComponent(matchId)}`);
}

export async function createMatch(payload: MatchPayload): Promise<AdminMatch> {
  return adminFetch<AdminMatch>("POST", "/matches", payload);
}

export async function updateMatch(
  matchId: string,
  payload: Omit<MatchPayload, "match_id">,
): Promise<AdminMatch> {
  return adminFetch<AdminMatch>("PUT", `/matches/${encodeURIComponent(matchId)}`, payload);
}

export async function deleteMatch(matchId: string): Promise<void> {
  await adminFetch("DELETE", `/matches/${encodeURIComponent(matchId)}`);
}

// ==================== 审计与系统 ====================

export type AuditQuery = {
  action?: string;
  targetType?: string;
  keyword?: string;
  page: number;
  pageSize: number;
};

export async function fetchAuditLogs(query: AuditQuery): Promise<AdminAuditPage> {
  const params = new URLSearchParams();
  if (query.action) params.set("action", query.action);
  if (query.targetType) params.set("target_type", query.targetType);
  if (query.keyword) params.set("keyword", query.keyword);
  params.set("page", String(query.page));
  params.set("page_size", String(query.pageSize));
  return adminFetch<AdminAuditPage>("GET", `/audit-logs?${params.toString()}`);
}

export async function fetchAuditActions(): Promise<string[]> {
  const data = await adminFetch<{ actions: string[] }>("GET", "/audit-logs/actions");
  return data.actions;
}

// ==================== 选手曾用名映射（二期） ====================

export async function fetchPlayerAliases(keyword = ""): Promise<PlayerAlias[]> {
  const query = keyword ? `?keyword=${encodeURIComponent(keyword)}` : "";
  const data = await adminFetch<{ aliases: PlayerAlias[] }>(
    "GET",
    `/player-aliases${query}`,
  );
  return data.aliases;
}

export async function upsertPlayerAlias(payload: {
  alias_name: string;
  canonical_name: string;
  note: string;
}): Promise<{ refreshed_staging: number }> {
  return adminFetch("POST", "/player-aliases", payload);
}

export async function importPlayerAliasLedger(): Promise<{
  imported: number;
  skipped: number;
  refreshed_staging: number;
}> {
  return adminFetch("POST", "/player-aliases/import");
}

export async function deletePlayerAlias(aliasName: string): Promise<void> {
  await adminFetch("DELETE", `/player-aliases/${encodeURIComponent(aliasName)}`);
}

// ==================== 历史选手战绩合并（二期） ====================

export async function mergePreview(payload: {
  from_name: string;
  to_name: string;
}): Promise<MergePreview> {
  return adminFetch("POST", "/players/merge-preview", payload);
}

export async function mergeExecute(payload: {
  from_name: string;
  to_name: string;
}): Promise<{ merged_rows: number }> {
  return adminFetch("POST", "/players/merge", payload);
}

// ==================== 参赛选手名单与改名 / 合并 ====================

export type AdminPlayerSort = "matches_desc" | "matches_asc" | "recent_desc";

export async function fetchAdminPlayers(query: {
  keyword?: string;
  sortBy: AdminPlayerSort;
  page: number;
  pageSize: number;
}): Promise<AdminPlayerPage> {
  const params = new URLSearchParams();
  if (query.keyword) params.set("keyword", query.keyword);
  params.set("sort_by", query.sortBy);
  params.set("page", String(query.page));
  params.set("page_size", String(query.pageSize));
  return adminFetch<AdminPlayerPage>("GET", `/players?${params.toString()}`);
}

export async function renamePlayerPreview(payload: {
  from_name: string;
  to_name: string;
}): Promise<PlayerRenamePreview> {
  return adminFetch<PlayerRenamePreview>(
    "POST",
    "/players/rename-preview",
    payload,
  );
}

export async function renamePlayerExecute(payload: {
  from_name: string;
  to_name: string;
  sync_aliases: boolean;
  keep_alias: boolean;
  sync_staging: boolean;
}): Promise<PlayerRenameResult> {
  return adminFetch<PlayerRenameResult>("POST", "/players/rename", payload);
}

// ==================== 审计快照一键还原（二期） ====================

export async function restoreAuditLog(
  logId: number,
): Promise<{ restored: boolean; action: string }> {
  return adminFetch("POST", `/audit-logs/${logId}/restore`);
}

// ==================== 采集审核（二期） ====================

export async function ingestFetch(): Promise<{
  fetched: number;
  skipped_existing: number;
  staged_warnings: number;
  pending_total: number;
  message: string;
}> {
  return adminFetch("POST", "/ingest/fetch");
}

export async function fetchStaging(query: {
  status: "pending" | "ignored";
  warningFilter?: string;
  page: number;
  pageSize: number;
}): Promise<StagingPage> {
  const params = new URLSearchParams();
  params.set("status", query.status);
  if (query.warningFilter) params.set("warning_filter", query.warningFilter);
  params.set("page", String(query.page));
  params.set("page_size", String(query.pageSize));
  return adminFetch("GET", `/ingest/staging?${params.toString()}`);
}

export async function assignStagingSeat(payload: {
  match_id: string;
  seat: number;
  player_name: string;
}): Promise<{ match_id: string; seat: number; player_name: string }> {
  return adminFetch(
    "PATCH",
    `/ingest/staging/${encodeURIComponent(payload.match_id)}/seat`,
    {
      seat: payload.seat,
      player_name: payload.player_name,
    },
  );
}

export async function commitStaging(matchIds: string[]): Promise<{
  committed: number;
  failed: number;
  detail: { match_id: string; season?: string; error?: string }[];
}> {
  return adminFetch("POST", "/ingest/commit", { match_ids: matchIds });
}

export async function ignoreStaging(
  matchIds: string[],
  ignored: boolean,
): Promise<{ updated: number }> {
  return adminFetch("POST", "/ingest/ignore", {
    match_ids: matchIds,
    ignored,
  });
}

// ==================== 复用的公开只读接口 ====================

/** 公开赛季目录：管理台选择「归属赛季」下拉复用 */
export async function fetchPublicSeasons(): Promise<{
  current: string;
  seasons: PublicSeasonOption[];
}> {
  const resp = await fetch("/api/stats/seasons", { credentials: "include" });
  if (!resp.ok) throw new ApiError(resp.status, "赛季目录加载失败");
  return resp.json();
}

/** 公开选人字典（season=all）：历史选手自动补全与棋手下拉复用 */
export async function fetchPublicPlayerOptions(): Promise<string[]> {
  const resp = await fetch("/api/predict/options?season=all", {
    credentials: "include",
  });
  if (!resp.ok) throw new ApiError(resp.status, "选手字典加载失败");
  const data = (await resp.json()) as { players: PublicPlayerOption[] };
  return data.players.map((item) => item.name);
}
