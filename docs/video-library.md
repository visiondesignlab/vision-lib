# 团队视频上传

视频页「上传视频」直接上传并公开，不进入原有的私密链接投稿审核队列。

- Cloudflare account: `3965f240830d69b74732b49919490c94`（Neoedon）。不要使用旧 Playground 的 `72011e6b862c542b74a1f1289ea0f689` 账户部署。
- R2: `vision-lab-videos`，Standard，亚太，保持私有。
- Worker: `vision-lab-videos`，通过 R2 binding 读写，SQLite Durable Object 保存目录、上传状态和配额。不需要把存储密钥放在网页中。
- 前端地址由 `static/video-library-config.json` 指定。本地页面和 Pages 均运行时读取在线目录，合并到原有案例，视频与新作品目录不进入 Git。
- 原有 CMS 内容、链接投稿与发布快照继续使用现有流程。云端投稿不显示指向本地 CMS 的无效编辑入口。

## 上传与限制

只接受可由浏览器播放的 MP4，建议 H.264/AAC；单文件 200 MiB，最长 60 分钟。浏览器生成 JPEG 封面，视频按 8 MiB 分片上传。服务核对文件头、每片大小、完整性和上传凭证后才公开。Range/HEAD 支持拖动播放。

每个 IP 每小时最多发起 5 次上传，最多 1,000 条作品；容量预留上限为 8 GiB（含每条 512 KiB 封面预留）。未完成上传两小时后清理。这些限制只覆盖本服务；账户其他桶、人工上传、请求用量和异常流量仍可能产生费用，并非 Cloudflare 的账单硬上限。

免登录意味着任何可访问网站的人都可以投稿。Origin 检查只是浏览器来源约束，不能替代身份认证。每次上传使用独立随机凭证，客户端保存到当前站点的 localStorage，仅能撤回对应作品。撤回先移除 R2 文件再删除目录记录。直接播放链接缓存最多 5 分钟。

## 部署和验证

在 `video-service` 运行 `wrangler deploy`，确保凭证可访问上述账户。禁止用全局旧账户配置替代。服务独立部署；网页首次接入需要一次 Pages 发布，以后上传不用重新发布。

本地测试：`wrangler dev --config video-service/wrangler.jsonc --local --port 8795`。运行 `VISION_VIDEO_TEST_URL=http://127.0.0.1:8795 python tests/test_video_library.py` 对本地服务测试权限、分片、配额、撤回与 Range；不要把破坏性测试指向生产服务。

更换域名或开发端口时同步调整 Worker 的允许来源列表。不要在静态 JSON、Git 或日志中写入上传凭证、Cloudflare API Token。

## 管理员

复用本地 CMS 的管理密码、HttpOnly 会话和 CSRF 校验。视频卡片与详情提供编辑标题、作者、介绍及删除入口，修改即时同步到云端；不把团队视频写回静态 CMS 快照。GitHub Pages 保持现有的公开浏览模式。

本地私有配置为 `data/video_service_admin.json`，权限 0600，字段为 `api_url` 与 `key`。同一密钥放在 Worker 的 `ADMIN_KEY` secret；部署时保留已有 secret binding。密钥不能写入 Git、静态站点、浏览器 localStorage 或日志。

本地 Worker 的 `.dev.vars` 可设置独立测试用 `ADMIN_KEY`，运行合约测试时通过 `VISION_VIDEO_TEST_ADMIN_KEY` 提供相同测试值。后台管理员连接使用 certifi CA 验证 HTTPS，不关闭证书校验。
