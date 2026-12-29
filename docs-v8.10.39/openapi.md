# TgtoDrive OpenAPI

在「实用工具 → OpenAPI」打开弹窗，创建访问令牌、搜索当前服务接口、下载 OpenAPI 3.0.3 JSON，并复制 curl / Python 示例。关闭后回到原页面，已显示的完整令牌会清除；文档不会自动执行业务请求，不依赖外部 CDN。原 `/openapi` 地址会返回主页面并打开此弹窗。

## 调用

业务接口保留原 `/api/...` 路径。脚本使用请求头 `Authorization: Bearer YOUR_OPENAPI_TOKEN`，不需要网页登录 Cookie。在容器中按实际网络和监听端口配置服务地址，默认端口为 12366。跨主机调用使用 HTTPS。

```python
import os
import requests

response = requests.get(
    os.environ["TGTO_OPENAPI_BASE_URL"].rstrip("/") + "/api/toolbox/plugins",
    headers={"Authorization": "Bearer " + os.environ["TGTO_OPENAPI_TOKEN"]},
    timeout=(5, 30),
    allow_redirects=False,
)
response.raise_for_status()
print(response.json())
```

`TGTO_OPENAPI_BASE_URL` 和 `TGTO_OPENAPI_TOKEN` 由使用者配置，不会自动创建或注入。开发时用占位符，把下载的规范与插件 AI 开发提示词一起提供给 AI；不要把真实令牌发给 AI 或打包进插件。

## 影视探索接入第三方站点

在「实用工具 → OpenAPI」点击「复制影视站点接入指南」，或把下载的规范和「我的插件 → AI 开发提示词」交给 AI。规范的 `GET /api/media/resources/plugins` 操作包含 `x-media-source-guide`，提供[完整协议和可导入的双站点示例](toolbox-plugins.md#影视探索--影视站点接入指南)。请同时提供目标站点的授权接口说明和脱敏响应样例。

插件声明 `media_sources` 并实现 `search_resources(query, params, context)` 即可自动接入。用户在「我的插件」中保存参数、逐站启停和测试。这个过程无需项目令牌。只有从外部调用 OpenAPI 时才使用 Bearer 令牌。

| 操作 | 用途 |
| --- | --- |
| `GET /api/media/resources/plugins` | 获取已安装站点及状态，选择 `available=true` 且 `search` 未关闭的 `key`。 |
| `PATCH /api/toolbox/plugins/{plugin_id}/media-sources/{source_id}` | 单独提交 enabled 开关或 messages 对象，配置消息入口和单次、每日积分上限。 |
| `GET /api/toolbox/plugins/media-example.py` | 下载含报价、按需解锁和消息识别的单文件示例。 |
| `POST /api/media/plugins/{plugin_id}/{source_id}/oauth/start` | 获取授权地址。站点通过同一路径前缀的 GET callback 返回 code 和一次性 state，始终使用发起时的会话。 |
| `POST /api/media/plugins/{plugin_id}/{source_id}/oauth/account` | 按插件声明提交 action 为 status 或 logout，刷新或退出账号。 |
| `POST /api/media/plugins/messages` | 传 text 预览机器人消息规则。明确提交 confirmed=true 和唯一 message_id 时会实际执行，可能扣分并转存。 |
| `POST /api/media/resources/copy-link` 和 `POST /api/media/resources/transfer` | 对 resolve 类型，征得用户确认后发送 source、provider、resolve_id、max_points 与 confirmed=true。价格未知不得执行。 |
| `POST /api/media/resources/preview` | 发送插件拟返回的 `{"items":[...]}`，检查 `data.items` 和 `data.rejected`。不会执行插件。 |
| `POST /api/media/resources/search` | 提交 `{"title":"示例电影","media_type":"movie","sources":["plugin:cinema-demo:north"]}`，读取 `data.items` 和逐站 `data.errors`。省略 sources 会查询所有可用来源。 |

## 手动增量 STRM 同步

网页「STRM 生成 → 手动增量同步」中的每行配置可通过 `POST /api/manual-strm-groups` 即时保存或更新，无需调用 `POST /api/env`、触发全局保存或重启。`DELETE /api/manual-strm-groups` 删除配置但不会删除已生成文件。保存组后的同步可使用 `POST /api/manual-strm-groups/run`。

也可直接用 `POST /api/manual-strm-sync/run` 启动一次同步，不需要预先创建或保存组：

```python
import os
import requests

response = requests.post(
    os.environ["TGTO_OPENAPI_BASE_URL"].rstrip("/") + "/api/manual-strm-sync/run",
    headers={"Authorization": "Bearer " + os.environ["TGTO_OPENAPI_TOKEN"]},
    json={"provider": "115", "folder_id": "123456789", "strm_dir": "/app/115网盘"},
    timeout=(5, 30),
    allow_redirects=False,
)
response.raise_for_status()
task_id = response.json()["task_id"]
```

`provider` 可设为 `123`、`115` 或 `guangya`；`folder_id` 是源目录 ID，`strm_dir` 是容器内 STRM 基础目录绝对路径。接口返回 HTTP 202 并在后台同步，不保存配置。程序会在基础目录下创建以源文件夹名称命名的子目录；例如源目录名为 `test`、`strm_dir` 为 `/app/115网盘`，文件会写入 `/app/115网盘/test`。使用 `GET /api/manual-strm-groups?provider=115` 查询 `tasks[task_id]` 的任务状态。`GET /api/manual-strm-groups/fs/list?path=/app` 用于浏览容器内 STRM 目录。

## 全量 STRM 目录排除

123、115、光鸭的 `ENV_123_STRM_SKIP_DIRS`、`ENV_115_STRM_SKIP_DIRS` 和 `ENV_GUANGYA_STRM_SKIP_DIRS` 接受英文逗号分隔的目录名。全量和定时 STRM 同步按完整目录名称精确匹配，命中后不进入该目录或任何子目录；已有本地 STRM 在清理时也会保留。该设置不作用于网页手动增量同步或 `POST /api/manual-strm-sync/run`。

业务接口要求网页登录会话或有效 Bearer Token。`/api/v1/access_token` 保持原有匿名调用方式，由请求体内的 123 云盘凭据完成上游交换，且不出现在 OpenAPI 文档中；它不是本项目 OpenAPI 令牌签发接口。

可信插件可调用 `POST /api/123/openapi-token`，携带本项目的 OpenAPI Bearer Token，并提交 `{"force_refresh": false}`（或 `{}`）。服务调用项目 `gettoken.get_access_token()`，返回 `{"success": true, "access_token": "...", "token_type": "Bearer"}`；123 返回令牌失效时，可提交 `{"force_refresh": true}` 调用 `force_refresh_access_token()`。此接口仅接受 Bearer 鉴权，网页登录会话不能代替；响应为 `Cache-Control: no-store`，获取失败返回 HTTP 503。调用方不得将返回的 123 Token 写入日志、报告或插件包。Docker 内正常导入编译后的 `gettoken.so`，无需明文源码。

`POST /api/guangya/openapi-token` 提供项目当前光鸭大号（`primary`）的访问 Token，同样仅接受 OpenAPI Bearer 鉴权。提交 `{}` 或 `{"force_refresh": false}` 时复用项目有效 Token，临近过期由项目自动刷新并保存；光鸭业务接口明确报告认证失效时，提交 `{"force_refresh": true}` 由项目强制刷新。返回 `success`、`access_token`、`token_type`（Bearer）、`device_id`（用于光鸭 `did` 请求头）、`dt`、`expires_at`（Unix 秒）。不返回 `refresh_token`，不接受账号切换参数，不读取媒体探测小号。响应禁止缓存，失败返回 HTTP 503 和 `code=guangya_token_unavailable`，错误中不包含上游凭据。可信的 115 → 光鸭插件只可在 TMDB 识别成功且小号日期目录文件已核验后临时使用它进行主号 GCID 秒传；主号结果未核验不得删除 115 源文件。

`POST /api/guangya/media-probe-account/openapi-token` 的请求体和返回字段相同，但**固定使用** `media_probe` 光鸭小号。它不能选择账号，也绝不会在小号不可用时回退到 `primary` 大号。115 → 光鸭普通离线插件必须调用此接口；普通 URL 离线直接提交到其目标根目录下由插件创建/复用的 `YYYY-MM-DD`（Asia/Shanghai）文件夹。光鸭业务接口明确返回 Token 无效、过期或未授权时，再以 `{"force_refresh": true}` 请求一次并仅重试同一个 HTTP 请求一次。网络超时、连接中断或未知写入结果不得自动重建离线。

`POST /api/115/openapi-cookie` 仅接受项目 OpenAPI Bearer Token 和空 JSON 对象 `{}`，返回项目当前 115 Cookie。可信插件应仅在内存中把它传给 115 客户端生成本轮直链；不得写入 JSON/SQLite 账本、日志、错误消息、插件结果或安装包。接口响应为 `Cache-Control: no-store`；Cookie 不可用时返回 HTTP 503。

`POST /api/ai-media-parser/recognize` 接收 `filename`，以及可选的 `relative_path`、`sibling_filenames`、`parent_name`、`source_root_path`、`parent_tmdb_id`、`source_folder_id`。它沿用 115 整理的名称识别路径，但不移动文件、不写整理历史、不做媒体探测。只有 `recognized=true`，并同时返回 `tmdb_id`、`media_type`、`standard_name`、`standard_title`、`title_start`、`title_end` 时，调用方才可基于**标准名称**替换标题片段并追加 TMDB 标签；否则必须保留原文件名。电影标准模板是 `标题 (年份) - 规格.扩展名`，剧集模板是 `标题.年份.SxxExx.第N集.规格.扩展名`，不能将两者混用。识别成功时还可能返回解析器确认的 `release_group`、`resource_metadata` 和剧集 `season`/`episode`/`episode_end`；调用方只能在这些字段确实存在时展示它们或精确移除标准名称末尾对应的 `-发布组`，不得从任意文件名猜测发布组。`recognized=false` 且 `upstream_failure=false` 表示正常的语义未匹配；`recognized=false` 且 `upstream_failure=true` 表示 API 内部访问 TMDB/AI 等上游失败，调用方应重试，不得把它当作正常未识别后改用不可信的站点标题或外部 ID。

115 的签名下载地址可能绑定生成它的 Android UA，而光鸭普通 URL 离线会先以 `Go-http-client/1.1` 探测元信息、后以 Android UA 下载。因此插件生成直链后应立即调用 `POST /api/115/offline-relay`，提交 `target_url`、真实 `size`、115 `sha1`、最终 `name` 和可选 `expires_in`（60–21600 秒）；接口返回稳定的 `relay_path`：`/offline/115/{size}/{SHA1}`。同一大小和 SHA1 再次登记时，路径保持不变，但服务端会刷新它背后的短时 115 签名直链；这让光鸭可以按同一个普通 URL 尝试命中自己的离线缓存，未命中时仍按普通离线继续。把该路径拼接到可被光鸭公网访问的项目根地址后，再作为普通 URL 调用光鸭解析/创建任务。中继对 Go UA 只返回文件大小和下载文件名，不跳转到 115；其他 UA 才收到 302。原始直链不得落盘或出现在日志中。若项目在内网，必须配置一个能从光鸭访问的 `relay_base_url`，而不能使用容器内 `127.0.0.1`。

既有的光鸭**大号**离线发布插件每轮先请求 `/api/guangya/openapi-token`；115 → 光鸭普通离线插件先请求上述 `media-probe-account` 小号接口执行普通 URL 离线，且不会用主号替代这一步。插件直接投递到小号目标根目录下当天的日期目录；仅可信 TMDB 识别且小号日期目录文件已核验的文件，才额外请求大号接口完成 GCID 秒传。未识别文件的小号核验成功后即可删除 115；已识别文件必须在主号目标目录核验成功后才可删除 115。日期目录、任务 ID 和阶段状态持久化在插件账本中，容器重启后恢复时不会盲目重建目录、离线或秒传。获取失败就结束/跳过本轮，下一轮再试。运行中 Token 明确失效时由项目刷新，不自行刷新，也不回退到插件本地 Token 文件。已经完成的外部操作不会回滚，原断点与队列用于后续轮次继续。

`POST /api/save_json` 需要 Bearer Token 或网页登录会话，并且每次必须在 JSON 顶层传入 `target_dir_id`。接受非负整数或数字字符串，推荐字符串以避免大整数精度丢失，`"0"` 表示明确选择根目录。缺少或格式错误时返回 HTTP 400，不创建任务。已移除“API 保存 JSON 目录 ID”设置及其目录选择入口；请求不会回退到旧配置，也不会因光鸭 JSON 的自动识别而忽略指定目录。

```python
payload["target_dir_id"] = "123456789"
response = requests.post(
    target_url,
    json=payload,
    headers={"Authorization": "Bearer " + os.environ["TGTO_OPENAPI_TOKEN"]},
    timeout=15,
)
```

## 凭据和会话

- 凭据具有后台管理员权限。只对可信插件或应用授权，最多同时保存 20 个凭据。撤销后后续请求立即失效。
- 完整令牌只在创建时显示一次，服务端仅保存 SHA-256 摘要。列表不返回明文、摘要或会话内容。
- 存储位于 `/app/db/openapi/tokens.sqlite3`，随 `/app/db` 持久卷保留。每个令牌的扫码、短信等业务会话在服务端隔离保存，Bearer 请求不会创建浏览器登录 Cookie。
- 创建、查看及撤销凭据只能通过网页登录会话完成，并受同源请求校验保护。不能用一个 API Token 签发更多 Token。
- 普通网页登录保持现有行为。已有独立认证的 Emby deep-delete webhook 与 PikPak captcha callback 保留原 query token / 一次性 state 校验。第三方授权和危险操作确认也继续生效。
- 如果收到 HTTP 503 且 `code` 为 `session_persistence_failed`，说明业务操作可能已完成，但会话保存失败。先核对业务结果，不要自动重试，以免重复执行。

## 接口规范

每个接口都有中文名称和具体用途说明。列表直接展示用途摘要，展开后可查看完整「接口说明」、参数及调用示例；搜索支持名称、用途和路径，下载的 JSON 规范也包含相同说明。保存配置、重启、后台任务、文件操作和图片或文件响应等行为会在对应接口说明中标明。

`GET /api/openapi/spec` 接受网页登录会话或 Bearer Token。规范按当前应用真实注册的路由生成，不展示未加载的功能。排除网页登录、退出、凭据管理及匿名兼容接口 `/api/v1/access_token`；页面、静态资源、播放器直链与独立代理服务不属于此业务接口目录。

当前业务界面未开放的影视收藏、自动订阅、Emby 缺集补档及种子文件上传接口不收录到 OpenAPI：包括 `/api/media/favorites`、`/api/media/subscriptions`、`/api/media/emby-missing` 下的接口，以及 `POST /api/media/resources/torrent`。弹窗、下载的 JSON 和插件 AI 提示词中的接口索引统一使用此公开范围。隐藏规则独立于原路由鉴权，原后端路由保持现有行为；其他影视查询、资源检索、手动转存和链接离线接口继续提供。

请求字段来自构建时 AST 静态分析，`x-documentation-level: inferred` 表示参数参考而非完整验证模型，`generic` 表示未细化。动态字段与委托其他模块解析的请求体保留开放定义，不猜测必填字段、默认值或全部响应结构。按实际业务校验补充参数。部分接口返回文件、图片、HTML 或 302，请按 Content-Type / 状态码处理；重定向不要携带 Token 跳转到其他服务。

插件导入、启停、运行、市场来源配置及安装接口标注 `documented`，已核对请求字段的类型和必填条件。运行接口的 `params` 内容仍由目标插件的 `inputs` 决定，先读取插件列表中的清单再填写；示例中的空对象适用于没有必填参数的插件。

导入支持单 `.py`、ZIP/PYZ、TAR 系列及 7z/RAR，实际能力由 `GET /api/toolbox/plugins` 的 `formats` 返回。市场接口 `GET /api/toolbox/marketplace` 同步频道内置来源与自定义目录，传 `cached=1` 仅读取本地缓存。安装请求的 `source_id`、`id`、`version`、`sha256` 来自选中的实际目录条目，`trusted` 为布尔值 `true`。详见[市场说明](toolbox-marketplace.md)。

从 `GET /api/toolbox/plugins/sidebar` 获取已启用页面的插件 ID、页面 ID、revision 和 actions。请求 `GET /api/toolbox/plugins/{plugin_id}/pages/{page_id}?revision=...` 加载资源，向同路径的 `/actions` 提交含 revision、action 和可选 payload 的 JSON 对象。版本变化后重新读取目录，避免重复执行有副作用的动作。详见[侧边栏示例](toolbox-plugins.md#插件侧边栏页面)。

构建镜像前执行 `python tools/generate_openapi_catalog.py` 更新 `docs/openapi-routes.json`。Docker builder 自动执行此步骤，再移除生成器源码、保护主程序。最终容器只需静态 JSON 与运行中的 Flask 路由表，不依赖 `.py` 源码或 requirements.txt。开发时可用 `python tools/generate_openapi_catalog.py --check` 检查目录是否同步。

接口名称和用途维护在 `docs/openapi-descriptions.json`，按「HTTP 方法 + 原 Flask 路径」区分；同一路径的读取、保存和删除分别说明。新增接口后需同步补充用途，再重新生成目录；缺少说明或说明为空会中止目录生成，避免构建出的镜像继续出现没有用途的接口。请求字段的 `inferred` / `generic` 标记表示参数模型的细化程度，与用途说明是否完整无关。
