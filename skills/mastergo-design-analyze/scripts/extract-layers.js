// MasterGo 设计稿图层提取脚本
// 使用方式：读取此文件内容，将 __PAGE_ID__ 替换为实际 pageId，
// 然后通过 chrome-devtools MCP 的 evaluate_script 执行。
//
// 依赖：页面已加载 MasterGo 设计稿，全局 mg 对象可用。

() => {
  const TARGET_PAGE_ID = "__PAGE_ID__";

  const doc = mg.document;
  if (!doc) return { error: "mg.document 不可用，页面可能未完全加载" };

  const page = doc.children.find(p => p.id === TARGET_PAGE_ID);
  if (!page) {
    return {
      error: "未找到页面 " + TARGET_PAGE_ID,
      availablePages: doc.children.map(p => ({ id: p.id, name: p.name }))
    };
  }

  const fileId = String(mg.documentId);
  const pageId = page.id;
  const pageName = page.name;

  // ===== 收集顶层节点 =====
  const allNodes = page.children.map(node => ({
    id: node.id,
    name: node.name,
    type: node.type,
    x: node.x,
    y: node.y,
    width: node.width,
    height: node.height,
    right: node.x + node.width,
    bottom: node.y + node.height,
    visible: node.visible,
    characters: node.type === "TEXT" ? node.characters : undefined
  }));

  // ===== 识别背景层 =====
  // 背景层通常是最大的 FRAME，或名称含"底版"/"背景"/"bg"
  const bgFrame = page.children.find(n =>
    n.type === "FRAME" && (
      /底版|背景|bg|background/i.test(n.name) ||
      (n.width > 2000 && n.height > 800)
    )
  );
  const bgFrameId = bgFrame ? bgFrame.id : null;

  // ===== 从背景层提取标题文本 =====
  function findAllTexts(node, depth) {
    const results = [];
    if (node.type === "TEXT" && node.characters) {
      results.push({
        characters: node.characters,
        x: node.absoluteTransform ? node.absoluteTransform[0][2] : node.x,
        y: node.absoluteTransform ? node.absoluteTransform[1][2] : node.y,
        width: node.width,
        height: node.height
      });
    }
    if (node.children && depth < 8) {
      for (const c of node.children) {
        results.push(...findAllTexts(c, depth + 1));
      }
    }
    return results;
  }
  const bgTexts = bgFrame ? findAllTexts(bgFrame, 0) : [];

  // ===== 收集标注气泡（小尺寸 INSTANCE）=====
  const smallInstances = allNodes.filter(n =>
    n.type === "INSTANCE" && n.width < 30 && n.height < 30
  );
  const annotationBubbles = smallInstances.map(a => {
    const node = mg.getNodeById(a.id);
    let number = "";
    if (node && node.children) {
      for (const c of node.children) {
        if (c.type === "TEXT") number = c.characters;
      }
    }
    return { id: a.id, x: a.x, y: a.y, number };
  });

  // ===== 主 Frame 列表（排除背景层）=====
  const frames = allNodes.filter(n =>
    n.type === "FRAME" && n.id !== bgFrameId
  );

  // ===== 描述文本来源（顶层 TEXT + 背景层内文本）=====
  const topLevelTexts = allNodes.filter(n => n.type === "TEXT").map(n => ({
    characters: n.characters,
    x: n.x,
    y: n.y,
    width: n.width,
    height: n.height
  }));
  const descTexts = [...topLevelTexts, ...bgTexts];

  // ===== 识别 section 标题 =====
  // section 标题位于背景层中、在主体 Frame 的上方区域
  // 排除小尺寸 Frame（如独立组件/气泡），避免离群值拉偏检测范围
  const mainFrames = frames.filter(f => f.width >= 400 && f.height >= 400);
  const frameMinY = mainFrames.length > 0
    ? Math.min(...mainFrames.map(f => f.y))
    : (frames.length > 0 ? Math.min(...frames.map(f => f.y)) : 0);
  const sectionTitles = bgTexts.filter(t =>
    t.y < frameMinY && t.y > frameMinY - 200
  );

  // ===== 空间关系分析 =====
  const frameAnalysis = frames.map(frame => {
    // 上方标题：找到 x 方向最近的 section 标题
    const frameCenterX = frame.x + frame.width / 2;
    let closestTitle = null;
    let closestDist = Infinity;
    for (const t of sectionTitles) {
      const titleCenterX = t.x + t.width / 2;
      const dist = Math.abs(frameCenterX - titleCenterX);
      if (dist < closestDist) {
        closestDist = dist;
        closestTitle = t;
      }
    }
    const titlesAbove = closestTitle && closestDist < 1000
      ? [closestTitle]
      : [];

    // 下方描述文本
    const descsBelow = descTexts.filter(t =>
      t.x >= frame.x - 20 && t.x <= frame.x + 100 &&
      t.y >= frame.bottom - 20 && t.y <= frame.bottom + 120
    );

    // 叠加的标注气泡
    const overlays = annotationBubbles.filter(a =>
      a.x >= frame.x - 20 && a.x <= frame.right + 20 &&
      a.y >= frame.y - 20 && a.y <= frame.bottom + 20
    );

    // 深入 Frame 提取关键文本（去重，按 y 排序）
    const innerNode = mg.getNodeById(frame.id);
    const innerTexts = [];
    function collectInner(n, d) {
      if (d > 10) return;
      if (n.type === "TEXT" && n.characters) {
        const absY = n.absoluteTransform
          ? n.absoluteTransform[1][2]
          : 0;
        innerTexts.push({
          text: n.characters.substring(0, 60),
          y: Math.round(absY)
        });
      }
      if (n.children) {
        for (const c of n.children) collectInner(c, d + 1);
      }
    }
    collectInner(innerNode, 0);
    innerTexts.sort((a, b) => a.y - b.y);
    const seen = new Set();
    const uniqueInnerTexts = innerTexts
      .filter(t => {
        if (seen.has(t.text)) return false;
        seen.add(t.text);
        return true;
      })
      .slice(0, 20);

    return {
      layerId: frame.id,
      layerName: frame.name,
      position: { x: frame.x, y: frame.y },
      size: { width: Math.round(frame.width), height: Math.round(frame.height) },
      sectionTitle: titlesAbove.map(t => t.characters).join(" / ") || null,
      descriptionBelow: descsBelow.map(t => t.characters),
      annotationMarkers: overlays.map(a => a.number).filter(Boolean).sort(),
      keyTextsInside: uniqueInnerTexts
    };
  });

  // ===== 按 x 排序 =====
  frameAnalysis.sort((a, b) => a.position.x - b.position.x);

  // ===== 按 section 分组 =====
  // 同一 section 标题的 Frame 归为一组
  const sectionMap = new Map();
  for (const f of frameAnalysis) {
    const title = f.sectionTitle || "(未标注)";
    if (!sectionMap.has(title)) {
      sectionMap.set(title, { title, frames: [] });
    }
    sectionMap.get(title).frames.push(f);
  }
  const sections = Array.from(sectionMap.values());

  // ===== 收集所有页面信息 =====
  const allPages = doc.children.map(p => ({
    id: p.id,
    name: p.name,
    childrenCount: p.children ? p.children.length : 0
  }));

  return {
    fileId,
    pageId,
    pageName,
    allPages,
    backgroundLayer: bgFrameId
      ? { id: bgFrameId, name: bgFrame.name }
      : null,
    sections,
    annotationBubbles: annotationBubbles.filter(a => a.number)
  };
}
