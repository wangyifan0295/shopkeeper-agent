/**
 * 采集审核页（二期）
 * 外部新对局 → 待审 → 入库的可视化流水线，替代原命令行三步流程：
 * - 顶部：「拉取最新未入库对局」+ 状态筛选（待审 / 含警告 / 已就绪 / 已忽略）
 * - 主体：每场一张卡片（3 × 2 战果网格复用对局管理样式），
 *   警告座位橙红描边、来源微标（本名 / 曾用名 / 映射 / 指认 / 按名保留）
 * - 点击任意座位弹出指认浮层：仅本场借号，或写入全局曾用名映射
 * - 勾选批量入库 / 一键入库全部无冲突场次 / 忽略废局
 */
import {
  CloudDownloadOutlined,
  ReloadOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import {
  App as AntdApp,
  AutoComplete,
  Badge,
  Button,
  Card,
  Checkbox,
  Input,
  Popconfirm,
  Popover,
  Segmented,
  Space,
  Spin,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import {
  assignStagingSeat,
  commitStaging,
  fetchPublicPlayerOptions,
  fetchStaging,
  ignoreStaging,
  ingestFetch,
} from "../adminApi";
import type { StagingMatch, StagingSeat, SeatWarning } from "../types";

const { Text } = Typography;

/** 待审列表每页场数：3 列 × 2 行战果网格卡片，一屏三张对齐布局 */
const STAGING_PAGE_SIZE = 9;

/** 状态筛选 */
type StatusFilter = "all" | "warning" | "clean" | "ignored";

/** 座位来源 -> 微标文案与配色 */
const SOURCE_META: Record<string, { label: string; color: string }> = {
  direct: { label: "本名", color: "default" },
  identity: { label: "曾用名归一", color: "cyan" },
  alias: { label: "映射规则", color: "green" },
  manual: { label: "本场指认", color: "blue" },
  kept: { label: "按名保留", color: "default" },
};

/** 座位警告 -> 提示文案 */
const WARNING_META: Record<SeatWarning, { label: string; hint: string }> = {
  ambiguous_name: {
    label: "同名多人",
    hint: "该昵称被多位选手用过，档案无法唯一归属，请人工指认",
  },
  unmapped_name: {
    label: "无档案",
    hint: "该昵称在站点选手目录中查无此人，请人工核对",
  },
  new_player: {
    label: "库外新选手",
    hint: "该选手是库内首次出现的新昵称，确认后入库即可",
  },
  unknown_lord: {
    label: "未收录棋手",
    hint: "该棋手不在 dim_lord 目录，请先到维表配置补录后再入库",
  },
  unknown_faction: {
    label: "未收录阵营",
    hint: "该禁用阵营不在 dim_faction 目录，请先到维表配置补录后再入库",
  },
  duplicated_in_match: {
    label: "同场重名",
    hint: "同场出现重复昵称（多为借号），请先完成指认再入库",
  },
  no_season_window: {
    label: "无归属赛季",
    hint: "对局日期不在任何赛季时间窗口内，请先补建赛季",
  },
};

export function IngestAdminPage() {
  const { message, modal } = AntdApp.useApp();
  const [rows, setRows] = useState<StagingMatch[]>([]);
  const [stats, setStats] = useState({
    pending: 0,
    pending_warning: 0,
    ignored: 0,
  });
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [fetching, setFetching] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [filter, setFilter] = useState<StatusFilter>("all");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [players, setPlayers] = useState<string[]>([]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const status = filter === "ignored" ? "ignored" : "pending";
      const warningFilter =
        filter === "warning" ? "warning" : filter === "clean" ? "clean" : "";
      const data = await fetchStaging({
        status,
        warningFilter,
        page,
        pageSize: STAGING_PAGE_SIZE,
      });
      setRows(data.rows);
      setStats(data.stats);
      setTotal(data.total);
      setSelected(new Set());
    } catch (error) {
      message.error(error instanceof Error ? error.message : "待审列表加载失败");
    } finally {
      setLoading(false);
    }
  }, [filter, page, message]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    fetchPublicPlayerOptions()
      .then(setPlayers)
      .catch(() => undefined);
  }, []);

  const handleFetch = async () => {
    setFetching(true);
    try {
      const result = await ingestFetch();
      message.success(result.message);
      setPage(1);
      void load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "拉取失败");
    } finally {
      setFetching(false);
    }
  };

  const toggleSelect = (matchId: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(matchId)) next.delete(matchId);
      else next.add(matchId);
      return next;
    });
  };

  const handleCommit = async (matchIds: string[]) => {
    setCommitting(true);
    try {
      const result = await commitStaging(matchIds);
      if (result.failed > 0) {
        const failedDetail = result.detail
          .filter((item) => item.error)
          .map((item) => `${item.match_id}：${item.error}`)
          .join("；");
        modal.warning({
          title: `入库 ${result.committed} 场，${result.failed} 场校验失败`,
          content: failedDetail.slice(0, 500),
        });
      } else {
        message.success(
          `已入库 ${result.committed} 场，胜率预测与问数索引已刷新`,
        );
      }
      setPage(1);
      void load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "入库失败");
    } finally {
      setCommitting(false);
    }
  };

  const handleIgnore = async (matchIds: string[], ignored: boolean) => {
    try {
      const result = await ignoreStaging(matchIds, ignored);
      message.success(`已${ignored ? "忽略" : "恢复待审"} ${result.updated} 场`);
      void load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "操作失败");
    }
  };

  const handleAssign = async (
    match: StagingMatch,
    seat: StagingSeat,
    playerName: string,
    scope: "match" | "global",
    note: string,
  ) => {
    try {
      const result = await assignStagingSeat({
        match_id: match.match_id,
        seat: seat.seat,
        player_name: playerName,
        scope,
        note,
      });
      message.success(
        `已指认 ${seat.seat} 号位为 ${playerName}` +
          (result.refreshed_staging
            ? `，并联动刷新 ${result.refreshed_staging} 场待审对局`
            : ""),
      );
      void load();
    } catch (error) {
      // 抛回给浮层：失败时保持浮层打开，方便管理员就地修正后重试
      message.error(error instanceof Error ? error.message : "指认失败");
      throw error;
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Card size="small" styles={{ body: { padding: "12px 16px" } }}>
        <Space wrap size={12}>
          <Button
            type="primary"
            icon={<CloudDownloadOutlined />}
            loading={fetching}
            onClick={() => void handleFetch()}
          >
            拉取最新未入库对局
          </Button>
          <Segmented<StatusFilter>
            value={filter}
            onChange={(value) => {
              setFilter(value);
              setPage(1);
            }}
            options={[
              { label: `全部待审 (${stats.pending})`, value: "all" },
              { label: `需核对 (${stats.pending_warning})`, value: "warning" },
              {
                label: `已就绪 (${stats.pending - stats.pending_warning})`,
                value: "clean",
              },
              { label: `已忽略 (${stats.ignored})`, value: "ignored" },
            ]}
          />
          {filter !== "ignored" && (
            <Space>
              <Button
                icon={<ThunderboltOutlined />}
                loading={committing}
                disabled={
                  selected.size === 0 &&
                  stats.pending - stats.pending_warning <= 0
                }
                onClick={() =>
                  selected.size > 0
                    ? void handleCommit([...selected])
                    : void handleCommit([])
                }
              >
                {selected.size > 0
                  ? `入库选中 (${selected.size})`
                  : "一键入库全部无冲突场次"}
              </Button>
              {selected.size > 0 && (
                <Popconfirm
                  title={`忽略选中的 ${selected.size} 场？`}
                  description="忽略后下次拉取不再重复弹出，可随时在已忽略列表恢复。"
                  okText="确认忽略"
                  okButtonProps={{ danger: true }}
                  cancelText="取消"
                  onConfirm={() => void handleIgnore([...selected], true)}
                >
                  <Button danger>忽略选中</Button>
                </Popconfirm>
              )}
              <Button icon={<ReloadOutlined />} onClick={() => void load()} />
            </Space>
          )}
        </Space>
      </Card>

      {loading ? (
        <div style={{ textAlign: "center", padding: 60 }}>
          <Spin size="large" />
        </div>
      ) : rows.length === 0 ? (
        <Card styles={{ body: { textAlign: "center", padding: 60 } }}>
          <Text type="secondary">
            {filter === "ignored"
              ? "暂无已忽略的对局"
              : "暂无待审对局，点击上方「拉取最新未入库对局」检查更新"}
          </Text>
        </Card>
      ) : (
        <Space direction="vertical" size={12} style={{ width: "100%" }}>
          {rows.map((match) => (
            <Card
              key={match.match_id}
              size="small"
              styles={{ body: { padding: "12px 16px" } }}
              title={
                <Space size={10} wrap>
                  {match.status === "pending" ? (
                    <Checkbox
                      checked={selected.has(match.match_id)}
                      onChange={() => toggleSelect(match.match_id)}
                    />
                  ) : null}
                  <Text strong>{match.match_id}</Text>
                  {match.season ? (
                    <Tag color="geekblue">{match.season}</Tag>
                  ) : (
                    <Tag color="red">无赛季</Tag>
                  )}
                  <Text type="secondary">
                    {match.match_date} {match.slot_hour}点
                  </Text>
                  {match.banned_faction ? (
                    <Tag color="volcano">禁 {match.banned_faction}</Tag>
                  ) : (
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      无禁用
                    </Text>
                  )}
                  {match.has_warning === 1 && (
                    <Badge count={countWarnings(match)} color="orange">
                      <Tag color="orange">需核对</Tag>
                    </Badge>
                  )}
                  {match.status === "ignored" && (
                    <Button
                      size="small"
                      type="link"
                      onClick={() => void handleIgnore([match.match_id], false)}
                    >
                      恢复待审
                    </Button>
                  )}
                </Space>
              }
              loading={loading}
            >
              <div className="admin-result-grid">
                {match.seats.map((seat) => (
                  <SeatCard
                    key={seat.seat}
                    match={match}
                    seat={seat}
                    players={players}
                    onAssign={handleAssign}
                  />
                ))}
              </div>
            </Card>
          ))}

          {total > STAGING_PAGE_SIZE && (
            <Space style={{ justifyContent: "center", width: "100%" }}>
              <Button
                disabled={page <= 1}
                onClick={() => setPage((prev) => prev - 1)}
              >
                上一页
              </Button>
              <Text type="secondary">
                第 {page} / {Math.ceil(total / STAGING_PAGE_SIZE)} 页（共 {total} 场）
              </Text>
              <Button
                disabled={page >= Math.ceil(total / STAGING_PAGE_SIZE)}
                onClick={() => setPage((prev) => prev + 1)}
              >
                下一页
              </Button>
            </Space>
          )}
        </Space>
      )}
    </Space>
  );
}

/** 一场对局内的警告座位总数（卡片标题徽章用） */
function countWarnings(match: StagingMatch): number {
  return match.seats.filter((seat) => seat.warnings.length > 0).length;
}

/**
 * 单个座位卡：复用对局管理的战果网格样式。
 * 点击弹出指认浮层：带历史选手自动补全 + 仅本场 / 全局映射二选一。
 */
function SeatCard({
  match,
  seat,
  players,
  onAssign,
}: {
  match: StagingMatch;
  seat: StagingSeat;
  players: string[];
  onAssign: (
    match: StagingMatch,
    seat: StagingSeat,
    playerName: string,
    scope: "match" | "global",
    note: string,
  ) => Promise<void>;
}) {
  const tierClass =
    seat.final_place === 1
      ? "admin-seat-card--top1"
      : seat.final_place <= 3
        ? "admin-seat-card--top3"
        : "admin-seat-card--bottom";
  const hasWarning = seat.warnings.length > 0;
  const sourceMeta = SOURCE_META[seat.source] ?? SOURCE_META.kept;

  const card = (
    <div
      className={`admin-seat-card ${tierClass}`}
      style={hasWarning ? { borderColor: "#f59e0b", boxShadow: "0 0 0 1px rgba(245, 158, 11, 0.3)" } : undefined}
    >
      <span className="admin-rank-badge">{seat.final_place}</span>
      <span className="admin-seat-player">{seat.player_name}</span>
      <span className="admin-seat-lord">{seat.lord_name}</span>
      <Tooltip title={`${sourceMeta.label}${seat.assigned_from ? `（原 ${seat.assigned_from}）` : ""}`}>
        <Tag
          color={sourceMeta.color}
          style={{ marginInlineEnd: 0, fontSize: 10, lineHeight: "16px", padding: "0 4px" }}
        >
          {sourceMeta.label}
        </Tag>
      </Tooltip>
      {hasWarning && (
        <Tooltip
          title={seat.warnings
            .map((code) => WARNING_META[code])
            .map((meta) => `${meta.label}：${meta.hint}`)
            .join("\n")}
        >
          <Tag
            color="orange"
            style={{ marginInlineEnd: 0, fontSize: 10, lineHeight: "16px", padding: "0 4px" }}
          >
            {seat.warnings.length}警
          </Tag>
        </Tooltip>
      )}
    </div>
  );

  if (match.status !== "pending") {
    return card;
  }
  return (
    <AssignPopover
      match={match}
      seat={seat}
      players={players}
      onAssign={onAssign}
    >
      {card}
    </AssignPopover>
  );
}

/** 指认浮层：输入真实选手 + 保存模式二选一 */
function AssignPopover({
  match,
  seat,
  players,
  onAssign,
  children,
}: {
  match: StagingMatch;
  seat: StagingSeat;
  players: string[];
  onAssign: (
    match: StagingMatch,
    seat: StagingSeat,
    playerName: string,
    scope: "match" | "global",
    note: string,
  ) => Promise<void>;
  children: ReactNode;
}) {
  const [playerName, setPlayerName] = useState(seat.player_name);
  const [scope, setScope] = useState<"match" | "global">("match");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [open, setOpen] = useState(false);
  const { message } = AntdApp.useApp();

  // 打开浮层时重置为当前座位名，避免上次残留
  const handleOpenChange = (next: boolean) => {
    if (next) {
      setPlayerName(seat.player_name);
      setScope("match");
      setNote("");
    }
    setOpen(next);
  };

  const handleSave = async () => {
    const cleaned = playerName.trim();
    if (!cleaned) {
      message.warning("请输入选手昵称");
      return;
    }
    const origin = (seat.origin_name ?? seat.assigned_from ?? seat.player_name).trim();
    if (cleaned === origin && scope === "global") {
      message.warning("原始昵称与标准名相同，改回原名请使用「仅本场」指认");
      return;
    }
    setSaving(true);
    try {
      await onAssign(match, seat, cleaned, scope, note.trim());
      setOpen(false);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Popover
      open={open}
      onOpenChange={handleOpenChange}
      trigger="click"
      content={
        <Space direction="vertical" size={8} style={{ width: 300 }}>
          <Text type="secondary" style={{ fontSize: 12 }}>
            {seat.seat} 号位 · 当前：{seat.player_name}（
            {SOURCE_META[seat.source]?.label ?? "按名保留"}
            {seat.assigned_from ? `，原 ${seat.assigned_from}` : ""}）
          </Text>
          <AutoComplete
            style={{ width: "100%" }}
            value={playerName}
            onChange={setPlayerName}
            options={players.map((name) => ({ value: name }))}
            filterOption={(input, option) => (option?.value ?? "").includes(input)}
            placeholder="输入或选择真实选手"
          />
          <Segmented<"match" | "global">
            block
            value={scope}
            onChange={setScope}
            options={[
              { label: "仅本场（借号/代打）", value: "match" },
              { label: "设为全局曾用名", value: "global" },
            ]}
          />
          {scope === "global" && (
            <Input
              size="small"
              placeholder="备注（如：某主播小号）"
              maxLength={255}
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          )}
          <Space style={{ justifyContent: "flex-end", width: "100%" }}>
            <Button size="small" onClick={() => setOpen(false)}>
              取消
            </Button>
            <Button
              type="primary"
              size="small"
              loading={saving}
              onClick={() => void handleSave()}
            >
              保存
            </Button>
          </Space>
        </Space>
      }
    >
      {children}
    </Popover>
  );
}
