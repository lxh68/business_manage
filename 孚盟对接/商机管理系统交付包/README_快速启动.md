# 商机管理系统对接 — 快速启动指南

> 详细字段说明、表结构、对接 SQL 见《交接文档_邮件采集系统.md》。
> 本文件只讲"怎么跑起来"。

## 一、环境准备（一次性）

```bash
pip install requests brotli playwright
```

Python 3.9+，本机需装有 Chrome 浏览器。

## 二、登录（令牌过期时才需要，约每天一次）

```bash
python fumeng_login.py
```

会弹出一个独立的真实 Chrome 窗口（账号密码在 `credentials.json`，脚本自动填；
如弹出滑块验证码，人工滑一下）。登录成功后关闭窗口即可，登录态保存在
`fm_login_profile/`（由 credentials.json 的 profile 字段指定）。

## 三、单次同步 + 导出

```bash
python fumeng_sync.py --sync --browser --folders 0,1,2 --export --out outbox
```

- `--folders 0,1,2`：0=待处理 1=收件箱 2=已发件箱（可加 3=发件箱 5=垃圾 6=草稿）
- 同步完成后自动导出到 `outbox/`

## 四、轮询模式（长期运行）

方式 A：双击 `start_polling.bat`（每 10 分钟一轮）。

方式 B：命令行：

```bash
python fumeng_sync.py --sync --loop 600 --browser --folders 0,1,2 --export --out outbox
```

方式 C：Windows 任务计划程序（推荐生产用，开机自启、断电恢复）：

```
程序: python
参数: fumeng_sync.py --sync --loop 600 --browser --folders 0,1,2 --export --out outbox
起始于: 本目录
```

> 注意：轮询不会"自动开始"，必须以以上任一方式启动。
> 令牌过期（约 24h）时脚本会打印提示并暂停抓取，重新登录后自动恢复。

## 五、数据位置

| 文件 | 内容 |
|---|---|
| `fumeng_mail.db` | SQLite 主库（当前已含 357 封全量邮件，正文 100%）|
| `outbox/*.json` | 按业务员邮箱导出的最新数据 |
| `salespeople.json` | 邮箱 → 业务员姓名映射（可自行增改）|

商机管理系统直接读 `fumeng_mail.db` 或定时读 `outbox/` 即可。

## 六、注意

- `credentials.json`、`fm_login_profile/` 含登录凭据，仅限内部使用，勿外传。
- `allen@kulon.com` 是老板邮箱，未做业务员映射（salespeople 列为空），如需显示名称
  在 salespeople.json 里加一条即可。
- 程序对孚盟全程只读，不会发送/删除/修改任何邮件。
