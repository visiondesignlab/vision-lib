# 公开资源存储与迁移

网站代码、HTML 正文和 JSON 内容索引保留在 GitHub Pages。公司 OSS `viaim-design`（新加坡）负责仓库原先托管的公开图片、字体、视频附件与设计下载包。团队成员上传的视频和作品数据库继续使用原有 Cloudflare R2 / Worker / Durable Object；Air PDF、原站播放器、Figma、Drive 链接不变。

## 当前切换状态

以 `catalog/storage.json` 的 `enabled` 为准。`false` 表示资源仍按原方式发布，OSS 清单仅供迁移验证；不能据此声称线上已切换。首次上线必须先通过跨域、浏览器和下载验证，再改为 `true`。

`assetBaseUrl` 是唯一的资源域名配置。`catalog/oss-assets.json` 保存公开路径、内容哈希、对象 Key、大小和原件哈希，不含密钥。对象位于 `vision-lib/assets/<hash-prefix>/<sha256>/<filename>`，使用一年缓存；内容变化生成新 Key。迁移脚本不会删除远端对象、覆盖共享目录或更改 Bucket ACL。

## 凭据

同步脚本在本机读取 `OSS_ACCESS_KEY_ID` / `OSS_ACCESS_KEY_SECRET`，或 `VISION_OSS_CREDENTIALS_CSV` 指向的 CSV。也可在已忽略的 `data/oss-storage.json` 配置 `credentialsCsv` 文件路径。不得把 CSV、密钥或签名写入目录清单、网页、日志或 Git。

GitHub Actions 只对已同步的公开资源执行无凭据读取校验，不需要 OSS 写密钥。新文件由运行 CMS 和日常导入任务的本机上传。

## 首次迁移

1. 核对本地、远端、其他项目聊天和已批准快照，生成拥有 `.vision-pages-build` 标记的公开构建。
2. 执行 `python3 scripts/sync_oss_assets.py --build <公开构建目录> --credentials-csv <本机凭据路径>`。它只读取公开构建内的媒体，保留网页优化版本，逐对象匿名下载并验证 SHA-256 后原子更新清单。失败时清单不更新，重新执行可从本机验证检查点恢复。
3. 让 Bucket 管理员配置读取 CORS：来源 `https://design.viaim.cn`、`https://visiondesignlab.github.io`、`http://127.0.0.1:8787`、`http://localhost:8787`；方法 GET、HEAD；允许请求头 Range；暴露 Content-Range、Content-Length、ETag、Accept-Ranges；建议开启 Vary: Origin。
4. `python3 scripts/verify_oss_assets.py --staged` 检查跨域和全部远端对象。随后使用 `python3 scripts/build_pages.py --preview-oss --output output/oss-preview` 生成候选版本。该命令本身不会开启线上切换。
5. 在本地端口 8787 验证修改后的应用；从允许的本地来源验证候选版本的日刊、拉片、品牌字体、产品图片导出与下载。确认后启用 `catalog/storage.json`，按 AGENTS.md 完成快照、测试、提交、部署和公网回读。
6. 公网确认后，依据已验证清单仅从 Git 当前版本移除媒体，保留本机原件和远端对象。新增素材目录加入忽略规则，避免后续再次提交二进制。

申请资源自定义域名时，先完成 OSS 域名映射、DNS、HTTPS 和跨域实测，再只修改 `assetBaseUrl`。默认 OSS 域名的 attachment 响应不影响普通图片展示，但跨域 fetch、字体和 Canvas 必须通过实测。

## 后续发布

启用后，继续运行 `python3 scripts/export_pages_snapshot.py`。它先导出公开记录，再准备尚未同步的素材，上传并逐项校验，最后更新 OSS 清单。已迁移且未变化的文件无需重新上传；本地专用、草稿、私有原片不进入这个流程。

`python3 scripts/verify_oss_assets.py` 是发布前检查，GitHub Actions 同样执行。构建遇到未同步或发生变化的媒体会失败，不能直接提交原图绕过检查。全新 Git checkout 不需要下载已迁移媒体即可构建；本地服务遇到已迁移但缺失的公开文件，会重定向到对应对象。

需要持续保留 `catalog/storage.json`、`catalog/oss-assets.json`、公开 JSON 索引及原始文本。拉片与日刊原件留在本机、Drive 等原来源，网页引用可继续使用旧路径，由构建和运行时映射到批准的优化副本。

全局 `asset-map.js` 只包含动态页面仍需要的映射，例如工具图标、CMS 素材和日刊封面；共同的 OSS 前缀只存一份，加载后仍提供完整 URL。拉片封面、正文关键帧和日刊正文图片在构建时改成 OSS 直链，不再进入全局表。正常浏览首页、拉片和日刊不会读取额外映射。

为兼容原来的图片书签，构建同时按报告或期刊生成 `static/asset-maps/<栏目>/<条目>.json`。仅当浏览器直接访问已迁走的旧图片地址时，404 页面读取对应的一份映射，再保留查询参数和片段跳转。主脚本与资源映射使用内容版本参数，避免发布时混用不同版本。增加栏目或修改动态媒体路径时，需验证构建直链与书签兼容，不能仅从全局表删条目。

全新 checkout 的产品界面浏览器回归会匿名读取 18 张批准的截图和 1 张设备框素材，逐张核验目录中的 SHA-256，恢复到已忽略的本地素材路径，再进行离线像素对比；路由回归也会按相同规则恢复缺失的学堂图标。以上测试不需要 OSS 凭据，也不会把截图重新提交。

## 回滚和清理

切换失败时不删除新旧对象，不更改 R2。尚未从 Git 移除旧媒体时，可以关闭 `enabled` 并重新部署。移除后若需回到本地托管，应恢复迁移前已验证的 Git 版本/原件，再构建，不能仅关闭开关。

2026-12-07 已经用户授权清理 Git 历史：保留 80 条提交，移除 6,946 个历史媒体对象；本地 Git pack 为 6.54 MiB，GitHub 全新完整克隆为 6.87 MiB。本地原件与独立历史备份保留，主站发布文件未变。GitHub 仍保留已合并 PR #1 的只读旧引用，后台存储统计不等同于普通克隆体积。其他电脑的旧克隆需重新克隆或按提交映射迁移，不要 merge/push 旧历史。

远端过期对象的删除也须单独审阅完整引用清单和回滚窗口，不能把同步命令当作 `--delete` 镜像工具。
