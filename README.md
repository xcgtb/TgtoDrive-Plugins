# TgtoDrive 插件合集

TgtoDrive（TTD）插件合集，作者 β（电视直播原仓库 xcgtb/tgto-aptv 迁移）。

| 插件 | 版本 | 干什么的 | 下载 |
|---|---|---|---|
| [栖影 HDHaven](ttd-hdhaven/) | v0.7.17 | 栖影资源站适配：影视探索搜 115/光鸭/ED2K/磁力并转存或离线，含每日签到、基础配置设置卡与机器人 `/hdhaven` 搜片。 | [ttd-hdhaven-v0.7.17.zip](releases/ttd-hdhaven-v0.7.17.zip) |
| [追更订阅](ttd-chase-desk/) | v1.10.17 | 追剧自动搜新集转存，115/光鸭/123 可多选、集数最新优先不重复解锁，可联动栖影，自动心跳。 | [ttd-chase-desk-v1.10.17.zip](releases/ttd-chase-desk-v1.10.17.zip) |
| [聚影 Juying](ttd-juying/) | v1.1.3 | 聚影资源站适配（作者 G od、执风）：影视探索搜 115/光鸭/磁力/电驴，含每日签到与通知，填自己的聚影 API Key。 | [ttd-juying-v1.1.3.zip](releases/ttd-juying-v1.1.3.zip) |
| [随机选片转盘](ttd-wheel/) | v0.7.4 | 最近入库 50 部抽 8 部上海报转盘，停哪部看哪部，只读不转存、无需令牌。 | [ttd-wheel-v0.7.4.zip](releases/ttd-wheel-v0.7.4.zip) |
| [夜航酒馆](ttd-nightbar/) | v2.3.0 | 聚会游戏（作者 β）：转盘（拖拽滑动/自定义选项/接龙炸弹）、国王牌（换指令/自拟）、真心话大冒险（自加题目/抽搭档，18+含情趣骰子/体位卡/场景）、成人飞行棋蛇形36格（只有18+版），遮屏+音效开关，罚酒记杯，纯前端无需令牌。 | [ttd-nightbar-v2.3.0.zip](releases/ttd-nightbar-v2.3.0.zip) |
| [盘搜 PanSou](ttd-pansou/) | v0.2.5 | 盘搜资源接入影视探索+侧边栏搜索（作者 β）：检索115/123/磁力/ED2K并转存，服务地址自动读本体配置。 | [ttd-pansou-v0.2.5.zip](releases/ttd-pansou-v0.2.5.zip) |
| [完整性守门分享](ttd-share-gate/) | v0.3.18 | 115 剧集按季/整部集齐才生成免转存分享 strm 并清理空壳，分享侧不碰，自动心跳防重复放行。 | [ttd-share-gate-v0.3.18.zip](releases/ttd-share-gate-v0.3.18.zip) |
| [STRM 增量同步触发](strm-incremental-sync/) | v1.2.8 | 一键/定时/mdc webhook 触发全部手动增量组，任务冲突自动等待重试。 | [strm-incremental-sync-v1.2.8.zip](releases/strm-incremental-sync-v1.2.8.zip) |
| [APTV 电视直播](tgto-aptv/) | v1.3.2 | 电视直播虚拟库，31 分组 1939 频道，支持搜索与订阅更新，播放时自动刷新令牌。 | 虚拟库订阅，见下 |

## 安装

**工具箱插件（栖影/聚影/追更/转盘/夜航酒馆/守门/增量）**：TTD v8.10.39+ 在「我的插件 → 插件市场」一键安装/更新（栖影/追更/守门启用后自动心跳每 5 分钟跑，不用再建定时计划）；或下载上表 zip（不要解压），到「实用工具 → 我的插件 → 导入插件」导入并勾信任，再按各插件 README 配置。追更详情页按钮靠注入，刷新仍没有时重启容器一次。

**电视直播（插件虚拟库）**：影视发现 → 插件虚拟库，添加订阅地址，读取目录后选目标 Emby 反代、勾「APTV 电视直播」保存，细节见 [tgto-aptv/README.md](tgto-aptv/README.md)。

```text
https://raw.githubusercontent.com/xcgtb/TgtoDrive-Plugins/main/tgto-aptv/subscription.json
```

上面是主入口（`tgto-aptv/` 子目录）。老订阅入口（原仓库及根目录旧地址）保留兼容、不再更新，老用户建议换主入口且只保留一个来源，避免重复入口。

## 注意

- 令牌只填在自己机器的插件设置里（明文存本机 settings.json，界面遮蔽），不要分享填了令牌的设置。
- 各插件详细规则与默认值以各自 README 为准。
