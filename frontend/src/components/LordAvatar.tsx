/**
 * 棋手（主公）统一头像组件
 * - 21 位现役官方棋手直接加载本地 /lords/<slug>.webp（256×256 高清裁剪，零外链依赖）
 * - 其余库内或未来新增棋手、以及图片异常时自动降级为带首字的稳定配色徽章，不裂图
 */
import { useEffect, useState } from "react";
import { cn } from "../lib/format";

const LORD_AVATAR_SLUG: Record<string, string> = {
  阿离: "ali",
  乔汐: "qiaoxi",
  常小娥: "changxiaoe",
  庄小鱼: "zhuangxiaoyu",
  马可: "make",
  白歌: "baige",
  闹闹: "naonao",
  姜导: "jiangdao",
  香香: "xiangxiang",
  瑶妹: "yaomei",
  小妲己: "xiaodaji",
  弈星: "yixing",
  武凤: "wufeng",
  镜: "jing",
  玉环: "yuhuan",
  昭君: "zhaojun",
  班叔: "banshu",
  孙小宾: "sunxiaobin",
  明先生: "mingxiansheng",
  安琪拉: "anqila",
  嬴律: "yinglv",
};

const FALLBACK_TONES = [
  "bg-amber-500/18 text-amber-300 border-amber-500/35",
  "bg-sky-500/18 text-sky-300 border-sky-500/35",
  "bg-emerald-500/18 text-emerald-300 border-emerald-500/35",
  "bg-rose-500/18 text-rose-300 border-rose-500/35",
  "bg-violet-500/18 text-violet-300 border-violet-500/35",
];

function fallbackTone(name: string): string {
  let hash = 0;
  for (let i = 0; i < name.length; i += 1) {
    hash = (hash * 31 + name.charCodeAt(i)) >>> 0;
  }
  return FALLBACK_TONES[hash % FALLBACK_TONES.length];
}

export function getLordAvatarSrc(lord: string): string | null {
  const slug = LORD_AVATAR_SLUG[lord.trim()];
  return slug ? `/lords/${slug}.webp` : null;
}

type LordAvatarSize = "xs" | "sm" | "md" | "lg";

const SIZE_CLASS: Record<LordAvatarSize, string> = {
  xs: "h-5 w-5 text-[10px] rounded-md",
  sm: "h-6 w-6 text-xs rounded-lg",
  md: "h-8 w-8 text-xs rounded-lg",
  lg: "h-12 w-12 text-sm rounded-xl",
};

type LordAvatarProps = {
  lord: string;
  size?: LordAvatarSize;
  className?: string;
};

export function LordAvatar({ lord, size = "sm", className }: LordAvatarProps) {
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setFailed(false);
  }, [lord]);
  const src = failed ? null : getLordAvatarSrc(lord);
  const initial = lord.trim().slice(0, 1) || "?";

  if (!src) {
    return (
      <span
        aria-hidden="true"
        className={cn(
          "inline-flex shrink-0 items-center justify-center border font-semibold select-none",
          SIZE_CLASS[size],
          fallbackTone(lord),
          className,
        )}
      >
        {initial}
      </span>
    );
  }

  return (
    <img
      src={src}
      alt={lord}
      loading="lazy"
      decoding="async"
      onError={() => setFailed(true)}
      className={cn(
        "shrink-0 border border-rule/80 bg-paper-3 object-cover object-center select-none",
        SIZE_CLASS[size],
        className,
      )}
    />
  );
}
