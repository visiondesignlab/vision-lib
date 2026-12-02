# 团队视频上传

视频页「提交作品」直接上传并公开，不进入原有的私密链接投稿审核队列。

- Cloudflare account: `3965f240830d69b74732b49919490c94`（Neoedon）。不要使用旧 Playground 的 `72011e6b862c542b74a1f1289ea0f689` 账户部署。
- R2: `vision-lab-videos`，Standard，亚太，保持私有。
- Worker: `vision-lab-videos`，通过 R2 binding 读写，SQLite Durable Object 保存目录、上传状态和配额。不需要把存储密钥放在网页中。
- 前端地址由 `static/video-library-config.json` 指定。本地页面和 Pages 均运行时读取在线目录，合并到原有案例，视频与新作品目录不进入 Git。
- 原有 CMS 内容、链接投稿与发布快照继续使用现有流程。云端投稿在 CMS 的「团队习作」中独立维护；不混入本地草稿审核队列。

## 上传与限制

只接受可由浏览器播放的 MP4，建议 H.264/AAC；单文件 200 MiB，最长 60 分钟。浏览器生成 JPEG 封面，视频按 8 MiB 分片上传。服务核对文件头、每片大小、完整性和上传凭证后才公开。Range/HEAD 支持拖动播放。

每个 IP 每小时最多发起 5 次上传，最多 1,000 条作品；容量预留上限为 8 GiB（含每条 512 KiB 封面预留）。未完成上传两小时后清理。这些限制只覆盖本服务；账户其他桶、人工上传、请求用量和异常流量仍可能产生费用，并非 Cloudflare 的账单硬上限。

免登录意味着任何可访问网站的人都可以投稿。Origin 检查只是浏览器来源约束，不能替代身份认证。每次上传使用独立随机凭证，客户端保存到当前站点的 localStorage，仅能撤回对应作品。撤回先移除 R2 文件再删除目录记录。直接播放链接缓存最多 5 分钟。

## 部署和验证

在 `video-service` 运行 `wrangler deploy`，确保凭证可访问上述账户。禁止用全局旧账户配置替代。服务独立部署；网页首次接入需要一次 Pages 发布，以后上传不用重新发布。

本地测试：`wrangler dev --config video-service/wrangler.jsonc --local --port 8795`。运行 `VISION_VIDEO_TEST_URL=http://127.0.0.1:8795 python tests/test_video_library.py` 对本地服务测试权限、分片、配额、撤回与 Range；不要把破坏性测试指向生产服务。

更换域名或开发端口时同步调整 Worker 的允许来源列表。不要在静态 JSON、Git 或日志中写入上传凭证、Cloudflare API Token。

## 管理员

复用本地 CMS 的管理密码、HttpOnly 会话和 CSRF 校验。视频卡片与详情提供编辑标题、作者、介绍及删除入口，修改即时同步到云端；不把团队视频写回静态 CMS 快照。公网也提供管理员登录，使用云端会话管理团队习作；原有静态内容的完整 CMS 保持本地工作流。

本地私有配置为 `data/video_service_admin.json`，权限 0600，字段为 `api_url` 与 `key`。同一密钥放在 Worker 的 `ADMIN_KEY` secret；部署时保留已有 secret binding。密钥不能写入 Git、静态站点、浏览器 localStorage 或日志。

本地 Worker 的 `.dev.vars` 可设置独立测试用 `ADMIN_KEY`，运行合约测试时通过 `VISION_VIDEO_TEST_ADMIN_KEY` 提供相同测试值。后台管理员连接使用 certifi CA 验证 HTTPS，不关闭证书校验。

### 公网管理员登录

Worker `ADMIN_PASSWORD_HASH` secret 保存带盐的 PBKDF2-SHA256 校验值（100,000 次），输入先使用 `ADMIN_KEY` 做 HMAC。首次配置沿用当前本机管理密码，明文不进入 Worker 配置、Git 或日志。启用完整 CMS 连接后，本机或公网改密都会先同步云端校验值并撤销旧会话；同步失败时保留原密码。重新配置此 secret 也会使已有云端会话失效。

`POST /auth/login` 每个 IP 五分钟最多五次失败尝试。成功后生成独立的 12 小时随机会话，只存摘要于 Durable Object；浏览器仅在 sessionStorage 保存此短期凭证，刷新仍可使用，关闭标签页结束。`POST /auth/logout` 服务端撤销会话。`GET /auth/session` 和 `/admin/videos` 逐次验证会话；本地服务器仍可通过私有 ADMIN_KEY 桥接。浏览器不会得到存储或管理员主密钥。

本地合约测试另设 `VISION_VIDEO_TEST_ADMIN_PASSWORD`；只可连接 localhost 的 Wrangler，不对真实团队作品做测试写入。

### 完整内容管理与云端团队习作

公网和本机统一加载 `cms.js`。团队习作是完整后台中的新增栏目，原有工作台、内容、审核、投稿、AI 导航与账号设置均保留。

原有 CMS 数据继续保存在当前本机内容服务中，不复制到第二套后台。开启私有 `data/video_service_admin.json` 中的 `cms_relay: true` 后，`server.py` 启动一个出站长轮询，通过已有 Worker 转交经过管理员会话验证且在白名单中的 CMS 请求。本机服务需在线；离线时保留完整栏目并明确显示连接状态，云端团队习作仍然可以管理。中继不开放任意本机 URL、不改变原有 CSRF 与版本校验，也不公开私有目录。素材转交上限 20 MB，较大素材使用本机后台；团队视频独立分片上传仍为 200 MB。

原有内容沿用审核与站点发布流程，团队视频操作即时对所有访客生效。公网修改管理密码时，同步更新本机和云端并使旧会话失效。公网中继仅在本机服务读取到显式私有配置时启用，测试临时数据目录不会自动连接生产服务。
