/**
 * 万象棋实时赛程计时条
 *
 * 常驻显示当前赛程阶段与下一个关键节点倒计时，引导用户何时该拉
 * 名单（开赛约 30 秒后）、何时该拉阵容（约 2 分钟后）、何时拉取
 * 窗口关闭（整点后 5 分钟）。阶段判定来自 liveSchedule 共享模块，
 * 与拉取按钮的拦截提示永远一致。
 */
import { useEffect, useState } from "react";
import {
  formatCountdown,
  liveSessionInfo,
  type LivePhase,
} from "../lib/liveSchedule";

/** 倒计时前的引导词，随阶段变化 */
const COUNTDOWN_PREFIX: Record<LivePhase, string> = {
  off: "今日首场开赛还有",
  diamond: "万象大赛开赛还有",
  identifying: "可拉名单还有",
  names: "棋手识别还有",
  window: "拉取窗口还有",
  over: "下一场开赛还有",
};

/** 状态指示圆点：可拉取的窗口期用主题色，其余灰色弱化 */
const PHASE_DOT: Record<LivePhase, string> = {
  off: "bg-muted",
  diamond: "bg-muted",
  identifying: "bg-accent animate-pulse",
  names: "bg-accent animate-pulse",
  window: "bg-accent",
  over: "bg-muted",
};

export function LiveSessionTimer() {
  const [info, setInfo] = useState(() => liveSessionInfo());

  useEffect(() => {
    const timer = setInterval(() => setInfo(liveSessionInfo()), 1000);
    return () => clearInterval(timer);
  }, []);

  return (
    <div className="flex items-center gap-1.5 text-xs text-muted" role="timer" aria-label="实时赛程计时">
      <span
        className={`inline-block h-1.5 w-1.5 rounded-pill ${PHASE_DOT[info.phase]}`}
        aria-hidden="true"
      />
      {info.statusText}
      <span className="text-ink-2">· {COUNTDOWN_PREFIX[info.phase]}</span>
      <span className="num font-medium text-ink">{formatCountdown(info.countdownMs)}</span>
    </div>
  );
}
