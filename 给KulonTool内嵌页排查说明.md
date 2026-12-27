# KulonTool 内嵌商机管理页面 —— 排查说明

**对接系统**：KULON 商机管理（后端 FastAPI，监听 `0.0.0.0:8000`）
**我方服务器**：`192.168.2.217`（内网）
**联系人**：张启明（微信 / 电话）

---

## 一、内嵌 URL（请确保 KulonTool 里配的是这两个）

| 入口 | URL |
|---|---|
| 客户管理 | `http://192.168.2.217:8000/客户管理?ticket=<JWT票据>` |
| 商机跟进 | `http://192.168.2.217:8000/商机跟进?ticket=<JWT票据>` |

> `<JWT票据>` 需由 KulonTool 签发，签名算法 HS256，共享密钥双方对齐。
> 票据必填字段：`iss=kulontool`、`aud=opportunity`、`sub=账号名`、`exp`（未过期）、`jti`（5 分钟内不重放）。

---

## 二、错误分类（根据浏览器报错判断）

### A. ERR_CONNECTION_REFUSED / 无法访问此页面（截图所示）

**含义**：我方服务器没在运行，或端口被防火墙拦截。

**请先在 KulonTool 所在机器上打开 cmd 跑两条命令**：

```cmd
:: 1. 看能不能 ping 通
ping 192.168.2.217

:: 2. 直接访问健康检查
curl http://192.168.2.217:8000/api/health
:: 正常应返回：{"ok":true,"service":"kulon-opportunity"}
```

- 如果 ping 不通 → **网络层问题**，请检查两台机器是否在同一网段、是否有 VPN、是否跨 VLAN
- 如果 ping 通但 curl 超时 / 拒绝 → **8000 端口被防火墙挡**，需要我方服务器放行（见下方第三条）
- 如果 curl 也返回 `{"ok":true}` → **KulonTool 内嵌配置问题**，请把配的 URL 原样发我核对（注意有没有 http:// 前缀、端口号、中文路径字符号）

### B. 403 请联系管理员分配商机权限

**含义**：KulonTool 签的票据没问题，但我方 users 表里找不到这个 sub（账号）或账号是 disabled。

请发我票据的 `sub` 字段值（账号名），我来核对。

### C. 401 票据签名无效 / 已过期 / 缺少账号

**含义**：票据格式 / 签名 / 字段不对。请把完整票据发我，我在我方验签。

### D. 打开后是白屏 / 一直转圈

**含义**：前端 JS 加载异常。请在 KulonTool 所在机器浏览器直接访问：
- `http://192.168.2.217:8000/styles.css?v=36`
- `http://192.168.2.217:8000/app.js?v=36`

能看到 CSS / JS 源码说明静态资源 OK；否则请检查对方机器是否有广告拦截器。

---

## 三、我方服务器侧可独立验证的地址

| 地址 | 说明 |
|---|---|
| `http://192.168.2.217:8000/api/health` | 健康探针，任何时候应该返回 `{"ok":true}` |
| `http://192.168.2.217:8000/客户管理`（不带 ticket） | 看前端是否能加载（会弹"身份校验失败"，这是正常的——说明静态资源 OK） |
| `http://192.168.2.217:8000/users` | 管理员后台独立登录（admin / &lt;ADMIN_PASSWORD&gt;） |

如果**健康探针**都返回不了 → **我方 server 挂了**，你直接微信喊我，我立即重启。

---

## 四、防火墙放行（在我方服务器上执行一次即可）

以**管理员身份**打开 PowerShell，跑：

```powershell
New-NetFirewallRule -DisplayName 'KULON 商机管理 8000 TCP' `
  -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8000
```

加完后，KulonTool 机器再 curl 就能通了。

---

## 五、给我方自己的备忘（不要发给对方）

1. 服务常驻脚本：`c:\Users\Kulon\Desktop\商机系统\server\start.bat`
2. 启动后会显示 `Uvicorn running on http://0.0.0.0:8000`，窗口不能关
3. 推荐做成开机自启：把 start.bat 的快捷方式放进 `shell:startup`
4. 下次进程挂掉第一步先跑 `netstat -ano | findstr ":8000"` 看 PID 在不在

---

## 六、快速自检 Checklist（对方技术同学可按此跑）

- [ ] 浏览器直接打开 `http://192.168.2.217:8000/api/health`，返回 `{"ok":true,...}`
- [ ] KulonTool 内嵌配置 URL 一字不差：`http://192.168.2.217:8000/客户管理?ticket=<JWT>`
- [ ] 票据签的 `iss=kulontool`、`aud=opportunity`、`sub=xxx`（小写账号名）
- [ ] 票据没过期（`exp` > 当前时间）
- [ ] 内嵌页里 F12 看 Network 里 `/api/auth/context` 的返回码（200 / 401 / 403）
