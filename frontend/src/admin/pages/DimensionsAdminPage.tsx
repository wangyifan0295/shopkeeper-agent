/**
 * 维表配置页
 * Tabs 聚合 赛季管理 / 棋手目录 / 禁用阵营 三个页签：
 * - 赛季：新增、编辑、设为当前（唯一默认赛季原子切换）、删除空赛季保护
 * - 棋手 / 阵营：新增、关键词搜索与状态筛选、行内 Switch 快速上下架、删除零引用保护
 */
import {
  CheckOutlined,
  PlusOutlined,
  SearchOutlined,
} from "@ant-design/icons";
import {
  App as AntdApp,
  Button,
  Card,
  DatePicker,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Segmented,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
} from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  createFaction,
  createLord,
  createSeason,
  deleteFaction,
  deleteLord,
  deleteSeason,
  fetchFactions,
  fetchLords,
  fetchSeasons,
  setCurrentSeason,
  setFactionEnabled,
  setLordEnabled,
  updateSeason,
} from "../adminApi";
import type { AdminFaction, AdminLord, AdminSeason } from "../types";

const { Text } = Typography;

type SeasonFormValues = {
  season_code: string;
  season_name: string;
  start_time: Dayjs;
  end_time?: Dayjs | null;
  sort_order: number;
};

/** ISO 时间串显示为本地可读格式 */
function fmtTime(value: string | null): string {
  if (!value) return "未封顶";
  return value.replace("T", " ").slice(0, 16);
}

export function DimensionsAdminPage() {
  return (
    <Card styles={{ body: { padding: "8px 20px 20px" } }}>
      <Tabs
        defaultActiveKey="seasons"
        items={[
          { key: "seasons", label: "赛季管理", children: <SeasonsTab /> },
          { key: "lords", label: "棋手目录", children: <LordsTab /> },
          { key: "factions", label: "禁用阵营", children: <FactionsTab /> },
        ]}
      />
    </Card>
  );
}

// ==================== 赛季页签 ====================

function SeasonsTab() {
  const { message } = AntdApp.useApp();
  const [form] = Form.useForm<SeasonFormValues>();
  const [seasons, setSeasons] = useState<AdminSeason[]>([]);
  const [loading, setLoading] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<AdminSeason | null>(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setSeasons(await fetchSeasons());
    } catch (error) {
      message.error(
        error instanceof Error ? error.message : "赛季列表加载失败",
      );
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => {
    void load();
  }, [load]);

  const openCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({ sort_order: seasons.length + 1 });
    setModalOpen(true);
  };

  const openEdit = (season: AdminSeason) => {
    setEditing(season);
    form.setFieldsValue({
      season_code: season.season_code,
      season_name: season.season_name,
      start_time: dayjs(season.start_time),
      end_time: season.end_time ? dayjs(season.end_time) : undefined,
      sort_order: season.sort_order,
    });
    setModalOpen(true);
  };

  const handleSave = async (values: SeasonFormValues) => {
    setSaving(true);
    try {
      const payload = {
        season_name: values.season_name,
        start_time: values.start_time.format("YYYY-MM-DDTHH:mm:ss"),
        end_time: values.end_time
          ? values.end_time.format("YYYY-MM-DDTHH:mm:ss")
          : null,
        sort_order: values.sort_order,
      };
      if (editing) {
        await updateSeason(editing.season_code, payload);
        message.success(`赛季 ${editing.season_code} 已更新`);
      } else {
        await createSeason({
          ...payload,
          season_code: values.season_code.trim().toUpperCase(),
        });
        message.success(`赛季 ${values.season_code.trim().toUpperCase()} 已创建`);
      }
      setModalOpen(false);
      void load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "保存失败");
    } finally {
      setSaving(false);
    }
  };

  const handleSetCurrent = async (season: AdminSeason) => {
    try {
      await setCurrentSeason(season.season_code);
      message.success(
        `已将 ${season.season_code} 设为默认当前赛季，预测缓存已刷新`,
      );
      void load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "切换失败");
    }
  };

  const handleDelete = async (season: AdminSeason) => {
    try {
      await deleteSeason(season.season_code);
      message.success(`已删除空赛季 ${season.season_code}`);
      void load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "删除失败");
    }
  };

  return (
    <Space direction="vertical" size={14} style={{ width: "100%" }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 12,
        }}
      >
        <Text type="secondary">
          共 {seasons.length} 个赛季；标记为「当前」的赛季将作为前台工作台与预测引擎的默认口径
        </Text>
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
          新增赛季
        </Button>
      </div>

      <Table<AdminSeason>
        rowKey="season_code"
        size="middle"
        loading={loading}
        dataSource={seasons}
        pagination={false}
        columns={[
          {
            title: "赛季编码",
            dataIndex: "season_code",
            width: 120,
            render: (code: string, record) => (
              <Space size={6}>
                <Text strong>{code}</Text>
                {record.is_current === 1 && <Tag color="green">当前默认</Tag>}
              </Space>
            ),
          },
          { title: "赛季名称", dataIndex: "season_name", width: 160 },
          {
            title: "开始时间",
            dataIndex: "start_time",
            width: 165,
            render: (value: string | null) => fmtTime(value),
          },
          {
            title: "结束时间",
            dataIndex: "end_time",
            width: 165,
            render: (value: string | null) =>
              value ? (
                fmtTime(value)
              ) : (
                <Tag color="processing">进行中 / 未封顶</Tag>
              ),
          },
          { title: "排序权重", dataIndex: "sort_order", width: 95 },
          {
            title: "已录对局数",
            dataIndex: "match_count",
            width: 110,
            render: (count: number) => `${count} 场`,
          },
          {
            title: "操作",
            key: "actions",
            render: (_: unknown, record: AdminSeason) => (
              <Space size={4}>
                {record.is_current !== 1 && (
                  <Popconfirm
                    title={`将 ${record.season_code} 设为默认当前赛季？`}
                    description="前台缺省口径与预测默认赛季会立即切换。"
                    okText="确认切换"
                    cancelText="取消"
                    onConfirm={() => void handleSetCurrent(record)}
                  >
                    <Button type="link" size="small" icon={<CheckOutlined />}>
                      设为当前
                    </Button>
                  </Popconfirm>
                )}
                <Button
                  type="link"
                  size="small"
                  onClick={() => openEdit(record)}
                >
                  编辑
                </Button>
                {record.is_current !== 1 && record.match_count === 0 && (
                  <Popconfirm
                    title={`删除空赛季 ${record.season_code}？`}
                    okText="确认删除"
                    okButtonProps={{ danger: true }}
                    cancelText="取消"
                    onConfirm={() => void handleDelete(record)}
                  >
                    <Button type="link" size="small" danger>
                      删除
                    </Button>
                  </Popconfirm>
                )}
              </Space>
            ),
          },
        ]}
      />

      <Modal
        title={editing ? `编辑赛季 · ${editing.season_code}` : "新增赛季"}
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={() => void form.submit()}
        confirmLoading={saving}
        okText="保存"
        cancelText="取消"
        destroyOnHidden
      >
        <Form<SeasonFormValues>
          form={form}
          layout="vertical"
          onFinish={(v) => void handleSave(v)}
        >
          <Form.Item
            name="season_code"
            label="赛季编码（大写字母 / 数字，如 S3）"
            rules={[
              { required: true, message: "请输入赛季编码" },
              {
                pattern: /^[A-Za-z0-9_-]{1,16}$/,
                message: "仅限字母、数字、下划线与中划线",
              },
            ]}
          >
            <Input
              maxLength={16}
              disabled={editing !== null}
              placeholder="如 S3"
            />
          </Form.Item>
          <Form.Item
            name="season_name"
            label="赛季名称"
            rules={[{ required: true, message: "请输入赛季名称" }]}
          >
            <Input maxLength={50} placeholder="如 S3 赛季" />
          </Form.Item>
          <Space size={16} style={{ display: "flex" }} align="start">
            <Form.Item
              name="start_time"
              label="开始时间"
              rules={[{ required: true, message: "请选择开始时间" }]}
            >
              <DatePicker showTime style={{ width: 220 }} />
            </Form.Item>
            <Form.Item name="end_time" label="结束时间（留空表示进行中）">
              <DatePicker showTime style={{ width: 220 }} />
            </Form.Item>
          </Space>
          <Form.Item
            name="sort_order"
            label="排序权重（越小越靠前）"
            rules={[{ required: true, message: "请输入排序权重" }]}
          >
            <InputNumber min={0} max={99999} style={{ width: 160 }} />
          </Form.Item>
        </Form>
      </Modal>
    </Space>
  );
}

// ==================== 棋手 / 阵营页签（结构一致，抽公共组件） ====================

type DictRow = {
  name: string;
  enabled: number;
  refLabel: string;
  refCount: number;
};

type StatusFilter = "all" | "enabled" | "disabled";

function useDimensionDict(
  loader: () => Promise<(AdminLord | AdminFaction)[]>,
  deleter: (name: string) => Promise<void>,
  toggler: (name: string, enabled: boolean) => Promise<unknown>,
  creator: (name: string) => Promise<unknown>,
  dictLabel: string,
) {
  const { message } = AntdApp.useApp();
  const [rows, setRows] = useState<DictRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [newName, setNewName] = useState("");
  const [creating, setCreating] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await loader();
      setRows(
        data.map((row) =>
          "lord_name" in row
            ? {
                name: row.lord_name,
                enabled: row.is_enabled,
                refLabel: "历史登场",
                refCount: row.match_count,
              }
            : {
                name: row.faction_name,
                enabled: row.is_enabled,
                refLabel: "历史被禁",
                refCount: row.ban_count,
              },
        ),
      );
    } catch (error) {
      message.error(error instanceof Error ? error.message : "列表加载失败");
    } finally {
      setLoading(false);
    }
  }, [loader, message]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCreate = async () => {
    const name = newName.trim();
    if (!name) {
      message.warning(`请先输入要新增的${dictLabel}名称`);
      return;
    }
    setCreating(true);
    try {
      await creator(name);
      message.success(`已新增${dictLabel}「${name}」，AI 问数已同步可检索`);
      setNewName("");
      void load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "新增失败");
    } finally {
      setCreating(false);
    }
  };

  const handleToggle = async (row: DictRow, enabled: boolean) => {
    try {
      await toggler(row.name, enabled);
      message.success(
        `${dictLabel}「${row.name}」已${enabled ? "上架" : "下架"}`,
      );
      void load();
      return true;
    } catch (error) {
      message.error(error instanceof Error ? error.message : "操作失败");
      void load();
      return false;
    }
  };

  const handleDelete = async (row: DictRow) => {
    try {
      await deleter(row.name);
      message.success(`已删除${dictLabel}「${row.name}」`);
      void load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "删除失败");
    }
  };

  return {
    rows,
    loading,
    creating,
    newName,
    setNewName,
    handleCreate,
    handleToggle,
    handleDelete,
  };
}

function DictTable({
  dictLabel,
  addPlaceholder,
  dict,
}: {
  dictLabel: string;
  addPlaceholder: string;
  dict: ReturnType<typeof useDimensionDict>;
}) {
  const [keyword, setKeyword] = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");

  const enabledCount = useMemo(
    () => dict.rows.filter((r) => r.enabled === 1).length,
    [dict.rows],
  );
  const disabledCount = dict.rows.length - enabledCount;

  const filteredRows = useMemo(() => {
    return dict.rows.filter((row) => {
      if (statusFilter === "enabled" && row.enabled !== 1) return false;
      if (statusFilter === "disabled" && row.enabled !== 0) return false;
      if (keyword.trim() && !row.name.includes(keyword.trim())) return false;
      return true;
    });
  }, [dict.rows, statusFilter, keyword]);

  return (
    <Space direction="vertical" size={14} style={{ width: "100%" }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 12,
        }}
      >
        <Space wrap size={12}>
          <Space.Compact style={{ width: 280 }}>
            <Input
              placeholder={addPlaceholder}
              value={dict.newName}
              maxLength={20}
              onChange={(event) => dict.setNewName(event.target.value)}
              onPressEnter={() => void dict.handleCreate()}
            />
            <Button
              type="primary"
              icon={<PlusOutlined />}
              loading={dict.creating}
              onClick={() => void dict.handleCreate()}
            >
              新增{dictLabel}
            </Button>
          </Space.Compact>

          <Input
            style={{ width: 190 }}
            allowClear
            prefix={<SearchOutlined style={{ color: "#94a3b8" }} />}
            placeholder={`筛选${dictLabel}名称`}
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
          />

          <Segmented<StatusFilter>
            value={statusFilter}
            onChange={setStatusFilter}
            options={[
              { label: `全部 (${dict.rows.length})`, value: "all" },
              { label: `已上架 (${enabledCount})`, value: "enabled" },
              { label: `已下架 (${disabledCount})`, value: "disabled" },
            ]}
          />
        </Space>

        <Text type="secondary" style={{ fontSize: 13 }}>
          有历史对局引用的{dictLabel}仅支持下架，禁止物理删除以保障战绩统计完整
        </Text>
      </div>

      <Table<DictRow>
        rowKey="name"
        size="middle"
        loading={dict.loading}
        dataSource={filteredRows}
        pagination={false}
        columns={[
          {
            title: `${dictLabel}名称`,
            dataIndex: "name",
            width: 180,
            render: (name: string, record: DictRow) => (
              <Space size={6}>
                <Text strong={record.enabled === 1} delete={record.enabled === 0}>
                  {name}
                </Text>
                {record.enabled === 0 && <Tag>已下架</Tag>}
              </Space>
            ),
          },
          {
            title: "当前状态",
            dataIndex: "enabled",
            width: 110,
            render: (enabled: number, record: DictRow) => (
              <Switch
                size="small"
                checked={enabled === 1}
                onChange={(checked) => void dict.handleToggle(record, checked)}
              />
            ),
          },
          {
            title: "历史引用场次",
            dataIndex: "refCount",
            width: 160,
            sorter: (a: DictRow, b: DictRow) => a.refCount - b.refCount,
            render: (_: unknown, record: DictRow) => (
              <Text type={record.refCount > 0 ? undefined : "secondary"}>
                {record.refLabel} {record.refCount} 场
              </Text>
            ),
          },
          {
            title: "操作",
            key: "actions",
            render: (_: unknown, record: DictRow) =>
              record.refCount === 0 ? (
                <Popconfirm
                  title={`确认删除${dictLabel}「${record.name}」？`}
                  okText="确认删除"
                  okButtonProps={{ danger: true }}
                  cancelText="取消"
                  onConfirm={() => void dict.handleDelete(record)}
                >
                  <Button type="link" size="small" danger>
                    删除
                  </Button>
                </Popconfirm>
              ) : (
                <Text type="secondary" style={{ fontSize: 12 }}>
                  已有对局引用（仅可下架）
                </Text>
              ),
          },
        ]}
      />
    </Space>
  );
}

function LordsTab() {
  const dict = useDimensionDict(
    fetchLords,
    deleteLord,
    (name, enabled) => setLordEnabled(name, enabled),
    createLord,
    "棋手",
  );
  return (
    <DictTable dictLabel="棋手" addPlaceholder="输入新棋手名称" dict={dict} />
  );
}

function FactionsTab() {
  const dict = useDimensionDict(
    fetchFactions,
    deleteFaction,
    (name, enabled) => setFactionEnabled(name, enabled),
    createFaction,
    "阵营",
  );
  return (
    <DictTable dictLabel="阵营" addPlaceholder="输入新阵营名称" dict={dict} />
  );
}
