# 实用工具 · Python 插件开发

在「实用工具 → 我的插件」下载 ZIP 或单文件开发示例，即可获得能直接导入的文本处理插件。修改后通过「导入插件」安装，不需要修改主程序或重启服务。也可以打开「插件市场」，从已配置的 GitHub 仓库下载并安装插件，详见下方市场说明。

也可以点击「AI 开发提示词」，一键复制后发给自己的 AI，并补充要开发的插件需求。提示词面向 Linux 容器；在正式容器内实时读取 Python 版本、操作系统、架构、已安装依赖及版本、常用命令可用性，并附上插件协议、参考代码和打包要求。本地开发预览只显示标注清楚的镜像构建参考，不会把本机环境当成容器环境。

需要调用项目功能时，可在「实用工具 → OpenAPI」创建访问令牌、下载接口规范，并将规范与提示词一起交给 AI。插件使用 Bearer Token 调用原 `/api/...` 路径；真实令牌只在运行时配置，不能写进插件 ZIP 或提示词。详见 [OpenAPI 使用说明](openapi.md)。

目录 ID、文件 ID 等精确标识符请使用 `text` 参数，并以字符串返回给网页。网页 `number` 输入不能精确表示超过 ±9,007,199,254,740,991 的整数，运行前会拒绝此类输入。

## 使用流程

1. 下载开发示例，或按下方协议自行创建插件。
2. 选择插件文件，阅读并勾选信任代码的确认项，然后导入。
3. 插件会显示为工具卡片。打开时自动读取上次保存的设置；填写参数，可单独点击「保存设置」，运行也会自动保存。点击「恢复默认设置」清除保存值。查看返回结果与标准输出、错误日志。
4. 导入相同 `id` 的包时，需要确认更新。更新保留插件数据和启停状态；失败的导入不会覆盖已有版本。
5. 停用插件后不能发起新任务。卸载会删除插件代码及其数据，需确认后执行。运行中不能更新、停用或卸载该插件。
6. 已声明心跳的插件启用后会自动运行。在「定时执行」中可以查看时间和结果。需要自定义计划时，点击工具栏「定时执行」，新增计划，选择插件并填写 cron 表达式，默认复用插件已保存的设置。也可取消复用，为此计划单独配置参数。可以预览接下来三次执行时间，再保存、编辑或启停计划。

卡片名称旁的铅笔按钮可编辑「备注名称」，最多 100 个字符。设置后，卡片标题、插件窗口和备注编辑窗口等名称位置只显示备注，清空后恢复插件原名。备注与插件清单独立保存，更新插件和重启服务后保留，不修改插件 ID、原始名称或已存在的定时计划名称。运行期间也可修改备注。

Python 插件以当前服务账户运行，可访问服务器文件、环境变量与网络。独立进程只用于隔离异常和限制执行时间，不是权限沙箱。请仅导入自己编写或已审查、可信来源的代码；导入时只校验文件，声明心跳的插件启用后会按计划执行。

## 支持格式与包结构

支持 `.py` 单文件，以及 `.zip`、`.pyz`、`.tar`、`.tar.gz` / `.tgz`、`.tar.bz2` / `.tbz2` / `.tbz`、`.tar.xz` / `.txz`、`.7z`、`.rar`。7z/RAR 需要 libarchive-c 和系统 libarchive，官方容器已配置这些依赖；页面按当前环境的实际能力显示可用格式。加密、分卷和解码器不支持的压缩方式会被拒绝。

所有压缩包使用相同结构。`.pyz` 在这里作为 ZIP 插件包读取，并不执行任意 zipapp；它仍需包含 `plugin.json` 和清单指定的 Python 文件。

```text
text-helper.zip
├── plugin.json
├── plugin.py
└── README.md       # 可选，也可以包含其他 Python 模块和资源
```

允许压缩包外包一层目录，但该目录内必须直接包含 `plugin.json`。清单与 Python 文件使用 UTF-8 编码。不支持绝对路径、`..`、反斜杠路径、软硬链接、特殊文件或重复路径。上传文件最大 10 MiB，解压总大小最多 50 MiB，最多 500 个条目。不要打包虚拟环境、缓存、账号密钥或 `__pycache__`。

## 单个 Python 文件

单文件无需额外的 `plugin.json`。把同样的清单写成文件顶层的 `PLUGIN_MANIFEST` 字典，应用会静态读取它并自动生成插件卡片及参数表单；导入时不会执行 Python 代码。字典必须为直接赋值的字面量，不能调用函数、读环境变量或拼接生成。Python 布尔值写 `True` / `False`，不是 JSON 的 `true` / `false`。入口固定为 `plugin.py`，省略清单的 `entry` 即可。

```python
PLUGIN_MANIFEST = {
    "schema_version": 1,
    "id": "hello-plugin",
    "name": "问候插件",
    "version": "1.0.0",
    "inputs": [{"name": "name", "label": "姓名", "type": "text", "default": "世界"}],
}

def run(params, context):
    return "你好，" + params["name"]
```

保存为 UTF-8 的 `hello.py` 后即可导入。必须提供同步的 `run(params, context)`；任意普通脚本、异步入口或依靠导入执行的脚本不能直接作为插件。单文件无需编写前端代码，多文件或额外资源使用压缩包。

## 插件侧边栏页面

插件可以给自己添加独立的工具页。把声明写在清单顶层，安装或启用后入口自动出现，停用或卸载后移除。页面随版本安装在持久卷 `/app/db/toolbox/plugins` 中，升级本体无需修改模板、写入 `static` 或重启容器。老插件迁移时请删掉注入逻辑，将原页面渲染到 `TTD.root`，用下方动作接口取代对宿主 DOM 和登录会话的直接访问。

### 两种写法

- `"sidebar": {"label": "追更订阅", "icon": "calendar"}` 直接展示插件的参数、运行按钮、历史和结果。也可在页面声明里用 `ui` 覆盖顶层布局，复用相同的 `inputs` 和设置。这种写法支持单文件 Python 插件。
- `"sidebar": {"label": "随机选片", "icon": "🎬", "page_js": "sidebar.js"}` 在隔离框架执行包内脚本。可以加 `page_html` 和 `page_css`，也可以只提供 HTML 片段做静态页面。把页面文件与 `plugin.json`、入口一起打包上传。脚本使用普通 JavaScript，第三方依赖请预先打包。导入和浏览目录都不会执行插件脚本。

| 字段 | 约定 |
| --- | --- |
| `sidebar` | 单个对象或 1–8 项数组。单页默认 `id` 为 `main`，多页必须显式指定。ID 以小写字母开头，含 1–32 位小写字母、数字、下划线或连字符。保持 ID 和分组稳定即可沿用导航偏好。 |
| `label`、`icon` | 标题必填，最多 48 字。图标可用 `calendar`、`tools` 等内置名称、表情或 `plugin://assets/icon.png`。 |
| `group`、`order` | 缺省归入「我的插件」。自定义组显示为「插件 · 分组名」，组名最多 32 字，每个插件最多 4 组。顺序为 −9999 到 9999 的整数，默认 0，越小越靠前。用户在侧边栏管理中保存的顺序和显隐优先。 |
| `ui` | 可选原生组件布局，和下列自定义文件互斥。 |
| `page_js`、`page_html`、`page_css` | UTF-8 编码的包内相对路径，扩展名分别为 `.js`、`.html`、`.css`。页面文件、图标、图片资源每页合计最多 2 MiB。 |
| `assets`、`image_origins` | 最多 32 个包内图片路径，例 `["assets/logo.png"]`。可指定最多 12 个 HTTPS 图片来源，例 `["https://image.tmdb.org"]`，不含路径、端口或通配符。 |
| `actions` | 每页最多 32 个不同动作，必须有 `page_js`。名称以英文字母开头，含 1–64 位英文字母、数字、点、下划线或连字符。 |

### 自定义页面 API

脚本启动前 `page_html` 已挂载到 `window.TTD.root`。页面使用 `sandbox="allow-scripts"`，禁止直接访问宿主 DOM 和会话、发起 fetch 或加载远程脚本。使用 `addEventListener` 绑定事件。图片默认只允许 data、blob 和声明的图片来源。离开页面后框架销毁，切回时重新加载。插件 Python 仍有服务账户权限，只安装可信代码。

- `TTD.info` 包含 `pluginId`、`pageId`、`version`、`label`、`actions`、`pages`（同插件的 `id` 和 `label`）。`TTD.asset("assets/logo.png")` 返回已声明图片的 data URL，未声明返回空字符串。
- `TTD.theme` 是 `light` 或 `dark`。`TTD.onThemeChange(fn)` 订阅主题，返回取消订阅函数。CSS 可用 `--ttd-text`、`--ttd-sub`、`--ttd-bg`、`--ttd-primary`、`--ttd-border`。
- `await TTD.call("pick", { ... })` 只调用本页声明的动作。可省略第二个参数，默认为空对象。失败时抛出错误，使用 `try/catch` 显示提示。相同动作尚未完成时再次点击，宿主会拦截并提示「正在运行，请稍候」。插件可返回 `{"error_code":"PLUGIN_BUSY"}`。HTTP 409 对应的 `error.code` 为 `PLUGIN_BUSY` 时，前端无需再次提示。其他异常仍按动作失败处理。宿主绑定插件、页面及版本，包更新后会拒绝旧页面请求。
- `TTD.openSettings()` 打开宿主的插件设置和运行窗口。`TTD.navigate("options")` 切换到同一插件的另一页。`TTD.notify("已更新", "success")` 显示带页面名的提示，也支持 `info`、`warning`、`error`。
- `await TTD.setState(value)` 保存当前标签页、当前页面和当前安装版本的 JSON 状态，最多 32 KiB。`await TTD.getState()` 返回上次保存的值，传 `null` 清除。持久业务数据请用 Python 的 `context["data_dir"]`。

有动作时，Python 入口需同时提供同步 `run(params, context)` 和 `handle_page_action(action, payload, context)`。后者的 `context` 额外包含 `plugin_id`、`page_id` 和 `params`（校验后的已保存设置和默认值）。必填参数请先通过宿主设置保存。不要向页面返回口令、令牌或完整设置。每次动作独立进程，参数对象上限 256 KiB，结果连同包装最多 1 MiB。动作与本插件的其他写操作互斥，最多 15 秒，插件设置更短时以较短为准。动作不写任务历史、不会自动重试，耗时操作请走原生运行入口。页面加载可能由恢复上次导航触发，写入、转存、删除等操作应由用户明确点击。

### 可下载的双页示例

从「我的插件 → 侧栏页面示例」下载并导入，点击「今天看什么」随机选一个主题，点击「编辑候选」可修改列表并保存。以下各段就是压缩包的文件内容。

#### plugin.json

```json
{
  "schema_version": 1, "id": "pick-a-theme", "name": "观影灵感", "version": "1.0.0",
  "description": "从自定义候选中随机选一个观影主题。",
  "inputs": [{"name": "choices", "type": "textarea", "label": "候选主题，每行一个",
              "default": "太空探索\n海岛假日\n城市漫步\n公路旅行", "required": true}],
  "sidebar": [
    {"id": "pick", "label": "今天看什么", "icon": "🎬", "order": 1,
     "page_js": "page.js", "page_html": "page.html", "page_css": "page.css", "actions": ["pick"]},
    {"id": "options", "label": "编辑候选", "icon": "tools", "order": 2,
     "ui": {"components": [{"type": "field", "name": "choices"}]}}
  ]
}
```

#### plugin.py

```python
from random import choice


def run(params, context):
    choices = [line.strip() for line in params["choices"].splitlines() if line.strip()]
    return {"theme": choice(choices), "count": len(choices)}


def handle_page_action(action, payload, context):
    if context["page_id"] == "pick" and action == "pick":
        return run(context["params"], context)
    raise ValueError("未知页面动作")
```

#### page.html

```html
<section>
  <p>观影灵感</p>
  <h1 id="result" aria-live="polite">今晚想看点什么？</h1>
  <button id="pick">随机选一个</button>
  <button id="options">编辑候选</button>
</section>
```

#### page.css

```css
#app { min-height: 100dvh; display: grid; place-items: center; text-align: center; padding: 20px; }
p { color: var(--ttd-sub); letter-spacing: .15em; }
h1 { font-size: clamp(24px, 6vw, 42px); margin: 12px 0 30px; }
button { background: var(--ttd-bg); color: var(--ttd-primary); border: 1px solid var(--ttd-border);
         border-radius: 12px; padding: 10px 16px; margin: 4px; }
#pick { background: var(--ttd-primary); color: var(--ttd-bg); }
```

#### page.js

```js
const pick = TTD.root.querySelector('#pick');
const result = TTD.root.querySelector('#result');
TTD.getState().then(last => { if (last) result.textContent = last; });
pick.addEventListener('click', async () => {
    pick.disabled = true;
    try {
        const data = await TTD.call('pick');
        result.textContent = data.theme;
        await TTD.setState(data.theme);
    } catch (error) {
        TTD.notify(error.message, 'error');
    } finally {
        pick.disabled = false;
    }
});
TTD.root.querySelector('#options').addEventListener('click', () => TTD.navigate('options'));
```

## 影视探索 · 影视站点接入指南

在「实用工具 → 我的插件」导入可信 Python 插件。一个插件可提供多个站点，多个插件也可以并存。打开电影或剧集详情时，系统按站点调用检索函数。只要有一个可用且支持检索的站点，即使没有登录 RE0 或观影，也显示「资源发现」。所有来源都不可用时显示完整 TMDB 资料。单次无匹配或站点报错仍保留资源页。

### 给开发者和 AI 的任务

请为指定站点编写可直接导入的 Python 插件。先确认站点公开或经授权的检索接口、鉴权方式、查询示例和已脱敏的成功及空结果响应。缺资料时向用户索取接口文档或脱敏样例，不要猜测地址和字段。按站点分别处理分页、限流、超时与电影或剧集匹配。交付文件、设置步骤和测试方法。不要把站点凭据写进文件、图标地址、结果或日志。

**基础检索只需在清单声明 media_sources 并实现 search_resources。** 按需解锁、OAuth 登录、消息识别均可独立选用。主程序自动调度，无需自建后台服务或申请项目令牌。不要在检索函数里回调本项目的 /api/media/resources/search，否则会递归检索。不要修改主程序或把插件加入 Docker 镜像。

### 可直接导入的双站点示例

把代码块保存为 UTF-8 的 sites.py。示例仅构造两个占位站点的搜索页链接，检索时不访问网络。测试后停用示例，或将函数替换为真实站点的查询和字段映射。需要自带图标或辅助模块时，使用 ZIP，根目录放 plugin.json、plugin.py 和 icons/。把下方字典写成 JSON 作为 plugin.json，增加 "entry": "plugin.py"。

```python
from urllib.parse import urlencode

PLUGIN_MANIFEST = {
    "schema_version": 1,
    "id": "cinema-demo",
    "name": "双站点接入示例",
    "version": "1.0.0",
    "media_sources": [
        {"id": "north", "label": "北站示例"},
        {"id": "south", "label": "南站示例"}
    ],
    "inputs": []
}

def run(params, context):
    return "请在影视站点区域输入片名，点击测试检索。"

def search_resources(query, params, context):
    sites = {"north": "https://example.org/search", "south": "https://example.com/search"}
    url = sites[query["source_id"]] + "?" + urlencode({"q": query["title"]})
    return {"items": [{"title": query["title"], "url": url, "link_type": "page"}]}
```

### 清单与调用约定

- 单文件顶层必须有唯一的 PLUGIN_MANIFEST 字典字面量。schema_version 固定为 1。插件 id 需匹配 ^[a-z][a-z0-9_-]{1,63}$。media_sources 声明 1–16 项，每项必填 id、label，可选 icon、search、resolve、auth、message_patterns、commands、default_message_limits。站点 id 匹配 ^[a-z][a-z0-9_-]{0,31}$，在插件内唯一。label 为 1–32 个字符。保留两个 id 以便更新后沿用开关。
- icon 首选包内图片，如 "plugin://icons/north.png"，也支持浏览器可访问的公开 HTTPS 图片地址。建议用正方形 PNG 或 WebP。未提供或加载失败时显示站名首字。站点唯一键是 plugin:<插件id>:<站点id>，例如 plugin:cinema-demo:north。
- 如需 Token，可在 inputs 中声明 {"name":"site_token","type":"password","label":"站点 Token","required":true}。由用户在「我的插件」填写并保存，插件从 params["site_token"] 读取。password 仅遮蔽表单显示，本地设置按明文保存。插件启用、站点开关开启、所有必填设置通过校验且满足授权要求时，站点自动可用。新站点默认开启。
- 入口文件顶层定义同步函数 run(params, context) 供手动或定时执行。search_resources(query, params, context) 每次仅查 query["source_id"] 指定的站点。params 是本插件已保存的参数及默认值。context 包含 plugin_dir 和 data_dir。主程序不传入其他站点的登录信息或项目 Bearer 令牌。
- 只需要消息识别或 OAuth 的站点可声明 `"search":false`，不会出现在作品详情中。所有站点都关闭检索时可省略 search_resources。外部开发者应从 /api/media/capabilities 的 resource_sources 选择可检索的站点。
- query 包含 source_id、title（最多 240 字符）、aliases（最多 10 个别名）、tmdb_id（整数或 null）、media_type（movie 或 tv）、year（四位字符串或空串）、season 和 episode（整数或 null）、provider（空串、115、123 或 guangya）。片名是主要检索条件，ID 和季集可能为空。优先匹配可信 ID，否则结合片名、别名、年份和类型校对。
- 每个站点独立子进程，同一插件的多个查询可能并行，检索应只读，避免同时写同一文件。单次查询最多 15 秒，插件设置更短时按较短时限执行。设置短网络超时并限制分页。无匹配返回 {"items":[]}，站点异常抛出不含敏感信息的异常。失败只影响本站。检索不写入手动任务历史。

### 结果映射

返回可 JSON 序列化的 {"items":[...]}，每站最多 100 条，整个返回值含封装不超过 1 MiB。每条必填 title（非空字符串，最多保留 500 字符）。公开链接使用 url 或 share_url（最多 3000 字符），也可用 link_type="offline" 和 link 提交离线链接。保留原始资源名中的季集、分辨率和发布组，平台会统一解析。每个链接单独一条。格式错误的条目会被过滤，非空列表全部无效时报告 PLUGIN_INVALID_RESULT。

- 网盘分享可返回 {"title":"示例剧.S01E03.2160p.WEB-DL","url":"https://115.com/s/demo","password":"abcd","size":"3.2 GB"}。支持 115、123、光鸭，password 仅用于分享提取码。系统根据实际链接识别目标，不要伪造 provider。
- 磁力或 ED2K 直接将完整链接放在 url，分别支持离线到 115 / 123 / 光鸭和 115 / 光鸭。可用有效的 magnet:?xt=urn:btih:... 或 ed2k://|file|... 链接测试。
- 只有站内详情页或其他不支持的链接时，提供 HTTP(S) 地址并显式添加 "link_type":"page"。页面仅提供「打开站点」与「复制链接」。不要返回含登录凭据的地址。
- 可选文本字段有 size、remark、sharer、release_group、published_at。resolution、source_tags、subtitle_languages、subtitle_types 支持字符串或字符串数组。source、item_key、resolve_id 和 supported_targets 由平台控制。仅 resolve 条目可指定 slug 和积分。禁止把上游整包响应当作结果返回。

### 季集与更新进度

每条资源可以提供 `{"season":1,"episode_start":1,"episode_end":17}`。支持已有的 `{"episode":{"season_num":1,"episode_num":1,"end_episode_num":17}}`。嵌套集号优先，其次使用顶层集号。季号是 0 到 999 的整数，集号是 0 到 9999 的整数，范围终点不能小于起点。只知道最新一集时只填 episode_end。

缺少集号时，RE0、插件和频道共用同一套解析。保留 title、remark 和公开正文 message_body（也可用 body、text）。可以在预览或检索结果中直接读取 season、episode_start、episode_end 和 is_complete，也可沿用 episode 对象。追更可比较 episode_end 与本地最新集号。同一段文字出现多个进度时取最新的一组。

| 备注 | 识别结果 |
| --- | --- |
| S01E01-E17、S01E01-17、更新1-17集、第1—17集、01~17 集 | 第 1 至 17 集 |
| 第16、17集、16-17集 | 第 16 至 17 集 |
| E017、EP 17、第 17 集、第十七集、更17集、更新至第17集、更至17集 | 当前第 17 集，不推断已包含之前的集数 |
| 更新至17集 / 全24集 | 更新至第 17 集，计划 24 集 |
| 全24集、24集全 | 第 1 至 24 集，已完结 |
| S01全、全集、完结 | 已完结，未知集数返回 null |

### 调试与验收

1. 在「我的插件」保存设置，勾选站点，选择电影或剧集并点击「测试检索」。也可以直接打开影视探索中的作品详情。验证仅启用插件、无匹配、单站超时、多站点同名、停用最后一个站点的情况。
2. 如需从外部调试以下 HTTP 接口，使用请求头 Authorization: Bearer YOUR_OPENAPI_TOKEN，JSON 请求加 Content-Type: application/json。令牌仅在本地配置，不发给 AI。可通过 POST /api/toolbox/plugins/import 上传文件（multipart 的 file 和 trusted=true），用 PUT /api/toolbox/plugins/{plugin_id}/settings 保存 {"params":{...}}。
3. GET /api/media/resources/plugins 返回 data.sources，核对 key、plugin_enabled、enabled、configured、available 和 icon_url。PATCH /api/toolbox/plugins/{plugin_id}/media-sources/{source_id} 提交 {"enabled":false} 可单独关闭站点。GET /api/media/capabilities 返回当前 mode 与可用 resource_sources。
4. POST /api/media/resources/preview 提交 {"items":[{"title":"示例电影","url":"https://example.org/title/1","link_type":"page"}]}。它只校验与解析数据，不执行插件。检查 data.items 与 data.rejected，每个拒绝项有从 0 开始的 index 和原因 error。
5. POST /api/media/resources/search 提交 {"title":"示例电影","media_type":"movie","sources":["plugin:cinema-demo:north"]}。sources 使用上一步得到的可用 key，省略会查所有可用来源。HTTP 403 表示来源不可用。HTTP 200 仍须检查 data.errors 中的 source、code 和 error，例如 PLUGIN_BUSY、PLUGIN_TIMEOUT、PLUGIN_INVALID_RESULT、PLUGIN_SEARCH_FAILED。data.items 中的实际链接字段为 share_url。检索、预览和测试均不会自动转存或下载。
6. 需要执行操作时先让用户核对资源和目标目录。网盘分享使用 POST /api/media/resources/transfer，提交 source、provider 和 share_url。离线使用 POST /api/media/resources/offline，提交 source、provider 和 link（取自 share_url），目标从 supported_targets 选择。普通分享、站点页面、离线链接直接复制 share_url。resolve 条目须按下文确认后调用 copy-link 或 transfer。

上面第 5 步的 HTTP 响应示例（仅列出核心字段）。注意区分 Python 插件返回的 url 与检索接口返回的 share_url。

```json
{
  "success": true,
  "data": {
    "sources": ["plugin:cinema-demo:north"],
    "items": [{
      "source": "plugin:cinema-demo:north",
      "title": "示例电影",
      "link_type": "page",
      "provider": "web",
      "share_url": "https://example.org/search?q=%E7%A4%BA%E4%BE%8B%E7%94%B5%E5%BD%B1",
      "supported_targets": []
    }],
    "errors": []
  }
}
```

### 可导入的按需解锁示例

在「我的插件」下载「影视站点示例」，或把下方代码保存为 UTF-8 的 tgto-media-source.py。可直接导入并测试检索、确认弹窗、取消和复制。示例只模拟价格，分享地址为占位符，不要用它转存。接入真实站点时，替换报价和解锁函数，并按需开启下方 OAuth。所有扩展入口都是顶层同步函数，导入时检查签名。扩展回调的 context 含 plugin_dir、data_dir、source_id 和本插件已保存的 params。每次调用在独立子进程内执行，最长 15 秒，不写手动任务日志。

```python
from urllib.parse import urlsplit

PLUGIN_MANIFEST = {
    "schema_version": 1, "id": "media-resolve-demo", "name": "按需解锁示例", "version": "1.0",
    "inputs": [{"name": "include_paid", "type": "switch", "label": "检索时展示付费资源", "default": True}],
    "settings_section": {"title": "示例站检索", "fields": ["include_paid"]},
    "media_sources": [{"id": "cinema", "label": "示例站", "resolve": True,
                       "commands": [{"command": "demosearch", "label": "示例站搜索"}],
                       "message_patterns": ["example.org/resource/*"]}]
}

def run(params, context):
    return "请测试检索，随后在影视探索中点击复制。示例不会扣除真实积分。"

def quote(slug):
    return {"slug": slug, "provider": "115", "unlock_points": 0 if slug == "free" else 4,
            "points_known": True, "is_unlocked": False}

def search_resources(query, params, context):
    return {"items": [{"title": query["title"] + " · " + slug, "link_type": "resolve", **quote(slug)}
                      for slug in ("free", "paid") if slug == "free" or params["include_paid"]]}

def handle_command(command, args, context):
    return search_resources({"title": args}, context["params"], context)

def handle_message(message, context):
    slug = urlsplit(message["links"][0]).path.rsplit("/", 1)[-1]
    if slug in ("free", "paid"):
        return {"claimed": True, "item": quote(slug)}
    return None

def resolve_resource(item, action, context):
    price = quote(item["slug"])["unlock_points"]
    if price > context["max_points"]:
        return {"error": "price_changed"}
    # 真实站点需把 max_points 一并提交给解锁接口，并保证重复解锁不重复扣费。
    return {"share_url": "https://115.com/s/example-" + item["slug"],
            "points_spent": price, "balance": 100 - price}
```

### 确认和积分约束

1. 声明 `"resolve": true`。只读检索返回 `link_type="resolve"`、稳定的 slug（1–160 字符，站点内唯一）、provider（115、123 或 guangya）和报价。可选 url 为站内详情页。已解锁用 is_unlocked=true，免费用 unlock_points=0，未知用 points_known=false。价格使用非负整数，未知时平台禁止解锁。不要在 search_resources、handle_message、handle_command、导入或预览阶段执行解锁。旧版插件必须自行移除检索时的付费调用。
2. 本体在实际检索时签发临时 resolve_id，预览不签发。用户确认前显示站名和价格。POST /api/media/resources/copy-link 或 /api/media/resources/transfer 提交 `{"source":"plugin:media-resolve-demo:cinema","provider":"115","resolve_id":"检索返回的值","max_points":4,"confirmed":true}`。max_points 与检索返回的 unlock_points 相同，不提交 share_url。接口不会替外部调用方弹窗，调用方必须先取得用户确认。站点停用、设置变化、服务重启或超过 10 分钟后需要重新检索。
3. 本体调用 resolve_resource(item, action, context)。action 为 copy_link 或 transfer。item 只含 slug、provider、url、上述三个积分字段和 max_points，context 另含 max_points 与本次操作 request_id。使用 slug 查最新价格，向站点提交扣分上限，按账号和资源保证幂等。如果价格上涨且未扣费，返回 `{"error":"price_changed"}`。无法保证扣费上限时请拒绝收费操作。插件运行的是受信任的 Python 代码，本体无法撤销站点实际扣费。
4. 分享资源返回真实网盘 share_url、付费时必填的实际 points_spent，可附 password 和余额 balance。本体核对链接所属网盘，复制和转存共用短期结果。同一个 resolve_id 首次成功后，后续操作可传 max_points=0 复用链接。相同凭据只提交一次转存。超时或结果不明请先查站点记录，避免盲目重试。插件只负责解锁，转存由本体执行。

### 离线提交与站点额度

resolve_resource 解锁后可返回单条完整的磁力或 ED2K 链接。以下两种写法等价，示例中的 link 变量代表真实链接。

```python
return {"link_type": "offline", "provider": item["provider"], "link": link, "points_spent": 2}
# 兼容写法
return {"share_url": link, "points_spent": 2}
```

磁力支持 115、123 和光鸭。ED2K 仅支持 115 和光鸭，报价时就应选择支持的目标。provider 必须与报价一致。复制仅返回 share_url 和 link_type=offline。点转存、机器人转发和频道监控由本体提交到相应目录并统一回执，成功表示网盘已接收任务。插件请移除自行调用离线 API 和自行发送回执的旧逻辑，无需申请本体 OpenAPI 令牌。

search_resources、handle_message 或 resolve_resource 遇到明确未扣分的额度拒绝时，直接返回 `{"error_code":"quota_exceeded","retry_after":3600}`。也识别 error_code 或 error 为 DAILY_QUOTA_EXCEEDED。retry_after 使用 1 至 86400 的整数秒，省略时按北京时间次日零点重置。检索错误位于 data.errors，确认解锁接口返回 HTTP 429、Retry-After 和 retry_after。不要附带链接、余额凭据或原始异常。已扣费或扣费不明时禁止用额度拒绝触发自动重试。

Telegram 机器人和频道监控会把未扣分的额度拒绝保存到本地队列，重置后按当前授权、目录和限额重新检查，最多自动重试一次。回执以实际排队结果为准。手动请求和消息测试接口需要自行重试。站点调用额度与用户设置的自动解锁积分上限分别计算。

### 基础配置设置卡和心跳

在 plugin.json 或 PLUGIN_MANIFEST 顶层声明。下例使用 JSON 格式。启用插件后，在「影视探索 → 基础配置」的站点登录区下方会出现一张独立保存的卡片。

```json
{
  "inputs": [
    {"name":"checkin","label":"自动签到","type":"switch","default":false},
    {"name":"clock","label":"签到时间","type":"time","default":"08:00"}
  ],
  "settings_section": {
    "title":"每日签到","description":"按北京时间执行","fields":["checkin","clock"],
    "ui":{"layout":"grid","columns":2,"components":[{"type":"field","name":"checkin"},{"type":"field","name":"clock"}]}
  },
  "heartbeat":{"cron":"*/5 * * * *"}
}
```

- 每个插件可声明一张设置卡。title 默认使用插件名称，description 可选。fields 按顺序引用 inputs，省略时使用全部参数，建议显式列出需要展示的字段。卡片 ui 可选，沿用表单组件和布局，动作按钮由宿主统一提供。卡片保存时校验所选字段，未传的可选字段恢复默认值或清空。卡片外的密码等其他参数保持不变。下一次调用就能读取新值。
- 心跳可独立声明。heartbeat.cron 使用北京时间五段 cron。上例每五分钟调用一次 run(params, context)，由插件检查开关、计划时间和当日完成记录。若要严格按分钟执行，请选择对应频率并自行防止重复签到。不要在模块加载时执行签到。
- 计划随插件启停和更新，卸载或移除声明后清理自动计划。已有同一插件、相同 cron 的手动计划时沿用原计划，保留其暂停状态和参数。自动心跳可查看结果或立即执行，无法单独编辑或删除。缺少必填值时请先补齐参数。停机期间不会补跑。

### OAuth 账号接入

在对应站点加入 `"auth":{"authorize_url":"https://example.org/oauth/authorize?client_id=demo&response_type=code","callback":true,"status":true,"logout":true}`。授权页须为 HTTPS，勿在 URL 或清单写入密钥。默认需要登录后才能检索，允许匿名检索可加 `"required":false`。若需动态参数，声明 `"dynamic":true` 并实现 build_oauth_url(context)，返回相同主机的完整 HTTPS 授权地址。主程序始终写入 state 和 redirect_uri。站点要求登记回调时，使用用户浏览器访问的主程序地址加上 `/api/media/plugins/{plugin_id}/{source_id}/oauth/callback`。

- 基础配置点击登录会 POST 相同前缀下的 /oauth/start。回调 GET 携带 code 和 state，每个 state 绑定当前会话、插件和站点，10 分钟内仅用一次。外部 API 测试需在同一 Bearer 会话完成，浏览器操作使用同一登录窗口的会话。站点取消授权时不会调用插件。
- 实现 handle_oauth_callback(code, state, context)，用 context["redirect_uri"] 换取 Token，按 source_id 分开保存在自己的 data_dir。返回公开状态，例如 `{"authorized":true,"username":"昵称","balance":42,"level":"VIP","daily_quota":300,"checked_in":false,"expires_at":"2027-06-01"}`。只要求 authorized 为布尔值。level 可用字符串或非负整数，积分与每日额度是非负整数，checked_in 为布尔值，expires_at 是展示用日期文本。账号卡隐藏缺失项。本体只存公开状态，不接收或代管插件令牌。
- status 和 logout 默认关闭。启用后分别实现 get_oauth_status(context) 和 logout_oauth(context)。前者返回相同账号结构，失效返回 `{"authorized":false}`。后者清理本站凭据，失败要抛异常。POST /oauth/account 传 `{"action":"status"}` 或 `{"action":"logout"}`。网页会话发起这两个 POST 时需带 X-Toolbox-Request 请求头，值为 1。

- 同一会话重复发起本站授权，只有最新窗口有效。回调页分别提示缺少或失效的 state、会话不匹配、重复登录、重复提交和缺少授权码。失败时建议返回 `{"authorized":false,"error_code":"code_expired"}`。支持 code_expired、expired_code、invalid_grant、access_denied、invalid_client、redirect_uri_mismatch、token_exchange_failed、server_error 和 temporarily_unavailable。其他错误统一给出重新登录建议，页面不会展示原始异常、授权码或令牌。

### Telegram 机器人命令

在 media_sources 的单个站点中增加 `"commands":[{"command":"hdhaven","label":"栖影搜索"}]`。每站 1–16 个，命令不带斜杠，首字符为小写字母，其余可用小写字母、数字和下划线，总长不超过 32，label 为 1–64 字。不可与内置命令或同插件命令重名。只接入机器人可以设 `"search":false`，无需 message_patterns。commands 默认开启 resolve，需要实现 handle_command 和 resolve_resource。

1. 在「我的插件」打开对应站点的消息识别，开启机器人并保存积分上限。一次只能授权一个站点使用同名命令。命令名变化后须重新授权。已启用且可用的命令会同步到 Telegram 菜单，列表受 Telegram 菜单条数限制。
2. 管理员发送 `/hdhaven 片名`，宿主调用 `handle_command("hdhaven", "片名", context)`。args 是去掉命令和两端空白的字符串，最长 1024 字。context 包含 source_id、params、read_only=True 和 max_points=0。只能查询报价，严禁在此调用扣费或转存接口。
3. 返回 `{"items":[{"title":"示例片名","slug":"abc","provider":"115","unlock_points":4,"points_known":true}]}`。最多返回 100 条，机器人展示前 20 条的标题、网盘和价格。检索不调用 resolve_resource，不消耗消息预算。按钮只传临时凭据，服务重启、配置变更或 10 分钟后失效。
4. 只有发起搜索的管理员可以在原对话点选。每个按钮限用一次。宿主再次检查站点、授权、保存目录和消息限额，积分未知或超限时停止。符合条件时以 transfer 调用 resolve_resource，和消息链接共用单次、每日上限及解锁缓存。返回的公开分享或离线链接交由本体转存。可下载上面的示例体验 `/demosearch 片名`，示例链接只用于演示。

### 消息识别和自动转存

- message_patterns 可填 1–16 个完整域名或域名加路径，路径末尾允许 *，如 example.org/resource/*。按精确主机和区分大小写的路径匹配 HTTP(S) 默认端口，子域需单独声明。每条消息最多匹配 10 个不同链接，逐个调用。多个站点匹配同一链接时，以首个认领者为准。
- 站点声明 message_patterns 或 commands 后可同时声明 `"default_message_limits":{"single":10,"daily":500}`。两项均为非负整数，分别预填单次和每日积分上限。未声明时预填 0。更新沿用用户保存的数值，包括 0。声明预设不会开启任何消息权限。
- 用户在「我的插件」分别勾选机器人、频道监控并保存，默认都关闭。也可以 PATCH 站点开关接口提交 `{"messages":{"bot":true,"channel":false,"max_points":4,"daily_points":12}}`。两个入口共用该站点的每日额度，北京时间零点重置。任一上限为 0 则仅允许免费。同一站点仅保留当日最近 512 个资源处理记录用于消息去重。超限或价格未知只回执。超时等结果不明的操作会保留额度。变更匹配规则后需重新授权。
- handle_message(message, context) 仅做识别和查价。message 含 kind（bot 或 channel）、text（最多 4096 字符）、links（单个匹配链接组成的数组）、channel、message_id、provider（频道目标网盘，机器人为空）、max_points，以及由本体解析的 episode、season、episode_start、episode_end、is_complete。未认领返回 None。只回执可返回 `{"claimed":true,"summary":"已识别"}`。需要自动转存则同时声明 resolve，返回 `{"claimed":true,"item":{"slug":"abc","provider":"115","unlock_points":2}}`。本体检查额度后再调用 resolve_resource。禁止直接在消息函数里解锁、转存或输出凭据。
- 无需解锁的公开资源可直接返回 `{"claimed":true,"item":{"provider":"115","share_url":"https://115.com/s/demo","password":"abcd"}}`，公开离线资源可在 item 使用 provider、link_type="offline"、link。此时可省略 resolve 和 resolve_resource。禁止在这个入口执行付费操作。
- 机器人使用影视探索保存目录。115、123、光鸭的公开频道和 API 监控会先执行各自的过滤规则，匹配网盘后将分享链接加入原有转存队列，离线链接使用频道目标目录并遵循关键词分流。普通直链继续走原流程。
- 外部联调可 POST /api/media/plugins/messages 提交 `{"text":"https://example.org/resource/paid"}`。默认只列出已启用机器人规则的匹配结果，不执行代码。增加唯一的 message_id 字符串并明确传 confirmed=true 后，按机器人权限和额度实际执行，可能消耗积分和转存。不要用真实付费链接试运行。

## 插件市场

打开「我的插件 → 插件市场」即可浏览频道维护的来源。也可添加可信 GitHub 仓库，默认检查 `main` 分支的 `plugins.json`，缺少默认索引时会尝试识别插件 ZIP 和子目录。按名称或分类查找，查看来源、依赖和版本，确认信任后安装。更新需再次确认覆盖，保留插件数据。启用后会按声明的心跳计划运行，Python 依赖需提前安装。

内置仓库由指定 TG 频道消息维护。维护者可使用项目中的 `plugin-marketplace-template/` 建立市场仓库，发布后让用户填入地址；或在容器配置 `TGTO_PLUGIN_MARKET_REPOSITORY=账号/仓库名` 作为默认来源。页面保存的来源优先于环境默认值。断网时可浏览上次成功的缓存，但新安装必须重新确认远端目录，无法连接时请使用可信的本地导入。

详细的用户操作和维护者发布流程见 [插件市场使用说明](toolbox-marketplace.md)，也可从市场页面打开「使用说明」。

## plugin.json

```json
{
  "schema_version": 1,
  "id": "text-helper",
  "name": "文本处理",
  "version": "1.0.0",
  "description": "逐行处理文本",
  "author": "你的名字",
  "entry": "plugin.py",
  "timeout": 60,
  "inputs": [
    {"name": "text", "label": "文本", "type": "textarea", "required": true},
    {"name": "limit", "label": "最多行数", "type": "number", "default": 100},
    {"name": "strip", "label": "清理空白", "type": "boolean", "default": true},
    {
      "name": "action", "label": "操作", "type": "select", "default": "unique",
      "options": [{"label": "去重", "value": "unique"}, {"label": "排序", "value": "sort"}]
    }
  ]
}
```

| 字段 | 说明 |
| --- | --- |
| `schema_version` | 固定为整数 `1`。 |
| `id` | 插件唯一标识，必须以小写英文字母开头，仅使用小写字母、数字、`-`、`_`，长度 2–64。更新必须保持相同 ID。 |
| `name` / `version` | 必填字符串，工具卡片上的名称和版本。本地导入允许手动更新到任意版本；市场版本需遵循 PEP 440，推荐 `1.0.0`，用于比较更新。 |
| `description` / `author` | 可选字符串。 |
| `entry` | 相对插件根目录的 `.py` 文件路径，通常为 `plugin.py`。 |
| `timeout` | 最长执行秒数，非负整数；`0`、`null` 或省略表示不限时。正整数可超过 86400。已有插件保留原值，也可在运行窗口勾选「不限时执行」，无需重新打包；此选择会保留到后续更新。 |
| `inputs` | 可省略或为空，最多 50 个输入字段。 |
| `media_sources` | 可选。声明影视站点后，打开作品详情时会调用独立的检索入口。详见上方影视站点接入指南。 |
| `sidebar` | 可选单页对象或多页数组。详见上方插件侧边栏页面。 |

输入字段的 `name` 是传入 Python 的参数键，使用英文字母、数字、下划线，建议字母开头，并保持唯一；`label` 为显示名称。支持 `text`、`textarea`、`password`、`email`、`url`、`tel`、`search`、`date`、`datetime-local`、`time`、`color`、`number`、`range`、`boolean`、`switch`、`select`、`radio`、`multiselect`；可以设置 `required`、`default`、`placeholder`、`help`。选择项用 `{ "label": "显示名", "value": "字符串值" }`，1–100 项，`value` 唯一。`multiselect` 的值为字符串数组；`boolean` 和 `switch` 为布尔值；`number` 和 `range` 为有限数值，支持 `min`、`max`、正数 `step`；其他类型为字符串。

必填文本/下拉值不能为空，必填多选至少一项；数字 `0` 和布尔值 `false` 是合法输入。可选字段可以省略；在 Python 内用 `params.get()` 设置业务默认值。文本最长 65,536 个字符。服务端校验参数类型、未知参数、选项取值和数值范围；其他业务规则由插件验证。

## 保存与恢复设置

表单参数保存到该插件目录的 `settings.json`，随 `/app/db` 持久卷保存；服务重启、插件更新后保留，卸载时删除。网页打开时读取，不会执行插件；输入定义更新后忽略已移除或不符合新类型的旧值。支持单独保存未填完的参数；运行时仍校验所有必填项。定时计划可复用插件最新保存的设置，也可单独配置参数；执行时不覆盖表单设置。

读取失败或保存文件损坏时，界面提供「重新读取设置」；读取成功前运行不会自动覆盖旧设置，用户仍可单独保存或恢复默认。等待读取期间已编辑的字段保留，其他字段正常恢复。隐藏页签中的必填项校验失败时，运行按钮自动展开对应页签并定位输入。

`password` 只遮蔽界面显示，保存值仍为服务器上的明文 JSON，管理员可读取。插件自己在 `data_dir` 保存的加密凭据由插件管理；界面保存的是 `inputs` 对应参数。不得在日志或返回结果中输出密码。

## 自定义组件与布局

可选顶层 `ui` 用于布局表单和展示内容，兼容 `schema_version: 1`；没有 `ui` 的插件沿用普通表单。`layout` 为 `stack` 或 `grid`，`columns` 为 1–4，`width` 为 `normal`、`wide` 或 `full`。界面最多 200 个组件、嵌套最多 8 层，手机端网格自动转为单列。输入仍在 `inputs` 声明，通过 `field.name` 放置；未放置的输入自动追加到表单，不能重复引用同一个输入。

```json
"ui": {
  "width": "wide", "layout": "stack",
  "components": [
    {"type": "heading", "text": "任务配置"},
    {"type": "grid", "columns": 2, "children": [
      {"type": "field", "name": "text"},
      {"type": "field", "name": "action"}
    ]},
    {"type": "alert", "text": "先预览，再开始处理。", "style": {"tone": "warning"}},
    {"type": "button", "label": "去重文本", "action": "run", "params": {"action": "unique"}, "style": {"tone": "primary"}},
    {"type": "image", "src": "plugin://assets/example.png", "alt": "示例图片"}
  ]
}
```

上面是清单的字段片段；图片需放入插件包的 `assets/example.png`。组件如下：

| type | 主要字段与行为 |
| --- | --- |
| `field` | `name` 引用 inputs 中的输入。 |
| `group` / `card` / `grid` | `label`、`children`，grid 可设 `columns`。 |
| `tabs` | `children` 中每个 group/card 为一个页签，使用其 `label` 与 `children`。 |
| `heading` / `text` / `code` / `badge` / `alert` | `text`；code 保留换行。 |
| `markdown` | `text`，支持标题、列表、加粗、行内代码和链接，HTML 作为文本。 |
| `divider` | 分隔线。 |
| `image` | `src`、`alt`、`caption`。支持 HTTP(S)、PNG/JPEG/GIF/WebP/AVIF 的 base64 data URL、`plugin://包内路径`、`data://数据目录路径`。 |
| `link` | `href`、`label`，HTTP(S) 链接在新标签打开。 |
| `table` | `label`、`headers`、`rows`，最多 30 列、200 行；清单单元格用字符串。 |
| `progress` | `label`、`value`、`max`，0 ≤ value ≤ max。 |
| `button` | `label`，`action` 为 `run`、`save`、`reset`。run 的 `params` 覆盖已声明输入并调用同一入口，不新增服务端路由。 |

组件可设 `style`：`tone` 为 default/primary/success/warning/danger/muted，`align` 为 left/center/right，`size` 为 small/normal/large，`variant` 为 solid/outline/soft，`span` 为 1–4（限定在所在网格列数内）。使用主程序的主题色，不执行任意 HTML、JS 或 CSS。

`image.src` 也可直接使用 TMDB CDN（image.tmdb.org）等外部图片的完整 HTTPS URL。外部图片由浏览器直接加载，不要求图片服务开放 CORS；浏览器所在网络需能访问该地址。页面采用延迟加载，且不向图片服务发送页面 Referrer；外部链接推荐 HTTPS，以兼容 HTTPS 部署。

运行结果可返回 `{"ui": {"layout": "grid", "columns": 2, "components": [...]}, "其他结果": ...}`，或 `{"ui": [...]}`；使用同一组件协议展示图片、表格、卡片等，原始 JSON 仍可展开查看。结果中不放 field；按钮可调用 run/save/reset。生成图片先写入 `Path(context["data_dir"]) / "preview.png"`，再返回 `{"ui": [{"type": "image", "src": "data://preview.png", "alt": "处理结果"}]}`。图片接口需要登录或 Bearer，只读取对应插件内图片文件，拒绝路径逃逸。清单仍限 64 KiB，运行结果仍限 1 MiB。

## Python 入口

```python
from pathlib import Path

def run(params, context):
    text = params["text"]
    limit = params.get("limit", 100)
    if not isinstance(limit, int) or not 1 <= limit <= 10000:
        raise ValueError("最多行数必须是 1–10000 的整数")

    lines = text.splitlines()[:limit]
    if params.get("strip", True):
        lines = [line.strip() for line in lines]
    if params.get("action", "unique") == "unique":
        lines = list(dict.fromkeys(lines))
    else:
        lines = sorted(lines)

    # 数据目录可写，更新时保留。插件代码目录用于读取随包资源。
    output = "\n".join(lines)
    (Path(context["data_dir"]) / "last-result.txt").write_text(output, encoding="utf-8")
    print(f"处理完成，共 {len(lines)} 行")
    return {"text": output, "count": len(lines)}
```

- `run(params, context)` 是同步函数，每次运行都会启动新的 Python 进程，模块全局变量不会跨任务保留。
- `params` 为校验后的字典；`context["plugin_dir"]` 是当前版本代码的绝对目录，`context["data_dir"]` 是该插件持久数据的绝对目录。
- 返回值为字符串或可 JSON 序列化的对象，包括列表、字典、数字、布尔值和 `None`。不要返回文件对象、字节、`Path`、集合或无限数值。结果大小最多 1 MiB。
- `print()` 与标准错误流会显示为日志，两种日志各保留最多 64 KiB，超出会截断。抛出异常时任务失败，显示错误信息。
- 可以导入插件包中的模块，以及服务 Python 环境已经安装的依赖。系统不会执行 `pip install` 或安装 `requirements.txt`；建议优先使用标准库，额外依赖由管理员放入运行环境。
- 文件路径对应服务器或容器内部路径。需要访问宿主机文件时，应由管理员先挂载目录；浏览器电脑上的路径不等于服务器路径。
- 所有已登录 Web 管理用户共享插件目录和数据。插件没有独立的用户权限系统。

## 执行与持久化

插件安装在项目的 `db/toolbox/plugins/` 下。Docker 使用现有 `/app/db` 持久卷；保留该卷即可在重建容器后保留插件、启停状态和数据。不要直接修改安装目录里的版本和状态文件，通过界面更新插件。

卸载会先将插件移出列表，再清理代码与数据。若存储清理失败，页面会明确提示残留文件尚未清理，服务下次启动时自动重试；此时插件已不能再运行。

插件由独立常驻服务调度和执行，与网页和业务进程分别运行，仍使用同一个容器。每天 3:30 或保存配置引起的业务进程重启，不会中断插件及其定时调度；网页恢复后会重新连接原任务。插件使用公开 API 时仍需对网页短暂离线设置网络重试。

同一插件的手动或定时任务不能重叠，也不能与本站点检索同时执行。影视站点查询彼此可并行。默认最多四个任务同时执行，最多八个未完成任务。任务、排队参数、结果和有限长度日志保存到 `db/toolbox/plugins/.jobs.sqlite3`，每个插件独立保留最近 20 条任务记录，不会被其他插件的任务挤掉；需要长期保存的结果仍应写入 `data_dir`。关闭窗口不取消任务，可以点击「停止任务」终止正在运行或排队的任务；已完成的外部操作不会回滚。

刷新页面后重新打开插件，默认读取最新一次任务的结果和日志；可在「任务记录」下拉框选择其他已保留的任务，点击「刷新记录」更新列表。列表显示执行日期、时间和状态，选中后显示创建、实际开始、结束时间，统一按北京时间（UTC+8）显示到秒。切换只读取记录，不重新执行插件。读取失败时会重连，也可点击「重新获取状态」；若任务已被历史记录上限清理，页面会提示记录已过期。

插件服务异常退出会由外层守护进程自动拉起。整个容器重启或插件服务退出时，正在运行的任务标记为「已中断」，不会自动重跑；已保存的排队任务恢复执行。插件服务只监听容器内的回环地址，通过私有凭据通信，不需要新增对外端口。请继续通过原有入口启动程序，以便外层守护进程同时管理两个服务。

插件可自行创建文件或启动外部程序，开发者应负责清理临时文件、设置网络请求超时、避免创建脱离父进程的后台服务。插件运行没有 CPU、内存或文件权限沙箱，不应作为多租户不可信代码执行平台。

## cron 定时执行

插件可通过顶层 `heartbeat` 声明一个自动计划，详见「基础配置设置卡和心跳」。自动计划复用已保存设置，不占用 100 个手动计划名额。

点击「我的插件」工具栏的「定时执行」，新增计划，选择已安装插件、填写名称（可选）和 cron 表达式。默认勾选「复用插件已保存的设置」，无需重复填写运行参数：每次触发都会读取插件最新保存的设置。先在插件中填写完整参数并保存，之后修改并保存插件设置，后续计划会自动使用新值，包括插件的预览/正式执行模式。

取消勾选可为此计划配置「独立运行参数」，适合不同计划使用不同配置。独立参数不会随插件设置变化，定时执行也不会覆盖插件表单设置。已有计划继续使用原来的独立参数，编辑时可改为复用保存设置。保存后从下一个匹配的分钟开始执行；支持预览时间、编辑、启用/停用、删除和查看最近任务结果。同一插件可以创建多个计划，总共最多 100 个。

计划卡片「删除」左侧的「立即执行」按该计划当前配置提交一次任务，结果通过「查看结果」查看。复用设置时读取插件最新保存值，独立参数计划使用自身参数；不会覆盖插件设置，也不改变 cron、下次定时执行或计划启停状态。停用的计划可手动执行；插件本身停用、不可用、已有运行/排队任务或队列已满时不能提交。

使用 5 段 cron：`分 时 日 月 周`，不含秒，固定按北京时间 `Asia/Shanghai`（UTC+8）执行。支持 `*`、逗号列表、范围及 `/` 步长，月份和星期也可用英文简称；周日可以写 `0` 或 `7`。日与周都有限定时使用“或”关系；其中有通配符（包括 `*/n`）时按两个字段同时匹配。

| cron 示例 | 执行时间（北京时间） |
| --- | --- |
| `0 9 * * *` | 每天 09:00。 |
| `*/30 * * * *` | 每小时的第 0、30 分钟。 |
| `0 9 * * 1-5` | 周一至周五 09:00。 |
| `0 2 1 * *` | 每月 1 日 02:00。 |

定时执行由插件常驻服务发起，复用插件 `run(params, context)`、执行时限和任务队列，不需要在插件内编写定时循环，自动计划使用 `heartbeat.cron`，不支持单独的顶层 `cron` 字段。上一轮仍在运行或排队、插件停用或队列已满时，跳过本次触发，不累积执行。停用/删除计划不会取消已经提交的任务；卸载插件同时删除该插件的计划。

计划、参数来源及独立参数保存在 `db/toolbox/plugins/.schedules.json`，复用设置的计划只保存引用方式。插件服务重启后自动恢复调度，离线期间错过的触发不补跑；同一分钟已触发的计划也不会因重启重复提交。插件更新保留计划；每次触发都会按当前插件定义校验参数。复用的设置读取失败或必填项缺失时，此次执行报错。最近任务结果从本地任务数据库查询。

## HTTP 接口

所有接口要求已登录 Web 会话或有效 OpenAPI Bearer Token。使用网页登录会话修改插件时，需携带请求头 `X-Toolbox-Request: 1`，不允许跨站调用；Bearer 调用无需该请求头。两种方式导入插件都必须提交 `trusted=true`。

浏览器同源请求通过反向代理改写 Host 或外部端口时，可根据浏览器的 `Sec-Fetch-Site: same-origin` 识别；不以代理后的内部地址误拦截。插件 API 响应设为不缓存，保存参数等私有内容不会作为可缓存响应返回。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/toolbox/plugins` | 插件列表与限制参数。 |
| `GET /api/toolbox/plugins/sidebar` | 获取已启用入口，含 plugin_id、页面 id、revision 和 actions。 |
| `GET /api/toolbox/plugins/<id>/pages/<page_id>?revision=当前版本标识` | 以 JSON 加载清单和声明的页面资源。 |
| `POST /api/toolbox/plugins/<id>/pages/<page_id>/actions` | JSON `{"revision":"当前版本标识","action":"pick","payload":{}}`，返回 result。 |
| `GET /api/toolbox/plugins/sidebar-example.zip` | 下载双页示例。 |
| `POST /api/toolbox/plugins/import` | multipart 字段 `file`（支持格式的插件文件）、`trusted=true`；更新另传 `replace=true`。 |
| `PATCH /api/toolbox/plugins/<id>` | JSON `{ "enabled": false }`、`{ "timeout": 0 }` 或 `{ "remark": "我的任务" }`，每次修改一项；备注留空恢复原名。执行时限 `0` 表示不限时，正整数不设 24 小时上限。 |
| `DELETE /api/toolbox/plugins/<id>` | 卸载代码和持久数据。 |
| `POST /api/toolbox/plugins/<id>/run` | JSON `{ "params": { ... } }`，返回任务及 HTTP 202。 |
| `GET /api/toolbox/plugins/<id>/settings` | 返回 `settings.params`、`saved_at`、`readable` 和输入更新提示；文件损坏时 readable 为 false。 |
| `PUT /api/toolbox/plugins/<id>/settings` | JSON `{ "params": { ... } }`，持久保存设置。 |
| `DELETE /api/toolbox/plugins/<id>/settings` | 清除保存值，恢复默认。 |
| `GET /api/toolbox/plugins/<id>/assets/<path>` | 当前插件包内图片。 |
| `GET /api/toolbox/plugins/<id>/files/<path>` | 插件 data_dir 中生成的图片。 |
| `GET /api/toolbox/plugins/<id>/jobs` | 该插件已保留的任务摘要，按最新到最旧排序；含创建、开始、结束时间（Unix 秒）及状态，结果与日志单独查询。 |
| `GET /api/toolbox/plugins/jobs/<job_id>` | 查询任务，状态为 `queued`、`running`、`success`、`error`、`timeout`、`cancelled` 或 `interrupted`。 |
| `POST /api/toolbox/plugins/jobs/<job_id>/cancel` | 停止正在运行或排队的任务。 |
| `GET /api/toolbox/plugins/settings-sections` | 返回启用插件的设置卡 sections，仅包含卡片选定的字段和已保存值。 |
| `PUT /api/toolbox/plugins/{plugin_id}/settings-section` | 传入卡片的 revision 和 params，替换卡片字段。版本变化或停用时须重新读取。 |
| `GET /api/toolbox/plugins/schedules` | 读取手动和自动心跳定时计划、下次执行时间和最近任务状态，时区固定为 `Asia/Shanghai`。 |
| `POST /api/toolbox/plugins/schedules` | 新增计划，JSON `{ "plugin_id": "text-helper", "name": "每天处理", "cron": "0 9 * * *", "enabled": true, "use_saved_settings": true }`，返回 HTTP 201。独立参数传 `use_saved_settings: false` 和 `params`。 |
| `POST /api/toolbox/plugins/schedules/preview` | JSON `{ "cron": "0 9 * * *" }`，预览接下来三次执行的 Unix 秒时间戳。 |
| `POST /api/toolbox/plugins/schedules/<schedule_id>/run` | JSON `{}` 立即按计划配置运行一次，返回 HTTP 202、`job` 与 `schedule`。可选 `request_key`（32 位小写十六进制）供同一请求重试去重，不接受参数覆盖。 |
| `PUT /api/toolbox/plugins/schedules/<schedule_id>` | 更新计划，字段与新增相同。 |
| `PATCH /api/toolbox/plugins/schedules/<schedule_id>` | JSON `{ "enabled": false }`，启用或停用计划。 |
| `DELETE /api/toolbox/plugins/schedules/<schedule_id>` | 删除计划，不取消已提交任务。 |
| `GET /api/toolbox/plugins/example.zip` | 下载可直接导入的示例。 |
| `GET /api/toolbox/plugins/example.py` | 下载包含内嵌清单的单文件示例。 |
| `GET /api/toolbox/plugins/marketplace-guide` | 查看市场使用与发布说明。 |
| `GET /api/toolbox/plugins/development-guide` | 查看本说明。 |
| `GET /api/toolbox/plugins/ai-development-prompt` | 获取包含当前容器实际环境的 AI 开发提示词；本地预览显示镜像构建参考。 |

运行接口可传 `save_settings: true` 保存当前参数，网页默认传 true，其他 API 调用默认 false。跨站市场操作单独允许，详见市场说明。
