/**
 * 审计日志页
 * 分页展示全部管理操作流水：时间、中文动作标签、摘要、目标对象、操作者、IP 与 request_id。
 * 点击「详情」弹出抽屉并排对比 before_json / after_json 完整快照；
 * 对局误删/误改与选手误合并支持「还原至变更前状态」一键回滚（二次确认）。
 */
import {
  ClearOutlined,
  FileSearchOutlined,
  ReloadOutlined,
  RollbackOutlined,
  SearchOutlined,
} from "@ant-design/icons";
import {
  App as AntdApp,
  Button,
  Card,
  Col,
  Drawer,
  Input,
  Popconfirm,
  Row,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import { useCallback, useEffect, useState } from "react";
import { fetchAuditActions, fetchAuditLogs, restoreAuditLog } from "../adminApi";
import type { AdminAuditLog } from "../types";

const { Text } = Typography;

/** 动作编码 -> 中文标签与配色映射 */
const ACTION_META: Record<string, { label: string; color: string }> = {
  "auth.login": { label: "管理员登录", color: "green" },
  "auth.login_failed": { label: "登录失败拦截", color: "orange" },
  "auth.logout": { label: "安全退出", color: "default" },
  "season.create": { label: "新增赛季", color: "blue" },
  "season.update": { label: "编辑赛季", color: "geekblue" },
  "season.set_current": { label: "切换当前赛季", color: "purple" },
  "season.delete": { label: "删除赛季", color: "red" },
  "lord.create": { label: "新增棋手", color: "blue" },
  "lord.enable": { label: "上架棋手", color: "green" },
  "lord.disable": { label: "下架棋手", color: "orange" },
  "lord.delete": { label: "删除棋手", color: "red" },
  "faction.create": { label: "新增阵营", color: "blue" },
  "faction.enable": { label: "上架阵营", color: "green" },
  "faction.disable": { label: "下架阵营", color: "orange" },
  "faction.delete": { label: "删除阵营", color: "red" },
  "match.create": { label: "新增对局", color: "blue" },
  "match.update": { label: "编辑对局", color: "geekblue" },
  "match.delete": { label: "删除对局", color: "red" },
  "match.restore": { label: "对局还原留痕", color: "purple" },
  "player.merge": { label: "合并选手昵称", color: "red" },
  "player.rename": { label: "选手改名", color: "geekblue" },
  "audit.restore": { label: "审计一键还原", color: "purple" },
  "alias.upsert": { label: "设置曾用名映射", color: "cyan" },
  "alias.delete": { label: "删除曾用名映射", color: "orange" },
  "alias.import": { label: "导入映射账本", color: "cyan" },
  "ingest.fetch": { label: "采集拉取", color: "blue" },
  "ingest.commit": { label: "批量入库", color: "green" },
  "ingest.commit_match": { label: "采集入库单场", color: "green" },
  "ingest.assign": { label: "座位指认", color: "geekblue" },
  "ingest.ignore": { label: "忽略废局", color: "orange" },
  "ingest.restore": { label: "恢复待审", color: "blue" },
  "cache.refresh": { label: "刷新缓存与索引", color: "purple" },
  "knowledge.rebuild": { label: "知识库重建", color: "purple" },
};

const TARGET_TYPE_LABELS: Record<string, string> = {
  auth: "登录认证",
  season: "赛季维表",
  lord: "棋手目录",
  faction: "禁用阵营",
  match: "比赛对局",
  player: "选手",
  ingest: "采集审核",
  cache: "系统缓存",
  knowledge: "问数知识库",
};

/** 支持一键还原的动作类型（与后端 RESTORABLE_ACTIONS 保持一致） */
const RESTORABLE_ACTIONS = new Set([
  "match.delete",
  "match.update",
  "match.restore",
  "player.merge",
  "player.rename",
]);

/** 兼容早期历史审计记录中的旧称谓，展示时统一规整为「棋手」 */
function normalizeLegacySummary(summary: string): string {
  return summary.replace(/主公/g, "棋手");
}

/** JSON 快照安全格式化：解析失败原样展示 */
function prettySnapshot(raw: string | null): string {
  if (!raw) return "（无）";
  try {
    return JSON.stringify(JSON.parse(raw), null, 2);
  } catch {
    return raw;
  }
}

export function AuditLogsPage() {
  const { message } = AntdApp.useApp();
  const [rows, setRows] = useState<AdminAuditLog[]>([]);
  const [actions, setActions] = useState<string[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [loading, setLoading] = useState(false);
  const [filterAction, setFilterAction] = useState<string | undefined>(
    undefined,
  );
  const [filterTarget, setFilterTarget] = useState<string | undefined>(
    undefined,
  );
  const [keywordInput, setKeywordInput] = useState("");
  const [keyword, setKeyword] = useState("");
  const [detail, setDetail] = useState<AdminAuditLog | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchAuditLogs({
        action: filterAction,
        targetType: filterTarget,
        keyword: keyword || undefined,
        page,
        pageSize,
      });
      setRows(data.rows);
      setTotal(data.total);
    } catch (error) {
      message.error(
        error instanceof Error ? error.message : "审计流水加载失败",
      );
    } finally {
      setLoading(false);
    }
  }, [filterAction, filterTarget, keyword, page, pageSize, message]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    fetchAuditActions()
      .then(setActions)
      .catch(() => undefined);
  }, []);

  const hasFilters = Boolean(filterAction || filterTarget || keyword);

  const resetFilters = () => {
    setFilterAction(undefined);
    setFilterTarget(undefined);
    setKeywordInput("");
    setKeyword("");
    setPage(1);
  };

  const [restoring, setRestoring] = useState(false);

  const handleRestore = async (log: AdminAuditLog) => {
    setRestoring(true);
    try {
      await restoreAuditLog(log.id);
      message.success(`已按审计流水 #${log.id} 还原数据，预测缓存已刷新`);
      setDetail(null);
      void load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "还原失败");
    } finally {
      setRestoring(false);
    }
  };

  const actionOptions = Array.from(
    new Set([...Object.keys(ACTION_META), ...actions]),
  ).map((code) => ({
    value: code,
    label: ACTION_META[code]
      ? `${ACTION_META[code].label}（${code}）`
      : code,
  }));

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Card size="small" styles={{ body: { padding: "14px 16px" } }}>
        <Row gutter={[12, 12]} align="middle">
          <Col>
            <Select
              style={{ width: 220 }}
              placeholder="全部操作动作"
              allowClear
              showSearch
              optionFilterProp="label"
              value={filterAction}
              onChange={(value) => {
                setFilterAction(value);
                setPage(1);
              }}
              options={actionOptions}
            />
          </Col>
          <Col>
            <Select
              style={{ width: 150 }}
              placeholder="全部对象类型"
              allowClear
              value={filterTarget}
              onChange={(value) => {
                setFilterTarget(value);
                setPage(1);
              }}
              options={Object.entries(TARGET_TYPE_LABELS).map(
                ([value, label]) => ({
                  value,
                  label,
                }),
              )}
            />
          </Col>
          <Col flex="auto" style={{ minWidth: 220 }}>
            <Input.Search
              placeholder="搜索操作摘要 / 目标编号"
              prefix={<SearchOutlined style={{ color: "#94a3b8" }} />}
              value={keywordInput}
              onChange={(event) => {
                const next = event.target.value;
                setKeywordInput(next);
                if (!next) {
                  setKeyword("");
                  setPage(1);
                }
              }}
              allowClear
              onSearch={(value) => {
                setKeyword(value.trim());
                setPage(1);
              }}
            />
          </Col>
          {hasFilters && (
            <Col>
              <Button icon={<ClearOutlined />} onClick={resetFilters}>
                重置
              </Button>
            </Col>
          )}
          <Col>
            <Button
              icon={<ReloadOutlined />}
              loading={loading}
              onClick={() => void load()}
            >
              刷新日志
            </Button>
          </Col>
        </Row>
      </Card>

      <Card styles={{ body: { padding: 0 } }}>
        <Table<AdminAuditLog>
          rowKey="id"
          size="middle"
          loading={loading}
          dataSource={rows}
          scroll={{ x: 920 }}
          pagination={{
            current: page,
            pageSize,
            total,
            showSizeChanger: true,
            showTotal: (t) => `共 ${t} 条记录`,
            style: { padding: "0 16px" },
            onChange: (nextPage, nextSize) => {
              setPage(nextPage);
              setPageSize(nextSize);
            },
          }}
          columns={[
            {
              title: "操作时间",
              dataIndex: "created_at",
              width: 175,
              render: (value: string) => value.replace("T", " ").slice(0, 19),
            },
            {
              title: "操作类型",
              dataIndex: "action",
              width: 155,
              render: (action: string) => {
                const meta = ACTION_META[action];
                return (
                  <Tooltip title={action}>
                    <Tag color={meta?.color ?? "default"}>
                      {meta?.label ?? action}
                    </Tag>
                  </Tooltip>
                );
              },
            },
            {
              title: "操作摘要",
              dataIndex: "summary",
              ellipsis: true,
              render: (summary: string) => normalizeLegacySummary(summary),
            },
            {
              title: "目标对象",
              key: "target",
              width: 180,
              render: (_: unknown, record: AdminAuditLog) => (
                <Text>
                  <Text type="secondary">
                    {TARGET_TYPE_LABELS[record.target_type] ??
                      record.target_type}
                  </Text>
                  {record.target_id ? ` · ${record.target_id}` : ""}
                </Text>
              ),
            },
            { title: "管理员", dataIndex: "actor", width: 100 },
            { title: "来源 IP", dataIndex: "ip_address", width: 130 },
            {
              title: "快照",
              key: "actions",
              width: 95,
              fixed: "right" as const,
              render: (_: unknown, record: AdminAuditLog) => (
                <Button
                  type="link"
                  size="small"
                  icon={<FileSearchOutlined />}
                  onClick={() => setDetail(record)}
                >
                  详情
                </Button>
              ),
            },
          ]}
        />
      </Card>

      <Drawer
        title={
          <Space size={10}>
            <span>
              {detail
                ? `审计详情 #${detail.id} · ${ACTION_META[detail.action]?.label ?? detail.action}`
                : "审计详情"}
            </span>
            {detail && RESTORABLE_ACTIONS.has(detail.action) && detail.before_json && (
              <Popconfirm
                title="还原至该条变更前的状态？"
                description="回滚操作本身也会写入审计流水，可再次还原。"
                okText="确认还原"
                cancelText="取消"
                onConfirm={() => void handleRestore(detail)}
              >
                <Button
                  size="small"
                  type="primary"
                  ghost
                  danger
                  icon={<RollbackOutlined />}
                  loading={restoring}
                >
                  还原至变更前状态
                </Button>
              </Popconfirm>
            )}
          </Space>
        }
        width={880}
        open={detail !== null}
        onClose={() => setDetail(null)}
      >
        {detail && (
          <Space direction="vertical" size={16} style={{ width: "100%" }}>
            <Card size="small" style={{ background: "#f8fafc" }}>
              <Space direction="vertical" size={4}>
                <Text strong>{normalizeLegacySummary(detail.summary)}</Text>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  时间：{detail.created_at.replace("T", " ").slice(0, 19)} ｜
                  管理员：{detail.actor} ｜ IP：{detail.ip_address || "—"} ｜
                  请求追踪 ID：{detail.request_id}
                </Text>
              </Space>
            </Card>

            <Row gutter={16}>
              <Col span={12}>
                <Text strong>变更前快照（before_json）</Text>
                <pre
                  style={{
                    background: "#0f172a",
                    color: "#e2e8f0",
                    borderRadius: 8,
                    padding: 14,
                    marginTop: 8,
                    maxHeight: 520,
                    overflow: "auto",
                    fontSize: 12,
                    lineHeight: 1.5,
                  }}
                >
                  {prettySnapshot(detail.before_json)}
                </pre>
              </Col>
              <Col span={12}>
                <Text strong>变更后快照（after_json）</Text>
                <pre
                  style={{
                    background: "#0f172a",
                    color: "#e2e8f0",
                    borderRadius: 8,
                    padding: 14,
                    marginTop: 8,
                    maxHeight: 520,
                    overflow: "auto",
                    fontSize: 12,
                    lineHeight: 1.5,
                  }}
                >
                  {prettySnapshot(detail.after_json)}
                </pre>
              </Col>
            </Row>
          </Space>
        )}
      </Drawer>
    </Space>
  );
}
