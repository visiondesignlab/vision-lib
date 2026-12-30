# GitHub Pages 发布

目标仓库：`visiondesignlab/vision-lib`。主站：`https://design.viaim.cn/`。

GitHub Pages 的 Custom domain 设为 `design.viaim.cn`，DNS CNAME 指向 `visiondesignlab.github.io`。主站发布在域名根目录，构建的 `basePath` 为空；旧 `https://visiondesignlab.github.io/vision-lib/` 由 Pages 重定向到新域名。当前使用 Actions 发布，域名以 Pages 设置为准，不依赖仓库中的 CNAME 文件。证书就绪后启用 Enforce HTTPS。

三个 Worker（视频上传 / CMS、Playground、作品链接投稿）的 `SITE_ORIGIN` 为 `https://design.viaim.cn`，`ADDITIONAL_SITE_ORIGINS` 保留旧 Pages 来源，兼容切换时尚未关闭的页面。域名或来源调整后，需要分别部署这些 Worker；仅发布 Pages 不会更新服务端白名单。新域名使用独立的浏览器存储，管理员需重新登录；本机收藏、Playground 记录和上传撤回凭证不会自动跨域迁移。

## 内容边界

`data/`、原始 `media/`、密码、令牌、会话、审核记录、待发布内容、日志和测试输出均不提交。
`publish/` 是仅含已发布内容的快照；包含这些内容实际引用的媒体。Python 内容管理服务继续在本机运行。
用户指定「先放本地」的记录在 CMS 私有备注中保留独立一行 `[local-only]`。本地前台可浏览，快照导出会排除该记录及其独占媒体；核对公开快照时应与去除这些保留项后的本地 API 内容比较。仅在用户明确允许上线后移除标记，日常自动发布不得清除它。
Pages 使用静态 JSON，图片切图和 AI 提示词跳转在浏览器中运行，不需要云端 Python 服务。

品牌规范和三份公司介绍直接引用 Air 的 PDF 地址，继续使用站内阅读器。Air 没有通过 CORS 暴露 Accept-Ranges，因此阅读器使用 HEAD 获取在线文件长度，再通过 PDF.js Range Transport 分段读取；在线 PDF 可能经过 Air 压缩，大小不能取原始上传文件的元数据。下载地址使用 Air 的 `dl` 参数，避免跨域 download 属性失效后跳出页面。

公开案例视频从原站在线播放，`catalog/video-sources.json` 保存已验证的 X 原站视频地址。公开 API 和快照通过 `media_delivery.py` 转换引用，不修改私有 CMS 记录和本地原片；新增或地址失效的条目可回退到来源播放器。运行 `python3 scripts/sync_video_sources.py` 补充新来源，使用 `--refresh` 重新验证全部地址。日刊使用 YouTube、Vimeo、Framerate 在线播放器；原站不允许嵌入时保留「查看原片」。

`catalog/external-assets.json` 列出的本地 PDF 和日刊视频仅作备份，不复制到 Pages，也不从旧 Release 重新下载。旧 Release 保留作历史备份。

## 发布更新

公开媒体外置流程见 [公开资源存储与迁移](asset-storage.md)。只有 `catalog/storage.json` 的 `enabled` 为 `true` 时才使用 OSS；启用后，快照导出会自动同步新增公开媒体并校验。CORS 与远端对象检查未通过时不得切换或发布。

先在本地完成审核，再执行：

```sh
python3 -m pip install -r requirements.txt
python3 scripts/sync_video_sources.py
python3 scripts/export_pages_snapshot.py
python3 -m unittest discover -s tests -p 'test_*.py'
python3 tests/browser_routes.py   # 先安装 Playwright 和 Chromium，见 README
python3 scripts/verify_oss_assets.py
python3 scripts/build_pages.py --base-path ''
python3 scripts/check_public_credentials.py
git add -u
git add static scripts tests docs publish catalog .github ai_directory.py media_delivery.py asset_storage.py
git diff --cached --stat
git commit -m "Update Vision Lib published content"
git push origin main
```

提交前遵循项目 AGENTS.md，检查其他项目聊天、当前差异和本地运行结果；其他聊天仍在调整时暂停提交与部署。GitHub CLI 必须使用 `visiondesignlab`，Pages 发布来源为 GitHub Actions。`main` 的推送自动触发构建部署。

本地预览与主站一致的根目录：

```sh
python3 scripts/build_pages.py --output output/pages-domain-preview --base-path ''
python3 -m http.server 8792 --bind 127.0.0.1 --directory output/pages-domain-preview
```

需要与线上构建逐字节比对时，使用相同的 `VISION_INTAKE_URL`（GitHub 仓库变量，公开的投稿接口地址）；它不属于 OSS 凭据。

打开 `http://127.0.0.1:8792/`。每条已发布详情、切图与品牌资产均生成独立入口文件，可刷新或直接分享。需要验证旧项目子目录部署时，仍可显式使用 `--base-path /vision-lib`。

构建会检查发布状态、内部字段、素材校验和及 1 GiB 体积上限。PDF 和在线来源视频不占 Pages 文件容量；无在线来源的本地上传附件仍计入体积，不应删除容量校验。

拉片报告的 JPEG 配图在发布包中生成同尺寸 WebP 预览（质量 90，method 6），仅在体积至少减少 5% 时采用。method 6 使用更充分的编码搜索减少体积，增加构建耗时，不降低质量参数或分辨率。列表封面、正文和镜头索引链接同步指向预览，图片来源清单分别记录原文件与预览的哈希。本地原图、Drive 原文件及原 Markdown 不改动，品牌资产和产品界面下载不参与此优化。

日刊的静态 PNG 配图在发布包中转换为无损 WebP，逐张验证尺寸与 RGBA 像素完全一致，仅在体积至少减少 5% 时采用。正文与封面链接同步更新，`static/journal/image-previews.json` 记录原图和预览的哈希。动画、超过 WebP 尺寸限制或高位深 PNG 保留原格式；本地原图不改动。

## 首次加载与故障恢复

Pages 构建把本地样式按原有顺序合成 `static/site.css`，并保留各文件相对素材地址；资源映射、共享运行时和菜单合成带内容版本的 `static/startup.js`。两个包随发布更新，不引入第三方 CDN。模块入口与直接依赖提前加载，字体请求不阻塞页面内容。

公开作品先读取发布快照，团队上传与管理员状态独立刷新。模型、日刊、拉片等页面不等待作品总数。公共 JSON / 正文读取在连续 20 秒无进展时超时，每次响应总时长最多 60 秒；接收数据时重置空闲计时，避免把仍在传输的慢速响应过早中断。网络错误、截断响应或临时服务故障最多重试一次；权限与不存在错误不重试，也不重放写入操作。团队视频配置的空闲时限为 4 秒，总时长最多 12 秒。

脚本加载失败或启动等待超过 15 秒时，首屏显示重新加载入口。网络恢复后正常加载的脚本仍可接管页面。`tests/browser_startup.py` 在隔离的 Pages 预览中阻塞字体、上传配置和目录请求，验证首屏独立渲染、错误恢复与团队作品直达；`tests/content_reads.mjs` 验证响应正文超时、取消和只读重试。

## 飞书发布通知

提交正文使用 1、2、3、4 或项目符号，逐项写清实际更新的内容名称、数量、使用变化及相关页面链接。通知优先读取这些详细改动，去重后按数字编号展示，最多展示 8 项；只有正文没有分项时才使用提交标题。验证和实现备注放在分项之外，避免混入用户公告。手动发布也读取当前提交正文。

`Publish Vision Lab` 在每次 `main` 推送或手动发布结束后，通过「Vision Lab Bot」应用机器人向「个个都是美工」发送信息卡片：标题为「Vision Lab · 发布成功」或「Vision Lab · 发布未完成」，正文显示操作人、提交编号与最新改动，底部提供「在线查看」「仓库地址」两个按钮。失败时补充构建和 Pages 状态，只有部署成功才标为发布成功。Pages 部署最多等待 30 分钟，避免同步文件超过默认 10 分钟时过早判定失败。

应用只需 `im:message:send_as_bot` 权限，并加入目标群。仓库 Actions Secrets 只保存 `FEISHU_APP_ID`、`FEISHU_APP_SECRET` 和 `FEISHU_CHAT_IDS`；当前群列表仅保留「个个都是美工」。凭据不进入仓库、静态构建或日志。2026-12-03 用户确认主动从「上市 aura mate」移除机器人，已停止向该群推送；不得自动重新加群、补发或持续报告其成员资格错误。

通知只发送到 `FEISHU_CHAT_IDS` 当前配置的目标群并记录结果；发送失败会将通知任务标为失败供排查。应用发送使用工作流、目标群和卡片内容共同生成的 UUID，超时仅以相同 UUID 重试一次（飞书去重窗口为 1 小时）；重跑后发布结果改变时会产生新的 UUID。结果仍不明时必须回读群消息后处理；超过 1 小时重跑工作流也应先回读，避免重复。日志记录成功消息 ID，核验须确认发送者为「Vision Lab Bot」应用。

## 独立设计工具发布包

`/tools/` 挂载 `visiondesignlab/viaim-icons-ui` 独立维护的静态产物；主站只保留「设计工具 ↗」普通链接，工作台通过「设计平台 ↗」返回主站。两个项目不合并源码、不使用 iframe。现有 `/tools/ai-nav`、`/tools/ai-models`、`/tools/image-slicer`、`/tools/playground` 继续由主站提供。

`catalog/design-tools-release.json` 固定 `version`、完整 `sourceCommit`、Release ZIP `url` 和 `sha256`；禁止 `latest` 下载地址。`null` 仅用于尚未接入产物时，不能发布带有工具入口但缺少产物的版本。ZIP 根的 `release.json` 必须与版本和提交一致，并声明 `basePath: "/tools/"`、`siteUrl: "https://design.viaim.cn/tools/"`、`assetPrefix: "design-tools/product-ui/"`。

构建通过 `scripts/design_tools_release.py` 下载和验证 ZIP，缓存位于忽略的 `output/design-tools-cache/`。解压拒绝越界、符号链接、重复文件及主站目录覆盖；仅允许工作台约定的顶层文件和目录。安装在主站 OSS 改写及路由生成之后，避免修改独立素材清单。`build-info.json.designTools` 记录来源、版本、提交及校验和。回滚时将固定配置恢复到已验收版本，重新构建发布。

本地启动前将发布包安装到一个新目录：

```sh
python3 scripts/design_tools_release.py --output output/design-tools-preview
VISION_DESIGN_TOOLS_DIR="$PWD/output/design-tools-preview" python3 server.py --host 127.0.0.1 --port 8787
```

本地预览只读已安装文件，不在请求中下载。更新版本时使用新目录，不覆盖旧缓存。独立截图继续直连 `viaim-design` 的 `design-tools/product-ui/`，不写入主站 `catalog/oss-assets.json`，也不清理历史 `vision-lib/assets/` 对象；同域部署无需新增 DNS 或 CORS 来源。

迁移分两次发布：第一阶段挂载工作台和互链，保留原「产品界面」全部功能；Icon System 会话完成线上验收并明确放行后，第二阶段才发布旧入口移除和旧链接参数兼容跳转。
