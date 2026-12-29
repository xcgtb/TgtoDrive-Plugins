# 插件市场：使用与发布

打开市场即可浏览内置来源的插件。维护者在[频道清单](https://t.me/TgtoDriveUpdate/605)发布公开 GitHub 仓库，容器读取各仓库默认分支，自动识别目录和安装包。无需登录 TG 或 GitHub。用户仍需核对来源并确认信任才能安装。

欢迎优质插件作者加入 [TG 交流群](https://t.me/TgtoDriveChat) 提交作品，审核通过后，插件来源将收录到内置市场。

### 维护频道清单

只编辑上述同一条消息。首尾标记之间每行填写一个仓库的公开首页、作者和 TG 用户名，用英文竖线分隔，最多 20 个不同仓库。示例使用占位值。

```text
[TTD-PLUGINS-V1]
https://github.com/example/plugins | 作者名 | @example
[/TTD-PLUGINS-V1]
```

打开市场、切回页面及市场可见期间每分钟自动同步频道名单。插件版本缓存 30 分钟，「刷新插件目录」会立即重新获取名单及版本。删除某行后该来源随下一次同步移除，已安装插件及单独保存的自定义来源保留。保留两个标记并清空中间内容可清空频道来源。消息格式错误或网络暂时不可用时保留上次有效清单，内置插件安装前会再次核对频道。用户不能通过市场接口修改频道清单。

### 没有市场索引的插件合集

保留默认路径 `plugins.json` 即可。首次读取返回 HTTP 404 时，市场会从 `codeload.github.com` 获取同仓库、同分支的快照，在内存中检查根目录和 `releases/`、`packages/`、`dist/` 中的 ZIP，以及包含 `plugin.json` 和 Python 入口的子目录。相同 ID 优先使用作者打包的最高版本 ZIP。没有包时，从对应目录生成稳定的 ZIP。填写 `子目录/plugin.json` 可以单独订阅该插件。虚拟库订阅（如 APTV 的 `subscription.json`）请在「影视发现 → 插件虚拟库」添加。

详情会显示真实包路径和本机计算的 SHA-256。确认安装时重新获取快照并核对插件 ID、版本、大小及摘要。摘要用于发现两次读取之间的变化，不能证明作者身份。快照下载上限 20 MiB，展开内容最多 80 MiB、5000 项，候选清单和 ZIP 合计最多 200 个。过大的仓库请使用标准市场或手动导入。已成功读取过的标准索引暂时失效时保留缓存，避免绕过下架决定。遇到其他下载错误请核对分支、路径大小写和网络。

## 用户如何安装

1. 打开「实用工具 → 我的插件 → 插件市场」。
2. 可直接选择内置插件。添加自定义来源时，在「配置 GitHub 市场来源」填写维护者提供的 `账号/仓库名` 或公开的 GitHub 仓库首页地址。分支默认 `main`，目录路径默认 `plugins.json`。需要时按维护者说明修改。不要填写下载链接或私人 Token。
3. 保存并加载，使用「新增来源」添加其他市场，最多 20 个；列表支持编辑、移除，使用搜索、分类、来源过滤查看插件。详情会列出作者、选中市场来源、当前版本、依赖要求及 SHA-256。
4. 确认信任后安装，完成后在「我的插件」打开、填写参数、点击运行。前端由插件清单自动生成，不需要安装浏览器扩展。
5. 已安装插件会显示版本。市场发布较新版本时可以选择更新，明确确认覆盖后保留已有数据与启停状态。启用后会按插件声明的心跳计划运行，依赖需提前安装。

插件具有容器服务账户的文件、环境变量与网络权限。目录收录和文件校验不等同于权限沙箱，请阅读来源和说明。插件需要调用项目接口时，自行在 OpenAPI 页面创建凭据并配置，市场不会自动分配 Token。

自定义来源保存在 `/app/db/toolbox/marketplace/state.json`，频道清单与目录缓存另存于同目录的 `featured*.json`，随现有 `/app/db` 持久卷保存。容器可设置 `TGTO_PLUGIN_MARKET_REPOSITORY=账号/仓库名` 提供默认自定义来源，页面显式保存的设置优先。

## 更新与故障提示

- 每个来源的目录缓存有效期为 30 分钟，支持手动刷新全部来源。某个来源失败保留该来源缓存，其他来源正常加载；失败信息分别展示。重复插件 ID 可以出现在不同市场，安装使用用户选中条目的来源。
- 每次安装前重新读取目录，确保所选 ID、版本及 SHA-256 未改变、未被撤回。断网或目录已变化时停止安装，请刷新后再确认；不会静默安装另一版本。
- 下载检查文件大小及 SHA-256，并核对包内清单的 ID、版本。校验失败不覆盖旧插件，不能通过改扩展名绕过格式验证。
- 缺少依赖、Python 版本不满足或本机解码器不可用时不能安装。请升级到完整容器或选择兼容插件，不要直接改主项目依赖。
- GitHub 不可达时可以手动导入已取得、可信的插件文件。当前不支持私人仓库、任意镜像地址或带 Token 的下载地址。
- 目录下载访问 raw.githubusercontent.com，附件通常从 github.com 跳转至 release-assets.githubusercontent.com 或 objects.githubusercontent.com。目录可刷新并不表示这些附件域名可达。优先使用全局 Web 代理（ENV_WEB_PROXY），未指定时遵循系统 HTTP_PROXY/HTTPS_PROXY/NO_PROXY；支持 REQUESTS_CA_BUNDLE/CURL_CA_BUNDLE 指定证书，保留证书校验，不继承 netrc 的账号密码。附件入口失败会尝试 api.github.com 的 Release API，再校验大小和 SHA-256。错误会区分超时、代理失败、TLS 失败或 HTTP 状态；服务器仍需有至少一条可达的下载路径。
- 被撤回的版本不再允许新安装。已安装副本不会被远程删除；自行停用、卸载或换用修复版本。

## 维护者如何建立市场

项目提供 `plugin-marketplace-template/`，将该目录内容（包括 `.github`）复制到一个新建的公开 GitHub 仓库根目录。默认分支使用 `main`，保留根目录 `plugins.json`。空目录是合法状态，用户会看到暂无插件。

模板包含：目录文件、文本处理示例、静态检查与打包脚本、Pull Request 校验工作流、手动发布工作流，以及详细 README。它们只在你将模板放到仓库并手动触发后运行；本项目不会代建仓库或自动上传代码。

最简单的发布步骤：

1. 在模板的 `plugins/<插件ID>/` 放入 `plugin.json`、Python 入口及资源；或按模板说明放入单文件插件。
2. 使用 `1.0.0` 这样的版本号，稳定保留插件 ID。不要带入账号、Token、缓存或运行数据。
3. 到仓库 Actions 手动运行「Publish plugin」，填写插件目录 ID 和独立 Release tag，例如 `text-helper-v1.0.0`。
4. 工作流静态检查、打包，发布固定版本 Release 安装包，计算真实 SHA-256 和大小，再更新根目录 `plugins.json`。不会导入或执行插件代码。
5. 让用户在市场来源设置填入该仓库地址；以后发布新版本，他们刷新市场即可看到更新。

工作流需要仓库 Contents 写权限，且默认分支允许 GitHub Actions 推送。若启用分支保护，可按模板 README 的本地命令生成目录变更，通过 PR 合并；Release 上传成功但目录更新失败时，用户仍看不到新条目，须完成该 PR。

第三方作者可以在自己的仓库发布固定版本附件，再向你的目录仓库提交条目 PR。审核后再合并。不要运行不可信 PR 的插件代码，也不要在 PR 校验中提供发布权限或仓库秘密。

## 目录格式

```json
{
  "schema_version": 1,
  "plugins": [{
    "id": "text-helper",
    "name": "文本处理示例",
    "description": "按行去重或排序文本",
    "author": "维护者",
    "version": "1.0.0",
    "category": "文本工具",
    "homepage": "https://github.com/YOUR_ACCOUNT/YOUR_REPOSITORY",
    "download_url": "https://github.com/YOUR_ACCOUNT/YOUR_REPOSITORY/releases/download/text-helper-v1.0.0/text-helper.zip",
    "sha256": "请使用发布脚本生成的64位小写SHA256，不要复制此占位符",
    "size": 1234,
    "python_requires": ">=3.13",
    "requirements": [],
    "status": "active",
    "notice": ""
  }]
}
```

上述 URL、校验值和大小只是结构示意，必须替换为实际发布结果。每个 ID 只收录一个当前版本；目录最多 500 项、2 MiB，安装包最多 10 MiB。版本需符合 PEP 440。`requirements` 使用分发包约束（例如 `requests>=2.32`），只检查已安装依赖，不支持 URL 依赖或 extras。

下载地址必须是 GitHub Releases 固定 tag 的附件，不能使用 `latest/download`。作者源码包若没有正确插件清单也不能安装。状态 `active` 表示可安装，`withdrawn` 表示撤回，可用 `notice` 解释原因；撤回时保留原文件信息以便识别版本。

## API

- `GET /api/toolbox/marketplace`：读取来源、缓存与插件列表。
- `PUT /api/toolbox/marketplace/source`：保存 `repository`、`ref`、`path`；空 `repository` 清除来源。
- `POST /api/toolbox/marketplace/sources`：新增来源，字段为 `repository`、`ref`、`path`。
- `PUT /api/toolbox/marketplace/sources/<source_id>`：编辑来源。
- `DELETE /api/toolbox/marketplace/sources/<source_id>`：移除来源，保留已安装插件。
- `POST /api/toolbox/marketplace/refresh`：刷新目录。
- `POST /api/toolbox/marketplace/install`：提交条目的 `source_id`、`id`、`version`、`sha256`、`trusted: true`；更新另传 `replace: true`。多个来源时 source_id 必填。

GET 返回 `sources`（每项含 id 和独立 cache）、聚合 plugins（每项含 source_id/source）。旧 `source` 字段和 `/source` 接口兼容首个来源；修改/清除首个来源保留其他来源，旧缓存自动迁移。

市场接口支持网页登录或 OpenAPI Bearer Token；浏览器修改请求需 `X-Toolbox-Request: 1`，Bearer 无需此标记。允许已认证的跨站市场操作及 CORS 预检，不再用 Origin/外部端口与内部地址比较来阻断反向代理。跨域浏览器建议用 Bearer Token，Cookie 能否随请求发送仍取决于浏览器策略；实际操作始终要求鉴权。这里只安装明确选定的目录版本，不提供任意 URL 抓取接口。
