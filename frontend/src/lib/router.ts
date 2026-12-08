/**
 * 基于浏览器 History API 的轻量路径跳转工具
 * 替代 Hash 路由，使用标准路径（/、/predict、/admin 等）并触发 popstate 同步视图。
 */

/** 跳转到指定站内路径（支持查询参数），并主动广播 popstate 事件供根壳与子应用同步 */
export function navigatePath(url: string, replace = false): void {
  const current = `${window.location.pathname}${window.location.search}`;
  if (current === url) return;
  if (replace) {
    window.history.replaceState(null, "", url);
  } else {
    window.history.pushState(null, "", url);
  }
  window.dispatchEvent(new PopStateEvent("popstate"));
}

/** 判断当前路径是否属于管理后台（/admin 或 /admin/*） */
export function isAdminPath(pathname: string): boolean {
  return pathname === "/admin" || pathname.startsWith("/admin/");
}
