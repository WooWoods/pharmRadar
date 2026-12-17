# PharmRadar 生产上线指南（Cloudflare Pages + 2C2G VPS + Cloudflare R2）

本方案面向 **2 核 2G 内存、小容量硬盘** 的 VPS：
- **前端**：托管于 **Cloudflare Pages**（免费全球 CDN，不在 VPS 上运行 Node.js 构建，节省内存与磁盘）。
- **后端 + 数据库**：**FastAPI（单 Worker）+ SQLite WAL** 部署在 VPS 上，常驻内存低且零外部数据库延迟。
- **异地容灾**：通过 **Litestream**（实时 WAL 增量同步）或 **rclone cron 脚本** 将 SQLite 备份至 **Cloudflare R2**（免费 10 GB 存储，无出口流量费），不在本地保留冗余备份包。

---

## 一、VPS 基础环境与后端部署

### 1. 控制日志与系统资源（防止小硬盘被日志打满）

```bash
sudo mkdir -p /etc/systemd/journald.conf.d
sudo tee /etc/systemd/journald.conf.d/size.conf >/dev/null <<'EOF'
[Journal]
SystemMaxUse=100M
MaxRetentionSec=14day
EOF
sudo systemctl restart systemd-journald
```

> 建议为 2G 内存配置 1–2 GB swap（若云厂商未默认开启），防止大型同步任务偶发峰值 OOM。

### 2. 拉取代码并初始化后端

```bash
sudo useradd --system --create-home --shell /bin/bash pharmradar || true
sudo mkdir -p /opt/pharm_intelligence
sudo chown -R pharmradar:pharmradar /opt/pharm_intelligence

# 切换为 pharmradar 用户部署
sudo -u pharmradar -H bash -lc '
  git clone <YOUR_REPO_URL> /opt/pharm_intelligence
  cd /opt/pharm_intelligence
  git checkout deploy
  cd backend
  uv sync --no-dev
'
```

### 3. 配置后端环境变量 `/opt/pharm_intelligence/backend/.env`

基于 [backend/config/.env.example](../backend/config/.env.example) 创建 `.env`（**不要提交到 Git**）：

```dotenv
ENVIRONMENT=production
DATABASE_URL=sqlite+aiosqlite:///./data/pharm_intelligence.db
LOG_LEVEL=INFO
CORS_ORIGINS=https://pharmradar.pages.dev,https://app.yourdomain.com

# 如需 LLM 抽取/摘要能力，填入对应配置
openai_baseurl=https://api.openai.com/v1
openai_apikey=<YOUR_API_KEY>
model=gpt-4o-mini
```

执行数据库迁移并安装 systemd 服务（配置文件见 [pharmradar-backend.service](../deploy/systemd/pharmradar-backend.service)）：

```bash
sudo -u pharmradar -H bash -lc '
  cd /opt/pharm_intelligence/backend
  uv run alembic upgrade head
'

sudo cp /opt/pharm_intelligence/deploy/systemd/pharmradar-backend.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pharmradar-backend
sudo systemctl status pharmradar-backend
```

本地健康检查：

```bash
curl -fsS http://127.0.0.1:8000/health
```

---

## 二、暴露后端 API（二选一）

### 方案 A（推荐）：Cloudflare Tunnel (`cloudflared`) 零开放端口

无需在 VPS 防火墙放行 80/443，直接把 `https://api.yourdomain.com` 安全穿透到 `http://127.0.0.1:8000`：

1. 在 Cloudflare Zero Trust 控制台创建 Tunnel，获取安装命令与 Token。
2. 在 VPS 上安装并运行 `cloudflared`：
   ```bash
   # 按 Zero Trust 控制台给出的服务安装命令执行，例如：
   sudo cloudflared service install <YOUR_TUNNEL_TOKEN>
   ```
3. 在 Tunnel 的 Public Hostname 中添加路由：
   - Subdomain / Domain: `api.yourdomain.com`
   - Service: `HTTP` → `127.0.0.1:8000`

### 方案 B：Nginx 反向代理

如果不使用 Tunnel，可使用 [pharmradar-api.conf](../deploy/nginx/pharmradar-api.conf)：

```bash
sudo cp /opt/pharm_intelligence/deploy/nginx/pharmradar-api.conf /etc/nginx/sites-available/pharmradar-api
sudo ln -sf /etc/nginx/sites-available/pharmradar-api /etc/nginx/sites-enabled/pharmradar-api
sudo nginx -t && sudo systemctl reload nginx
```

并配合 Cloudflare SSL/TLS（Full / Strict + Certbot）或直接启用 HTTPS。

---

## 三、SQLite 备份到 Cloudflare R2

先在 Cloudflare R2 创建存储桶（例如 `pharmradar-backup`）与具有读写权限的 R2 API Token，记录：
- `Account ID`
- `Access Key ID`
- `Secret Access Key`

### 方案 A（推荐）：Litestream 实时增量同步

1. 安装 `litestream` 到 `/usr/local/bin/litestream`（从官方 Release 下载对应架构二进制）。
2. 配置 `/etc/litestream.yml`（模板见 [litestream.yml.example](../deploy/litestream/litestream.yml.example)）与 `/etc/litestream.env`：
   ```bash
   sudo cp /opt/pharmRadar/deploy/litestream/litestream.yml.example /etc/litestream.yml
   sudo sed -i 's/<CLOUDFLARE_ACCOUNT_ID>/你的AccountID/' /etc/litestream.yml

   sudo tee /etc/litestream.env >/dev/null <<'EOF'
   LITESTREAM_ACCESS_KEY_ID=<YOUR_R2_ACCESS_KEY_ID>
   LITESTREAM_SECRET_ACCESS_KEY=<YOUR_R2_SECRET_ACCESS_KEY>
   EOF
   sudo chmod 600 /etc/litestream.env
   ```
3. 启动服务（见 [litestream.service](../deploy/systemd/litestream.service)）：
   ```bash
   sudo cp /opt/pharmRadar/deploy/systemd/litestream.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now litestream
   ```
4. **灾难恢复演练命令**（先停后端，恢复后重启）：
   ```bash
   sudo systemctl stop pharmradar-backend
   set -a && source /etc/litestream.env && set +a
   litestream restore -config /etc/litestream.yml -o /opt/pharmRadar/backend/data/pharm_intelligence.db.restored /opt/pharmRadar/backend/data/pharm_intelligence.db
   mv /opt/pharmRadar/backend/data/pharm_intelligence.db.restored /opt/pharmRadar/backend/data/pharm_intelligence.db
   sudo systemctl start pharmradar-backend
   ```

### 方案 B（极简备选）：Cron 定时压缩上传到 R2

如果不使用 Litestream，可用 `rclone` 配置名为 `r2` 的 S3 Remote，并定期运行 [backup-sqlite-r2.sh](../deploy/scripts/backup-sqlite-r2.sh)：

```bash
sudo chmod +x /opt/pharm_intelligence/deploy/scripts/backup-sqlite-r2.sh
# 每日凌晨 03:30 备份（脚本会在上传完成后自动清理本地临时压缩包）
(crontab -u pharmradar -l 2>/dev/null; echo "30 3 * * * /opt/pharm_intelligence/deploy/scripts/backup-sqlite-r2.sh >> /tmp/pharmradar-backup.log 2>&1") | crontab -u pharmradar -
```

---

## 四、前端部署到 Cloudflare Pages（Direct Upload，不依赖 GitHub）

> 本方案**不连接 GitHub 仓库**（后续下线或私有化 GitHub 公共仓库均不影响前端运行与发版）：在本地开发机完成 `npm run build` 后，将静态产物 `frontend/dist` 直接上传至 Cloudflare Pages（不在 2C2G VPS 上执行 Node.js 构建）。

### 1. 在本地构建静态产物

1. 在 `frontend/.env.production.local`（已被 `.gitignore` 忽略，不会提交到 Git）中写入生产 API 地址（注意不要带结尾 `/`；本地开发留空，参见 [frontend/.env.example](../frontend/.env.example)）：
   ```dotenv
   VITE_API_BASE_URL=https://api.yourdomain.com
   ```
2. 在本地 `frontend/` 目录安装依赖并构建：

   **PowerShell（Windows）：**
   ```powershell
   cd frontend
   npm ci
   npm run build
   ```

   **Bash（macOS / Linux）：**
   ```bash
   cd frontend
   npm ci
   VITE_API_BASE_URL=https://api.yourdomain.com npm run build
   ```

   构建产物输出到 `frontend/dist/`；SPA 路由回退规则由 [frontend/public/_redirects](../frontend/public/_redirects) 自动复制到 `dist/_redirects`，确保直接刷新 `/drugs`、`/trials` 等子路由返回 `index.html`。

### 2. 上传 `dist/` 到 Cloudflare Pages（二选一）

#### 方式 A（推荐）：Wrangler CLI 一键部署
在本地 `frontend/` 目录执行：

```bash
# 首次部署：登录 Cloudflare 并创建 Pages 项目（仅需执行一次）
npx wrangler login
npx wrangler pages project create pharmradar --production-branch main

# 构建并上传 dist/（后续每次前端发版只需重新 build + 执行这一句）
npx wrangler pages deploy dist --project-name pharmradar
wrangler pages deploy dist --project-name pharmradar --branch main
```

#### 方式 B：Cloudflare Dashboard 网页端直接上传
1. 打开 Cloudflare Dashboard → **Workers & Pages** → **Create** → **Pages** → 选择 **Upload assets（Direct Upload）**。
2. 输入项目名（如 `pharmradar`）后，直接将本地 `frontend/dist` 文件夹拖入上传区域完成部署。
3. 后续更新前端时，在项目详情页点击 **Create new deployment** 重新上传新的 `frontend/dist` 即可。

### 3. 绑定自定义域名并同步后端 CORS

1. 在 Pages 项目的 **Custom domains** 中绑定自定义域名（例如 `yourdomain.com`、`www.yourdomain.com`）。
2. 确认 VPS 上 `/opt/pharm_intelligence/backend/.env` 中的 `CORS_ORIGINS` 已包含实际前端访问域名（自定义域名及/或 `*.pages.dev` 域名），修改后重启后端：
   ```bash
   sudo systemctl restart pharmradar-backend
   ```

---

## 五、上线验收清单

1. **后端健康检查**：`curl -fsS https://api.yourdomain.com/health` 返回 `{"status":"ok","database":"ok","environment":"production"}`。
2. **CORS 预检验证**：
   ```bash
   curl -i -X OPTIONS https://api.yourdomain.com/api/v1/drugs \
     -H "Origin: https://pharmradar.pages.dev" \
     -H "Access-Control-Request-Method: GET"
   ```
   确认响应头包含 `Access-Control-Allow-Origin: https://pharmradar.pages.dev`。
3. **前端页面与导出下载**：打开 Pages 域名，确认首页、`/drugs`、`/trials` 直接访问与刷新无 404，点击「下载情报周报」「导出档案」正常指向 `https://api.yourdomain.com/api/v1/...`。
4. **R2 备份确认**：在 Cloudflare R2 桶 `pharmradar-backup` 中看到 `sqlite/pharm_intelligence.db`（Litestream）或快照文件，并确认 VPS 磁盘余量充足（`df -h`）。

---

## 六、EC2 同源全栈 + GitHub Actions CI/CD 自动化部署

> 适用于生产环境统一部署在同一台 EC2（`/opt/pharmRadar`）的场景：Nginx 托管前端静态产物并反代 `/api/` 与 `/health` 到本机 `127.0.0.1:8000`，由 GitHub Actions 在云端 Runner 完成测试与前端编译后通过 SSH `rsync` 发布，避免 2C2G 机器运行 `vite build` 引发 OOM。

### 1. 目录结构与 Nginx 同源配置

- 生产目录：`/opt/pharmRadar`
  - 前端产物：`/opt/pharmRadar/frontend/dist`
  - 后端服务：`/opt/pharmRadar/backend`（`.env`、`.venv`、`data/*.db*` 均保留在 EC2 本机，CI 仅白名单同步代码与迁移脚本）
- Nginx 配置模板：[pharmradar-all-in-one.conf](../deploy/nginx/pharmradar-all-in-one.conf)
- Systemd 服务模板：[pharmradar-backend.service](../deploy/systemd/pharmradar-backend.service)
- 自动化工作流：[.github/workflows/ci-cd.yml](../.github/workflows/ci-cd.yml)（触发分支：`deploy`）
- 后端部署脚本：[deploy-backend.sh](../deploy/scripts/deploy-backend.sh)

### 2. EC2 一次性初始化

1. **生成专用 Deploy SSH 密钥**（建议在 EC2 或本机生成专用于 CI 的 Ed25519 密钥对，将公钥追加到 `pharmradar` 用户的 `authorized_keys`）：
   ```bash
   ssh-keygen -t ed25519 -C "github-actions-pharmradar" -f ~/.ssh/pharmradar_deploy -N ""
   sudo install -d -m 700 -o pharmradar -g pharmradar /home/pharmradar/.ssh
   sudo tee -a /home/pharmradar/.ssh/authorized_keys < ~/.ssh/pharmradar_deploy.pub >/dev/null
   sudo chown pharmradar:pharmradar /home/pharmradar/.ssh/authorized_keys
   sudo chmod 600 /home/pharmradar/.ssh/authorized_keys
   ```
2. **配置最小权限 `sudoers`**（允许 `pharmradar` 无密码重启/查看后端服务；Ubuntu 22.04/24.04 下 `/bin` 为 `/usr/bin` 软链，建议同时兼容 `/usr/bin/systemctl` 与 `/bin/systemctl`）：
   ```bash
   echo 'pharmradar ALL=(root) NOPASSWD: /usr/bin/systemctl restart pharmradar-backend, /usr/bin/systemctl status pharmradar-backend, /bin/systemctl restart pharmradar-backend, /bin/systemctl status pharmradar-backend' | sudo tee /etc/sudoers.d/pharmradar-deploy >/dev/null
   sudo chmod 440 /etc/sudoers.d/pharmradar-deploy
   sudo visudo -cf /etc/sudoers.d/pharmradar-deploy
   ```
3. **确认目录归属**：
   ```bash
   sudo chown -R pharmradar:pharmradar /opt/pharmRadar
   ```

### 3. GitHub 仓库 Secrets 与 Variables 配置

在 GitHub 仓库 **Settings → Secrets and variables → Actions** 中添加：

- **Repository secrets**：
  - `EC2_HOST`：EC2 公网 IP（如 `32.237.76.52`）
  - `EC2_USER`：`pharmradar`
  - `EC2_SSH_KEY`：`~/.ssh/pharmradar_deploy` 私钥全文
  - `EC2_SSH_PORT`：`22`（可选，默认 `22`）
- **Repository variables**：
  - `VITE_GA_MEASUREMENT_ID`：Google Analytics Measurement ID（如 `G-NY87NWNRCX`）

### 4. 每日自动增量扫描（systemd timer）

使用 [pharmradar-sync-daily.service](../deploy/systemd/pharmradar-sync-daily.service) 和 [pharmradar-sync-daily.timer](../deploy/systemd/pharmradar-sync-daily.timer)，每天凌晨 **04:00 北京时间（20:00 UTC）** 自动执行一次 `python -m src.cli sync daily`（限制单次内存上限 `768M` 与低 I/O 优先级，避免影响线上 API）：

```bash
sudo cp /opt/pharmRadar/deploy/systemd/pharmradar-sync-daily.service /etc/systemd/system/
sudo cp /opt/pharmRadar/deploy/systemd/pharmradar-sync-daily.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pharmradar-sync-daily.timer

# 查看下次触发时间
systemctl list-timers pharmradar-sync-daily.timer

# 如需立即手动触发一次并查看日志
sudo systemctl start pharmradar-sync-daily.service
sudo journalctl -u pharmradar-sync-daily -n 50 --no-pager
```
