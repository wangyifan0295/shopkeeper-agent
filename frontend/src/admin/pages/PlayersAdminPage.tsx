/**
 * 参赛选手管理页
 * - 浏览库内全部参赛选手（出场场次、吃鸡数/吃鸡率、最近出场、关联曾用名）
 * - 支持按场次最少排序快速揪出 1~2 场的错字/小号
 * - 二合一「改名 / 合并」弹窗：输入库外新名直接全库改名；选择库内已有选手自动切为合并战绩并检测同场冲突
 * - 联动选项：同步迁移曾用名映射、可选保留原名为曾用名、同步刷新采集待审队列
 */
import {
  EditOutlined,
  ExclamationCircleOutlined,
  ReloadOutlined,
  SearchOutlined,
} from "@ant-design/icons";
import {
  Alert,
  App as AntdApp,
  AutoComplete,
  Button,
  Card,
  Checkbox,
  Col,
  Input,
  Modal,
  Popconfirm,
  Row,
  Segmented,
  Space,
  Spin,
  Table,
  Tag,
  Typography,
} from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  type AdminPlayerSort,
  fetchAdminPlayers,
  fetchPublicPlayerOptions,
  renamePlayerExecute,
  renamePlayerPreview,
} from "../adminApi";
import type { AdminPlayer, PlayerRenamePreview } from "../types";

const { Text } = Typography;

export function PlayersAdminPage() {
  const { message } = AntdApp.useApp();

  const [rows, setRows] = useState<AdminPlayer[]>([]);
  const [total, setTotal] = useState(0);
  const [totalPlayers, setTotalPlayers] = useState(0);
  const [lowMatchPlayers, setLowMatchPlayers] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [sortBy, setSortBy] = useState<AdminPlayerSort>("matches_desc");
  const [keywordInput, setKeywordInput] = useState("");
  const [keyword, setKeyword] = useState("");
  const [loading, setLoading] = useState(false);

  const [allPlayerNames, setAllPlayerNames] = useState<string[]>([]);

  // 改名 / 合并弹窗状态
  const [targetPlayer, setTargetPlayer] = useState<AdminPlayer | null>(null);
  const [newName, setNewName] = useState("");
  const [syncAliases, setSyncAliases] = useState(true);
  const [keepAlias, setKeepAlias] = useState(false);
  const [syncStaging, setSyncStaging] = useState(true);
  const [preview, setPreview] = useState<PlayerRenamePreview | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const previewSeqRef = useRef(0);

  const loadPlayers = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchAdminPlayers({
        keyword: keyword || undefined,
        sortBy,
        page,
        pageSize,
      });
      setRows(data.rows);
      setTotal(data.total);
      setTotalPlayers(data.total_players);
      setLowMatchPlayers(data.low_match_players);
    } catch (error) {
      message.error(
        error instanceof Error ? error.message : "选手名单加载失败",
      );
    } finally {
      setLoading(false);
    }
  }, [keyword, sortBy, page, pageSize, message]);

  const loadDictionary = useCallback(() => {
    fetchPublicPlayerOptions()
      .then(setAllPlayerNames)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    void loadPlayers();
  }, [loadPlayers]);

  useEffect(() => {
    loadDictionary();
  }, [loadDictionary]);

  const openRenameModal = (player: AdminPlayer) => {
    setTargetPlayer(player);
    setNewName("");
    setSyncAliases(true);
    setKeepAlias(player.matches >= 5);
    setSyncStaging(true);
    setPreview(null);
    setPreviewError(null);
    loadDictionary();
  };

  const closeRenameModal = () => {
    previewSeqRef.current += 1;
    setTargetPlayer(null);
    setNewName("");
    setPreview(null);
    setPreviewError(null);
    setPreviewLoading(false);
  };

  // 目标名输入防抖自动预检
  useEffect(() => {
    if (!targetPlayer) return;
    const fromName = targetPlayer.player_name;
    const toName = newName.trim();
    if (!toName || toName === fromName) {
      previewSeqRef.current += 1;
      setPreview(null);
      setPreviewError(null);
      setPreviewLoading(false);
      return;
    }

    const seq = ++previewSeqRef.current;
    const timer = setTimeout(async () => {
      setPreviewLoading(true);
      setPreviewError(null);
      try {
        const res = await renamePlayerPreview({
          from_name: fromName,
          to_name: toName,
        });
        if (seq !== previewSeqRef.current) return;
        setPreview(res);
      } catch (error) {
        if (seq !== previewSeqRef.current) return;
        setPreview(null);
        setPreviewError(error instanceof Error ? error.message : "预检失败");
      } finally {
        if (seq === previewSeqRef.current) {
          setPreviewLoading(false);
        }
      }
    }, 280);

    return () => clearTimeout(timer);
  }, [targetPlayer, newName]);

  const candidateOptions = useMemo(() => {
    if (!targetPlayer) return [];
    return allPlayerNames
      .filter((name) => name !== targetPlayer.player_name)
      .map((name) => ({ value: name }));
  }, [allPlayerNames, targetPlayer]);

  const handleConfirmRename = async () => {
    if (!targetPlayer || !preview || preview.has_conflict) return;
    setSubmitting(true);
    try {
      const result = await renamePlayerExecute({
        from_name: targetPlayer.player_name,
        to_name: newName.trim(),
        sync_aliases: syncAliases,
        keep_alias: keepAlias,
        sync_staging: syncStaging,
      });
      const verb = result.mode === "merge" ? "已合并战绩" : "已更名";
      const extras = [
        result.alias_updated > 0 ? `联动 ${result.alias_updated} 条映射` : "",
        result.keep_alias ? "已新增曾用名映射" : "",
        result.staging_updated > 0 ? `刷新 ${result.staging_updated} 场待审` : "",
      ]
        .filter(Boolean)
        .join("，");
      message.success(
        `${verb} ${result.from_name} → ${result.to_name}（改写 ${result.merged_rows} 个座位` +
          (extras ? `，${extras}` : "") +
          "），可在审计日志一键还原",
      );
      closeRenameModal();
      loadDictionary();
      if (rows.length === 1 && page > 1) {
        setPage((prev) => prev - 1);
      } else {
        void loadPlayers();
      }
    } catch (error) {
      message.error(error instanceof Error ? error.message : "改名执行失败");
    } finally {
      setSubmitting(false);
    }
  };

  const trimmedNewName = newName.trim();
  const isSameAsOld = Boolean(
    targetPlayer && trimmedNewName && trimmedNewName === targetPlayer.player_name,
  );
  const canSubmit = Boolean(
    targetPlayer &&
      trimmedNewName &&
      !isSameAsOld &&
      preview &&
      !preview.has_conflict &&
      preview.affected_count > 0 &&
      !previewLoading,
  );

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Card size="small" styles={{ body: { padding: "14px 16px" } }}>
        <Row gutter={[12, 12]} align="middle" justify="space-between">
          <Col flex="auto">
            <Space wrap size={12}>
              <Input.Search
                style={{ width: 260 }}
                placeholder="搜索选手名或关联曾用名"
                prefix={<SearchOutlined style={{ color: "#94a3b8" }} />}
                value={keywordInput}
                allowClear
                onChange={(event) => {
                  const next = event.target.value;
                  setKeywordInput(next);
                  if (!next) {
                    setKeyword("");
                    setPage(1);
                  }
                }}
                onSearch={(value) => {
                  setKeyword(value.trim());
                  setPage(1);
                }}
              />
              <Segmented<AdminPlayerSort>
                value={sortBy}
                onChange={(value) => {
                  setSortBy(value);
                  setPage(1);
                }}
                options={[
                  { label: "场次最多", value: "matches_desc" },
                  { label: "场次最少（揪错名）", value: "matches_asc" },
                  { label: "最近出场", value: "recent_desc" },
                ]}
              />
            </Space>
          </Col>

          <Col>
            <Space size={8} wrap>
              <Tag style={{ marginInlineEnd: 0, padding: "3px 10px" }}>
                共 {totalPlayers} 位参赛选手
              </Tag>
              {lowMatchPlayers > 0 && (
                <Button
                  size="small"
                  type={sortBy === "matches_asc" ? "primary" : "default"}
                  ghost={sortBy === "matches_asc"}
                  onClick={() => {
                    setSortBy("matches_asc");
                    setPage(1);
                  }}
                >
                  仅 1–2 场（{lowMatchPlayers} 位）
                </Button>
              )}
              <Button
                icon={<ReloadOutlined />}
                onClick={() => void loadPlayers()}
              />
            </Space>
          </Col>
        </Row>
      </Card>

      <Card size="small" styles={{ body: { padding: 0 } }}>
        <Table<AdminPlayer>
          rowKey="player_name"
          size="middle"
          loading={loading}
          dataSource={rows}
          pagination={{
            current: page,
            pageSize,
            total,
            showSizeChanger: true,
            pageSizeOptions: ["20", "50", "100"],
            showTotal: (t) => `共 ${t} 位选手`,
            onChange: (nextPage, nextSize) => {
              setPage(nextPage);
              setPageSize(nextSize);
            },
          }}
          columns={[
            {
              title: "参赛选手名称",
              dataIndex: "player_name",
              width: 240,
              render: (name: string, record: AdminPlayer) => (
                <Space size={6} wrap>
                  <Text strong>{name}</Text>
                  {record.matches <= 2 && <Tag color="orange">低频</Tag>}
                  {record.pending_hits > 0 && (
                    <Tag color="blue">待审 {record.pending_hits} 场</Tag>
                  )}
                </Space>
              ),
            },
            {
              title: "历史场次",
              dataIndex: "matches",
              width: 110,
              align: "right",
              render: (val: number) => `${val} 场`,
            },
            {
              title: "吃鸡数 / 吃鸡率",
              key: "wins",
              width: 160,
              align: "right",
              render: (_: unknown, record: AdminPlayer) => (
                <Space size={8}>
                  <Text strong>{record.wins} 鸡</Text>
                  <Text type="secondary">{record.win_rate.toFixed(1)}%</Text>
                </Space>
              ),
            },
            {
              title: "平均名次",
              dataIndex: "avg_place",
              width: 100,
              align: "right",
              render: (val: number) => val.toFixed(2),
            },
            {
              title: "最近出场",
              dataIndex: "last_match_date",
              width: 120,
            },
            {
              title: "关联曾用名（映射规则）",
              dataIndex: "aliases",
              render: (aliases: string[]) =>
                aliases.length > 0 ? (
                  <Space size={4} wrap>
                    {aliases.map((alias) => (
                      <Tag key={alias} style={{ marginInlineEnd: 0 }}>
                        {alias}
                      </Tag>
                    ))}
                  </Space>
                ) : (
                  <Text type="secondary">—</Text>
                ),
            },
            {
              title: "操作",
              key: "actions",
              width: 120,
              align: "right",
              render: (_: unknown, record: AdminPlayer) => (
                <Button
                  type="link"
                  size="small"
                  icon={<EditOutlined />}
                  onClick={() => openRenameModal(record)}
                >
                  改名 / 合并
                </Button>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title={
          targetPlayer
            ? `改名 / 合并 · ${targetPlayer.player_name}`
            : "改名 / 合并"
        }
        open={targetPlayer !== null}
        onCancel={closeRenameModal}
        width={540}
        destroyOnHidden
        footer={[
          <Button key="cancel" onClick={closeRenameModal}>
            取消
          </Button>,
          preview?.mode === "merge" ? (
            <Popconfirm
              key="submit-merge"
              title={`确认将「${targetPlayer?.player_name}」合并到「${trimmedNewName}」？`}
              description={`将改写 ${preview.affected_count} 个历史座位并合并战绩，支持在审计日志一键还原。`}
              okText="确认合并"
              cancelText="再想想"
              disabled={!canSubmit}
              onConfirm={() => void handleConfirmRename()}
            >
              <Button
                type="primary"
                loading={submitting}
                disabled={!canSubmit}
              >
                确认合并战绩
              </Button>
            </Popconfirm>
          ) : (
            <Button
              key="submit-rename"
              type="primary"
              loading={submitting}
              disabled={!canSubmit}
              onClick={() => void handleConfirmRename()}
            >
              确认直接改名
            </Button>
          ),
        ]}
      >
        {targetPlayer && (
          <Space direction="vertical" size={14} style={{ width: "100%" }}>
            <Text type="secondary" style={{ fontSize: 13 }}>
              当前统计：{targetPlayer.matches} 场 · {targetPlayer.wins} 鸡 ·
              关联 {targetPlayer.aliases.length} 条曾用名映射
              {targetPlayer.pending_hits > 0
                ? ` · 待审队列命中 ${targetPlayer.pending_hits} 场`
                : ""}
            </Text>

            <div>
              <Text strong style={{ display: "block", marginBottom: 6 }}>
                目标新名称（输入新名字 = 直接改名；选库内选手 = 合并战绩）
              </Text>
              <AutoComplete
                style={{ width: "100%" }}
                allowClear
                autoFocus
                maxLength={50}
                value={newName}
                onChange={(val) => setNewName(val ?? "")}
                options={candidateOptions}
                filterOption={(input, option) =>
                  (option?.value ?? "")
                    .toLowerCase()
                    .includes(input.trim().toLowerCase())
                }
                placeholder="输入全新名字，或下拉选择库内已有选手"
              />
            </div>

            <Card
              size="small"
              style={{ background: "#f8fafc", borderColor: "#e2e8f0" }}
            >
              {!trimmedNewName ? (
                <Text type="secondary">
                  请输入目标名称，系统会自动识别「直接改名」或「合并战绩」并预检影响范围。
                </Text>
              ) : isSameAsOld ? (
                <Text type="warning">
                  新名称与原名称相同，请输入不同的名字。
                </Text>
              ) : previewLoading ? (
                <Space>
                  <Spin size="small" />
                  <Text type="secondary">正在预检影响范围与冲突…</Text>
                </Space>
              ) : previewError ? (
                <Alert type="error" showIcon message={previewError} />
              ) : preview ? (
                preview.affected_count === 0 ? (
                  <Alert
                    type="warning"
                    showIcon
                    message="该选手在库内已无出场记录，请刷新列表后再试"
                  />
                ) : preview.has_conflict ? (
                  <Space direction="vertical" size={6} style={{ width: "100%" }}>
                    <Space size={6}>
                      <ExclamationCircleOutlined style={{ color: "#ef4444" }} />
                      <Text type="danger" strong>
                        合并被拦截：检测到 {preview.conflict_matches.length}{" "}
                        场同场冲突
                      </Text>
                    </Space>
                    <Space wrap>
                      {preview.conflict_matches.slice(0, 8).map((match) => (
                        <Tag key={match.match_id} color="red">
                          {match.match_id}（{match.match_date}）
                        </Tag>
                      ))}
                    </Space>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      两名选手在这些对局中同时出场（疑似借号同局），请先到「对局管理」核实后再合并。
                    </Text>
                  </Space>
                ) : preview.mode === "merge" ? (
                  <Space direction="vertical" size={6} style={{ width: "100%" }}>
                    <Space size={8}>
                      <Tag color="orange" style={{ marginInlineEnd: 0 }}>
                        合并战绩模式
                      </Tag>
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        目标「{preview.to_name}」已存在（当前{" "}
                        {preview.target_matches} 场），未检测到同场冲突
                      </Text>
                    </Space>
                    <Text style={{ fontSize: 13 }}>
                      将改写{" "}
                      <Text strong>{preview.affected_count}</Text> 个历史座位（合并后共{" "}
                      <Text strong>
                        {preview.target_matches + preview.affected_count}
                      </Text>{" "}
                      场）
                      {preview.alias_count > 0
                        ? `，关联 ${preview.alias_count} 条映射`
                        : ""}
                      {preview.pending_hits > 0
                        ? `，待审队列命中 ${preview.pending_hits} 场`
                        : ""}
                    </Text>
                  </Space>
                ) : (
                  <Space direction="vertical" size={6} style={{ width: "100%" }}>
                    <Space size={8}>
                      <Tag color="blue" style={{ marginInlineEnd: 0 }}>
                        直接改名模式
                      </Tag>
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        「{preview.to_name}」为全新名称，无同场冲突风险
                      </Text>
                    </Space>
                    <Text style={{ fontSize: 13 }}>
                      将改写{" "}
                      <Text strong>{preview.affected_count}</Text> 个历史座位
                      {preview.alias_count > 0
                        ? `，同步更新 ${preview.alias_count} 条曾用名映射`
                        : ""}
                      {preview.pending_hits > 0
                        ? `，待审队列命中 ${preview.pending_hits} 场`
                        : ""}
                    </Text>
                  </Space>
                )
              ) : null}
            </Card>

            <Card size="small">
              <Space direction="vertical" size={8} style={{ width: "100%" }}>
                <Text strong style={{ fontSize: 13 }}>
                  联动选项
                </Text>
                <Checkbox
                  checked={syncAliases}
                  onChange={(e) => setSyncAliases(e.target.checked)}
                >
                  同步更新关联的曾用名映射（把指向「{targetPlayer.player_name}」的规则改指向新名）
                </Checkbox>
                <Checkbox
                  checked={keepAlias}
                  onChange={(e) => setKeepAlias(e.target.checked)}
                >
                  将原名保存为曾用名映射（{targetPlayer.player_name} →{" "}
                  {trimmedNewName || "新名"}）
                </Checkbox>
                <Checkbox
                  checked={syncStaging}
                  onChange={(e) => setSyncStaging(e.target.checked)}
                >
                  同步修改采集待审队列中的同名座位
                </Checkbox>
              </Space>
            </Card>
          </Space>
        )}
      </Modal>
    </Space>
  );
}
