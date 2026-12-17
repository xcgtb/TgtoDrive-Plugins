# TgtoDrive 插件合集

TgtoDrive（TTD）插件合集，作者 β（增量同步为原作者 shared 收录，电视直播原仓库 xcgtb/tgto-aptv 迁移）。

| 插件 | 版本 | 干什么的 |
|---|---|---|
| [追更订阅](ttd-chase-desk/) | v1.5.0 | 影视发现里追剧，有新集自动转存；115/光鸭/123 可多选同追一部，集数最新优先、不重复解锁 |
| [随机选片转盘](ttd-wheel/) | v0.5.2 | 不知道看啥？最近入库 50 部抽 8 部海报上转盘，开转停哪部看哪部；只读不转存、无需令牌 |
| [完整性守门分享](ttd-share-gate/) | v0.2.6 | 只做 115：监控目录电影直接放行、剧集等 TMDB 完结+集齐才生成免转存分享 strm 并删源进回收站；空壳和本地普通 strm 自动清理 |
| [STRM 增量同步触发](strm-incremental-sync/) | v1.2.0 | 一键触发本体「手动增量同步」全部已保存组（115/123/光鸭），任务冲突自动等待重试，可配 mdc webhook |
| [APTV 电视直播](tgto-aptv/) | v1.2.1 | 插件虚拟库电视直播，32 分组 2041 频道，本地频道索引支持搜索与订阅更新 |

## 插件市场订阅（单个订阅，不要合集）

TgtoDrive → 实用工具 → 我的插件 → 插件市场 → 来源设置：仓库填 `xcgtb/TgtoDrive-Plugins`，分支填 `main`，目录路径填对应插件那一行（不要填完整链接）：

| 插件 | 目录路径 | raw 链接 |
|---|---|---|
| 追更订阅 | `ttd-chase-desk/plugins.json` | https://raw.githubusercontent.com/xcgtb/TgtoDrive-Plugins/main/ttd-chase-desk/plugins.json |
| 随机选片转盘 | `ttd-wheel/plugins.json` | https://raw.githubusercontent.com/xcgtb/TgtoDrive-Plugins/main/ttd-wheel/plugins.json |
| 完整性守门分享 | `ttd-share-gate/plugins.json` | https://raw.githubusercontent.com/xcgtb/TgtoDrive-Plugins/main/ttd-share-gate/plugins.json |
| STRM 增量同步 | `strm-incremental-sync/plugins.json` | https://raw.githubusercontent.com/xcgtb/TgtoDrive-Plugins/main/strm-incremental-sync/plugins.json |

电视直播是插件虚拟库，不走插件市场订阅，订阅方式见下面「安装方法（电视直播）」。

## 安装方法（工具箱插件：追更/转盘/守门/增量）

1. 把对应目录的 `plugin.py` + `plugin.json` 打成 zip（或用发布 zip 包）
2. TgtoDrive → 实用工具 → 我的插件 → 导入 zip，勾信任代码确认
3. 按各插件目录里的 README 分步教程配置（令牌、定时等）
4. 追更、转盘装侧边栏入口后需重启 TgtoDrive 容器一次；本体升级后入口消失，重新运行安装+重启

## 安装方法（电视直播，插件虚拟库）

影视发现 → 插件虚拟库，添加订阅地址：

```text
https://raw.githubusercontent.com/xcgtb/TgtoDrive-Plugins/main/tgto-aptv/subscription.json
```

读取目录后选择目标 Emby 反代，勾选「APTV 电视直播」保存。细节见 [tgto-aptv/README.md](tgto-aptv/README.md)。

## 注意

- 令牌只填在自己机器的插件设置里（明文存本机 settings.json，界面遮蔽），不要把填了令牌的设置分享出去
- 各插件详细规则、设置默认值以各自 README 为准
