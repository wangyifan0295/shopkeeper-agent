/**
 * 管理端 TypeScript 类型定义
 * 与后端 /api/admin/* 及复用的公开只读接口的响应结构一一对应
 */

/** 管理端赛季维表行（GET /api/admin/seasons） */
export type AdminSeason = {
  season_code: string;
  season_name: string;
  start_time: string | null;
  end_time: string | null;
  /** 数据库 TINYINT：1=当前默认赛季，0=否 */
  is_current: number;
  sort_order: number;
  match_count: number;
};

/** 管理端棋手维表行（GET /api/admin/lords） */
export type AdminLord = {
  lord_name: string;
  is_enabled: number;
  match_count: number;
};

/** 管理端阵营维表行（GET /api/admin/factions） */
export type AdminFaction = {
  faction_name: string;
  is_enabled: number;
  ban_count: number;
};

/** 对局单个席位明细 */
export type AdminSeat = {
  seat: number;
  player_name: string;
  lord_name: string;
  final_place: number;
};

/** 管理端对局完整数据（头信息 + 6 席位，按 final_place 升序） */
export type AdminMatch = {
  match_id: string;
  season: string;
  match_date: string;
  slot_hour: number;
  banned_faction: string | null;
  players: AdminSeat[];
};

/** 对局分页响应 */
export type AdminMatchPage = {
  total: number;
  page: number;
  page_size: number;
  rows: AdminMatch[];
};

/** 审计流水行 */
export type AdminAuditLog = {
  id: number;
  request_id: string;
  actor: string;
  action: string;
  target_type: string;
  target_id: string;
  summary: string;
  before_json: string | null;
  after_json: string | null;
  ip_address: string;
  created_at: string;
};

/** 审计分页响应 */
export type AdminAuditPage = {
  total: number;
  page: number;
  page_size: number;
  rows: AdminAuditLog[];
};

/** 新增/编辑赛季请求体 */
export type SeasonPayload = {
  season_code?: string;
  season_name: string;
  start_time: string;
  end_time: string | null;
  sort_order: number;
};

/** 新增/编辑对局请求体 */
export type MatchPayload = {
  match_id?: string;
  season: string;
  match_date: string;
  slot_hour: number;
  banned_faction: string | null;
  seats: AdminSeat[];
};

/** 公开赛季目录项（GET /api/stats/seasons，管理台复用做下拉） */
export type PublicSeasonOption = {
  code: string;
  name: string;
  start_time: string | null;
  end_time: string | null;
  is_current: boolean;
  matches: number;
  latest_date: string | null;
};

/** 公开选人字典里的选手项（GET /api/predict/options?season=all，做自动补全） */
export type PublicPlayerOption = {
  name: string;
  matches: number;
  win_rate: number;
  avg_place: number;
  recent_win_rate: number;
};

// ==================== 二期：选手映射 / 采集审核 / 知识库 ====================

/** 选手全局曾用名映射行 */
export type PlayerAlias = {
  alias_name: string;
  canonical_name: string;
  note: string;
  updated_at: string;
};

/**
 * 座位来源：direct=本名 / manual=人工指认 / kept=按名保留。
 * identity / alias 为旧版自动归一写入的来源值，仅为兼容存量暂存数据保留。
 */
export type SeatSource = "direct" | "identity" | "alias" | "manual" | "kept";

/** 座位警告编码 */
export type SeatWarning =
  | "ambiguous_name"
  | "unmapped_name"
  | "new_player"
  | "unknown_lord"
  | "unknown_faction"
  | "duplicated_in_match"
  | "no_season_window";

/** 采集暂存对局的席位明细 */
export type StagingSeat = {
  seat: number;
  origin_name?: string;
  player_name: string;
  lord_name: string;
  final_place: number;
  source: SeatSource;
  warnings: SeatWarning[];
  assigned_from?: string;
};

/** 原始抓取席位（展示曾用名痕迹用） */
export type RawSeat = {
  seat: number;
  raw_name: string;
  lord_name: string;
};

/** 采集暂存对局行 */
export type StagingMatch = {
  match_id: string;
  status: "pending" | "ignored";
  season: string;
  match_date: string;
  slot_hour: number;
  banned_faction: string | null;
  raw_seats: RawSeat[];
  seats: StagingSeat[];
  has_warning: number;
  fetched_at: string;
};

/** 采集暂存分页响应（含顶部统计） */
export type StagingPage = {
  total: number;
  page: number;
  page_size: number;
  rows: StagingMatch[];
  stats: {
    pending: number;
    pending_warning: number;
    ignored: number;
  };
};

/** 合并预检结果 */
export type MergePreview = {
  from_name: string;
  to_name: string;
  affected_matches: {
    match_id: string;
    seat: number;
    season: string;
    match_date: string;
  }[];
  affected_count: number;
  conflict_matches: { match_id: string; match_date: string }[];
  has_conflict: boolean;
};

/** 后台参赛选手名单行（GET /api/admin/players） */
export type AdminPlayer = {
  player_name: string;
  matches: number;
  wins: number;
  win_rate: number;
  avg_place: number;
  last_match_date: string;
  aliases: string[];
  pending_hits: number;
};

/** 后台参赛选手分页响应 */
export type AdminPlayerPage = {
  total: number;
  page: number;
  page_size: number;
  total_players: number;
  low_match_players: number;
  rows: AdminPlayer[];
};

/** 选手改名 / 合并预检响应 */
export type PlayerRenamePreview = MergePreview & {
  mode: "rename" | "merge";
  target_exists: boolean;
  target_matches: number;
  alias_count: number;
  pending_hits: number;
};

/** 选手改名 / 合并执行响应 */
export type PlayerRenameResult = {
  from_name: string;
  to_name: string;
  mode: "rename" | "merge";
  merged_rows: number;
  alias_updated: number;
  keep_alias: boolean;
  staging_updated: number;
};
