/**
 * 万象棋 foxminer 赛程计算（北京时间整点场，纯函数无副作用）
 *
 * 每日 12:00–23:00 整点各一场：12:00–15:00 场为钻石狂潮、16:00–23:00 场为
 * 万象大赛。单场节奏：开赛 +30s 识别出选手名单、约 +2min 识别出棋手阵容、
 * +3min 投注结束、+5min 预测窗口关闭（拉取按钮此后直接本地拦截，不发请求）。
 *
 * 供 PredictView 拉取按钮（hint 拦截）与 LiveSessionTimer（常驻计时条）
 * 共用同一套阶段判定，保证两边提示永远一致。
 */

export const BJ_OFFSET_MS = 8 * 60 * 60 * 1000;
/** 开赛 +30s 名单识别完成 */
const NAME_READY_SECONDS = 30;
/** 开赛 +2min 棋手阵容识别完成 */
const LINEUP_READY_SECONDS = 2 * 60;
/** 开赛 +5min 拉取窗口关闭（用户约定：此时按钮不再发请求） */
const PULL_WINDOW_SECONDS = 5 * 60;
const FIRST_DIAMOND_HOUR = 12;
const FIRST_WX_HOUR = 16;
const LAST_WX_HOUR = 23;

export type LivePhase =
  | "off" // 凌晨到 11:59，无比赛
  | "diamond" // 12:00–15:59，钻石狂潮时段（含场次间隙）
  | "identifying" // 万象大赛开赛 30 秒内，名单识别中
  | "names" // 名单已出、棋手识别中
  | "window" // 名单棋手已齐，拉取窗口内
  | "over"; // 本场拉取窗口已过，等下一场

export type LiveSessionInfo = {
  phase: LivePhase;
  /** 非空 = 拉取按钮应本地拦截并直接显示的提示 */
  hint: string | null;
  /** 计时条常驻阶段文案 */
  statusText: string;
  /** 到下一个关键节点的剩余毫秒 */
  countdownMs: number;
};

function pad2(value: number): string {
  return String(value).padStart(2, "0");
}

/** 倒计时格式化：1 小时内 mm:ss，超出 h:mm:ss */
export function formatCountdown(ms: number): string {
  const total = Math.max(0, Math.ceil(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return h > 0 ? `${h}:${pad2(m)}:${pad2(s)}` : `${pad2(m)}:${pad2(s)}`;
}

export function liveSessionInfo(nowMs: number = Date.now()): LiveSessionInfo {
  const bj = new Date(nowMs + BJ_OFFSET_MS);
  const hour = bj.getUTCHours();
  const secondsIn = bj.getUTCMinutes() * 60 + bj.getUTCSeconds();
  // 北京时间当天某个整点的 epoch 起点（dayShift 用于跨天）
  const hourStart = (h: number, dayShift = 0) =>
    Date.UTC(bj.getUTCFullYear(), bj.getUTCMonth(), bj.getUTCDate() + dayShift, h) -
    BJ_OFFSET_MS;

  // 非比赛时段：万象大赛今日从 16:00 开始
  if (hour < FIRST_DIAMOND_HOUR) {
    return {
      phase: "off",
      hint: "当前非比赛时段（万象大赛为每日 16:00–23:00 整点场，名单约开赛 30 秒后可拉取）",
      statusText: "非比赛时段",
      countdownMs: hourStart(FIRST_WX_HOUR) - nowMs,
    };
  }

  // 钻石狂潮时段：整段 12:00–15:59 都不发起拉取
  if (hour < FIRST_WX_HOUR) {
    return {
      phase: "diamond",
      hint: "当前为钻石狂潮时段（12:00–15:00 整点场），本工具仅支持万象大赛名单（16:00–23:00 整点场），无需拉取",
      statusText: "钻石狂潮时段 · 万象大赛 16:00 开赛",
      countdownMs: hourStart(FIRST_WX_HOUR) - nowMs,
    };
  }

  // 16:00–23:59：万象大赛场次
  const start = hourStart(hour);
  const secondsTo = (target: number) => start + target * 1000 - nowMs;
  const hh = pad2(hour);

  if (secondsIn < NAME_READY_SECONDS) {
    return {
      phase: "identifying",
      hint: `${hh}:00 场刚刚开赛，名单识别中（约 30 秒后可拉取，请稍候）`,
      statusText: `${hh}:00 场 · 名单识别中`,
      countdownMs: secondsTo(NAME_READY_SECONDS),
    };
  }
  if (secondsIn < LINEUP_READY_SECONDS) {
    return {
      phase: "names",
      hint: null,
      statusText: `${hh}:00 场 · 名单已出，可拉实时名单`,
      countdownMs: secondsTo(LINEUP_READY_SECONDS),
    };
  }
  if (secondsIn < PULL_WINDOW_SECONDS) {
    return {
      phase: "window",
      hint: null,
      statusText: `${hh}:00 场 · 阵容已齐，可拉取 / 仅拉阵容`,
      countdownMs: secondsTo(PULL_WINDOW_SECONDS),
    };
  }

  // 本场拉取窗口已过
  if (hour < LAST_WX_HOUR) {
    const next = pad2(hour + 1);
    return {
      phase: "over",
      hint: `本场（${hh}:00）预测时间已过——整点后 5 分钟内可拉取，下一场 ${next}:00 开赛后再拉`,
      statusText: `${hh}:00 场已过拉取窗口 · 下一场 ${next}:00`,
      countdownMs: hourStart(hour + 1) - nowMs,
    };
  }
  // 23:00 场窗口过后：今日比赛全部结束
  return {
    phase: "over",
    hint: "今日比赛已结束，明日万象大赛 16:00 开赛后再拉取",
    statusText: "今日比赛已结束 · 明日 16:00 开赛",
    countdownMs: hourStart(FIRST_WX_HOUR, 1) - nowMs,
  };
}
