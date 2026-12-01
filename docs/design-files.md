# Figma 设计文件目录

本地入口：`/assets/files`。共享侧栏在「资产」下提供「设计文件」；页面支持目录筛选、文件与页面名称搜索、最近修改排序、文件详情和目录变更记录。

## 数据来源

主来源是已认证 Figma 账户的文件夹清单，不读取导航板表格，也不按导航板中的链接确定文件范围。当前范围为用户确认的 7 个 viaim 根目录；个人账户中的其他团队不在此栏目范围内。

- `figjam-navigation-folder-discovery.json` 是账户目录采集结果，提供文件夹层级、文件归属、文件名、类型和最近修改时间。源采集器使用 Figma `/v2/folders/{id}/meta`、`/files` 和 `/folders`。文件名中的 `figjam-navigation` 是原采集工程的历史命名，不表示从 FigJam 读取。
- `figjam-navigation-live.json` 只补充已采集的页面快照。它不能覆盖账户清单中的文件名、归属或文件范围。
- `figjam-navigation-changelog-source.json` 的完整目录范围提供账户快照差异；`figjam-navigation-editors-supplement.json` 用 Figma 文件版本记录补充编辑时间与署名。两者均直接使用源数据，不读取已排版到 FigJam 中的表格。
- Figma 官方工具的只读结构结果提供页面、分区、画板与组件。画板内部的布局图层不作为独立画板重复列出。Slides 的幻灯片节点转为可直接跳转的页面。

这些是带时间的快照，不是实时账户连接或访问日志。目录采集时间、文件结构核对时间与本站导入时间分别保存，重新生成页面不会刷新来源采集时间。创建时间、创建人、完整访客名单不在当前数据源中，保留 `null`，界面显示「未提供」。版本编辑署名不能推断创建人或访问者。

`catalog.json` 的 `source.kind` 为 `figma-account`，`inventoryMethod` 为 `authenticated-folder-api`；`historyMethod` 为 `account-snapshot-diff`。历史记录的 `source` 统一为 `figma-account-diff`。账户文件夹的 ID、名称及上下级关系直接来自采集清单，不能通过 FigJam 显示名称反推。

头像覆盖概览中的参与者和全部变更记录。Figma 官方评论接口返回的 `users` 元数据提供用户 ID、姓名和头像，保存为 `<evidence>/users.json`（`generatedAt`、`source`、`users: [{id, name, avatarUrl, sourceFileKey}]`）；不保存评论正文。历史编辑记录只有姓名，因此仅在姓名完全相同且对应唯一用户 ID 时匹配。未知或同名不明用户显示姓名首字，头像加载失败也使用相同占位；不得用编辑者信息推断访问者。

名为「Figma」的系统用户使用官方全彩 Logo（`static/icons/figma.svg`），原文件来自 [Figma 品牌资源](https://www.figma.com/using-the-figma-brand/)提供的 [Logo 下载包](https://static.figma.com/uploads/4fbf4d754dbbc027ba1530205f8747cd97d532e5)，保持图形比例；这属于显示标识，不视为取得了用户个人头像。

## 更新

取得账户目录采集快照和版本记录补充数据，再通过 Figma 官方工具核对源文件的页面与画板，将只读结果保存到：

```text
<evidence>/files/<file-key>.json
```

不需要读取或更新任何 FigJam 导航板。保留实际采集时间，不能把账户身份确认时间当成目录刷新时间。

结构文件包含 `fileKey`、`verifiedAt`、`pages`、`nodes`、`totalNodes` 和 `nextOffset: null`。每个节点记录 `id`、`name`、`type`、`pageId`、`parentId`；分页结果需收齐后保存。读取失败的文件仍保留页面快照，不能标记为已核对。

```sh
python3 scripts/import_design_directory.py \
  --source-state '<Figma Project Dashboard>/figma-dashboard-state' \
  --evidence output/design-directory
python3 -m unittest tests.test_design_files tests.test_guide tests.test_pages
BROWSER_CHANNEL=chrome python3 tests/browser_design_files.py
```

导入结果位于 `static/design-files/catalog.json` 及 `static/design-files/files/`。目录包含团队内部文件名、页面名和编辑署名。发布采用经用户授权并完成本地验证的目录快照；源 Figma 文件仍受原访问权限控制。

页面使用共享的控件、菜单、搜索框和 Hugeicons。目录列表采用两栏布局，700px 以下上下排列；文件详情使用原生 dialog 保留键盘焦点和 Escape 关闭。GitHub Pages 构建包含此路由，路径通过共享 `VisionSite.path` 适配子目录。
