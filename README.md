# TgtoDrive 插件合集

TgtoDrive（TTD）插件合集，作者 β（电视直播原仓库 xcgtb/tgto-aptv 迁移）。

| 插件 | 版本 | 干什么的 | 下载 |
|---|---|---|---|
| [追更订阅](ttd-chase-desk/) | v1.7.0 | 声明式侧边栏（TTD v8.10.37+，市场一键安装，升级不掉入口）；影视发现里追剧，有新集自动转存；115/光鸭/123 可多选同追一部，集数最新优先、不重复解锁；v1.6.0 联动栖影 HDHaven（源码不内置应用凭证，完整包见下载） | [ttd-chase-desk-v1.7.0.zip](releases/ttd-chase-desk-v1.7.0.zip) |
| [栖影 HDHaven](ttd-hdhaven/) | v0.4.4 | 栖影站点适配：影视探索与 Re0 并排，115/光鸭资源；基础配置点登录自动授权（v0.4.4 修复授权失败），内网 http 授权不了可用设置页手动粘贴回调兜底，检索显示积分不扣、点转存/复制确认才扣，机器人/频道转发识别，普通/赌狗每日签到+通知 | [ttd-hdhaven-v0.4.4.zip](releases/ttd-hdhaven-v0.4.4.zip) |
| [随机选片转盘](ttd-wheel/) | v0.7.0 | 自定义侧边栏页面（TTD v8.10.37+），海报转盘动画回归；不知道看啥？最近入库 50 部抽 8 部海报上转盘，开转停哪部看哪部；只读不转存、无需令牌 | [ttd-wheel-v0.7.0.zip](releases/ttd-wheel-v0.7.0.zip) |
| [完整性守门分享](ttd-share-gate/) | v0.3.5 | 只做 115：监控目录电影直接放行、剧集整部完结集齐或已入库每一季集齐（v0.3.5 按季判定：直连 TMDB 拿每季集数，只存一季的长剧该季集齐无缺号即放行，多季混合有一季缺集整部不放行）才生成免转存分享 strm 并删源进回收站；网盘侧空壳（含 mediainfo.json）和本地普通 strm 自动清理，分享侧只读不碰；批次结束自动通知 Emby 路径级增量刷新 | [ttd-share-gate-v0.3.5.zip](releases/ttd-share-gate-v0.3.5.zip) |
| [STRM 增量同步触发](strm-incremental-sync/) | v1.2.0 | 一键触发本体「手动增量同步」全部已保存组（115/123/光鸭），任务冲突自动等待重试，可配 mdc webhook | [strm-incremental-sync-v1.2.0.zip](releases/strm-incremental-sync-v1.2.0.zip) |
| [APTV 电视直播](tgto-aptv/) | v1.2.1 | 插件虚拟库电视直播，32 分组 2041 频道，本地频道索引支持搜索与订阅更新 | 虚拟库订阅，见下 |

## 安装方法（工具箱插件：追更/栖影/转盘/守门/增量）

1. TTD v8.10.37+ 直接在「我的插件 → 插件市场」一键安装/更新；或点上表「下载」zip 手动导入（不要解压）
2. TgtoDrive → 实用工具 → 我的插件 → 导入该 zip 文件，勾信任代码确认
3. 按各插件目录里的 README 分步教程配置（令牌、定时等）
4. 追更 v1.7.0、转盘 v0.6.0 为声明式侧边栏，安装后入口自动出现，升级本体不掉、无需重启（需 TTD v8.10.37+）

## 安装方法（电视直播，插件虚拟库）

影视发现 → 插件虚拟库，添加订阅地址：

```text
https://raw.githubusercontent.com/xcgtb/TgtoDrive-Plugins/main/tgto-aptv/subscription.json
```

读取目录后选择目标 Emby 反代，勾选「APTV 电视直播」保存。细节见 [tgto-aptv/README.md](tgto-aptv/README.md)。

## 注意

- 令牌只填在自己机器的插件设置里（明文存本机 settings.json，界面遮蔽），不要把填了令牌的设置分享出去
- 各插件详细规则、设置默认值以各自 README 为准
