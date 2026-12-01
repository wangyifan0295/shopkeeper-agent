/**
 * 对局管理页（管理台默认首页）
 * - 顶部筛选卡片：赛季 / 日期范围 / 禁用阵营 / 选手棋手搜索 / 一键重置 + 新增对局 + 刷新缓存
 * - 主体分页表格：对局编号、赛季、日期整点、禁用阵营、1~6 名战果徽章（直接显示选手与棋手）、编辑与删除
 * - 宽抽屉表单：日期 / 整点（自动联动生成标准编号）/ 赛季 / 禁用阵营 + 固定 6 行席位
 *   （选手 AutoComplete 历史补全与同场去重校验、棋手下拉、名次 1~6 实时去重校验）
 */
import {
  ClearOutlined,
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
  Drawer,
  Form,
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
import dayjs, { type Dayjs } from "dayjs";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ApiError,
  createMatch,
  deleteMatch,
  fetchFactions,
  fetchLords,
  fetchMatch,
  fetchMatches,
  fetchPublicPlayerOptions,
  fetchPublicSeasons,
  refreshSystemCache,
  updateMatch,
} from "../adminApi";
import type { AdminFaction, AdminLord, AdminMatch, AdminSeat } from "../types";

const { Text } = Typography;

type MatchFormValues = {
  match_id: string;
  season: string;
  match_date: Dayjs;
  slot_hour: number;
  banned_faction?: string;
  seats: { player_name: string; lord_name: string; final_place: number }[];
};

const STANDARD_ID_RE = /^\d{4}-\d{2}-\d{2}T\d{1,2}-万象大赛$/;

/** 标准 match_id 生成：如 2026-12-01T20-万象大赛 */
function buildStandardMatchId(
  date: Dayjs | null | undefined,
  hour: number | null | undefined,
): string {
  if (!date || hour === null || hour === undefined) return "";
  return `${date.format("YYYY-MM-DD")}T${hour}-万象大赛`;
}

export function MatchesAdminPage() {
  const { message, modal } = AntdApp.useApp();
  const [form] = Form.useForm<MatchFormValues>();

  // 字典数据：赛季（公开目录）、阵营/棋手（管理端维表）、历史选手（公开选人字典）
  const [seasons, setSeasons] = useState<
    { code: string; name: string; is_current: boolean }[]
  >([]);
  const [factions, setFactions] = useState<AdminFaction[]>([]);
  const [lords, setLords] = useState<AdminLord[]>([]);
  const [players, setPlayers] = useState<string[]>([]);

  // 筛选与分页状态
  const [filterSeason, setFilterSeason] = useState<string | undefined>(
    undefined,
  );
  const [filterRange, setFilterRange] = useState<
    [Dayjs | null, Dayjs | null] | null
  >(null);
  const [filterFaction, setFilterFaction] = useState<string | undefined>(
    undefined,
  );
  const [searchInput, setSearchInput] = useState("");
  const [filterSearch, setFilterSearch] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(8);
  const [total, setTotal] = useState(0);
  const [rows, setRows] = useState<AdminMatch[]>([]);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  // 抽屉状态：editing 非空表示编辑既有对局
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editing, setEditing] = useState<AdminMatch | null>(null);
  const [saving, setSaving] = useState(false);

  const loadDictionaries = useCallback(() => {
    fetchPublicSeasons()
      .then((data) => setSeasons(data.seasons))
      .catch(() => undefined);
    fetchLords()
      .then(setLords)
      .catch(() => undefined);
    fetchFactions()
      .then(setFactions)
      .catch(() => undefined);
    fetchPublicPlayerOptions()
      .then(setPlayers)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    loadDictionaries();
  }, [loadDictionaries]);

  const loadMatches = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchMatches({
        season: filterSeason,
        dateFrom: filterRange?.[0]
          ? filterRange[0].format("YYYY-MM-DD")
          : undefined,
        dateTo: filterRange?.[1]
          ? filterRange[1].format("YYYY-MM-DD")
          : undefined,
        faction: filterFaction,
        search: filterSearch || undefined,
        page,
        pageSize,
      });
      setRows(data.rows);
      setTotal(data.total);
    } catch (error) {
      message.error(
        error instanceof Error ? error.message : "对局列表加载失败",
      );
    } finally {
      setLoading(false);
    }
  }, [
    filterSeason,
    filterRange,
    filterFaction,
    filterSearch,
    page,
    pageSize,
    message,
  ]);

  useEffect(() => {
    void loadMatches();
  }, [loadMatches]);

  const hasActiveFilters = Boolean(
    filterSeason || filterRange || filterFaction || filterSearch,
  );

  const resetFilters = () => {
    setFilterSeason(undefined);
    setFilterRange(null);
    setFilterFaction(undefined);
    setSearchInput("");
    setFilterSearch("");
    setPage(1);
  };

  const handleRefreshCache = async () => {
    setRefreshing(true);
    try {
      const result = await refreshSystemCache();
      message.success(result.message);
      loadDictionaries();
      void loadMatches();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "缓存刷新失败");
    } finally {
      setRefreshing(false);
    }
  };

  const openCreateDrawer = () => {
    setEditing(null);
    form.resetFields();
    const today = dayjs();
    const defaultHour = 20;
    const currentSeason =
      seasons.find((item) => item.is_current)?.code ?? seasons[0]?.code;
    form.setFieldsValue({
      match_date: today,
      slot_hour: defaultHour,
      match_id: buildStandardMatchId(today, defaultHour),
      season: currentSeason,
      banned_faction: undefined,
      seats: Array.from({ length: 6 }, (_, idx) => ({
        player_name: "",
        lord_name: undefined as unknown as string,
        final_place: idx + 1,
      })),
    });
    setDrawerOpen(true);
  };

  const openEditDrawer = async (matchId: string) => {
    try {
      const detail = await fetchMatch(matchId);
      setEditing(detail);
      form.setFieldsValue({
        match_id: detail.match_id,
        season: detail.season,
        match_date: dayjs(detail.match_date),
        slot_hour: detail.slot_hour,
        banned_faction: detail.banned_faction ?? undefined,
        seats: detail.players.map((seat: AdminSeat) => ({
          player_name: seat.player_name,
          lord_name: seat.lord_name,
          final_place: seat.final_place,
        })),
      });
      setDrawerOpen(true);
    } catch (error) {
      message.error(
        error instanceof Error ? error.message : "对局详情加载失败",
      );
    }
  };

  /** 新增模式下修改日期或整点时，若编号仍为标准模板或为空则自动同步更新 */
  const handleValuesChange = (
    changedValues: Partial<MatchFormValues>,
    allValues: MatchFormValues,
  ) => {
    if (editing !== null) return;
    if ("match_date" in changedValues || "slot_hour" in changedValues) {
      const currentId = (allValues.match_id ?? "").trim();
      if (!currentId || STANDARD_ID_RE.test(currentId)) {
        const nextId = buildStandardMatchId(
          allValues.match_date,
          allValues.slot_hour,
        );
        if (nextId) {
          form.setFieldValue("match_id", nextId);
        }
      }
    }
  };

  const handleDelete = async (matchId: string) => {
    try {
      await deleteMatch(matchId);
      message.success(`已删除对局 ${matchId}（原数据可在审计日志中还原）`);
      if (rows.length === 1 && page > 1) setPage(page - 1);
      else void loadMatches();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "删除失败");
    }
  };

  const handleDrawerSubmit = async (values: MatchFormValues) => {
    setSaving(true);
    try {
      const payload = {
        season: values.season,
        match_date: values.match_date.format("YYYY-MM-DD"),
        slot_hour: values.slot_hour,
        banned_faction: values.banned_faction ?? null,
        seats: values.seats.map((seat, idx) => ({
          seat: idx + 1,
          player_name: seat.player_name.trim(),
          lord_name: seat.lord_name,
          final_place: seat.final_place,
        })),
      };
      if (editing) {
        await updateMatch(editing.match_id, payload);
        message.success(`对局 ${editing.match_id} 已更新，胜率预测缓存已刷新`);
      } else {
        await createMatch({ ...payload, match_id: values.match_id.trim() });
        message.success(
          `对局 ${values.match_id.trim()} 已入库，胜率预测缓存已刷新`,
        );
      }
      setDrawerOpen(false);
      loadDictionaries();
      if (!editing) setPage(1);
      void loadMatches();
    } catch (error) {
      const text = error instanceof Error ? error.message : "保存失败";
      if (error instanceof ApiError && error.status === 409) {
        modal.warning({ title: "无法保存", content: text });
      } else {
        message.error(text);
      }
    } finally {
      setSaving(false);
    }
  };

  /** 选手跨行去重：同一场 6 位选手昵称不可重复 */
  const playerValidator =
    (index: number) => (_: unknown, value: string | undefined) => {
      const cleaned = (value ?? "").trim();
      if (!cleaned) return Promise.resolve();
      const seats = form.getFieldValue("seats") as
        | { player_name?: string }[]
        | undefined;
      const duplicated = (seats ?? []).some(
        (seat, idx) =>
          idx !== index && (seat?.player_name ?? "").trim() === cleaned,
      );
      return duplicated
        ? Promise.reject(new Error("同场选手重复"))
        : Promise.resolve();
    };

  /** 名次跨行去重：任一行修改都触发全部席位名次重新校验 */
  const placeValidator =
    (index: number) => (_: unknown, value: number | undefined) => {
      if (value === undefined || value === null) {
        return Promise.reject(new Error("请选择名次"));
      }
      const seats = form.getFieldValue("seats") as
        | { final_place: number | undefined }[]
        | undefined;
      const duplicated = (seats ?? []).some(
        (seat, idx) => idx !== index && seat?.final_place === value,
      );
      return duplicated
        ? Promise.reject(new Error("名次重复"))
        : Promise.resolve();
    };

  const columns = useMemo(
    () => [
      {
        title: "对局时间 / 编号",
        key: "match_meta",
        width: 225,
        render: (_: unknown, record: AdminMatch) => (
          <div style={{ lineHeight: 1.45 }}>
            <Space size={6} align="center">
              <Tag color="geekblue" style={{ marginInlineEnd: 0 }}>
                {record.season}
              </Tag>
              <Text strong>{record.match_date}</Text>
              <Text type="secondary">
                {String(record.slot_hour).padStart(2, "0")}:00
              </Text>
            </Space>
            <div style={{ marginTop: 3 }}>
              <Text
                type="secondary"
                style={{ fontSize: 12 }}
                copyable={{ text: record.match_id }}
              >
                {record.match_id}
              </Text>
            </div>
          </div>
        ),
      },
      {
        title: "禁用阵营",
        dataIndex: "banned_faction",
        key: "banned_faction",
        width: 108,
        render: (value: string | null) =>
          value ? (
            <Tag color="volcano" style={{ marginInlineEnd: 0 }}>
              禁 {value}
            </Tag>
          ) : (
            <Text type="secondary" style={{ fontSize: 12 }}>
              无禁用
            </Text>
          ),
      },
      {
        title: "战果明细（上排 1~3 名吃分 · 下排 4~6 名）",
        key: "players",
        render: (_: unknown, record: AdminMatch) => {
          const kw = filterSearch.trim().toLowerCase();
          return (
            <div className="admin-result-grid">
              {record.players.map((seat) => {
                const tierClass =
                  seat.final_place === 1
                    ? "admin-seat-card--top1"
                    : seat.final_place <= 3
                      ? "admin-seat-card--top3"
                      : "admin-seat-card--bottom";
                const isMatched =
                  kw.length > 0 &&
                  (seat.player_name.toLowerCase().includes(kw) ||
                    seat.lord_name.toLowerCase().includes(kw));
                return (
                  <Tooltip
                    key={seat.seat}
                    title={`第 ${seat.final_place} 名 · ${seat.player_name}（棋手：${seat.lord_name} · ${seat.seat}号位）`}
                  >
                    <div
                      className={`admin-seat-card ${tierClass}${isMatched ? " admin-seat-card--matched" : ""}`}
                    >
                      <span className="admin-rank-badge">
                        {seat.final_place}
                      </span>
                      <span className="admin-seat-player">
                        {seat.player_name}
                      </span>
                      <span className="admin-seat-lord">{seat.lord_name}</span>
                    </div>
                  </Tooltip>
                );
              })}
            </div>
          );
        },
      },
      {
        title: "操作",
        key: "actions",
        width: 128,
        fixed: "right" as const,
        render: (_: unknown, record: AdminMatch) => (
          <Space size={2}>
            <Button
              type="link"
              size="small"
              onClick={() => void openEditDrawer(record.match_id)}
            >
              编辑
            </Button>
            <Popconfirm
              title="确认删除该对局？"
              description="原数据将完整存入审计日志，可随时核查还原。"
              okText="确认删除"
              okButtonProps={{ danger: true }}
              cancelText="取消"
              onConfirm={() => void handleDelete(record.match_id)}
            >
              <Button type="link" size="small" danger>
                删除
              </Button>
            </Popconfirm>
          </Space>
        ),
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [rows, page, form, filterSearch],
  );

  const lordOptions = useMemo(
    () =>
      lords.map((lord) => ({
        value: lord.lord_name,
        label:
          lord.is_enabled === 1
            ? lord.lord_name
            : `${lord.lord_name}（已下架）`,
      })),
    [lords],
  );

  const factionOptions = useMemo(
    () =>
      factions.map((item) => ({
        value: item.faction_name,
        label:
          item.is_enabled === 1
            ? item.faction_name
            : `${item.faction_name}（已下架）`,
      })),
    [factions],
  );

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Card size="small" styles={{ body: { padding: "14px 16px" } }}>
        <Row gutter={[12, 12]} align="middle">
          <Col>
            <Select
              style={{ width: 150 }}
              placeholder="全部赛季"
              allowClear
              showSearch
              optionFilterProp="label"
              value={filterSeason}
              onChange={(value) => {
                setFilterSeason(value);
                setPage(1);
              }}
              options={seasons.map((item) => ({
                value: item.code,
                label: `${item.code} ${item.name}`,
              }))}
            />
          </Col>
          <Col>
            <DatePicker.RangePicker
              value={filterRange}
              onChange={(range) => {
                setFilterRange(range as [Dayjs | null, Dayjs | null] | null);
                setPage(1);
              }}
              allowEmpty={[true, true]}
            />
          </Col>
          <Col>
            <Select
              style={{ width: 145 }}
              placeholder="禁用阵营"
              allowClear
              value={filterFaction}
              onChange={(value) => {
                setFilterFaction(value);
                setPage(1);
              }}
              options={factions.map((item) => ({
                value: item.faction_name,
                label: item.faction_name,
              }))}
            />
          </Col>
          <Col flex="auto" style={{ minWidth: 220 }}>
            <Input.Search
              placeholder="搜索选手昵称 / 棋手名称"
              prefix={<SearchOutlined style={{ color: "#94a3b8" }} />}
              value={searchInput}
              onChange={(event) => {
                const next = event.target.value;
                setSearchInput(next);
                if (!next) {
                  setFilterSearch("");
                  setPage(1);
                }
              }}
              allowClear
              onSearch={(value) => {
                setFilterSearch(value.trim());
                setPage(1);
              }}
            />
          </Col>
          {hasActiveFilters && (
            <Col>
              <Button icon={<ClearOutlined />} onClick={resetFilters}>
                重置
              </Button>
            </Col>
          )}
          <Col>
            <Space>
              <Button
                icon={<ReloadOutlined />}
                onClick={() => void handleRefreshCache()}
                loading={refreshing}
              >
                刷新预测与检索缓存
              </Button>
              <Button
                type="primary"
                icon={<PlusOutlined />}
                onClick={openCreateDrawer}
              >
                新增对局
              </Button>
            </Space>
          </Col>
        </Row>
      </Card>

      <Card styles={{ body: { padding: 0 } }}>
        <Table<AdminMatch>
          rowKey="match_id"
          columns={columns}
          dataSource={rows}
          loading={loading}
          size="middle"
          scroll={{ x: 960 }}
          pagination={{
            current: page,
            pageSize,
            total,
            pageSizeOptions: [8, 16, 32, 64],
            showSizeChanger: true,
            showTotal: (t) => `共 ${t} 场对局`,
            style: { padding: "0 16px" },
            onChange: (nextPage, nextSize) => {
              setPage(nextPage);
              setPageSize(nextSize);
            },
          }}
        />
      </Card>

      <Drawer
        title={editing ? `编辑对局 · ${editing.match_id}` : "新增 6 人对局"}
        width={740}
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        destroyOnHidden
        extra={
          <Space>
            <Button onClick={() => setDrawerOpen(false)}>取消</Button>
            <Button
              type="primary"
              loading={saving}
              onClick={() => void form.submit()}
            >
              保存对局
            </Button>
          </Space>
        }
      >
        <Form<MatchFormValues>
          form={form}
          layout="vertical"
          onValuesChange={handleValuesChange}
          onFinish={(values) => void handleDrawerSubmit(values)}
        >
          <Row gutter={12}>
            <Col span={8}>
              <Form.Item
                name="match_date"
                label="对局日期"
                rules={[{ required: true, message: "请选择日期" }]}
              >
                <DatePicker style={{ width: "100%" }} allowClear={false} />
              </Form.Item>
            </Col>
            <Col span={6}>
              <Form.Item
                name="slot_hour"
                label="整点时段"
                rules={[{ required: true, message: "请选择整点" }]}
              >
                <Select
                  showSearch
                  optionFilterProp="label"
                  options={Array.from({ length: 24 }, (_, idx) => ({
                    value: idx,
                    label: `${idx}:00（${idx}点）`,
                  }))}
                />
              </Form.Item>
            </Col>
            <Col span={10}>
              <Form.Item
                name="match_id"
                label="对局编号"
                rules={[
                  { required: true, message: "请填写对局编号" },
                  { max: 20, message: "编号最长 20 字符" },
                ]}
              >
                <Input
                  maxLength={20}
                  disabled={editing !== null}
                  placeholder="如 2026-12-01T20-万象大赛"
                  addonAfter={
                    editing === null ? (
                      <Button
                        type="text"
                        size="small"
                        style={{ marginInline: -8 }}
                        onClick={() => {
                          const values = form.getFieldsValue();
                          const standard = buildStandardMatchId(
                            values.match_date,
                            values.slot_hour,
                          );
                          if (standard) form.setFieldValue("match_id", standard);
                          else message.warning("请先选择日期与整点");
                        }}
                      >
                        重置编号
                      </Button>
                    ) : undefined
                  }
                />
              </Form.Item>
            </Col>
          </Row>

          <Row gutter={12}>
            <Col span={12}>
              <Form.Item
                name="season"
                label="归属赛季"
                rules={[{ required: true, message: "请选择赛季" }]}
              >
                <Select
                  showSearch
                  optionFilterProp="label"
                  options={seasons.map((item) => ({
                    value: item.code,
                    label: `${item.code} ${item.name}${item.is_current ? "（当前）" : ""}`,
                  }))}
                />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="banned_faction" label="禁用阵营（未禁用可留空）">
                <Select
                  allowClear
                  showSearch
                  placeholder="无禁用阵营"
                  optionFilterProp="label"
                  options={factionOptions}
                />
              </Form.Item>
            </Col>
          </Row>

          <div
            style={{
              background: "#f8fafc",
              border: "1px solid #e2e8f0",
              borderRadius: 10,
              padding: 14,
              marginTop: 4,
            }}
          >
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                marginBottom: 10,
              }}
            >
              <Text strong>6 人席位明细</Text>
              <Text type="secondary" style={{ fontSize: 12 }}>
                支持历史选手自动补全；同场选手与 1~6 名次均不可重复
              </Text>
            </div>

            <Row
              gutter={8}
              style={{
                padding: "0 4px 6px",
                borderBottom: "1px solid #e2e8f0",
                marginBottom: 8,
                fontSize: 12,
                color: "#64748b",
                fontWeight: 600,
              }}
            >
              <Col span={3}>座位</Col>
              <Col span={9}>选手昵称</Col>
              <Col span={7}>选用棋手</Col>
              <Col span={5}>最终名次</Col>
            </Row>

            <Form.List name="seats" initialValue={[]}>
              {(fields) => (
                <>
                  {fields.map(({ key, name }) => (
                    <Row
                      key={key}
                      gutter={8}
                      align="top"
                      style={{ marginBottom: name === 5 ? 0 : 10 }}
                    >
                      <Col span={3} style={{ paddingTop: 5 }}>
                        <Tag style={{ marginInlineEnd: 0 }}>{name + 1}号位</Tag>
                      </Col>
                      <Col span={9}>
                        <Form.Item
                          name={[name, "player_name"]}
                          style={{ marginBottom: 0 }}
                          dependencies={["seats"]}
                          rules={[
                            {
                              required: true,
                              message: "请输入选手昵称",
                              whitespace: true,
                            },
                            { validator: playerValidator(name) },
                          ]}
                        >
                          <PlayerAutoComplete options={players} />
                        </Form.Item>
                      </Col>
                      <Col span={7}>
                        <Form.Item
                          name={[name, "lord_name"]}
                          style={{ marginBottom: 0 }}
                          rules={[{ required: true, message: "请选择棋手" }]}
                        >
                          <Select
                            showSearch
                            optionFilterProp="label"
                            placeholder="选择棋手"
                            options={lordOptions}
                          />
                        </Form.Item>
                      </Col>
                      <Col span={5}>
                        <Form.Item
                          name={[name, "final_place"]}
                          style={{ marginBottom: 0 }}
                          dependencies={["seats"]}
                          rules={[
                            { required: true, message: "名次" },
                            { validator: placeValidator(name) },
                          ]}
                        >
                          <Select
                            placeholder="名次"
                            options={Array.from({ length: 6 }, (_, idx) => ({
                              value: idx + 1,
                              label:
                                idx === 0
                                  ? "第 1 名（冠军）"
                                  : `第 ${idx + 1} 名`,
                            }))}
                          />
                        </Form.Item>
                      </Col>
                    </Row>
                  ))}
                </>
              )}
            </Form.List>
          </div>
        </Form>
      </Drawer>
    </Space>
  );
}

/** 选手自动补全：透传 Form.Item 注入的 value / onChange，从历史选手字典按输入实时过滤 */
function PlayerAutoComplete({
  options,
  value,
  onChange,
}: {
  options: string[];
  value?: string;
  onChange?: (value: string) => void;
}) {
  const autoOptions = useMemo(
    () => options.map((name) => ({ value: name })),
    [options],
  );
  return (
    <AutoComplete
      style={{ width: "100%" }}
      placeholder="输入或选择选手昵称"
      value={value}
      onChange={onChange}
      options={autoOptions}
      filterOption={(input, option) =>
        (option?.value ?? "").toLowerCase().includes(input.toLowerCase())
      }
    />
  );
}
