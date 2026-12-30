# 独立设计工具工作台迁移

本变更只移除 Vision Lab 主站原产品界面的入口、实现与运行依赖。Icon System 是独立项目，源码与素材清单分别维护；主站按固定 Release 安装静态产物，不嵌入 iframe。

## 部署与导航

工具站最终地址是 `https://design.viaim.cn/tools/`。主站通过固定 GitHub Release ZIP、版本、源码提交和 SHA256 挂载独立产物，规则见 [Pages 部署](github-pages.md#独立设计工具发布包)。不新增域名或 DNS，不修改现有 OSS CORS。

- 主导航和使用说明中的「设计工具 ↗」是普通新标签页链接，主站 SPA 不接管。
- 旧 `/assets/brand?section=product-ui` 使用 `location.replace` 跳往同域 `/tools/product-ui.html`；Pages 子目录预览自动保留 basePath。
- 其他品牌分区和路径不受跳转影响。「设计平台 ↗」返回链接由工具站项目维护。
- 不再使用 `VISION_DESIGN_TOOLS_URL`，也不采用曾提议的独立子域名。

## 旧链接参数

已核对工具站正式 Release 的 `src/product-ui.js` 与 `assets/product-ui/catalog.json`，采用以下参数契约：

| 旧参数 | 新参数与规则 |
| --- | --- |
| `section=product-ui` | 只在主站 `/assets/brand`（含末尾斜杠或 Pages basePath）匹配，目的路径改为 `product-ui.html` |
| `locale` | 同名，`zh-Hans` / `en` / `ja`；缺省或无效用 `zh-Hans` |
| `export` | 同名，`raw` / `shadow` / `clean`；缺省或无效用 `clean`（机模 · 无阴影），与工具站当前默认一致；显式样式保持原值 |
| `scale` | 同名，`1` / `2` / `3`；缺省或无效用 `3` |
| `shot` | 同名，保留 `P074.now` 等页面编号；新站验证是否存在，不存在时回退默认页面 |
| `q` | 同名，保留搜索词并通过 URLSearchParams 编码 |
| 设备 | 固定增加 `device=iphone-air&view=portrait&color=space-black`，匹配新站 `air-portrait` |

其他查询参数与片段不转发；选择状态和预览底色原本不在旧链接中。未登录、无历史状态的新标签页也应能恢复上述设置。

## OSS 与构建边界

主站仍由 `visiondesignlab/vision-lib` 的 `.github/workflows/pages.yml` 构建、发布 GitHub Pages，域名 `design.viaim.cn`。`main` 推送会触发发布。

主站 OSS 配置保持原样：Bucket `viaim-design`、地域 `ap-southeast-1`、prefix `vision-lib/assets/`。本次从主站活动清单 `catalog/oss-assets.json` 移除原产品界面的 19 条映射（18 张源截图和 1 张设备框），不删除、不覆盖任何远端对象。历史映射可从 Git 恢复。本机移除备份在忽略的 `output/product-ui-removal/`，不参与构建。

旧 `static/assets/viaim/product-ui` 目录列入 `catalog/external-assets.json`，即使旧 checkout 留有已忽略原图，也不会复制到 Pages 或成为后续同步的输入。专用 JS、CSS、目录清单、阴影 SVG 与原截图回归脚本已移除。共享图片/PDF 查看器、菜单、JSZip（图片切图仍使用）保留。

新工作台确定使用独立前缀 `design-tools/product-ui/`，由其自己的素材清单与发布流程管理；不得复用或写入主站 `oss-assets.json`，也不得清理 `vision-lib/assets/`。新站本地上传当前使用标签页 Blob，不会自动持久化到 OSS。其正式产物在第一阶段先上线并通过验收。

## 上线衔接

1. 第一阶段安装固定工具站发布包和互链，保留主站旧产品界面；`ffb6aa4` 是该阶段主站提交。
2. Icon System 会话完成真实线上 `/tools/` 的页面、下载、参数、素材和返回链接验收，并明确放行第二阶段。此前不得提交或部署移除版。
3. 主站核查其他聊天、工作区、最新本地应用和公开数据，验证旧链接参数、其他品牌分区、桌面/窄屏与共享查看器，按正常流程导出公开快照后发布移除版。
4. 公网回读确认旧入口、帮助和运行依赖已移除，旧链接确实到达 `/tools/product-ui.html`。历史 OSS 对象继续保留，不执行远端清理。
5. 如需回滚移除，恢复第一阶段已验证版本；工具站更新或回滚通过固定 Release 配置完成。

自动回归：`node --test tests/site_links.mjs` 覆盖匹配范围、参数组合、basePath 和当前默认值；`tests/test_pages.py` 覆盖旧目录不进入构建；`tests/test_design_tools_release.py` 保护固定产物、独立资源和主站原工具路由。共享交互仍通过 `tests/browser_routes.py` 的隔离数据回归。
