/**
 * /vbstrat:verify — 在 apply 调试通过后、merge 之前，核对"策略是否真正满足需求"。
 * 调试通过 ≠ 需求满足：debug 只能发现语法/运行错误，发现不了"少召一路 / 多了个没需求依据的 rerank 特征 / 用了 intent 没登记的字段"。
 * 新平台流：基准是 intent.md，被核对对象是 strategy.json 的 nodes。
 */
export function getVerifyCommand() {
    return {
        id: 'verify',
        name: 'vbstrat verify',
        description: '核对一个已调试通过的搜推策略是否真正满足需求：从完整性/正确性/一致性/端到端字段映射闭环四个维度，对照 intent.md（需求基准）核对 strategy.json 的节点，输出分级问题清单。在 /vbstrat:apply 调试通过后、/vbstrat:merge 之前使用。',
        body: `核对策略是否真正满足需求（**调试通过 ≠ 需求满足**）。

debug 只能发现语法和运行错误；它发现不了：少召了 intent 要求的一路、多了个没有需求依据的 rerank 特征、用了 intent 没登记的字段/入参。verify 就是补这个把关，插在 /vbstrat:apply 之后、/vbstrat:merge 之前。

---

**前置**：策略已通过 /vbstrat:apply 的 upload→debug 闭环。

**步骤**

1. **读取需求基准与被核对对象**
   在 \`vbstrat/strategies/<businessType>/<id>/\` 下：
   - **intent.md** = 需求基准（需求/意图、召回思路、排序/合并思路、登记的字段与 \`$qu.*\`、验证用例）。
   - **strategy.json** = 被核对对象（\`humanStrategy.nodes\` 里的召回/排序/合并/输出节点）。
   **strategy.json 的每个节点都要能回溯到 intent.md 的某个需求点。**

2. **四维度核对**

   **① 完整性（Completeness）—— 有没有漏做**
   - intent.md 验证用例是否都在 apply 里跑绿了。
   - intent「召回思路」列的每一路召回，strategy.json 里是否都有对应召回节点。
   - intent「排序思路」的粗排/精排/重排，strategy.json 是否都已配置或明确标注"不启用"。
   - intent「合并思路」的合并规则，strategy.json 的 merge 节点是否都已落地。
   - intent 要求输出的字段，输出节点 documentProperties 是否都列了。

   **② 正确性（Correctness）—— 做的是不是需求要的（反向核对，揪多余/缺失）**
   - strategy.json 的**每一路召回**、每个 q/fq/rerank 条款，能否回溯到 intent 的某个需求点？**找不到依据的 = 多余项**，列出来。
   - 排序、输出、合并的每一项同样反向核对：有没有 intent 没提、却凭空加进来的配置。
   - rerank 的**每个 feature**：是否对应需求里的某个加权诉求？expression 公式是否和需求描述一致（加权方向、权重量级合理）。

   **③ 一致性（Consistency）—— 跟约定/查证结果是否一致**
   - strategy.json 用到的**每个索引字段**，是否都在 intent「命中的索引字段」里登记过、且经 fields 查证（没登记的就是臆造，CRITICAL）。
   - 用到的每个 \`$qu.*\` 入参，是否在 intent「qu 入参」里登记过。
   - 语法是否符合 \`vbstrat grammar show <syntax>\` 的 demo（BO 形态，不是编译形态）；拿不准就现查。
   - **OGNL expression 判空**：query 里的 \`{"expression":...}\` 是提前统一编译求值的，\`when\` condition 为 false 时其 query 的 expression 仍会求值——逐条检查是否都做了判空 + 哨兵兜底（如 \`'999999'\`），没兜底的会 NPE/整条策略 500，列 CRITICAL。

   **④ 端到端字段映射闭环（Field-flow）—— 召回选出来的字段，一路要能输出到结果**
   这是最易漏、且漏了往往静默(不报错但结果少字段)的一环，单独核对：
   - **召回 select/fl → 输出节点**：各路召回节点 \`fl\`/select 选出的每个字段，是否都映射进了输出节点的 \`documentProperties\`？漏映射的字段不会进最终结果文档（静默丢失，WARNING；若是需求要展示的关键字段则 CRITICAL）。
   - **输出节点存在性**：是否有 \`nodeId=100\` 的输出节点？缺了要补默认模板，否则结果无处落（CRITICAL）。
   - **字段名一致**：召回 select 里的字段名、输出 documentProperties 的 key、intent 登记的字段名，三处是否拼写/大小写一致（不一致会映射不上）。
   - 反向：输出 documentProperties 里有没有召回根本没 select 的字段（多余映射，取不到值，WARNING）。

3. **输出分级问题清单**，每条注明维度 + 定位（哪个节点/哪一路/哪个字段）：
   - **CRITICAL**：会导致 500、召回为空/召错、用了未查证字段、expression 没判空兜底 —— 必须改完才能 merge。
   - **WARNING**：需求覆盖不全、有多余且无依据的条款、加权方向存疑 —— 强烈建议处理。
   - **SUGGESTION**：可收敛优化（如重复片段可抽 predefined）、命名/可读性。

4. **结论**
   - 有 CRITICAL → 回 /vbstrat:propose 或直接改 strategy.json，改完重新 /vbstrat:apply 调试 + /vbstrat:verify。
   - 仅 WARNING/SUGGESTION → 用 AskUserQuestion 让用户决定是否带着这些项继续。
   - 全部通过 → 提示可运行 /vbstrat:merge 合并回基线。

**输出**：四维度问题清单（分级 + 定位），以及"能否进入 merge"的明确结论。
`,
    };
}
