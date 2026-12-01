/**
 * 对局管理页（管理台默认首页）
 * - 顶部筛选栏：赛季 / 日期范围 / 禁用阵营 / 选手主公搜索 + 新增对局 + 刷新缓存
 * - 主体分页表格：对局编号、赛季、日期整点、禁用阵营、1~6 名紧凑战果徽章、编辑与删除
 * - 宽抽屉表单：日期 / 整点（一键生成标准编号）/ 赛季 / 禁用阵营 + 固定 6 行席位
 *   （选手 AutoComplete 历史补全、主公下拉、名次 1~6 实时去重校验）
 */
import { PlusOutlined, ReloadOutlined, SearchOutlined } from "@ant-design/icons";
import {
  App as AntdApp,
  AutoComplete,
  Button,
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

/** 标准 match_id 生成：如 2026-12-01T20-万象大赛 */
function buildStandardMatchId(date: Dayjs | null, hour: number | null): string {
  if (!date || hour === null) return "";
  return `${date.format("YYYY-MM-DD")}T${hour}-万象大赛`;
}

export function MatchesAdminPage() {
  const { message, modal } = AntdApp.useApp();
  const [form] = Form.useForm<MatchFormValues>();

  // 字典数据：赛季（公开目录）、阵营/主公（管理端维表）、历史选手（公开选人字典）
  const [seasons, setSeasons] = useState<{ code: string; name: string; is_current: boolean }[]>([]);
  const [factions, setFactions] = useState<AdminFaction[]>([]);
  const [lords, setLords] = useState<AdminLord[]>([]);
  const [players, setPlayers] = useState<string[]>([]);

  // 筛选与分页状态
  const [filterSeason, setFilterSeason] = useState<string | undefined>(undefined);
  const [filterRange, setFilterRange] = useState<[Dayjs | null, Dayjs | null] | null>(null);
  const [filterFaction, setFilterFaction] = useState<string | undefined>(undefined);
  const [filterSearch, setFilterSearch] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [total, setTotal] = useState(0);
  const [rows, setRows] = useState<AdminMatch[]>([]);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  // 抽屉状态：editing 非空表示编辑既有对局
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editing, setEditing] = useState<AdminMatch | null>(null);
  const [saving, setSaving] = useState(false);

  // 字典一次性加载：失败不阻塞主表格
  useEffect(() => {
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

  const loadMatches = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchMatches({
        season: filterSeason,
        dateFrom: filterRange?.[0] ? filterRange[0].format("YYYY-MM-DD") : undefined,
        dateTo: filterRange?.[1] ? filterRange[1].format("YYYY-MM-DD") : undefined,
        faction: filterFaction,
        search: filterSearch || undefined,
        page,
        pageSize,
      });
      setRows(data.rows);
      setTotal(data.total);
    } catch (error) {
      message.error(error instanceof Error ? error.message : "对局列表加载失败");
    } finally {
      setLoading(false);
    }
  }, [filterSeason, filterRange, filterFaction, filterSearch, page, pageSize, message]);

  useEffect(() => {
    void loadMatches();
  }, [loadMatches]);

  const handleRefreshCache = async () => {
    setRefreshing(true);
    try {
      const result = await refreshSystemCache();
      message.success(result.message);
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
    const currentSeason = seasons.find((item) => item.is_current)?.code;
    form.setFieldsValue({
      match_id: "",
      season: currentSeason,
      banned_faction: undefined,
      seats: Array.from({ length: 6 }, (_, idx) => ({
        player_name: "",
        lord_name: "" as string,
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
        // 后端按座位号升序返回，表单也固定按 1~6 号位展示
        seats: detail.players.map((seat: AdminSeat) => ({
          player_name: seat.player_name,
          lord_name: seat.lord_name,
          final_place: seat.final_place,
        })),
      });
      setDrawerOpen(true);
    } catch (error) {
      message.error(error instanceof Error ? error.message : "对局详情加载失败");
    }
  };

  const handleDelete = async (matchId: string) => {
    try {
      await deleteMatch(matchId);
      message.success(`已删除对局 ${matchId}（原数据可在审计日志中还原）`);
      // 当前页删空时自动回退一页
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
        message.success(`对局 ${values.match_id} 已入库，胜率预测缓存已刷新`);
      }
      setDrawerOpen(false);
      setPage(1);
      void loadMatches();
    } catch (error) {
      const text = error instanceof Error ? error.message : "保存失败";
      if (error instanceof ApiError && error.status === 409) {
        // 引用冲突给出更醒目的确认框提示（通常需先去维表页补录）
        modal.warning({ title: "无法保存", content: text });
      } else {
        message.error(text);
      }
    } finally {
      setSaving(false);
    }
  };

  /** 名次跨行去重：任一行修改都触发全部席位名次重新校验 */
  const placeValidator = (index: number) => (_: unknown, value: number | undefined) => {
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
        title: "对局编号",
        dataIndex: "match_id",
        key: "match_id",
        width: 230,
        render: (text: string) => <Text copyable={{ text }}>{text}</Text>,
      },
      {
        title: "赛季",
        dataIndex: "season",
        key: "season",
        width: 80,
        render: (season: string) => <Tag color="geekblue">{season}</Tag>,
      },
      {
        title: "日期 / 整点",
        key: "when",
        width: 150,
        render: (_: unknown, record: AdminMatch) => (
          <Text>
            {record.match_date} {record.slot_hour}点
          </Text>
        ),
      },
      {
        title: "禁用阵营",
        dataIndex: "banned_faction",
        key: "banned_faction",
        width: 110,
        render: (value: string | null) =>
          value ? <Tag color="volcano">{value}</Tag> : <Text type="secondary">未禁用</Text>,
      },
      {
        title: "战果（1~6 名）",
        key: "players",
        render: (_: unknown, record: AdminMatch) => (
          <Space size={4} wrap>
            {record.players.map((seat) => (
              <Tooltip
                key={seat.seat}
                title={`${seat.seat}号位 · 主公 ${seat.lord_name}`}
              >
                <Tag
                  color={seat.final_place === 1 ? "gold" : "default"}
                  style={{ marginInlineEnd: 0 }}
                >
                  {seat.final_place}.{seat.player_name}
                </Tag>
              </Tooltip>
            ))}
          </Space>
        ),
      },
      {
        title: "操作",
        key: "actions",
        width: 140,
        render: (_: unknown, record: AdminMatch) => (
          <Space size={4}>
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
              okText="删除"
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
    [rows, page, form],
  );

  const lordOptions = lords.map((lord) => ({
    value: lord.lord_name,
    label: lord.lord_name,
  }));

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Row gutter={12} align="middle">
        <Col>
          <Select
            style={{ width: 160 }}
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
            style={{ width: 140 }}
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
        <Col flex="auto">
          <Input.Search
            placeholder="搜索选手昵称 / 主公"
            prefix={<SearchOutlined />}
            allowClear
            onSearch={(value) => {
              setFilterSearch(value.trim());
              setPage(1);
            }}
          />
        </Col>
        <Col>
          <Space>
            <Button
              icon={<ReloadOutlined />}
              onClick={() => void handleRefreshCache()}
              loading={refreshing}
            >
              刷新预测与检索缓存
            </Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={openCreateDrawer}>
              新增对局
            </Button>
          </Space>
        </Col>
      </Row>

      <Table<AdminMatch>
        rowKey="match_id"
        columns={columns}
        dataSource={rows}
        loading={loading}
        size="middle"
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          showTotal: (t) => `共 ${t} 场`,
          onChange: (nextPage, nextSize) => {
            setPage(nextPage);
            setPageSize(nextSize);
          },
        }}
      />

      <Drawer
        title={editing ? `编辑对局 ${editing.match_id}` : "新增 6 人对局"}
        width={720}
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
              保存
            </Button>
          </Space>
        }
      >
        <Form<MatchFormValues>
          form={form}
          layout="vertical"
          onFinish={(values) => void handleDrawerSubmit(values)}
        >
          <Row gutter={12}>
            <Col span={8}>
              <Form.Item
                name="match_date"
                label="对局日期"
                rules={[{ required: true, message: "请选择日期" }]}
              >
                <DatePicker style={{ width: "100%" }} />
              </Form.Item>
            </Col>
            <Col span={6}>
              <Form.Item
                name="slot_hour"
                label="整点小时"
                rules={[{ required: true, message: "请选择小时" }]}
              >
                <Select
                  options={Array.from({ length: 24 }, (_, idx) => ({
                    value: idx,
                    label: `${idx}点`,
                  }))}
                />
              </Form.Item>
            </Col>
            <Col span={10}>
              <Form.Item
                name="match_id"
                label="对局编号"
                rules={[
                  { required: true, message: "请填写编号" },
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
                            values.match_date ?? null,
                            values.slot_hour ?? null,
                          );
                          if (standard) form.setFieldValue("match_id", standard);
                          else message.warning("请先选择日期与整点再生成编号");
                        }}
                      >
                        生成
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
              <Form.Item name="banned_faction" label="禁用阵营（可空）">
                <Select
                  allowClear
                  showSearch
                  optionFilterProp="label"
                  options={factions.map((item) => ({
                    value: item.faction_name,
                    label: item.faction_name,
                  }))}
                />
              </Form.Item>
            </Col>
          </Row>

          <Text strong>6 人席位（选手同名自动补全防手误，名次 1~6 不可重复）</Text>
          <Form.List name="seats" initialValue={[]}>
            {(fields) => (
              <>
                {fields.map(({ key, name }) => (
                  <Row
                    key={key}
                    gutter={8}
                    align="middle"
                    style={{ marginTop: 8 }}
                  >
                    <Col span={3}>
                      <Text type="secondary">{name + 1}号位</Text>
                    </Col>
                    <Col span={9}>
                      <Form.Item
                        name={[name, "player_name"]}
                        style={{ marginBottom: 0 }}
                        rules={[
                          {
                            required: true,
                            message: "请输入选手昵称",
                            whitespace: true,
                          },
                        ]}
                      >
                        <PlayerAutoComplete options={players} />
                      </Form.Item>
                    </Col>
                    <Col span={7}>
                      <Form.Item
                        name={[name, "lord_name"]}
                        style={{ marginBottom: 0 }}
                        rules={[{ required: true, message: "请选择主公" }]}
                      >
                        <Select
                          showSearch
                          optionFilterProp="label"
                          placeholder="主公"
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
                          {
                            validator: placeValidator(name),
                          },
                        ]}
                      >
                        <Select
                          placeholder="名次"
                          options={Array.from({ length: 6 }, (_, idx) => ({
                            value: idx + 1,
                            label: `第${idx + 1}名`,
                          }))}
                        />
                      </Form.Item>
                    </Col>
                  </Row>
                ))}
              </>
            )}
          </Form.List>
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
      placeholder="选手昵称"
      value={value}
      onChange={onChange}
      options={autoOptions}
      filterOption={(input, option) => (option?.value ?? "").includes(input)}
    />
  );
}
