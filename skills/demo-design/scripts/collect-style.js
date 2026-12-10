() => {
  // demo-design 风格采集脚本：量测当前页面的设计 token 与组件渲染值，供沉淀新风格集使用。
  // 用法：把整个文件内容作为 MCP 浏览器（chrome-devtools / browser-use）evaluate_script 的 function 参数传入。
  // 可选配置（注入前在页面执行）：window.__DEMO_DESIGN_COLLECT__ = { extraSelectors: { 名称: [选择器...] }, maxElements: 8000 }
  // 输出为 JSON-serializable 对象；未采集到的组件统一记入 missing，交互态（hover / 展开浮层）需另行补采。

  const cfg = Object.assign(
    { maxElements: 8000, topN: 15, textLimit: 24, maxCssVars: 400 },
    window.__DEMO_DESIGN_COLLECT__ || {}
  );
  const notes = [];
  const round = (n) => Math.round(n * 10) / 10;

  // rgb(1, 2, 3) / rgb(1 2 3) -> #hex，alpha < 1 的 rgba 原样保留
  const normColor = (raw) => {
    if (!raw) return raw;
    const v = String(raw).toLowerCase().replace(/\s+/g, ' ').trim();
    const m = v.match(/^rgb\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)\s*\)$/);
    if (!m) return v;
    return '#' + [m[1], m[2], m[3]].map((n) => (+n).toString(16).padStart(2, '0')).join('');
  };

  const isVisible = (el) => {
    if (!el || !(el instanceof Element)) return false;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 1 && r.height > 1;
  };

  const brief = (el) => {
    if (!el) return null;
    const tag = el.tagName.toLowerCase();
    if (typeof el.className !== 'string' || !el.className.trim()) return tag;
    return tag + '.' + el.className.trim().split(/\s+/).slice(0, 3).join('.');
  };

  const textOf = (el) => (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, cfg.textLimit);

  // 量测元素：临时禁用过渡，避免读到动画中间帧；量完立即恢复原值
  const measure = (el, extra) => {
    if (!el) return null;
    const prev = el.style.transition;
    try {
      el.style.transition = 'none';
      const cs = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      return Object.assign({
        selector: brief(el),
        text: textOf(el),
        size: { width: round(r.width), height: round(r.height) },
        fontSize: cs.fontSize,
        fontWeight: cs.fontWeight,
        lineHeight: cs.lineHeight,
        color: normColor(cs.color),
        background: normColor(cs.backgroundColor),
        borderTop: cs.borderTopWidth + ' ' + cs.borderTopStyle + ' ' + normColor(cs.borderTopColor),
        borderRadius: cs.borderTopLeftRadius,
        padding: [cs.paddingTop, cs.paddingRight, cs.paddingBottom, cs.paddingLeft].join(' '),
        boxShadow: cs.boxShadow === 'none' ? null : cs.boxShadow,
        display: cs.display,
      }, extra || {});
    } catch (err) {
      return { selector: brief(el), error: String((err && err.message) || err) };
    } finally {
      el.style.transition = prev;
    }
  };

  const find = (candidates) => {
    for (const sel of candidates) {
      let list;
      try { list = document.querySelectorAll(sel); } catch (err) { continue; }
      for (const el of list) {
        if (isVisible(el)) return el;
      }
    }
    return null;
  };

  // ---------- 1. 页面 meta ----------
  const meta = {
    url: location.href,
    title: document.title,
    viewport: {
      width: innerWidth,
      height: innerHeight,
      dpr: devicePixelRatio,
      scrollWidth: document.documentElement.scrollWidth,
      scrollHeight: document.documentElement.scrollHeight,
    },
    bodyMinWidth: getComputedStyle(document.body).minWidth,
    readyState: document.readyState,
  };
  if (document.querySelector('input[type="password"]')) {
    notes.push('页面存在密码输入框，可能是登录页：请先完成登录再采集');
  }

  const all = Array.from(document.querySelectorAll('*'));
  const scope = all.slice(0, cfg.maxElements);
  if (all.length > cfg.maxElements) {
    notes.push('页面共 ' + all.length + ' 个元素，仅统计前 ' + cfg.maxElements + ' 个（可调 maxElements）');
  }

  // ---------- 2. 组件库探测 ----------
  const PREFIX_NAMES = {
    el: 'Element Plus',
    ant: 'Ant Design',
    elp: 'Element Plus (elp namespace)',
    van: 'Vant',
    arco: 'Arco Design',
    s: 'zpfe s- components',
  };
  const prefixCount = {};
  for (const el of scope) {
    if (typeof el.className !== 'string' || !el.className) continue;
    for (const cls of el.className.split(/\s+/)) {
      const head = cls.indexOf('-') > 0 ? cls.split('-')[0].toLowerCase() : '';
      if (head) prefixCount[head] = (prefixCount[head] || 0) + 1;
    }
  }
  const library = { known: {}, otherPrefixes: {}, globals: {} };
  Object.keys(prefixCount).sort((a, b) => prefixCount[b] - prefixCount[a]).forEach((head) => {
    if (PREFIX_NAMES[head]) library.known[head] = { name: PREFIX_NAMES[head], count: prefixCount[head] };
    else if (prefixCount[head] >= 5) library.otherPrefixes[head] = prefixCount[head];
  });
  ['Vue', 'ElementPlus', 'antd', 'Vant', 'ArcoVue'].forEach((key) => {
    const obj = window[key];
    if (!obj) return;
    library.globals[key] = obj.version || (obj.default && obj.default.version) || true;
  });

  // ---------- 3. CSS 变量 ----------
  const THEME_VARS = [
    '--el-color-primary', '--el-color-primary-light-3', '--el-color-primary-light-5', '--el-color-primary-light-9',
    '--el-color-success', '--el-color-warning', '--el-color-danger', '--el-color-error', '--el-color-info',
    '--el-border-radius-base', '--el-border-radius-small', '--el-font-size-base', '--el-text-color-primary', '--el-text-color-regular',
    '--el-border-color', '--el-border-color-light', '--el-bg-color',
    '--ant-color-primary', '--ant-color-success', '--ant-color-warning', '--ant-color-error', '--ant-border-radius', '--ant-font-size',
    '--primary-color', '--color-primary', '--primary', '--brand-color', '--theme-color', '--main-color',
  ];
  const cssVariables = { theme: {}, declared: {}, declaredTruncated: false };
  const rootCs = getComputedStyle(document.documentElement);
  for (const name of THEME_VARS) {
    const v = rootCs.getPropertyValue(name).trim();
    if (v) cssVariables.theme[name] = v;
  }
  // 兜底：遍历同源样式表收集自定义属性声明（跨域样式表会抛 SecurityError，跳过并记 note）
  try {
    let truncated = false;
    outer:
    for (const sheet of document.styleSheets) {
      let rules;
      try { rules = sheet.cssRules; } catch (err) { notes.push('样式表跨域已跳过：' + (sheet.href || 'inline')); continue; }
      const walk = (list) => {
        for (const rule of list) {
          if (rule.style) {
            for (let i = 0; i < rule.style.length; i++) {
              const prop = rule.style[i];
              if (prop && prop.charAt(0) === '-' && prop.charAt(1) === '-') {
                if (Object.keys(cssVariables.declared).length >= cfg.maxCssVars) { truncated = true; return true; }
                if (!(prop in cssVariables.declared)) cssVariables.declared[prop] = rule.style.getPropertyValue(prop).trim();
              }
            }
          }
          if (rule.cssRules && walk(rule.cssRules)) return true;
        }
        return false;
      };
      if (walk(rules)) break outer;
    }
    cssVariables.declaredTruncated = truncated;
  } catch (err) {
    notes.push('遍历样式表失败：' + String((err && err.message) || err));
  }

  // ---------- 4. token 统计 ----------
  const counterKinds = ['background', 'text', 'border', 'radius', 'shadow', 'fontSize', 'fontWeight', 'paddingTop', 'gap'];
  const counters = {};
  const samples = {};
  counterKinds.forEach((k) => { counters[k] = new Map(); samples[k] = {}; });

  const bump = (kind, rawValue, el) => {
    if (!rawValue) return;
    const v = String(rawValue).trim();
    if (!v || v === 'transparent' || v === 'none' || v === 'normal' || v === '0px' || v === '0') return;
    if (/^rgba\(0, 0, 0, 0\)$/.test(v)) return;
    counters[kind].set(v, (counters[kind].get(v) || 0) + 1);
    if (!samples[kind][v]) {
      const t = textOf(el);
      samples[kind][v] = brief(el) + (t ? ' 「' + t + '」' : '');
    }
  };

  for (const el of scope) {
    if (!isVisible(el)) continue;
    const cs = getComputedStyle(el);
    bump('background', normColor(cs.backgroundColor), el);
    if (textOf(el)) bump('text', normColor(cs.color), el);
    if (parseFloat(cs.borderTopWidth) > 0 && cs.borderTopStyle !== 'none') {
      bump('border', normColor(cs.borderTopColor), el);
    }
    if (cs.borderTopLeftRadius !== '0px') bump('radius', cs.borderTopLeftRadius, el);
    if (cs.boxShadow !== 'none') bump('shadow', cs.boxShadow, el);
    bump('fontSize', cs.fontSize, el);
    bump('fontWeight', cs.fontWeight, el);
    bump('paddingTop', cs.paddingTop, el);
    bump('gap', cs.gap, el);
  }

  const topList = (kind) =>
    Array.from(counters[kind].entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, cfg.topN)
      .map(([value, count]) => ({ value, count, sample: samples[kind][value] || null }));

  const bodyCs = getComputedStyle(document.body);
  const tokens = {
    background: topList('background'),
    text: topList('text'),
    border: topList('border'),
    radius: topList('radius'),
    shadow: topList('shadow'),
    fontSize: topList('fontSize'),
    fontWeight: topList('fontWeight'),
    paddingTop: topList('paddingTop'),
    gap: topList('gap'),
  };
  const typography = {
    bodyFontFamily: bodyCs.fontFamily,
    bodyFontSize: bodyCs.fontSize,
    bodyColor: normColor(bodyCs.color),
    bodyLineHeight: bodyCs.lineHeight,
  };

  // ---------- 5. 组件量测 ----------
  const SELECTORS = {
    buttonPrimary: ['.el-button--primary:not(.el-button--small):not(.el-button--mini)', '.ant-btn-primary:not(.ant-btn-sm)', '.el-button--primary', '.ant-btn-primary', '.van-button--primary', 'button[type="submit"]', '[class*="btn-primary"]', '[class*="button-primary"]'],
    buttonDefault: ['.el-button--default:not(.el-button--small):not(.el-button--mini)', '.ant-btn-default:not(.ant-btn-sm)', '.el-button--default', '.ant-btn-default', '.el-button:not(.el-button--primary):not(.is-text)', '.ant-btn:not(.ant-btn-primary):not(.ant-btn-link)', 'button'],
    buttonText: ['.el-button.is-text', '.el-button--text', '.ant-btn-text', '.ant-btn-link'],
    buttonDanger: ['.el-button--danger', '.ant-btn-dangerous', '.ant-btn-danger'],
    input: ['.el-input__wrapper', '.ant-input-affix-wrapper', '.ant-input', 'input[type="text"]:not([readonly])', 'input:not([type])'],
    select: ['.el-select__wrapper', '.el-select', '.ant-select-selector', 'select'],
    checkbox: ['.el-checkbox__inner', '.ant-checkbox-inner', 'input[type="checkbox"]'],
    radio: ['.el-radio__inner', '.ant-radio-inner', 'input[type="radio"]'],
    switch: ['.el-switch', '.ant-switch', 'button[role="switch"]'],
    tag: ['.el-tag', '.ant-tag'],
    tableWrapper: ['.el-table', '.ant-table', 'table'],
    tableHeadCell: ['.el-table th.el-table__cell', '.ant-table-thead > tr > th', 'table thead th'],
    tableBodyCell: ['.el-table td.el-table__cell', '.ant-table-tbody > tr > td', 'table tbody td'],
    pagination: ['.el-pagination', '.ant-pagination'],
    paginationItem: ['.el-pager li', '.el-pagination li', '.ant-pagination-item', '.el-pagination button.btn-prev', '.ant-pagination-prev'],
    paginationActive: ['.el-pager li.is-active', '.ant-pagination-item-active'],
    tabsNav: ['.el-tabs__nav-wrap', '.ant-tabs-nav', '[role="tablist"]'],
    tabActive: ['.el-tabs__item.is-active', '.ant-tabs-tab-active', '[role="tab"][aria-selected="true"]'],
    card: ['.el-card', '.ant-card', '.app-card'],
    dialog: ['.el-dialog', '.ant-modal', '[role="dialog"]'],
    dialogHeader: ['.el-dialog__header', '.ant-modal-header'],
    drawer: ['.el-drawer', '.ant-drawer'],
    aside: ['.app-aside', '.el-menu', '.ant-menu', 'aside'],
    asideItem: ['.app-aside__menu-item', '.app-menu-item', '.el-menu-item', '.ant-menu-item', '[class*="menu-item"]'],
    asideItemActive: ['.app-aside__menu-item.is-active', '.app-menu-item.is-active', '.el-menu-item.is-active', '.ant-menu-item-selected', '[class*="menu-item"].is-active'],
    headerBar: ['.app-header', 'header'],
    breadcrumb: ['.el-breadcrumb', '.ant-breadcrumb'],
    empty: ['.el-table__empty-block', '.ant-empty', '.el-empty'],
  };

  const components = {};
  const missing = [];
  const probe = (name, selectors) => {
    try {
      const el = find(selectors);
      if (!el) {
        missing.push(name);
        components[name] = null;
        return null;
      }
      components[name] = measure(el);
      return el;
    } catch (err) {
      notes.push('组件量测失败 ' + name + '：' + String((err && err.message) || err));
      components[name] = null;
      return null;
    }
  };

  Object.keys(SELECTORS).forEach((name) => probe(name, SELECTORS[name]));
  if (components.paginationActive === null && components.paginationItem) {
    components.paginationActive = components.paginationItem;
    notes.push('未命中当前页项（paginationActive），已回落到页码项值');
  }
  if (components.asideItemActive === null && components.asideItem) {
    components.asideItemActive = components.asideItem;
    notes.push('未命中菜单选中项（asideItemActive），已回落到普通菜单项值');
  }

  // 输入框聚焦态：focus 后量测承载边框 / 阴影的容器，量完 blur 恢复
  let inputFocus = null;
  try {
    const box = find(SELECTORS.input);
    const inputEl = box && (box.matches('input, textarea') ? box : box.querySelector('input, textarea'));
    if (inputEl && typeof inputEl.focus === 'function') {
      inputEl.focus();
      inputFocus = measure(box);
      inputEl.blur();
    }
  } catch (err) {
    notes.push('聚焦态采集失败：' + String((err && err.message) || err));
  }
  components.inputFocus = inputFocus;
  if (!inputFocus) missing.push('inputFocus');

  // ---------- 6. 自定义补充选择器 ----------
  const custom = {};
  if (cfg.extraSelectors) {
    Object.keys(cfg.extraSelectors).forEach((name) => {
      const sels = [].concat(cfg.extraSelectors[name]);
      const el = find(sels);
      custom[name] = el ? measure(el) : null;
      if (!el) notes.push('自定义选择器未命中：' + name);
    });
  }

  return {
    meta,
    library,
    cssVariables,
    tokens,
    typography,
    components,
    custom,
    missing,
    notes,
  };
}
