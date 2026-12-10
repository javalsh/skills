# ERP 账号查鉴权身份（identity#identityByErp，备用·待接入）

按操作人 ERP 账号解析出网关鉴权身份（`username`/`rolename`/`operatorId`）。**这是备用解析路径，主路径是统一登录（见 [login-get-user-by-token.md](login-get-user-by-token.md)）。**

## 入参

`{ "erp": "<ERP账号>" }`（POST）。

## 出参

`data`：`{ username, rolename, operatorId }`。

## 状态

接口未接入。`config.json` 的 `metaEndpoints.identityByErp` 为空时，`vbstrat identity set` 只记录 ERP + business 到 `vbstrat/context/identity.json`。填入真实路径后自动启用：解析成功的凭据缓存进 identity.json。

## CLI 映射

`vbstrat identity set [--erp <账号>] --business <bt>` / `vbstrat identity get` / `vbstrat identity clear`

- 这是创建/修改类写操作（`new patch`/`strategy upload`/`predefined create`）的**前置门槛**：未登录（identity.json 缺凭据）或未确认 business 时，写操作被硬拦截、不发请求。
