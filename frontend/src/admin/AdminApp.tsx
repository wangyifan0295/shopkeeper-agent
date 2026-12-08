/**
 * 管理后台根壳
 * - 首行引入 React 19 兼容补丁与管理端局部隔离样式
 * - ConfigProvider 中文语言包 + 统一晴空蓝主题令牌
 * - 登录守卫：未登录渲染登录页，登录后进入左侧导航 + 顶栏状态 + 主内容区布局
 * - 内部 /admin/matches、/admin/dimensions、/admin/audit 等路径路由
 */
import "@ant-design/v5-patch-for-react-19";
import "dayjs/locale/zh-cn";
import "./admin.css";
import dayjs from "dayjs";
import {
  ArrowLeftOutlined,
  AuditOutlined,
  CloudDownloadOutlined,
  CrownOutlined,
  LogoutOutlined,
  SettingOutlined,
  TeamOutlined,
  TrophyOutlined,
  UserOutlined,
} from "@ant-design/icons";
import {
  App as AntdApp,
  Button,
  ConfigProvider,
  Divider,
  Layout,
  Menu,
  Space,
  Spin,
  Tag,
  Typography,
} from "antd";
import zhCN from "antd/locale/zh_CN";
import { useEffect, useState, type ReactNode } from "react";
import {
  adminCheckSession,
  adminLogout,
  setAuthExpiredHandler,
} from "./adminApi";
import { navigatePath } from "../lib/router";
import { AuditLogsPage } from "./pages/AuditLogsPage";
import { DimensionsAdminPage } from "./pages/DimensionsAdminPage";
import { IngestAdminPage } from "./pages/IngestAdminPage";
import { LoginPage } from "./pages/LoginPage";
import { MatchesAdminPage } from "./pages/MatchesAdminPage";
import { PlayersAdminPage } from "./pages/PlayersAdminPage";

dayjs.locale("zh-cn");

const { Header, Sider, Content } = Layout;
const { Text } = Typography;

type AdminView = "matches" | "ingest" | "players" | "dimensions" | "audit";

const MENU_ITEMS: {
  key: AdminView;
  label: string;
  subtitle: string;
  icon: ReactNode;
}[] = [
  {
    key: "matches",
    label: "对局管理",
    subtitle: "检索、新增与修正 6 人对局战绩，实时联动胜率预测与问数索引",
    icon: <TrophyOutlined />,
  },
  {
    key: "ingest",
    label: "采集审核",
    subtitle: "外部新对局增量拉取、保留原始昵称人工核对，勾选批量入库",
    icon: <CloudDownloadOutlined />,
  },
  {
    key: "players",
    label: "选手管理",
    subtitle: "参赛选手全量名录、快速排查低频错名，支持直接改名与合并战绩",
    icon: <TeamOutlined />,
  },
  {
    key: "dimensions",
    label: "维表配置",
    subtitle: "赛季窗口、棋手目录、禁用阵营与选手映射",
    icon: <SettingOutlined />,
  },
  {
    key: "audit",
    label: "审计日志",
    subtitle: "全量操作轨迹与快照对比，误删误改支持一键还原",
    icon: <AuditOutlined />,
  },
];

/** 从当前路径解析管理台视图，默认对局管理 */
function parseView(): AdminView {
  const path = window.location.pathname;
  if (path.startsWith("/admin/ingest")) return "ingest";
  if (path.startsWith("/admin/players")) return "players";
  if (path.startsWith("/admin/dimensions")) return "dimensions";
  if (path.startsWith("/admin/audit")) return "audit";
  return "matches";
}

export default function AdminApp() {
  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: "#2563eb",
          borderRadius: 8,
          colorBgLayout: "#f5f7fa",
          fontFamily:
            '"Inter", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei UI", "Microsoft YaHei", system-ui, sans-serif',
        },
        components: {
          Layout: {
            siderBg: "#0f172a",
            headerBg: "#ffffff",
          },
          Menu: {
            darkItemBg: "#0f172a",
            darkItemSelectedBg: "#2563eb",
          },
          Table: {
            headerBg: "#f8fafc",
            headerColor: "#334155",
          },
        },
      }}
    >
      <AntdApp>
        <div className="admin-shell">
          <AdminAppContent />
        </div>
      </AntdApp>
    </ConfigProvider>
  );
}

function AdminAppContent() {
  // undefined = 会话自检中；string = 已登录用户名；null = 未登录
  const [adminUser, setAdminUser] = useState<string | null | undefined>(
    undefined,
  );
  const [view, setView] = useState<AdminView>(() => parseView());
  const { message } = AntdApp.useApp();

  // 启动会话自检：有效则顺带刷新 csrf_token
  useEffect(() => {
    let cancelled = false;
    adminCheckSession().then((username) => {
      if (!cancelled) setAdminUser(username);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  // 任一接口返回 401 时统一切回登录页
  useEffect(() => {
    setAuthExpiredHandler(() => setAdminUser(null));
    return () => setAuthExpiredHandler(null);
  }, []);

  // 视图切换与浏览器路径双向同步
  useEffect(() => {
    const onPopState = () => setView(parseView());
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const navigate = (next: AdminView) => {
    navigatePath(`/admin/${next}`);
    setView(next);
  };

  const handleLogout = async () => {
    await adminLogout();
    message.success("已安全登出");
    setAdminUser(null);
  };

  const backToWorkbench = () => {
    navigatePath("/");
  };

  if (adminUser === undefined) {
    return (
      <div
        style={{
          minHeight: "100vh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <Space direction="vertical" align="center" size={12}>
          <Spin size="large" />
          <Text type="secondary">正在校验管理会话…</Text>
        </Space>
      </div>
    );
  }

  if (!adminUser) {
    return (
      <LoginPage
        onSuccess={(username) => {
          setAdminUser(username);
          navigate("matches");
        }}
      />
    );
  }

  const currentMeta =
    MENU_ITEMS.find((item) => item.key === view) ?? MENU_ITEMS[0];

  return (
    <Layout style={{ height: "100dvh", overflow: "hidden" }}>
      <Sider
        theme="dark"
        width={220}
        style={{
          height: "100dvh",
          overflowY: "auto",
          boxShadow: "2px 0 8px rgba(15, 23, 42, 0.08)",
          zIndex: 10,
        }}
      >
        <div
          style={{
            height: 60,
            display: "flex",
            alignItems: "center",
            gap: 10,
            padding: "0 20px",
            borderBottom: "1px solid rgba(255, 255, 255, 0.08)",
          }}
        >
          <div
            style={{
              width: 30,
              height: 30,
              borderRadius: 8,
              background: "linear-gradient(135deg, #3b82f6, #1d4ed8)",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              color: "#fff",
              fontSize: 15,
            }}
          >
            <CrownOutlined />
          </div>
          <div style={{ lineHeight: 1.25 }}>
            <div style={{ color: "#fff", fontWeight: 600, fontSize: 15 }}>
              王牌对决管理台
            </div>
            <div style={{ color: "rgba(255,255,255,0.5)", fontSize: 11 }}>
              赛事与维表中心
            </div>
          </div>
        </div>
        <Menu
          theme="dark"
          mode="inline"
          style={{ padding: "12px 8px", borderInlineEnd: "none" }}
          selectedKeys={[view]}
          onClick={({ key }) => navigate(key as AdminView)}
          items={MENU_ITEMS.map((item) => ({
            key: item.key,
            icon: item.icon,
            label: item.label,
          }))}
        />
      </Sider>

      <Layout style={{ minWidth: 0, height: "100dvh", overflow: "hidden" }}>
        <Header
          style={{
            flexShrink: 0,
            height: 60,
            lineHeight: "normal",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            padding: "0 24px",
            borderBottom: "1px solid #e2e8f0",
          }}
        >
          <div>
            <Text strong style={{ fontSize: 16, color: "#0f172a" }}>
              {currentMeta.label}
            </Text>
            <Text
              type="secondary"
              style={{ marginLeft: 12, fontSize: 13 }}
            >
              {currentMeta.subtitle}
            </Text>
          </div>

          <Space size={8}>
            <Button
              size="small"
              icon={<ArrowLeftOutlined />}
              onClick={backToWorkbench}
            >
              返回前台工作台
            </Button>
            <Divider type="vertical" />
            <Tag icon={<UserOutlined />} color="processing" style={{ marginInlineEnd: 0 }}>
              {adminUser}
            </Tag>
            <Button
              size="small"
              icon={<LogoutOutlined />}
              onClick={() => void handleLogout()}
              danger
              type="text"
            >
              退出
            </Button>
          </Space>
        </Header>

        <Content style={{ flex: 1, minHeight: 0, overflowY: "auto" }}>
          <div style={{ padding: 24, maxWidth: 1520, margin: "0 auto" }}>
            {view === "matches" && <MatchesAdminPage />}
            {view === "ingest" && <IngestAdminPage />}
            {view === "players" && <PlayersAdminPage />}
            {view === "dimensions" && <DimensionsAdminPage />}
            {view === "audit" && <AuditLogsPage />}
          </div>
        </Content>
      </Layout>
    </Layout>
  );
}
