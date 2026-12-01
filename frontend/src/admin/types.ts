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

/** 管理端主公维表行（GET /api/admin/lords） */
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
