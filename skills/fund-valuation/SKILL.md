---
name: fund-valuation
description: Documents real-time fund valuation data sources (天天基金 fundgz, 新浪 sina_ds2/sina_ds3, Supabase QDII) and auto source switching. Use when working on fund valuation, dataSource, autoSource, fetchFundValuationBySource, best-valuation-source, get_fund_best_source, FundDataSourceSelector, or gsz/gszzl logic.
---

# 基金估值数据源

入口：`app/api/fund.js` 的 `fetchFundValuationBySource(code, dataSource)`。  
上层编排：`fetchFundData(code, overrideDataSource)`（估值失败 → `fetchFundDataFallback`，无实时估值）。

## 四个数据源

| ID | `valuationSource` | 提供方 | 获取方式 |
|----|-------------------|--------|----------|
| 1 | `fundgz` | 天天基金 | JSONP `<script>` → `https://fundgz.1234567.com.cn/js/{code}.js`，回调 `window.jsonpgz`（经 `ensureJsonpgzDispatcher` 分发） |
| 2 | `sina_ds2` | 新浪口径一 | JSONP → `FdFundService.getEstimateNetworthPic`；取 `networth` 末点 `pre_nav` / `growthrate`（`*100`→`gszzl`） |
| 3 | `sina_ds3` | 新浪口径二 | 与 2 **同一请求**（`sinaEstimateNetworthInflight` 去重）；取 `pre_nav2` / `growthrate2` |
| 4 | `supabase_qdii` | Supabase QDII | `supabase.from('gs_qdii').select('gztime, gszzl, gzstatus')`；`gsz` 由调用方用 `dwjz*(1+gszzl/100)` 补算 |

映射常量：`SOURCE_NAME_TO_ID = { fundgz:1, sina_ds2:2, sina_ds3:3, supabase_qdii:4 }`。  
规范化：`normalizeValuationDataSource` — 仅 2/3/4 有效，其余默认 1。

### 新浪接口

```
https://stock.finance.sina.com.cn/fundInfo/api/openapi.php/FdFundService.getEstimateNetworthPic?symbol={code}&callback={name}
```

源 2/3 另构建 `fundValuationTimeseries`（分时序列）。

### 统一返回字段

`code`, `gsz`, `gztime`, `gszzl`, `valuationSource`；可选 `fundValuationTimeseries`、`gzstatus`。

失败兜底：`fetchFundDataFallback` → `valuationSource: 'fallback'`，`noValuation: true`（净值来自东方财富 pingzhongdata，非估值源）。

## 自动切换逻辑（`autoSource`）

产品提示：自动源基于**历史估值走势与业绩走势线段拟合**选最优源。

### 存储字段（`storageStore` / funds）

- `dataSource: number` — 当前使用的源 ID（1–4，默认 1）
- `autoSource: boolean` — 是否自动选源
- `valuationSource: string|null` — 最近一次实际拉取标识

### 选源 API（需登录 + Supabase）

| API | 用途 |
|-----|------|
| `fetchFundBestSource(code)` | RPC `get_fund_best_source({ p_fund_code })` → 名称映射为 ID |
| `fetchFundsBestSources(codes)` | 同上批量（`p_fund_codes`） |
| `fetchBestValuationSource(code, jzrq, actualZzl)` | Edge Function `best-valuation-source`：按净值日实际涨跌幅比对各源误差，返回 `{ bestSource, isTodayAccuracy, isYesterdayAccuracy, diffs }` |
| `isQdiiFund(code)` | `gs_qdii` 是否存在该 code（决定 UI 是否展示源 4） |

缓存：TanStack Query，最佳源约 1h；`isQdiiFund` 约 12h。

### 何时写入 / 刷新 `dataSource`

1. **选择器确认**（`FundDataSourceSelector` → `handleDataSourceSelect`）  
   - 开自动：调用 `fetchFundBestSource`，写入 `dataSource=bestId`、`autoSource=true`；找不到则关自动。  
   - 关自动：可选手动 radio（源 1–3，QDII 另加 4）。  
   - 确认后清空该基金 `gsz/gszzl/gztime/valuationSource` 并 `refreshAll([code])`。

2. **批量刷新**（`useRefreshManager`）  
   - 未登录：强制清掉所有 `autoSource`。  
   - 已登录：对 `autoSource===true` 的基金 `fetchFundsBestSources`，若最优 ID ≠ 当前 `dataSource` 则更新；随后 `fetchFundData(code, bestSourcesMap[code])`。

3. **扫码导入**（`useScanImport`）  
   - 勾选自动数据源时，批量取 best source 写入新基金的 `dataSource` + `autoSource`。

### 精度标签（展示用，不改源）

- `useDataSourceAccuracyLabels` / `FundDataSourceSelector`：用 `fetchBestValuationSource` 得历史最优。  
- 若 `jzrq === 今天`：并行拉源 1–3（及 QDII 的 4）实时 `gszzl`，与 `zzl` 比绝对误差，重算「今日最准」。  
- 仅当最优源 === 当前 `dataSource` 时显示「今日最准」/「昨日最准」。

### UI 约束

- 自动开关：仅**已添加基金且已登录**时显示（`FundDataSourceSelector`）。  
- `autoSource===true` 时禁用手动 radio。  
- 源 4 仅 `isQdiiFund` 为真时展示。

## 关键文件

| 文件 | 职责 |
|------|------|
| `app/api/fund.js` | 拉估值、最佳源、QDII、`fetchFundData` |
| `app/components/FundDataSourceSelector.jsx` | 数据源弹框 + 自动开关 |
| `app/hooks/useRefreshManager.js` | 刷新时自动换源 |
| `app/hooks/useDataSourceAccuracyLabels.js` | 列表精度标签 |
| `app/hooks/useScanImport.js` | 导入时套用自动源 |
| `app/page.jsx` (`handleDataSourceSelect`) | 持久化切换并刷新 |
| `app/components/ModalsLayer.jsx` | 挂载选择器 |

## 修改约定

1. 新增/变更估值源：同步改 `normalizeValuationDataSource`、`SOURCE_NAME_TO_ID`、`fetchFundValuationBySource`、选择器选项、文档字段说明。  
2. 业务读写 `dataSource`/`autoSource` 必须走 `storageStore`，禁止直接 `localStorage`（未添加基金临时源除外：`rtf_unadded_ds`）。  
3. 浏览器外（无 `window`/`document`）不能跑源 1–3 JSONP；源 4 走 Supabase。  
4. 新浪源 2/3 共用一次请求，勿拆成两次网络。  
5. 自动源依赖 Supabase；未配置或未登录时不要假定能选优。
