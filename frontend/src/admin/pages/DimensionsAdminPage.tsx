/**
 * 维表配置页
 * Tabs 聚合 赛季管理 / 主公目录 / 禁用阵营 三个页签：
 * - 赛季：新增、编辑、设为当前（唯一默认赛季原子切换）、删除空赛季保护
 * - 主公 / 阵营：新增、行内 Switch 快速上下架、删除零引用保护
 */
import { CheckOutlined, PlusOutlined } from "@ant-design/icons";
import {
  App as AntdApp,
  Button,
  DatePicker,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  Typography,
} from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { useCallback, useEffect, useState } from "react";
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
    <Tabs
      defaultActiveKey="seasons"
      items={[
        { key: "seasons", label: "赛季管理", children: <SeasonsTab /> },
        { key: "lords", label: "主公目录", children: <LordsTab /> },
        { key: "factions", label: "禁用阵营", children: <FactionsTab /> },
      ]}
    />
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
      message.error(error instanceof Error ? error.message : "赛季列表加载失败");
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
        message.success(`赛季 ${values.season_code} 已创建`);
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
      message.success(`已将 ${season.season_code} 设为默认当前赛季，预测缓存已刷新`);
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
    <Space direction="vertical" size={12} style={{ width: "100%" }}>
      <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
        新增赛季
      </Button>
      <Table<AdminSeason>
        rowKey="season_code"
        size="middle"
        loading={loading}
        dataSource={seasons}
        pagination={false}
        columns={[
          {
            title: "编码",
            dataIndex: "season_code",
            width: 90,
            render: (code: string, record) => (
              <Space size={4}>
                <Text strong>{code}</Text>
                {record.is_current === 1 && <Tag color="green">当前</Tag>}
              </Space>
            ),
          },
          { title: "名称", dataIndex: "season_name", width: 160 },
          {
            title: "开始时间",
            dataIndex: "start_time",
            width: 150,
            render: (value: string | null) => fmtTime(value),
          },
          {
            title: "结束时间",
            dataIndex: "end_time",
            width: 150,
            render: (value: string | null) =>
              value ? fmtTime(value) : <Text type="secondary">未封顶</Text>,
          },
          { title: "排序", dataIndex: "sort_order", width: 70 },
          { title: "对局数", dataIndex: "match_count", width: 90 },
          {
            title: "操作",
            key: "actions",
            render: (_: unknown, record: AdminSeason) => (
              <Space size={4}>
                {record.is_current !== 1 && (
                  <Popconfirm
                    title={`将 ${record.season_code} 设为默认当前赛季？`}
                    description="前台缺省口径与预测默认赛季会立即切换。"
                    okText="切换"
                    cancelText="取消"
                    onConfirm={() => void handleSetCurrent(record)}
                  >
                    <Button type="link" size="small" icon={<CheckOutlined />}>
                      设为当前
                    </Button>
                  </Popconfirm>
                )}
                <Button type="link" size="small" onClick={() => openEdit(record)}>
                  编辑
                </Button>
                {record.is_current !== 1 && record.match_count === 0 && (
                  <Popconfirm
                    title={`删除赛季 ${record.season_code}？`}
                    okText="删除"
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
        title={editing ? `编辑赛季 ${editing.season_code}` : "新增赛季"}
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={() => void form.submit()}
        confirmLoading={saving}
        okText="保存"
        cancelText="取消"
        destroyOnHidden
      >
        <Form<SeasonFormValues> form={form} layout="vertical" onFinish={(v) => void handleSave(v)}>
          <Form.Item
            name="season_code"
            label="赛季编码（大写字母 / 数字，如 S3）"
            rules={[
              { required: true, message: "请输入编码" },
              {
                pattern: /^[A-Z0-9_-]{1,16}$/,
                message: "仅限大写字母、数字、下划线与中划线",
              },
            ]}
          >
            <Input maxLength={16} disabled={editing !== null} placeholder="S3" />
          </Form.Item>
          <Form.Item
            name="season_name"
            label="赛季名称"
            rules={[{ required: true, message: "请输入名称" }]}
          >
            <Input maxLength={50} placeholder="S3 赛季" />
          </Form.Item>
          <Space size={16} style={{ display: "flex" }} align="start">
            <Form.Item
              name="start_time"
              label="开始时间"
              rules={[{ required: true, message: "请选择开始时间" }]}
            >
              <DatePicker showTime style={{ width: 220 }} />
            </Form.Item>
            <Form.Item name="end_time" label="结束时间（可空=进行中）">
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

// ==================== 主公 / 阵营页签（结构一致，抽公共组件） ====================

type DictRow = {
  name: string;
  enabled: number;
  refLabel: string;
  refCount: number;
};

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
    if (!name) return;
    try {
      await creator(name);
      message.success(`已新增${dictLabel} ${name}，AI 问数已可检索`);
      setNewName("");
      void load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "新增失败");
    }
  };

  const handleToggle = async (row: DictRow, enabled: boolean) => {
    try {
      await toggler(row.name, enabled);
      message.success(`${row.name} 已${enabled ? "上架" : "下架"}`);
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
      message.success(`已删除${dictLabel} ${row.name}`);
      void load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "删除失败");
    }
  };

  return { rows, loading, newName, setNewName, handleCreate, handleToggle, handleDelete };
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
  return (
    <Space direction="vertical" size={12} style={{ width: "100%" }}>
      <Space.Compact style={{ width: 320 }}>
        <Input
          placeholder={addPlaceholder}
          value={dict.newName}
          maxLength={20}
          onChange={(event) => dict.setNewName(event.target.value)}
          onPressEnter={() => void dict.handleCreate()}
        />
        <Button type="primary" icon={<PlusOutlined />} onClick={() => void dict.handleCreate()}>
          新增
        </Button>
      </Space.Compact>
      <Table<DictRow>
        rowKey="name"
        size="middle"
        loading={dict.loading}
        dataSource={dict.rows}
        pagination={false}
        columns={[
          { title: dictLabel, dataIndex: "name", width: 160 },
          {
            title: "启用状态",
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
            title: "引用场次",
            key: "ref",
            width: 140,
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
                  title={`删除${dictLabel} ${record.name}？`}
                  okText="删除"
                  okButtonProps={{ danger: true }}
                  cancelText="取消"
                  onConfirm={() => void dict.handleDelete(record)}
                >
                  <Button type="link" size="small" danger>
                    删除
                  </Button>
                </Popconfirm>
              ) : (
                <Text type="secondary">有历史引用不可删</Text>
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
    "主公",
  );
  return (
    <DictTable dictLabel="主公" addPlaceholder="新主公名称" dict={dict} />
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
    <DictTable dictLabel="阵营" addPlaceholder="新阵营名称" dict={dict} />
  );
}
