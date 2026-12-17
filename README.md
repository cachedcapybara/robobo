# robobo

一个查询 Debian 生态信息的小型 Telegram Bot，基于 **python-telegram-bot 22.x**（异步）+ **long polling**。

> 不需要域名、不需要公网 IP、不需要 TLS 证书——只要运行它的机器能出网访问 `api.telegram.org`。

## 功能

| 命令 | 说明 |
| --- | --- |
| `/start` | 欢迎语 |
| `/help` | 命令列表 |
| `/ping` | 探活，返回 `I am still alive.` |
| `/tracker <包名>` | 抓取 [tracker.debian.org](https://tracker.debian.org) 页面，列出 stable / testing / unstable 等各发行版版本 |
| `/pkg <包名>` | 从 [UDD](https://udd.debian.org/) 镜像查询版本（可关闭） |
| `/bug <编号>` | 查询 [Debian BTS](https://bugs.debian.org) 缺陷标题、包名、严重度、标签、状态与链接 |

除命令外，配置 `DISCOURSE_URL` 后 bot 会**定时轮询 Discourse 论坛**，把新主题的标题和链接推送到 `NOTIFY_CHAT_ID`（主动出站轮询，不需要域名/入站端口）。

配置 `SECURITY_NOTIFY_ENABLED=true` 后，bot 还会**定时轮询 Debian 安全公告（DSA/DLA）**，把新公告推送到 `NOTIFY_CHAT_ID`。

## 快速开始

需要 Python 3.10 及以上。

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env      # 填入 BOT_TOKEN
python -m robobo          # 或 python main.py
```

在 Telegram 里给 bot 发送 `/start` 即可。

## 配置

全部通过环境变量（`.env` 仅用于本地开发，已被 `.gitignore` 排除）：

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `BOT_TOKEN` | ✅ | 从 [@BotFather](https://t.me/BotFather) 获取 |
| `ALLOWED_USER_IDS` | — | 用户白名单，逗号/空格分隔；留空表示所有人可用 |
| `UDD_DSN` | — | UDD 连接串；留空则 `/pkg` 回复"未配置" |
| `TELEGRAM_PROXY` | — | 访问 `api.telegram.org` 需要代理时填写，支持 `http://` / `socks5://` |
| `LOG_LEVEL` | — | 默认 `INFO` |
| `DISCOURSE_URL` | — | Discourse 站点地址（如 `https://forum.example.com`）；留空则不启用新帖通知 |
| `DISCOURSE_CATEGORY` | — | 只关注某个分类（slug，如 `feedback`）；留空则关注全站 |
| `DISCOURSE_POLL_INTERVAL` | — | 轮询间隔秒数，默认 `60` |
| `NOTIFY_CHAT_ID` | — | 接收新帖通知的群/会话 ID；设置 `DISCOURSE_URL` 时必须配置 |
| `SECURITY_NOTIFY_ENABLED` | — | `true` 启用 Debian 安全公告（DSA/DLA）通知 |
| `SECURITY_POLL_INTERVAL` | — | 安全公告轮询间隔秒数，默认 `300`，最小 `60` |
| `SECURITY_STATE_FILE` | — | 已见记录文件，默认 `state/security.json`（建议挂持久卷） |

> `socks5://` 代理需要在镜像/环境里额外安装 `httpx[socks]`。

## Docker 部署

基础镜像为 `python:3.13-alpine`（压缩后约 17 MB，最终镜像约 25 MB），以非 root 用户运行，不暴露任何端口（long polling 只做出站连接）。

### 使用 GHCR 镜像

GitHub Actions 会在每次 push 到 master 时构建 `linux/amd64` + `linux/arm64` 镜像并发布到 GHCR：

```bash
docker pull ghcr.io/cachedcapybara/robobo:latest
docker run -d --name robobo --restart unless-stopped --env-file .env ghcr.io/cachedcapybara/robobo:latest
```

> 启用安全公告通知时，给状态文件挂一个持久卷，否则容器重启会漏掉重启期间的公告：
>
> ```bash
> docker run -d --name robobo --restart unless-stopped --env-file .env \
>   -v robobo-state:/app/state ghcr.io/cachedcapybara/robobo:latest
> ```

镜像标签：`latest`（默认分支）、`sha-<短 sha>`、`v<版本>`（如 `v0.2.0`）、分支名。

> GHCR 上的包默认是 private。首次构建后需要到 GitHub → Packages → robobo → Package settings → Change visibility → Public，才能被匿名拉取。

### 本地构建

```bash
cp .env.example .env    # 填 token
docker compose up -d --build
docker compose logs -f
```

或者不用 compose：

```bash
docker build -t robobo .
docker run -d --name robobo --restart unless-stopped --env-file .env robobo
```

## systemd（不用 Docker）

```ini
[Unit]
Description=robobo telegram bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/robobo
EnvironmentFile=/opt/robobo/.env
ExecStart=/opt/robobo/.venv/bin/python -m robobo
Restart=always
RestartSec=5
User=robobo

[Install]
WantedBy=multi-user.target
```

## Discourse 新帖通知

配置 `DISCOURSE_URL` 和 `NOTIFY_CHAT_ID` 后，bot 会后台轮询 Discourse 的公开 JSON feed，发现新主题就推送到目标群/会话：

```bash
DISCOURSE_URL=https://forum.example.com   # 必填
DISCOURSE_CATEGORY=feedback               # 可选，只关注某个分类
DISCOURSE_POLL_INTERVAL=60                # 可选，秒
NOTIFY_CHAT_ID=-1001234567890              # 必填，群 ID（supergroup 以 -100 开头）
```

实现要点：

- **主动轮询，不需要 webhook**：Discourse 的 `/latest.json`（或 `/c/<slug>/l/latest.json`）公开可访问，bot 定时出站抓取即可，因此不需要域名、证书或入站端口，和 long polling 架构一致。
- **水位线去重**：首次轮询只记录当前最大 topic id，不补发历史主题；之后只推送 `id` 更大的新主题。
- **发送失败不丢帖**：某条推送失败时保留水位线，下一轮会重试该主题。
- 公开论坛无需 API key；如需只看某个分类，填写 `DISCOURSE_CATEGORY` 即可。

> 若要改成 Discourse webhook 实时推送，则必须提供一个公网 HTTPS 入口（Discourse 无法访问内网/NAT 地址），可以额外跑一个小的 webhook 接收端再调用 Bot API 发消息。

## Debian 安全公告通知（DSA / DLA）

配置 `SECURITY_NOTIFY_ENABLED=true` 和 `NOTIFY_CHAT_ID` 后，bot 会后台轮询 Debian 官方
RSS（`dsa-long` / `dla-long`），发现新公告就推送到目标群/会话：

```bash
SECURITY_NOTIFY_ENABLED=true
NOTIFY_CHAT_ID=-1001234567890
SECURITY_POLL_INTERVAL=300               # 可选，秒，默认 300
SECURITY_STATE_FILE=state/security.json  # 可选
```

新公告合并成**一条消息**发送，每行一条（编号为 tracker 链接）：

```
🛡️ Security
DSA-6654-1 · mediawiki · security update
DSA-6653-1 · chromium · security update
DLA-4932-1 · chromium · security update
```

实现要点：

- **官方 RSS 主动轮询**：`www.debian.org` 的 `security/dsa-long`、`lts/security/dla-long`
  公开可访问，bot 定时出站抓取，不需要域名、证书或入站端口。
- **类型来自标题尾部**：`编号 · 包名 · 类型`，例如 `security update`、`regression update`、
  `new timezone database`。
- **首次启动用完整列表核对**：从 security-tracker 的完整 `DSA/list`、`DLA/list` 补发停机
  期间漏掉的公告；没有状态文件时只建基线、不刷历史。
- **已见 ID 持久化**：状态写在 `SECURITY_STATE_FILE`，原子落盘；发送失败不标记、下轮重试。
  部署时**务必挂持久卷**，否则容器重启会重新基线、漏掉重启期间的公告。
- 单条消息超过 Telegram 4096 字符时自动分块（每块重复 `🛡️ Security` 头）。

## 为什么不需要域名？

Telegram 提供两种收消息的方式：

- **Webhook**：Telegram 主动 POST 到你的公网 HTTPS 地址 → 必须有域名 + 有效证书 + 开放端口。
- **Long polling**：bot 主动向 Telegram 拉取更新 → **只需要出站网络**。

本项目使用 long polling，所以可以跑在：

- 任意一台能上网的 VPS / 家用电脑 / 树莓派；
- NAT、防火墙后面的内网机器；
- 免费或低价的容器平台。

代价只有一个：同一个 token 同时只能有一个 polling 进程，否则会报 `409 Conflict`。

## 为什么 `/bug` 单独设置 User-Agent？

`bugs.debian.org` 前面有一层 Varnish 反爬（2026-12 实测）：

- **它目前用的不是 Anubis**：被拦时返回的是它自己的 Varnish PoW 挑战页
  （`/.internal/challenge.html`，`pow_challenge` cookie + `pow_nonce`），
  或者直接 `429` + `Reason: Abusive scraper`，都不是 Anubis 那种 403 `/.within.website/` 页面。
- **按 UA 分流**：带 `Mozilla/5.0 …` 等浏览器标记的 UA 会被拉去解 PoW；不带浏览器标记的 UA 正常放行。
- **按异常流量限流**：实测单个 IP 几百次正常请求仍返回 200，不会因为"请求多了"就 403；
  真正触发拦截的是 UA 伪装成浏览器、或大量 404/400 之类的扫站行为（触发后整条 IP 会被 429 一段时间）。

所以 `robobo/services/bts.py` 里：

1. 请求 `/bug` 一律用 `BTS_USER_AGENT = USER_AGENT + " (no-JS)"`，**绝不**伪装成浏览器；
   按 Anubis 的判定优先级，声明不支持 JS 的客户端会被直接放行，以后 BTS 真换上 Anubis 也不会被拦。
2. 直接请求 `/cgi-bin/bugreport.cgi?bug=<id>`，省掉 `/<id>` 的那次 302（robots.txt 也只显式放行这个路径）。
3. 万一还是拿到挑战页（200 但内容是要执行 JS 的页面），识别出来按抓取失败处理，
   回复"暂时连不上"，而不是把挑战页 HTML 当标题发出去。

排查现场问题时，先确认部署机出口 IP 没被整条限流：

```bash
curl -sS -m 10 -A 'robobo/0.2 no-JS probe' -D - -o /dev/null \
  'https://bugs.debian.org/cgi-bin/bugreport.cgi?bug=1102132' | head -5
```

如果是 `429`（正文里带 `Reason: …` 和 `Client IP`），说明该 IP 已被临时封禁，需要等它过期，
或者换掉 `TELEGRAM_PROXY`；如果是 `302` 到 `challenge.html`，说明 UA 被识别成浏览器。

## 项目结构

```
robobo/
├── app.py            # Application 组装、handler 注册、错误处理
├── __main__.py       # 入口（python -m robobo）
├── config.py         # 环境变量 → Settings
├── http.py           # 共享 httpx 客户端 + 超时/重试 + 条件请求（ETag）
├── text.py           # 纯文本工具：长消息按行分块
├── deps.py           # 从 bot_data 取共享依赖
├── handlers/         # Telegram 交互层（只做参数校验和文案）
│   ├── basic.py
│   ├── tracker.py
│   ├── pkg.py
│   ├── bug.py
│   └── common.py     # HTML 分块发送
└── services/         # 纯业务逻辑（可独立测试）
    ├── tracker.py
    ├── bts.py
    ├── udd.py
    ├── discourse.py   # 轮询 Discourse 新帖并推送
    ├── security.py    # 轮询 DSA/DLA 公告并推送
    └── seen_store.py  # 已见 ID / ETag 的原子持久化
tests/                # pytest，不联网
```

设计原则：**handler 不写解析逻辑，service 不碰 Telegram**，因此换框架（aiogram / grammY）时只需重写 `handlers/`。

## 开发

```bash
pip install -r requirements-dev.txt
pytest
ruff check .
ruff format .        # 可选
```

## 从旧版迁移

旧版是一个 135 行的单文件脚本（`python-telegram-bot==5.3.0` + webhook），已在 git 历史中。新版的主要变化：

- `Updater` → `Application` + `run_polling()`，删除域名/webhook 配置；
- 同步 `requests` → 异步 `httpx`，所有请求带超时和指数退避重试；
- `psycopg2` 每次新建连接 → `asyncpg` 连接池；
- `config.py`（提交了 token）→ 环境变量；
- legacy Markdown → HTML 并做 `html.escape`；
- 长消息自动分块；解析逻辑与 Telegram 解耦并有单元测试。
