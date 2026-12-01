/**
 * 审计日志页
 * 分页展示全部管理操作流水：时间、动作、摘要、目标对象、操作者、IP 与 request_id。
 * 点击「详情」弹出抽屉并排对比 before_json / after_json 完整快照，
 * 误删或误改的数据可据此核查还原。
 */
import { FileSearchOutlined } from "@ant-design/icons";
import {
  App as AntdApp,
  Button,
  Col,
  Drawer,
  Input,
  Row,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import { useCallback, useEffect, useState } from "react";
import { fetchAuditActions, fetchAuditLogs } from "../adminApi";
import type { AdminAuditLog } from "../types";

const { Text } = Typography;

/** 动作编码 -> 展示配色 */
const ACTION_COLORS: Record<string, string> = {
  "auth.login": "green",
  "auth.login_failed": "orange",
  "auth.logout": "default",
  "season.create": "blue",
  "season.update": "geekblue",
  "season.set_current": "purple",
  "season.delete": "red",
  "lord.create": "blue",
  "lord.enable": "green",
  "lord.disable": "orange",
  "lord.delete": "red",
  "faction.create": "blue",
  "faction.enable": "green",
  "faction.disable": "orange",
  "faction.delete": "red",
  "match.create": "blue",
  "match.update": "geekblue",
  "match.delete": "red",
  "cache.refresh": "purple",
};

const TARGET_TYPES = ["auth", "season", "lord", "faction", "match", "cache"];

/** JSON 快照安全格式化：解析失败原样展示 */
function prettySnapshot(raw: string | null): string {
  if (!raw) return "—";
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
  const [filterAction, setFilterAction] = useState<string | undefined>(undefined);
  const [filterTarget, setFilterTarget] = useState<string | undefined>(undefined);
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
      message.error(error instanceof Error ? error.message : "审计流水加载失败");
    } finally {
      setLoading(false);
    }
  }, [filterAction, filterTarget, keyword, page, pageSize, message]);

  useEffect(() => {
    void load();
  }, [load]);

  // 动作清单只拉一次
  useEffect(() => {
    fetchAuditActions()
      .then(setActions)
      .catch(() => undefined);
  }, []);

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space wrap>
        <Select
          style={{ width: 200 }}
          placeholder="全部动作"
          allowClear
          showSearch
          value={filterAction}
          onChange={(value) => {
            setFilterAction(value);
            setPage(1);
          }}
          options={actions.map((action) => ({ value: action, label: action }))}
        />
        <Select
          style={{ width: 150 }}
          placeholder="全部对象类型"
          allowClear
          value={filterTarget}
          onChange={(value) => {
            setFilterTarget(value);
            setPage(1);
          }}
          options={TARGET_TYPES.map((type) => ({ value: type, label: type }))}
        />
        <Input.Search
          style={{ width: 260 }}
          placeholder="搜索摘要 / 目标关键词"
          allowClear
          onSearch={(value) => {
            setKeyword(value.trim());
            setPage(1);
          }}
        />
      </Space>

      <Table<AdminAuditLog>
        rowKey="id"
        size="middle"
        loading={loading}
        dataSource={rows}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          showTotal: (t) => `共 ${t} 条`,
          onChange: (nextPage, nextSize) => {
            setPage(nextPage);
            setPageSize(nextSize);
          },
        }}
        columns={[
          {
            title: "时间",
            dataIndex: "created_at",
            width: 170,
            render: (value: string) => value.replace("T", " ").slice(0, 19),
          },
          {
            title: "动作",
            dataIndex: "action",
            width: 170,
            render: (action: string) => (
              <Tag color={ACTION_COLORS[action] ?? "default"}>{action}</Tag>
            ),
          },
          { title: "操作摘要", dataIndex: "summary", ellipsis: true },
          {
            title: "目标对象",
            key: "target",
            width: 150,
            render: (_: unknown, record: AdminAuditLog) => (
              <Text>
                {record.target_type}
                {record.target_id ? ` · ${record.target_id}` : ""}
              </Text>
            ),
          },
          { title: "操作者", dataIndex: "actor", width: 100 },
          { title: "IP", dataIndex: "ip_address", width: 120 },
          {
            title: "操作",
            key: "actions",
            width: 90,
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

      <Drawer
        title={detail ? `审计详情 #${detail.id} · ${detail.action}` : "审计详情"}
        width={860}
        open={detail !== null}
        onClose={() => setDetail(null)}
      >
        {detail && (
          <Space direction="vertical" size={16} style={{ width: "100%" }}>
            <Text type="secondary">
              request_id：{detail.request_id} ｜ 操作者：{detail.actor} ｜ IP：
              {detail.ip_address}
            </Text>
            <Text>{detail.summary}</Text>
            <Row gutter={16}>
              <Col span={12}>
                <Text strong>变更前快照</Text>
                <pre
                  style={{
                    background: "#fafafa",
                    border: "1px solid #f0f0f0",
                    borderRadius: 6,
                    padding: 12,
                    maxHeight: 480,
                    overflow: "auto",
                    fontSize: 12,
                  }}
                >
                  {prettySnapshot(detail.before_json)}
                </pre>
              </Col>
              <Col span={12}>
                <Text strong>变更后快照</Text>
                <pre
                  style={{
                    background: "#fafafa",
                    border: "1px solid #f0f0f0",
                    borderRadius: 6,
                    padding: 12,
                    maxHeight: 480,
                    overflow: "auto",
                    fontSize: 12,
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
