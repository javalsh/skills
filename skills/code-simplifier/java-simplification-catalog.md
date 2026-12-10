# Java 简化前后对照清单

配合 `SKILL.md` 使用。每个例子只展示改动点，实际改写时保持周围代码不动。

## 一、结构

### 1.1 深层嵌套 → 提前返回

```java
// 改写前
public void deliver(JobBO job, UserBO user) {
    if (job != null && user != null) {
        if (job.getState() == JobStateEnum.VALID) {
            if (user.getResumeId() != null) {
                doDeliver(job, user);
            } else {
                log.warn("用户 {} 无简历", user.getUserId());
            }
        }
    }
}

// 改写后
public void deliver(JobBO job, UserBO user) {
    if (job == null || user == null) {
        return;
    }
    if (job.getState() != JobStateEnum.VALID) {
        return;
    }
    if (user.getResumeId() == null) {
        log.warn("用户 {} 无简历", user.getUserId());
        return;
    }
    doDeliver(job, user);
}
```

要点：每个 guard 只表达一个拒绝条件；日志与副作用位置保持原样。

### 1.2 行内注释 → 有名字的子方法

```java
// 改写前
public void process(DeliveryRecordBO record) {
    // 1. 校验状态
    if (record.getState() != DeliveryStateEnum.PENDING.getValue()) {
        throw new IllegalDeliveryStateException("状态非法", "recordId=" + record.getId());
    }
    // 2. 判断是否在投递窗口内
    Instant now = Instant.now();
    boolean inWindow = !now.isBefore(record.getWindowStart()) && now.isBefore(record.getWindowEnd());
    // 3. 落库
    if (inWindow) {
        deliveryDAO.save(record);
    }
}

// 改写后
public void process(DeliveryRecordBO record) {
    validatePending(record);
    if (isInDeliveryWindow(record)) {
        deliveryDAO.save(record);
    }
}

private void validatePending(DeliveryRecordBO record) {
    if (record.getState() != DeliveryStateEnum.PENDING.getValue()) {
        throw new IllegalDeliveryStateException("状态非法", "recordId=" + record.getId());
    }
}

private boolean isInDeliveryWindow(DeliveryRecordBO record) {
    Instant now = Instant.now();
    return !now.isBefore(record.getWindowStart()) && now.isBefore(record.getWindowEnd());
}
```

要点：方法名替代注释；私有方法之间空一行，方法体内不留空行。

### 1.3 循环内的多分支 → 抽方法

```java
// 改写前
for (DeliveryRecordBO record : records) {
    if (record.getRetryCount() < MAX_RETRY_COUNT
            && record.getNextRetryTime() != null
            && !Instant.now().isBefore(record.getNextRetryTime())) {
        retry(record);
    } else {
        skip(record);
    }
}

// 改写后
for (DeliveryRecordBO record : records) {
    if (canRetry(record)) {
        retry(record);
    } else {
        skip(record);
    }
}
```

## 二、表达

### 2.1 魔法值 → 枚举 / 常量

```java
// 改写前
if (record.getState() == 3) {
    record.setModifiedTime(Instant.now());
}

// 改写后
if (record.getState() == DeliveryStateEnum.COMPLETED.getValue()) {
    record.setModifiedTime(Instant.now());
}
```

要点：值只在枚举里出现一次；禁止新增 0 值、禁止复用历史值。

### 2.2 嵌套三元 → if/else

```java
// 改写前
String desc = job == null ? "职位不存在" : (job.getState() == JobStateEnum.VALID ? "在招" : "已下线");

// 改写后
String desc;
if (job == null) {
    desc = "职位不存在";
} else if (job.getState() == JobStateEnum.VALID) {
    desc = "在招";
} else {
    desc = "已下线";
}
```

单层二元三元（如 `max = a > b ? a : b`）可以保留；两层及以上一律改 if/else 或 switch。

### 2.3 布尔返回

```java
// 改写前
if (CollectionUtils.isNotEmpty(jobIds)) {
    return true;
} else {
    return false;
}

// 改写后
return CollectionUtils.isNotEmpty(jobIds);
```

### 2.4 分支内重复逻辑 → 提取公共尾段

```java
// 改写前
if (autoDelivery) {
    record.setSource(DeliverySourceEnum.AUTO.getValue());
    record.setModifiedTime(Instant.now());
    deliveryDAO.save(record);
} else {
    record.setSource(DeliverySourceEnum.MANUAL.getValue());
    record.setModifiedTime(Instant.now());
    deliveryDAO.save(record);
}

// 改写后
int source = autoDelivery ? DeliverySourceEnum.AUTO.getValue() : DeliverySourceEnum.MANUAL.getValue();
record.setSource(source);
record.setModifiedTime(Instant.now());
deliveryDAO.save(record);
```

### 2.5 null 判断链 → 工具类

```java
// 改写前
if (user != null && user.getPhone() != null && !user.getPhone().isEmpty()) {
    sendSms(user.getPhone());
}

// 改写后
if (user != null && StringUtils.isNotBlank(user.getPhone())) {
    sendSms(user.getPhone());
}
```

集合判空统一 `CollectionUtils.isEmpty` / `isNotEmpty`，不要手写 `list == null || list.size() == 0`。

### 2.6 冗余临时变量

```java
// 改写前
boolean expired = isExpired(record);
return expired;

// 改写后
return isExpired(record);
```

## 三、分层与框架

### 3.1 手写字段拷贝 → MapStruct

```java
// 改写前
public JobDTO convertToJobDTO(JobBO bo) {
    JobDTO dto = new JobDTO();
    dto.setJobId(bo.getJobId());
    dto.setJobName(bo.getJobName());
    dto.setSalary(bo.getSalary());
    return dto;
}

// 改写后
@Mapper(componentModel = "spring")
public interface JobServiceConverter {

    JobDTO convertToJobDTO(JobBO bo);
}
```

属于结构改动：新增 `@Mapper` 接口可能牵动依赖与编译配置，改前先说明，并要求全量编译验证。

### 3.2 业务判断下沉 business

```java
// 改写前：service 里做业务判断
@Override
public JobDTO getJob(GetJobRequest request) {
    JobBO job = jobBusiness.getJob(request.getJobId());
    if (job.getState() != JobStateEnum.VALID.getValue()) {
        throw new NotExistException("职位不存在", "jobId=" + request.getJobId());
    }
    return jobServiceConverter.convertToJobDTO(job);
}

// 改写后：service 只做转换
@Override
public JobDTO getJob(GetJobRequest request) {
    GetJobRequestBO requestBO = jobServiceConverter.convertToGetJobRequestBO(request);
    JobBO job = jobBusiness.getValidJob(requestBO);
    return jobServiceConverter.convertToJobDTO(job);
}
```

判断已被 business 的 `getValidJob` 承接后才可下沉；不要在半途制造一个"看起来合理"的新方法而改变异常语义。

### 3.3 日志字符串拼接 → 占位符

```java
// 改写前
log.info("开始处理用户 " + userId + " 的职位 " + jobId);

// 改写后
log.info("开始处理用户 {} 的职位 {}", userId, jobId);
```

异常日志把异常对象放最后一个参数：`log.error("上报失败, recordId={}", record.getId(), e)`。

### 3.4 时间 API

```java
// 改写前
long start = System.currentTimeMillis() - 24 * 60 * 60 * 1000L;

// 改写后
Instant start = Instant.now().minus(Duration.ofDays(1));
```

## 四、清理

### 4.1 只复述代码的注释

```java
// 改写前
/** 设置用户姓名 */
user.setName(name);

// 改写后
user.setName(name);
```

保留解释"为什么"的注释：

```java
// 投递窗口用半开区间 [start, end)，避免边界时刻重复投递
```

### 4.2 孤儿清理

删掉自己改动后不再被使用的 import、局部变量、私有方法。删除前用 `rg` 确认全仓无引用；对外可见的方法、常量、枚举值不在此列。

### 4.3 调试残留

删除 `System.out.println`、`e.printStackTrace()`、大段注释掉的旧实现。如果这些不是自己引入的，只在汇报里提示，不擅自删除。

## 五、看着像简化、其实会改变行为（必须先确认）

| 候选写法 | 风险 |
|---|---|
| `return null` → `return Collections.emptyList()` | 调用方若用 `== null` 判断会进入不同分支 |
| 删除"看起来多余"的空判断 | 上游确实可能传 null，会抛 NPE |
| 合并 `catch` 分支或改异常类型 | 客户端错误码 / 重试策略可能依赖原类型 |
| 改 `@Transactional` 范围或 `propagation` | 事务与回滚语义变化 |
| 改缓存 `key` 表达式或 `cacheNames` | 线上缓存命中率与一致性问题 |
| 把 `BigDecimal` 计算改成 `double` | 金额精度丢失 |
| 循环内 RPC 改成批量 | 接口行为、限流、超时可能变化 |
| 合并两个接口 / 改方法名 | 破坏对外契约 |

这类改动不在"简化"范围内。先说明收益与风险，得到用户确认后再做。
