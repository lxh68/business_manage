# KULON 商机管理系统

FastAPI + SQLite 后端，原生 JavaScript 前端（`kulon-opportunity-sj`），通过 KulonTool 内嵌页访问。

## 1. 目录结构

```
商机系统/
├─ server/                    # 后端
│  ├─ app/
│  │  ├─ main.py              # 入口：路由、静态文件、后台线程
│  │  ├─ config.py            # 配置（读取 server/.env）
│  │  ├─ models.py            # 数据表模型
│  │  ├─ serializers.py       # 卡片/人员/归属序列化
│  │  ├─ routers/             # 客户、商机、用户、排行榜、自动化等接口
│  │  └─ services/            # AI 自动化、WhatsApp、孚盟、PI/报价动作
│  ├─ collector/              # 孚盟邮件采集器
│  ├─ data/                   # 数据库与证据（迁移核心）
│  ├─ .env                    # 密钥与配置（不要外传）
│  ├─ requirements.txt
│  └─ start.bat / start-hidden.vbs
├─ kulon-opportunity-sj/      # 前端（index.html / app.js / styles.css）
├─ docs/                      # 业务与迁移文档
└─ README.md
```

`config.py` 里 `STATIC_DIR = server 的上一级 / kulon-opportunity-sj`，所以 **server 和前端目录必须保持同级**。

## 2. 快速启动（Windows）

```powershell
# 1) 安装 Python 3.12
# 2) 在项目根目录创建虚拟环境
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r server\requirements.txt

# 3) 启动（二选一）
#    a. 修改 server\start.bat 里的路径后双击
#    b. 命令行
cd server
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

访问：

- 前端首页：`http://127.0.0.1:8000/`
- 客户管理：`http://127.0.0.1:8000/customers`
- 商机跟进：`http://127.0.0.1:8000/follow`
- 用户与权限：`http://127.0.0.1:8000/users`（管理员后台独立登录）
- 健康检查：`http://127.0.0.1:8000/api/health`

管理员账号在 `server/.env` 的 `KULON_ADMIN_USERNAME` / `KULON_ADMIN_PASSWORD`。

## 3. 配置

配置文件是 `server/.env`，关键项：

| 变量 | 作用 |
|---|---|
| `KULON_DATA_DIR` | 数据目录，默认 `./data`（相对 server） |
| `KULON_TICKET_SECRET` | KulonTool 票据签名密钥 |
| `KULON_SESSION_SECRET` | 会话签名密钥 |
| `KULON_DEV_AUTH` | 开发态允许 `?dev_user=`，生产建议关 |
| `KULON_ADMIN_USERNAME/PASSWORD` | 管理员后台账号 |
| `DEEPSEEK_API_KEY` / `DEEPSEEK_MODEL` | AI 判定 |
| `KULONTOOL_BASE` | KulonTool 受控服务地址（默认 `https://192.168.2.150:9443`） |
| `KULONTOOL_CA` | KulonTool 证书，默认项目根 `kulon-pilot-ca.pem` |
| `KULON_FUMENG_MAIL_DB` | 孚盟邮件库，默认 `data/fumeng_mail.db` |
| `KULON_FUMENG_SYNC_HOURS` | 孚盟档案同步间隔，默认 12 小时 |

孚盟开放平台凭据：`server/collector/credentials.json`；若不存在，会回退到 `孚盟对接/商机管理系统交付包/credentials.json`（相对项目根）。

## 4. 数据

| 内容 | 位置 |
|---|---|
| 主库（客户/商机/聊天/人员/排行快照） | `server/data/kulon.db` |
| 孚盟邮件库 | `server/data/fumeng_mail.db` |
| 证据附件 | `server/data/evidence/` |
| 自动化开关/配置 | `server/data/automation_*.json` |
| 排行快照 | `server/data/ranking_snapshot.json` |

备份必须用 SQLite 备份接口（直接复制会漏掉 `-wal`），见 `docs/数据迁移指南.md`。

## 5. 主要文档

- [功能清单](docs/功能清单.md)
- [业务逻辑说明](docs/业务逻辑说明.md) — **改代码前必读**
- [数据迁移指南](docs/数据迁移指南.md)

## 6. 开发注意事项

1. **前端改动必须升版本**：修改 `kulon-opportunity-sj` 后，把 `index.html` 里的 `app.js?v=N` 和 `styles.css?v=N` 加一，否则浏览器会用旧缓存。
2. **KulonTool 内嵌页不会自动重载**：前端更新后要关闭「商机跟进 / 用户与权限」模块再打开，或重启 KulonTool。
3. **后端改 Python 必须重启服务**，前端改 JS 只需升版本号并重开模块。
4. **不要随意改归属规则**：客户归属、业绩归属、排行榜口径见 `docs/业务逻辑说明.md`，改动前先确认业务口径。
5. **数据库新增字段**：在 `models.py` 加列后，还要在 `database.py` 的 `ensure_columns()` 里补一行，启动时才会自动建列。
