SET NAMES utf8mb4;

CREATE DATABASE IF NOT EXISTS dw DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
GRANT ALL PRIVILEGES ON dw.* TO 'didilili'@'%';
USE dw;


-- 赛季维表：按开赛与结赛时间点（本地时区）划分赛季，如 S1、S2
DROP TABLE IF EXISTS dim_season;
CREATE TABLE dim_season
(
    season_code VARCHAR(16) PRIMARY KEY COMMENT '赛季编码，如：S1、S2',
    season_name VARCHAR(50) NOT NULL COMMENT '赛季名称，如：S1 赛季、S2 赛季',
    start_time  DATETIME    NOT NULL COMMENT '赛季开始时间（本地时区，含）',
    end_time    DATETIME    NULL     COMMENT '赛季结束时间（本地时区，不含）；NULL 表示未封顶/进行中',
    is_current  TINYINT     NOT NULL DEFAULT 0 COMMENT '是否为默认当前赛季：1=是，0=否',
    sort_order  INT         NOT NULL DEFAULT 1 COMMENT '前端展示排序权重，越小越靠前'
);

INSERT INTO dim_season (season_code, season_name, start_time, end_time, is_current, sort_order)
VALUES ('S1', 'S1 赛季', '2026-10-01 00:00:00', NULL, 1, 1),
       ('S2', 'S2 赛季', '2099-01-01 00:00:00', NULL, 0, 2);


-- 阵营维表：王牌对决中可被禁用的阵营（阵营隶属于英雄牌，主公不隶属阵营）
DROP TABLE IF EXISTS dim_faction;
CREATE TABLE dim_faction
(
    faction_name VARCHAR(20) PRIMARY KEY COMMENT '阵营名称，如：大河流域、逐鹿、日落海',
    is_enabled   TINYINT NOT NULL DEFAULT 1 COMMENT '是否启用：1=现役，0=已下架'
);

INSERT INTO dim_faction (faction_name, is_enabled)
VALUES ('大河流域', 1),
       ('逐鹿', 1),
       ('河洛', 1),
       ('日落海', 1),
       ('三分之地', 1),
       ('大河沧海', 0);


-- 主公维表：王牌对决中玩家选择的棋手（主公），完整目录含未登场主公
DROP TABLE IF EXISTS dim_lord;
CREATE TABLE dim_lord
(
    lord_name  VARCHAR(20) PRIMARY KEY COMMENT '主公（棋手）名称，如：阿离、乔汐、常小娥',
    is_enabled TINYINT NOT NULL DEFAULT 1 COMMENT '是否启用：1=现役可选，0=已下架'
);

INSERT INTO dim_lord (lord_name, is_enabled)
VALUES ('阿离', 1),
       ('乔汐', 1),
       ('常小娥', 1),
       ('庄小鱼', 1),
       ('马可', 1),
       ('白歌', 1),
       ('闹闹', 1),
       ('姜导', 1),
       ('香香', 1),
       ('瑶妹', 1),
       ('小妲己', 1),
       ('弈星', 1),
       ('武凤', 1),
       ('镜', 1),
       ('玉环', 1),
       ('昭君', 1),
       ('班叔', 1),
       ('孙小宾', 1),
       ('明先生', 1),
       ('安琪拉', 1),
       ('嬴律', 1),
       ('鸢', 1),
       ('姜奇', 1);


-- 对局事实表：一局王牌对决（6 人同场，赛前禁用一个阵营）
DROP TABLE IF EXISTS fact_match;
CREATE TABLE fact_match
(
    match_id       VARCHAR(20) PRIMARY KEY COMMENT '对局编号，格式：日期T小时-模式，如 2026-11-23T23-万象大赛',
    season         VARCHAR(16) NOT NULL DEFAULT 'S1' COMMENT '所属赛季编码，如 S1、S2，关联 dim_season.season_code',
    match_date     DATE        NOT NULL COMMENT '对局日期（本地时区）',
    slot_hour      TINYINT     NOT NULL COMMENT '对局小时（本地时区 0-23），取自对局开始时间，与 match_id 中 T 后的小时一致',
    banned_faction VARCHAR(20) NULL COMMENT '本场禁用的阵营，关联 dim_faction.faction_name；未禁用为 NULL',
    INDEX idx_season_date (season, match_date)
);


-- 对局玩家明细事实表：每局每位玩家的主公选择与最终名次
DROP TABLE IF EXISTS fact_match_player;
CREATE TABLE fact_match_player
(
    match_id        VARCHAR(20) NOT NULL COMMENT '对局编号，关联 fact_match.match_id',
    seat            TINYINT     NOT NULL COMMENT '座位号 1-6',
    player_name     VARCHAR(50) NOT NULL COMMENT '玩家昵称，如：小祥、世薄情',
    lord_name       VARCHAR(20) NOT NULL COMMENT '本局使用的主公，关联 dim_lord.lord_name',
    final_place     TINYINT     NOT NULL COMMENT '最终名次 1-6，1=冠军（吃鸡），前 3 名算上分',
    PRIMARY KEY (match_id, seat)
);
