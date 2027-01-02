# TgtoDrive 插件合集

TgtoDrive（TTD）插件合集，作者 β（电视直播原仓库 xcgtb/tgto-aptv 迁移）。

| 插件 | 版本 | 干什么的 | 下载 |
|---|---|---|---|
| [栖影 HDHaven](ttd-hdhaven/) | v0.7.53 | 栖影资源站适配：影视探索搜 115/光鸭/ED2K/磁力并转存或离线，含每日签到、基础配置设置卡与机器人 `/hdhaven` 先 TMDB 匹配再搜片（匹配不到按片名搜）。 | [ttd-hdhaven-v0.7.53.zip](releases/ttd-hdhaven-v0.7.53.zip) |
| [追更订阅](ttd-chase-desk/) | v2.1.11 | 多路检索，自动补集追新并转存到所选网盘，支持 115/光鸭/123 多选和自动心跳。资源账本可按 Re0、栖影、聚影、盘搜查看转存、离线和积分记录。 | [ttd-chase-desk-v2.1.11.zip](releases/ttd-chase-desk-v2.1.11.zip) |
| [聚影 Juying](ttd-juying/) | v1.2.31 | 聚影资源站适配（作者 β）：影视探索搜聚影 115/光鸭/123/磁力/ED2K 资源（分页拉全、来源按开关，磁力离线目标可选 115/光鸭/123、ED2K 离线目标可选 115/光鸭）并转存，机器人 /juying 先 TMDB 匹配再搜片点选（匹配不到按片名搜），含自动心跳签到；安装可留空 Key，装完实用工具填 Key。 | [ttd-juying-v1.2.31.zip](releases/ttd-juying-v1.2.31.zip) |
| [随机选片转盘](ttd-wheel/) | v0.7.14 | 最近入库抽 8 部上海报转盘，停哪部看哪部，只读不转存、无需令牌。 | [ttd-wheel-v0.7.14.zip](releases/ttd-wheel-v0.7.14.zip) |
| [盘搜 PanSou](ttd-pansou/) | v0.2.31 | 盘搜资源接入影视探索+侧边栏搜索（作者 β）：来源只由右上角设置开关决定（关掉隐藏、打开弹出），检索115/123/光鸭/磁力/ED2K并转存，服务地址自动读本体配置，令牌只在实用工具配、侧栏标注已保存/未填。 | [ttd-pansou-v0.2.31.zip](releases/ttd-pansou-v0.2.31.zip) |
| [PT资源](ttd-pt/) | v0.1.6 | PT 站（NexusPHP）资源接入影视探索+侧边栏（作者 β）：搜免费种看免费到期、只下免费默认开，一键加入 qB 做种，账号密码登录免复制Cookie、端口守卫与已完成待秒传清单（不自动上传、不删种）。 | [ttd-pt-v0.1.6.zip](releases/ttd-pt-v0.1.6.zip) |
| [完整性守门分享](ttd-share-gate/) | v0.3.52 | 115 剧集按季/整部集齐才生成免转存分享 strm 并清理空壳，只认自有分享集齐、第三方全集也生成自有换旧引用，已集齐但新版画质明显更好时整季/整部洗版替换，自动心跳防重复放行。 | [ttd-share-gate-v0.3.52.zip](releases/ttd-share-gate-v0.3.52.zip) |
| [STRM 增量同步触发](strm-incremental-sync/) | v1.2.22 | 一键/定时/mdc webhook 触发全部手动增量组，任务冲突自动等待重试。 | [strm-incremental-sync-v1.2.22.zip](releases/strm-incremental-sync-v1.2.22.zip) |
| [APTV 电视直播](tgto-aptv/) | v1.3.2 | 电视直播虚拟库，31 分组 1939 频道，支持搜索与订阅更新，播放时自动刷新令牌。 | 虚拟库订阅，见下 |

## 安装

**工具箱插件（栖影/聚影/盘搜/追更/转盘/守门/增量）**：TTD v8.10.39+ 在「我的插件 → 插件市场」一键安装/更新（栖影/追更/守门/聚影启用后自动心跳每 5 分钟跑，不用再建定时计划）；或下载上表 zip（不要解压），到「实用工具 → 我的插件 → 导入插件」导入并勾信任，再按各插件 README 配置。追更详情页按钮靠注入，刷新仍没有时重启容器一次。

**电视直播（插件虚拟库）**：影视发现 → 插件虚拟库，添加订阅地址，读取目录后选目标 Emby 反代、勾「APTV 电视直播」保存，细节见 [tgto-aptv/README.md](tgto-aptv/README.md)。

```text
https://raw.githubusercontent.com/xcgtb/TgtoDrive-Plugins/main/tgto-aptv/subscription.json
```

上面是主入口（`tgto-aptv/` 子目录）。老订阅入口（原仓库及根目录旧地址）保留兼容、不再更新，老用户建议换主入口且只保留一个来源，避免重复入口。

## 注意

- 令牌只填在自己机器的插件设置里（明文存本机 settings.json，界面遮蔽），不要分享填了令牌的设置。
- 栖影授权换令牌及栖影、追更的栖影 API 调用通过 `relay.xclogc.top`。该服务会接收相关授权数据和栖影用户令牌，请在信任服务时使用。
- 各插件详细规则与默认值以各自 README 为准。

## 免责声明

本仓库插件仅供学习交流。资源均来自第三方站点，本仓库不存储、不提供任何资源内容；使用产生的积分消耗、账号风险（如限流、封禁）由使用者自行承担。与 TgtoDrive、栖影、聚影等官方无关，不保证插件长期可用。使用者应自行遵守法律法规与各站点规则，因使用本插件产生的后果与作者无关。
