const {icon, path} = window.VisionSite;
const softwareIcon = name => path(`/static/tools/design-software-icons/${name}.webp`);

const craftApps = [
  ['PhotoCraft', 'Photoshop', '图层、蒙版、修图与 PSD 编辑'],
  ['VectorCraft', 'Illustrator', '标志、插画、路径与 SVG 绘制'],
  ['DesignCraft', 'InDesign', '多页排版、手册与出版物制作'],
  ['FilmCraft', 'Premiere Pro', '多轨剪辑、转场与视频输出'],
  ['EffectCraft', 'After Effects', '关键帧动效、合成与视觉特效'],
  ['LightCraft', 'Lightroom', '照片管理与非破坏性 RAW 调色'],
  ['PdfCraft', 'Acrobat', 'PDF 阅读、页面整理、合并与拆分'],
  ['AniCraft', 'Animate', '二维矢量动画与时间轴编辑'],
];

export function designSoftware() {
  const external = icon('external');
  const affinityDownload = `<a class="pill-btn dark" href="https://www.affinity.studio/download" target="_blank" rel="noopener noreferrer">官方下载 ${external}</a>`;
  const artcraftDownloads = `<a class="pill-btn dark" href="https://www.getartcraft.com/apps" target="_blank" rel="noopener noreferrer">官网与下载 ${external}</a>
    <a class="pill-btn shadow" href="https://github.com/storytold" target="_blank" rel="noopener noreferrer">GitHub ${external}</a>
    <a class="pill-btn shadow" href="https://github.com/storytold/craft-launcher/releases/latest" target="_blank" rel="noopener noreferrer">Launcher ${external}</a>`;
  return `<section class="design-software" aria-labelledby="design-software-heading">
    <header class="design-software-heading">
      <h2 id="design-software-heading">设计软件下载</h2>
      <p>面向设计团队开放官方下载入口，按工作流逐步替代 Adobe Creative Cloud 的常用工具。</p>
    </header>
    <div class="design-software-grid">
      <article class="design-software-card">
        <h3><img class="design-software-icon" src="${softwareIcon('affinity')}" alt="" width="36" height="36">Affinity Designer</h3>
        <p>原 Affinity Designer 的矢量工具已并入 Affinity by Canva，与修图和出版排版共用一个文件。适合制作品牌视觉、产品素材、海报与印刷手册。</p>
        <p class="design-software-platforms">macOS、Windows、iPadOS · 个人免费，需 Canva 账号激活</p>
        <div class="design-software-actions">${affinityDownload}</div>
        <button class="design-software-more" type="button" data-software-open="affinity" aria-haspopup="dialog" aria-controls="design-software-dialog">查看三个工作区与文件兼容性 ${icon('next')}</button>
      </article>
      <article class="design-software-card">
        <h3><span class="design-software-icon design-software-icon-grid" aria-hidden="true">
          <img src="${softwareIcon('photocraft')}" alt="" width="17" height="17">
          <img src="${softwareIcon('vectorcraft')}" alt="" width="17" height="17">
          <img src="${softwareIcon('filmcraft')}" alt="" width="17" height="17">
          <img src="${softwareIcon('effectcraft')}" alt="" width="17" height="17">
        </span>ArtCraft Crafting Apps</h3>
        <p>免费开源的创作套件，可用 Launcher 统一安装与更新，也可按需下载单个应用。覆盖修图、矢量绘制、排版、剪辑、动效、照片管理和 PDF。</p>
        <p class="design-software-platforms">macOS、Windows、Linux · 多款应用处于 Alpha 或开发阶段</p>
        <div class="design-software-actions">${artcraftDownloads}</div>
        <button class="design-software-more" type="button" data-software-open="artcraft" aria-haspopup="dialog" aria-controls="design-software-dialog">查看 Adobe 对应工具与迁移实测 ${icon('next')}</button>
      </article>
    </div>
    <dialog class="design-software-dialog" id="design-software-dialog" aria-labelledby="design-software-dialog-title">
      <header class="design-software-dialog-head">
        <div class="design-software-dialog-title">
          <h2 id="design-software-dialog-title">设计软件详情</h2>
          <form method="dialog"><button class="pill-btn grey" type="submit" aria-label="关闭详情">${icon('close')}</button></form>
        </div>
        <div class="design-software-tabs" role="tablist" aria-label="设计软件">
          <button type="button" role="tab" id="design-software-tab-affinity" aria-controls="design-software-affinity" aria-selected="true" data-software-tab="affinity">Affinity</button>
          <button type="button" role="tab" id="design-software-tab-artcraft" aria-controls="design-software-artcraft" aria-selected="false" tabindex="-1" data-software-tab="artcraft">ArtCraft</button>
        </div>
      </header>
      <div class="design-software-dialog-content">
        <div role="tabpanel" id="design-software-affinity" aria-labelledby="design-software-tab-affinity" tabindex="0">
          <h3>Affinity by Canva</h3>
          <p>同一份 Affinity 文档可以在矢量、像素和排版工作区中编辑。适合需要在一份稿件里反复调整插画、产品图和版式的项目，例如品牌手册、包装和产品宣传物料。</p>
          <h4>三个工作区</h4>
          <dl class="design-software-apps">
            <div><dt>Vector Studio <span>对应 Illustrator</span></dt><dd>用钢笔路径、布尔运算、矢量描摹与多画板制作标志、图标和插画。可导入启用 PDF 兼容性的 AI 文件。需要在不同软件间交付时，可导出 SVG 或 PDF。</dd></div>
            <div><dt>Pixel Studio <span>对应 Photoshop</span></dt><dd>用蒙版、调整图层和 RAW 显影做产品精修、抠图与合成。可导入和导出 PSD。交付前在接收方软件中检查文字、智能对象与图层效果。</dd></div>
            <div><dt>Layout Studio <span>对应 InDesign</span></dt><dd>用母版、文字样式、出血和印前检查制作画册与说明书。可导入 INDD、IDML，成品可导出印刷 PDF 或 EPUB。分页、段落样式与链接图片需要重新核对。</dd></div>
          </dl>
          <section class="design-software-callout">
            <h4>迁移旧项目</h4>
            <p>把 Adobe 源文件保留一份，导入后另存为 <code>.af</code>。用原稿 PDF 对照字体、配色和换行。需要继续交付可编辑的 AI、INDD 或 IDML 时，保留 Adobe 里的源稿，Affinity 支持读取这些格式，交付可选 SVG 或 PDF。</p>
            <a href="https://www.affinity.studio/help/appendix-fileformat/" target="_blank" rel="noopener noreferrer">查看官方导入导出说明 ${external}</a>
          </section>
          <h4>下载与激活</h4>
          <p>macOS 和 Windows 从官网安装，iPad 从 App Store 获取。首次启动用 Canva 账号激活。个人可免费使用矢量、修图和排版工具，生成式填充等 Canva AI 功能需付费方案。</p>
          <div class="design-software-actions">${affinityDownload}</div>
        </div>
        <div role="tabpanel" id="design-software-artcraft" aria-labelledby="design-software-tab-artcraft" tabindex="0" hidden>
          <h3>ArtCraft Crafting Apps</h3>
          <p>一组可独立安装的开源创作工具。可先用新项目试跑单个环节，例如做 SVG 图标、整理 PDF，或用原始视频素材试剪。各应用的开发进度和工程格式兼容性不同。</p>
          <h4>对应的 Adobe 工具</h4>
          <dl class="design-software-apps">
            ${craftApps.map(([name, adobe, use]) => `<div>
              <dt><a href="https://www.getartcraft.com/apps/${name.toLowerCase()}" target="_blank" rel="noopener noreferrer">${name} ${external}</a> <span>对应 ${adobe}</span></dt>
              <dd>${use}</dd>
            </div>`).join('')}
          </dl>
          <section class="design-software-callout">
            <h4>旧文件迁移实测</h4>
            <p>以下是 2026 年 11 月 23 日样本测试的结果。</p>
            <ul>
              <li><strong>PSD / AI</strong>：PhotoCraft 的部分 PSD 出现色差，VectorCraft 的中文样本发生排版变化。导出后对照颜色、字体和换行。</li>
              <li><strong>AEP / PRPROJ</strong>：EffectCraft 简化了样本中部分关键帧的插值。FilmCraft 的受测版本未能打开 PRPROJ，可用原素材重建试剪。</li>
              <li><strong>INDD</strong>：DesignCraft 的长篇样本在导出时出现文字溢出。核对输出页数，并检查每页末段与文本框。</li>
            </ul>
          </section>
          <h4>选择安装方式</h4>
          <p>用 Launcher 安装和更新多款应用，或在应用官网单独下载。按 macOS、Windows 或 Linux 选择适合的安装包，也可在 GitHub 查看项目、版本记录和已知问题。</p>
          <div class="design-software-actions">${artcraftDownloads}</div>
        </div>
      </div>
    </dialog>
  </section>`;
}

export function bindDesignSoftware(section) {
  const dialog = section.querySelector('dialog');
  const tablist = dialog.querySelector('[role="tablist"]');
  const tabs = [...tablist.querySelectorAll('[role="tab"]')];
  const content = dialog.querySelector('.design-software-dialog-content');
  let opener;

  function selectTab(selected) {
    for (const tab of tabs) {
      const active = tab === selected;
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
      dialog.querySelector(`#${tab.getAttribute('aria-controls')}`).hidden = !active;
    }
    content.scrollTop = 0;
  }

  for (const button of section.querySelectorAll('[data-software-open]')) {
    button.addEventListener('click', () => {
      opener = button;
      const tab = tabs.find(item => item.dataset.softwareTab === button.dataset.softwareOpen);
      selectTab(tab);
      dialog.showModal();
      tab.focus({preventScroll: true});
    });
  }
  tablist.addEventListener('click', event => {
    const tab = event.target.closest('[role="tab"]');
    if (tab) selectTab(tab);
  });
  tablist.addEventListener('keydown', event => {
    const index = tabs.indexOf(event.target);
    if (index < 0) return;
    const next = {
      ArrowLeft: (index - 1 + tabs.length) % tabs.length,
      ArrowRight: (index + 1) % tabs.length,
      Home: 0,
      End: tabs.length - 1,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    selectTab(tabs[next]);
    tabs[next].focus({preventScroll: true});
  });
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const {left, right, top, bottom} = dialog.getBoundingClientRect();
    if (event.clientX < left || event.clientX > right || event.clientY < top || event.clientY > bottom) dialog.close();
  });
  dialog.addEventListener('close', () => opener?.focus({preventScroll: true}));
}
