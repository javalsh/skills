# Business Types

## 职位相关业务

| businessType | 关键词 | 功能 | 关联 schema | enabled |
|--------------|--------|------|-------------|---------|
| C_SEARCH | jd, job, position / search | 搜索 | jd_search_rule, jd_commercial, jd_vector | 1 |
| C_RECOMMEND | jd, job, position / recommend | 推荐 | jd_recommend_rule, jd_behaviour, jd_vector, jd_commercial, jd_collaborative | 1 |
| C_FACET | jd, job, position / facet | 聚合统计 | jd_recommend_rule | 0 |
| C_GROUP | jd, job, position / group | 分组统计 | jd_recommend_rule | 0 |
| C_ORG | jd, job, position / org | 公司信息 | jd_recommend_rule | 0 |
| C_IM_SESSION_RANKING | jd, job, position / im_session_ranking | IM会话排序 |  | 0 |
| C_OPERATION_OFFLINE | jd, job, position / operation_offline | 运营 | jd_operation, jd_collaborative, jd_vector | 1 |
| C_RECOMMEND_BEST_EMPLOYER | jd, job, position / recommend_best_employer | 最佳雇主推荐 | jd_recommend_rule | 0 |
| C_RECOMMEND_CAMPUS | jd, job, position / recommend_campus | 校园推荐 | jd_recommend_rule, jd_collaborative, jd_vector, jd_commercial | 0 |
| C_RECOMMEND_IM | jd, job, position / recommend_im | IM推荐（又名：快投） | jd_recommend_rule, jd_collaborative, jd_commercial, jd_behaviour | 0 |
| C_RECOMMEND_JOB_ADVICE | jd, job, position / recommend_job_advice | 求职建议 | jd_recommend_rule | 0 |
| C_RECOMMEND_OPERATION_ACTIVITY | jd, job, position / recommend_operation_activity | 运营活动 | jd_recommend_rule, jd_collaborative, jd_vector | 0 |
| C_SEARCH_CAMPUS | jd, job, position / search_campus | 校园搜索 | jd_search_rule, jd_commercial, jd_vector | 0 |
| C_SEARCH_CAMPUS_FAMOUS_COMPANY | jd, job, position / search_campus_famous_company | 校园搜索-名企 | jd_search_rule | 0 |
| C_SEARCH_GRACE | jd, job, position / search_grace | grace | jd_search_rule | 0 |
| C_SEO | jd, job, position / seo | SEO | jd_search_rule | 1 |
| C_SPIDER | jd, job, position / spider | 外网 | jd_spider | 1 |

## 简历

| businessType | 关键词 | 功能 | 关联 schema | enabled |
|--------------|--------|------|-------------|---------|
| B_SEARCH | cv, resume / search | 搜索 | cv_search_rule, cv_vector, cv_search_top | 1 |
| B_RECOMMEND | cv, resume / recommend | 推荐 | cv_recommend_rule, cv_behaviour, cv_vector, cv_collaborative | 1 |
| B_AI | cv, resume / ai | AI | cv_search_rule | 0 |
| B_DELIVERY_MATCHING | cv, resume / delivery_matching | 简历投递匹配度 |  | 0 |
| B_IM_SESSION_RANKING | cv, resume / im_session_ranking | IM会话排序 |  | 0 |
| B_OPERATION_OFFLINE | cv, resume / operation_offline | 运营 | cv_operation, cv_vector | 1 |
| B_RECOMMEND_AI | cv, resume / recommend_ai | AI推荐 | cv_vector | 0 |
| B_RECOMMEND_CALL | cv, resume / recommend_call | 推荐最准 | cv_recommend_rule, cv_vector | 0 |
| B_RECOMMEND_CAMPUS | cv, resume / recommend_campus | 校园推荐 | cv_recommend_rule | 0 |
| B_RECOMMEND_CANDIDATE_RANKING | cv, resume / recommend_candidate_ranking | 候选人排序 |  | 0 |
| B_RECOMMEND_CLICKED | cv, resume / recommend_clicked | 点后推 | cv_recommend_rule, cv_collaborative | 0 |
| B_RECOMMEND_EFFECT_OPERATION | cv, resume / recommend_effect_operation | 效果运营 | cv_recommend_rule, cv_vector | 0 |
| B_RECOMMEND_PUSH | cv, resume / recommend_push | 今日速配 | cv_recommend_rule | 0 |
| B_RECOMMEND_RPO | cv, resume / recommend_rpo | RPO推荐 | cv_recommend_rule, cv_vector | 1 |
| B_SEARCH_RPO | cv, resume / search_rpo | RPO搜索 | cv_search_rule, cv_secret, cv_rpo | 1 |

## 其他业务

| businessType | 关键词 | 功能 | 关联 schema | enabled |
|--------------|--------|------|-------------|---------|
| LIVE | live, video / recommend | 直播内容 |  | 1 |
| C_CONTENT_RECOMMEND_CAMPUS | content / recommend | 校园内容推荐 | content_rule | 1 |
| C_CONTENT_CREATOR | content / content_creator | 内容创作者 | content_rule | 1 |
| C_AD_RECOMMEND | advert / recommend | 广告 | advert_rule | 1 |
| HOT_WORD | word / recommend | 词语（所有"词"相关：热词 + 各种联想词，含 C搜联想词/CAI联想词/校园内容联想词等） | word_rule | 1 |
| ZQ_CONTENT | zq / recommend | 职Q内容 | zq_question, zq_moment | 1 |
| XC_OFFERING | xc / recommend | 智联闲才服务 | xc_offering | 1 |
| XC_REQUIREMENT | xc / recommend | 智联闲才需求 | xc_requirement | 1 |

## 常用中文映射

| 用户说 | businessType |
|--------|--------------|
| 职位搜索 / JD搜索 / 岗位搜索 | C_SEARCH |
| 职位推荐 / JD推荐 / 岗位推荐 | C_RECOMMEND |
| 职位聚合 / 聚合统计 | C_FACET |
| 职位分组 / 分组统计 | C_GROUP |
| 公司信息 | C_ORG |
| 职位运营 | C_OPERATION_OFFLINE |
| 校园职位搜索 | C_SEARCH_CAMPUS |
| 校园职位推荐 | C_RECOMMEND_CAMPUS |
| SEO | C_SEO |
| 外网职位 | C_SPIDER |
| 简历搜索 / CV搜索 | B_SEARCH |
| 简历推荐 / CV推荐 | B_RECOMMEND |
| 简历AI | B_AI |
| 简历运营 | B_OPERATION_OFFLINE |
| RPO推荐 | B_RECOMMEND_RPO |
| RPO搜索 | B_SEARCH_RPO |
| 直播推荐 | LIVE |
| 内容推荐 | C_CONTENT_RECOMMEND_CAMPUS |
| 内容创作者 | C_CONTENT_CREATOR |
| 广告推荐 | C_AD_RECOMMEND |
| 热词 / 词语推荐 | HOT_WORD |
| 联想词 / 搜索联想词 / C搜联想词 / CAI联想词 | HOT_WORD（**不是 C_SEARCH**！见下方辨析） |
| 职Q内容 | ZQ_CONTENT |
| 闲才服务 | XC_OFFERING |
| 闲才需求 | XC_REQUIREMENT |

## ⚠️ 易混辨析：「C搜联想词」≠「C搜」

**"C搜联想词" / "联想词" / "CAI联想词" 属于 HOT_WORD，不属于 C_SEARCH。**

- **HOT_WORD** = 所有"词"相关的业务：热词、各种**联想词**（C搜联想词、CAI联想词、校园内容联想词、SEO 关键词等都在这里）。它的流程图 `graphId=208「关键词联想词」`，召回节点标题常带「联想词」「关键词」字样，schema 是 `word_rule`。
- **C_SEARCH** = 职位搜索（搜出职位列表），schema 是 `jd_search_rule`。

**坑点**：一条 HOT_WORD 策略的 title 可能带「【C搜】」前缀（如「【C搜】联想词-基线策略」），意思是"C搜场景用的联想词"——但它的 businessType 仍是 **HOT_WORD**，不是 C_SEARCH。**看到「联想词」就归 HOT_WORD，别被「C搜」前缀带偏去选 C_SEARCH。** 拿不准时 `vbstrat strategy get --id <id>` 看 `businessType` 字段为准。
