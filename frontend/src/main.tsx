/**
 * React 应用入口
 * 按 URL 路径前缀分流前台与后台：
 * - `/admin` 及 `/admin/*` 懒加载管理后台（Ant Design 独立异步 Chunk，与前台完全物理隔离）
 * - 其余路径渲染前台工作台
 * 普通访客打开前台页面时不会下载任何 antd 相关 JS/CSS。
 */
import { StrictMode, Suspense, lazy, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { isAdminPath } from "./lib/router";
import "./styles.css";

const AdminApp = lazy(() => import("./admin/AdminApp"));

function Root() {
  // 初始渲染按当前路径判定，之后监听 popstate 动态切换
  const [isAdmin, setIsAdmin] = useState<boolean>(() =>
    isAdminPath(window.location.pathname),
  );

  useEffect(() => {
    const onPopState = () => setIsAdmin(isAdminPath(window.location.pathname));
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  if (isAdmin) {
    return (
      <Suspense
        fallback={
          <div
            style={{
              height: "100vh",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              fontSize: 16,
              color: "#888",
            }}
          >
            管理后台加载中…
          </div>
        }
      >
        <AdminApp />
      </Suspense>
    );
  }
  return <App />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Root />
  </StrictMode>,
);
