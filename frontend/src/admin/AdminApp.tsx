/**
 * 管理后台根壳
 * - 首行引入 React 19 兼容补丁（必须在任何 antd 组件使用前执行）
 * - ConfigProvider 中文locale + AntdApp 消息上下文
 * - 登录守卫：未登录渲染登录页，登录后进入左侧菜单 + 主内容区布局
 * - 内部 #admin/matches、#admin/dimensions、#admin/audit Hash 路由
 */
import "@ant-design/v5-patch-for-react-19";
import "dayjs/locale/zh-cn";
import dayjs from "dayjs";
import {
  AuditOutlined,
  LogoutOutlined,
  SettingOutlined,
  TrophyOutlined,
} from "@ant-design/icons";
import {
  App as AntdApp,
  Button,
  ConfigProvider,
  Layout,
  Menu,
  Space,
  Typography,
} from "antd";
import zhCN from "antd/locale/zh_CN";
import { useEffect, useState, type ReactNode } from "react";
import {
  adminCheckSession,
  adminLogout,
  setAuthExpiredHandler,
} from "./adminApi";
import { AuditLogsPage } from "./pages/AuditLogsPage";
import { DimensionsAdminPage } from "./pages/DimensionsAdminPage";
import { LoginPage } from "./pages/LoginPage";
import { MatchesAdminPage } from "./pages/MatchesAdminPage";

dayjs.locale("zh-cn");

const { Header, Sider, Content } = Layout;
const { Text } = Typography;

type AdminView = "matches" | "dimensions" | "audit";

const MENU_ITEMS: { key: AdminView; label: string; icon: ReactNode }[] = [
  { key: "matches", label: "对局管理", icon: <TrophyOutlined /> },
  { key: "dimensions", label: "维表配置", icon: <SettingOutlined /> },
  { key: "audit", label: "审计日志", icon: <AuditOutlined /> },
];

/** 从当前 Hash 解析管理台视图，默认对局管理 */
function parseView(): AdminView {
  const hash = window.location.hash;
  if (hash.startsWith("#admin/dimensions")) return "dimensions";
  if (hash.startsWith("#admin/audit")) return "audit";
  return "matches";
}

/**
 * 管理台根壳：所有业务组件都必须渲染在 ConfigProvider + AntdApp 之内，
 * 否则 AntdApp.useApp() 拿到空桩对象，message/modal 调用会静默失效。
 */
export default function AdminApp() {
  return (
    <ConfigProvider locale={zhCN}>
      <AntdApp>
        <AdminAppContent />
      </AntdApp>
    </ConfigProvider>
  );
}

function AdminAppContent() {
  // null = 会话自检中；true = 已登录；false = 未登录
  const [authed, setAuthed] = useState<boolean | null>(null);
  const [view, setView] = useState<AdminView>(() => parseView());
  const { message } = AntdApp.useApp();

  // 启动会话自检：有效则顺带刷新 csrf_token
  useEffect(() => {
    let cancelled = false;
    adminCheckSession().then((ok) => {
      if (!cancelled) setAuthed(ok);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  // 任一接口返回 401 时统一切回登录页
  useEffect(() => {
    setAuthExpiredHandler(() => setAuthed(false));
    return () => setAuthExpiredHandler(null);
  }, []);

  // 视图切换与 Hash 双向同步
  useEffect(() => {
    const onHashChange = () => setView(parseView());
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const navigate = (next: AdminView) => {
    window.location.hash = `#admin/${next}`;
    setView(next);
  };

  const handleLogout = async () => {
    await adminLogout();
    message.success("已安全登出");
    setAuthed(false);
  };

  if (authed === null) {
    return (
      <div
        style={{
          height: "100vh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          color: "#888",
        }}
      >
        正在校验管理会话…
      </div>
    );
  }

  if (!authed) {
    return (
      <LoginPage
        onSuccess={() => {
          setAuthed(true);
          navigate("matches");
        }}
      />
    );
  }

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Sider theme="dark" width={200}>
        <div
          style={{
            height: 48,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            color: "#fff",
            fontWeight: 600,
            fontSize: 16,
          }}
        >
          管理后台
        </div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[view]}
          onClick={({ key }) => navigate(key as AdminView)}
          items={MENU_ITEMS.map((item) => ({
            key: item.key,
            icon: item.icon,
            label: item.label,
          }))}
        />
      </Sider>
      <Layout>
        <Header
          style={{
            background: "#fff",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            padding: "0 24px",
            borderBottom: "1px solid #f0f0f0",
          }}
        >
          <Text strong style={{ fontSize: 16 }}>
            王牌对决 · 赛事数据管理端
          </Text>
          <Space>
            <Button
              icon={<LogoutOutlined />}
              onClick={handleLogout}
              danger
              type="text"
            >
              登出
            </Button>
          </Space>
        </Header>
        <Content style={{ padding: 24 }}>
          {view === "matches" && <MatchesAdminPage />}
          {view === "dimensions" && <DimensionsAdminPage />}
          {view === "audit" && <AuditLogsPage />}
        </Content>
      </Layout>
    </Layout>
  );
}
