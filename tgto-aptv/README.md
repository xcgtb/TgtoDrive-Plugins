# TGTO 电视直播 v1.3.2

当前主发布入口为本目录：31 个分组，1939 个频道（版本与频道数以 `subscription.json` / 插件包为准，构建时一并生成）。

供 TgtoDrive「插件虚拟库」使用的 APTV 频道插件。插件在本地查找频道和播放地址，支持分组、分页及搜索。播放器仍需连接频道源站。

## 接入

在「影视发现 → 插件虚拟库」添加下面的订阅地址，读取目录后选择目标 Emby 反代，勾选「APTV 电视直播」并保存。

```text
https://raw.githubusercontent.com/xcgtb/TgtoDrive-Plugins/main/tgto-aptv/subscription.json
```

也可以直接填写[单个插件地址](https://raw.githubusercontent.com/xcgtb/TgtoDrive-Plugins/main/tgto-aptv/packages/aptv.idjplugin)。两个地址任选其一。此前使用本地上传版的用户，切换时请只保留一个来源，避免出现重复入口。

老订阅入口（原仓库 `xcgtb/tgto-aptv` 及根目录旧地址）保留兼容、不再更新版本与频道表；老用户建议换成上面主入口，换时只保留一个来源。

## 更新方式

TGTO 可以按设置的周期检查 GitHub 版本。频道表随安装包发布，源站变更不会实时反映到已安装的版本。播放时自动刷新令牌：并发播放合并为一次刷新，刷新超时或失败后冷却 60 秒再试，期间优先用上次成功地址、没有则用包内地址，不阻塞播放。仓库仅提供频道索引和插件代码，不存储视频。频道的可用性、访问范围和播放速度取决于源站、服务器和客户端。请在有权访问的范围内使用。

## 本地构建

使用 Node.js 20 或更新版本。准备相同格式的 APTV M3U 文件并指定新版本号。构建程序会校验频道 ID 和地址结构，生成订阅目录、插件包及入口脚本的 SHA-256 校验值。请勿提交私人订阅或含个人凭据的地址。

```sh
node build.mjs playlist.m3u 1.3.3
node check.mjs
```

发布时一并更新 `subscription.json` 和 `packages/aptv.idjplugin`（示例版本号按实际递增；只改播放代码也要递增，否则已装用户不会更新）。构建脚本已指向主仓库 `xcgtb/TgtoDrive-Plugins`；使用自己的仓库时，还需相应修改构建脚本中的目录地址和作者。
