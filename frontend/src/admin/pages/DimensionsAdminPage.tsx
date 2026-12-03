/**
 * 维表配置页
 * Tabs 聚合 赛季管理 / 棋手目录 / 禁用阵营 / 选手映射 / 问数知识库 五个页签：
 * - 赛季：新增、编辑、设为当前（唯一默认赛季原子切换）、删除空赛季保护
 * - 棋手 / 阵营：新增、关键词搜索与状态筛选、行内 Switch 快速上下架、删除零引用保护
 * - 选手映射（二期）：全局曾用名字典 + 存量账本一键导入 + 历史战绩合并（含 Dry-Run 预检）
 * - 问数知识库（二期）：Meta / Qdrant / ES 三库健康概览与受保护的全量重建
 */
import {
  CheckOutlined,
  CloudUploadOutlined,
  DeleteOutlined,
  MergeOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
} from "@ant-design/icons";
import {
  App as AntdApp,
  AutoComplete,
  Button,
  Card,
  Col,
  DatePicker,
  Descriptions,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Row,
  Segmented,
  Space,
  Statistic,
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
  deletePlayerAlias,
  deleteSeason,
  fetchFactions,
  fetchKnowledgeStatus,
  fetchLords,
  fetchPlayerAliases,
  fetchPublicPlayerOptions,
  fetchSeasons,
  importPlayerAliasLedger,
  mergeExecute,
  mergePreview,
  rebuildKnowledge,
  setCurrentSeason,
  setFactionEnabled,
  setLordEnabled,
  updateSeason,
  upsertPlayerAlias,
} from "../adminApi";
import type {
  AdminFaction,
  AdminLord,
  AdminSeason,
  KnowledgeStatus,
  MergePreview,
  PlayerAlias,
} from "../types";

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
          { key: "aliases", label: "选手映射", children: <PlayerAliasTab /> },
          { key: "knowledge", label: "问数知识库", children: <KnowledgeTab /> },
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

// ==================== 选手映射页签（二期） ====================

function PlayerAliasTab() {
  const { message } = AntdApp.useApp();
  const [aliases, setAliases] = useState<PlayerAlias[]>([]);
  const [players, setPlayers] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [keyword, setKeyword] = useState("");
  const [form] = Form.useForm<{
    alias_name: string;
    canonical_name: string;
    note: string;
  }>();
  const [mergeOpen, setMergeOpen] = useState(false);
  const [mergeFrom, setMergeFrom] = useState("");
  const [mergeTo, setMergeTo] = useState("");
  const [preview, setPreview] = useState<MergePreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [merging, setMerging] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setAliases(await fetchPlayerAliases());
    } catch (error) {
      message.error(error instanceof Error ? error.message : "映射列表加载失败");
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => {
    void load();
    fetchPublicPlayerOptions()
      .then(setPlayers)
      .catch(() => undefined);
  }, [load]);

  const handleAdd = async (values: {
    alias_name: string;
    canonical_name: string;
    note: string;
  }) => {
    try {
      const result = await upsertPlayerAlias({
        alias_name: values.alias_name.trim(),
        canonical_name: values.canonical_name.trim(),
        note: values.note.trim(),
      });
      message.success(
        `已保存映射 ${values.alias_name} → ${values.canonical_name}` +
          (result.refreshed_staging
            ? `，联动刷新 ${result.refreshed_staging} 场待审核对局`
            : ""),
      );
      form.resetFields();
      void load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "保存失败");
    }
  };

  const handleImport = async () => {
    try {
      const result = await importPlayerAliasLedger();
      message.success(
        `账本导入完成：新增/覆盖 ${result.imported} 条，跳过 ${result.skipped} 条`,
      );
      void load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "导入失败");
    }
  };

  const handleDelete = async (alias: PlayerAlias) => {
    try {
      await deletePlayerAlias(alias.alias_name);
      message.success(`已删除映射 ${alias.alias_name}`);
      void load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "删除失败");
    }
  };

  /** 行内「编辑」：把该条映射回填到顶部表单（曾用名是主键不可改，改标准名/备注后保存即覆盖） */
  const handleEdit = (alias: PlayerAlias) => {
    form.setFieldsValue({
      alias_name: alias.alias_name,
      canonical_name: alias.canonical_name,
      note: alias.note,
    });
    message.info(`已载入映射 ${alias.alias_name}，修改后点击「保存映射」覆盖`);
  };

  const runPreview = async () => {
    if (!mergeFrom.trim() || !mergeTo.trim()) {
      message.warning("请先填写原昵称与目标标准名");
      return;
    }
    setPreviewing(true);
    try {
      const result = await mergePreview({
        from_name: mergeFrom.trim(),
        to_name: mergeTo.trim(),
      });
      setPreview(result);
    } catch (error) {
      message.error(error instanceof Error ? error.message : "预检失败");
    } finally {
      setPreviewing(false);
    }
  };

  const runMerge = async () => {
    setMerging(true);
    try {
      const result = await mergeExecute({
        from_name: mergeFrom.trim(),
        to_name: mergeTo.trim(),
      });
      message.success(
        `已合并 ${mergeFrom} → ${mergeTo}（${result.merged_rows} 个座位），`
          + "可在审计日志中一键还原",
      );
      setMergeOpen(false);
      setPreview(null);
      setMergeFrom("");
      setMergeTo("");
    } catch (error) {
      message.error(error instanceof Error ? error.message : "合并失败");
    } finally {
      setMerging(false);
    }
  };

  const filtered = useMemo(
    () =>
      aliases.filter(
        (row) =>
          !keyword.trim() ||
          row.alias_name.includes(keyword.trim()) ||
          row.canonical_name.includes(keyword.trim()),
      ),
    [aliases, keyword],
  );

  return (
    <Space direction="vertical" size={14} style={{ width: "100%" }}>
      <Row gutter={[12, 12]} align="middle">
        <Col flex="auto">
          <Text type="secondary">
            维护全局曾用名映射：新增 / 修改规则会实时联动刷新待审队列中命中的席位名；
            采集拷取本身不做自动归一，座位归属由审核台人工辨别。下方可对已入库
            历史战绩执行昵称合并（合并前强制预检，合并后可在审计日志一键还原）
          </Text>
        </Col>
        <Col>
          <Popconfirm
            title="导入本地存量账本 canonical-renames.json？"
            description="已存在的映射会被账本覆盖。"
            okText="确认导入"
            cancelText="取消"
            onConfirm={() => void handleImport()}
          >
            <Button icon={<CloudUploadOutlined />}>导入存量映射账本</Button>
          </Popconfirm>
        </Col>
        <Col>
          <Button
            type="primary"
            icon={<MergeOutlined />}
            onClick={() => setMergeOpen(true)}
          >
            合并历史选手昵称
          </Button>
        </Col>
      </Row>

      <Form
        form={form}
        layout="inline"
        onFinish={(values) => void handleAdd(values)}
        style={{ flexWrap: "wrap", rowGap: 8 }}
      >
        <Form.Item
          name="alias_name"
          rules={[{ required: true, message: "曾用名" }, { max: 50 }]}
        >
          <AutoComplete
            style={{ width: 200 }}
            placeholder="曾用名 / 小号"
            options={players.map((name) => ({ value: name }))}
            filterOption={(input, option) => (option?.value ?? "").includes(input)}
          />
        </Form.Item>
        <Text type="secondary">→</Text>
        <Form.Item
          name="canonical_name"
          rules={[{ required: true, message: "标准名" }, { max: 50 }]}
        >
          <AutoComplete
            style={{ width: 200 }}
            placeholder="标准选手名（须有出场记录）"
            options={players.map((name) => ({ value: name }))}
            filterOption={(input, option) => (option?.value ?? "").includes(input)}
          />
        </Form.Item>
        <Form.Item name="note" initialValue="">
          <Input style={{ width: 220 }} placeholder="备注（可空）" maxLength={255} />
        </Form.Item>
        <Form.Item>
          <Button type="primary" htmlType="submit" icon={<PlusOutlined />}>
            保存映射
          </Button>
        </Form.Item>
      </Form>

      <Input
        style={{ width: 240 }}
        allowClear
        prefix={<SearchOutlined style={{ color: "#94a3b8" }} />}
        placeholder="筛选曾用名 / 标准名"
        value={keyword}
        onChange={(event) => setKeyword(event.target.value)}
      />

      <Table<PlayerAlias>
        rowKey="alias_name"
        size="middle"
        loading={loading}
        dataSource={filtered}
        pagination={filtered.length > 20 ? { pageSize: 20 } : false}
        columns={[
          { title: "曾用名 / 小号", dataIndex: "alias_name", width: 220 },
          {
            title: "→",
            key: "arrow",
            width: 50,
            render: () => <Text type="secondary">→</Text>,
          },
          { title: "标准选手名", dataIndex: "canonical_name", width: 220 },
          { title: "备注", dataIndex: "note", ellipsis: true },
          {
            title: "更新时间",
            dataIndex: "updated_at",
            width: 165,
            render: (value: string) => value.replace("T", " ").slice(0, 19),
          },
          {
            title: "操作",
            key: "actions",
            width: 130,
            render: (_: unknown, record: PlayerAlias) => (
              <Space size={2}>
                <Button
                  type="link"
                  size="small"
                  onClick={() => handleEdit(record)}
                >
                  编辑
                </Button>
                <Popconfirm
                  title={`删除映射 ${record.alias_name}？`}
                  description="只影响后续拉取，已入库数据不变。"
                  okText="删除"
                  okButtonProps={{ danger: true }}
                  cancelText="取消"
                  onConfirm={() => void handleDelete(record)}
                >
                  <Button type="link" size="small" danger icon={<DeleteOutlined />}>
                    删除
                  </Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />

      <Modal
        title="合并历史选手昵称"
        open={mergeOpen}
        onCancel={() => {
          setMergeOpen(false);
          setPreview(null);
        }}
        footer={
          preview && !preview.has_conflict && preview.affected_count > 0
            ? [
                <Button
                  key="cancel"
                  onClick={() => {
                    setMergeOpen(false);
                    setPreview(null);
                  }}
                >
                  取消
                </Button>,
                <Popconfirm
                  key="merge"
                  title={`确认执行合并 ${mergeFrom} → ${mergeTo}？`}
                  description={`将改写 ${preview?.affected_count} 个座位记录。`}
                  okText="确认合并"
                  cancelText="再想想"
                  onConfirm={() => void runMerge()}
                >
                  <Button type="primary" loading={merging}>
                    执行合并
                  </Button>
                </Popconfirm>,
              ]
            : [
                <Button
                  key="close"
                  onClick={() => {
                    setMergeOpen(false);
                    setPreview(null);
                  }}
                >
                  关闭
                </Button>,
              ]
        }
      >
        <Space direction="vertical" size={12} style={{ width: "100%" }}>
          <Text type="secondary">
            把某个旧昵称的全部历史出场归并到标准名下（例如换小号前的战绩）。
            先预检（Dry-Run）确认影响范围，存在同场冲突时必须先去对局管理核实。
          </Text>
          <Space wrap>
            <AutoComplete
              style={{ width: 220 }}
              placeholder="原昵称（from）"
              value={mergeFrom}
              onChange={(value) => {
                setMergeFrom(value);
                setPreview(null);
              }}
              options={players.map((name) => ({ value: name }))}
              filterOption={(input, option) => (option?.value ?? "").includes(input)}
            />
            <Text type="secondary">→</Text>
            <AutoComplete
              style={{ width: 220 }}
              placeholder="目标标准名（to）"
              value={mergeTo}
              onChange={(value) => {
                setMergeTo(value);
                setPreview(null);
              }}
              options={players.map((name) => ({ value: name }))}
              filterOption={(input, option) => (option?.value ?? "").includes(input)}
            />
            <Button
              icon={<SearchOutlined />}
              loading={previewing}
              onClick={() => void runPreview()}
            >
              预检影响
            </Button>
          </Space>

          {preview && (
            <Card size="small" style={{ background: "#f8fafc" }}>
              {preview.has_conflict ? (
                <Space direction="vertical" size={6}>
                  <Text type="danger" strong>
                    检测到 {preview.conflict_matches.length} 场同场冲突，已阻止合并：
                  </Text>
                  {preview.conflict_matches.slice(0, 8).map((match) => (
                    <Tag key={match.match_id} color="red">
                      {match.match_id}（{match.match_date}）
                    </Tag>
                  ))}
                  <Text type="secondary">
                    这些场次两名同时在场（借号同局），请先在对局管理核实该场归属。
                  </Text>
                </Space>
              ) : preview.affected_count === 0 ? (
                <Text type="secondary">该昵称没有可合并的历史出场记录。</Text>
              ) : (
                <Space direction="vertical" size={6}>
                  <Text strong>
                    将合并 {preview.affected_count} 个座位，涉及场次：
                  </Text>
                  <Space wrap>
                    {preview.affected_matches
                      .slice(0, 12)
                      .map((match) => (
                        <Tag key={`${match.match_id}-${match.seat}`} color="blue">
                          {match.match_id}#{match.seat}
                        </Tag>
                      ))}
                    {preview.affected_count > 12 && (
                      <Text type="secondary">…等 {preview.affected_count} 个</Text>
                    )}
                  </Space>
                </Space>
              )}
            </Card>
          )}
        </Space>
      </Modal>
    </Space>
  );
}

// ==================== 问数知识库页签（二期） ====================

function KnowledgeTab() {
  const { message, modal } = AntdApp.useApp();
  const [status, setStatus] = useState<KnowledgeStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [rebuilding, setRebuilding] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setStatus(await fetchKnowledgeStatus());
    } catch (error) {
      message.error(error instanceof Error ? error.message : "状态加载失败");
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleRebuild = async () => {
    setRebuilding(true);
    try {
      await rebuildKnowledge();
      message.success("全量重建已开始，稍后刷新查看结果");
      // 重建在后台执行，隔几秒轮询一次状态
      setTimeout(() => void load(), 4000);
    } catch (error) {
      message.error(error instanceof Error ? error.message : "触发失败");
    } finally {
      setRebuilding(false);
    }
  };

  const fmtTime = (value: number | null) =>
    value ? new Date(value * 1000).toLocaleString("zh-CN") : "—";

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Row gutter={[12, 12]} align="middle">
        <Col flex="auto">
          <Text type="secondary">
            AI 问数依赖的三处知识库存储的当前规模与健康状态。维表结构或指标口径
            变更后需全量重建（重建期间问数召回短暂不完整）。
          </Text>
        </Col>
        <Col>
          <Button
            icon={<ReloadOutlined />}
            loading={loading}
            onClick={() => void load()}
          >
            刷新状态
          </Button>
        </Col>
        <Col>
          <Button
            type="primary"
            danger
            icon={<CloudUploadOutlined />}
            loading={rebuilding || (status?.rebuild.running ?? false)}
            disabled={status?.rebuild.running ?? false}
            onClick={() =>
              modal.confirm({
                title: "确认全量重建问数知识库？",
                content:
                  "会清空并重建 Meta 元数据、Qdrant 向量与 ES 值域索引，" +
                  "期间 AI 问数召回短暂不完整，通常需要数秒到数十秒。",
                okText: "确认重建",
                okButtonProps: { danger: true },
                cancelText: "取消",
                onOk: () => void handleRebuild(),
              })
            }
          >
            全量同步元数据知识库
          </Button>
        </Col>
      </Row>

      {status && (
        <>
          <Row gutter={16}>
            <Col span={8}>
              <Card size="small">
                <Statistic
                  title={
                    <Space size={6}>
                      Meta MySQL
                      <Tag color={status.meta_mysql.ok ? "green" : "red"}>
                        {status.meta_mysql.ok ? "正常" : "不可达"}
                      </Tag>
                    </Space>
                  }
                  value={status.meta_mysql.tables}
                  suffix="张表"
                />
                <Text type="secondary" style={{ fontSize: 12 }}>
                  {status.meta_mysql.columns} 个字段 ｜{" "}
                  {status.meta_mysql.metrics} 个指标
                </Text>
              </Card>
            </Col>
            <Col span={8}>
              <Card size="small">
                <Statistic
                  title={
                    <Space size={6}>
                      Qdrant 向量库
                      <Tag color={status.qdrant.ok ? "green" : "red"}>
                        {status.qdrant.ok ? "正常" : "不可达"}
                      </Tag>
                    </Space>
                  }
                  value={status.qdrant.column_points ?? "—"}
                  suffix="个字段向量"
                />
                <Text type="secondary" style={{ fontSize: 12 }}>
                  {status.qdrant.metric_points ?? "—"} 个指标向量
                </Text>
              </Card>
            </Col>
            <Col span={8}>
              <Card size="small">
                <Statistic
                  title={
                    <Space size={6}>
                      Elasticsearch 值域
                      <Tag color={status.elasticsearch.ok ? "green" : "red"}>
                        {status.elasticsearch.ok ? "正常" : "不可达"}
                      </Tag>
                    </Space>
                  }
                  value={status.elasticsearch.value_documents ?? "—"}
                  suffix="条取值词条"
                />
              </Card>
            </Col>
          </Row>

          {status.metric_catalog.length > 0 && (
            <Card size="small" title="核心指标口径（meta_config.yaml 只读浏览）">
              <Table
                size="small"
                rowKey="name"
                pagination={false}
                dataSource={status.metric_catalog}
                columns={[
                  { title: "指标", dataIndex: "name", width: 110 },
                  { title: "口径说明", dataIndex: "description", ellipsis: true },
                  {
                    title: "问法别名",
                    dataIndex: "alias",
                    width: 320,
                    render: (aliases: string[]) => (
                      <Space size={4} wrap>
                        {aliases.map((alias) => (
                          <Tag key={alias} style={{ marginInlineEnd: 0 }}>
                            {alias}
                          </Tag>
                        ))}
                      </Space>
                    ),
                  },
                ]}
              />
            </Card>
          )}

          <Card size="small" title="最近一次全量重建">
            <Descriptions
              size="small"
              column={2}
              items={[
                {
                  key: "running",
                  label: "状态",
                  children: status.rebuild.running ? (
                    <Tag color="processing">执行中</Tag>
                  ) : status.rebuild.last_error ? (
                    <Tag color="red">失败</Tag>
                  ) : status.rebuild.last_finished_at ? (
                    <Tag color="green">已完成</Tag>
                  ) : (
                    <Tag>从未执行</Tag>
                  ),
                },
                {
                  key: "by",
                  label: "触发人",
                  children: status.rebuild.last_triggered_by || "—",
                },
                {
                  key: "start",
                  label: "开始时间",
                  children: fmtTime(status.rebuild.last_started_at),
                },
                {
                  key: "duration",
                  label: "耗时",
                  children: status.rebuild.last_duration_seconds
                    ? `${status.rebuild.last_duration_seconds}s`
                    : "—",
                },
                ...(status.rebuild.last_error
                  ? [
                      {
                        key: "error",
                        label: "失败原因",
                        children: (
                          <Text type="danger" style={{ fontSize: 12 }}>
                            {status.rebuild.last_error}
                          </Text>
                        ),
                      },
                    ]
                  : []),
              ]}
            />
          </Card>
        </>
      )}
    </Space>
  );
}
