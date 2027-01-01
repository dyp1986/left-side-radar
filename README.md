# 左侧观察 · 拉升前信号雷达

一个“**A 股左侧信号筛选器 + 微信小程序观察清单**”的完整小项目。
它复刻了海量数据（603138.SH）、天奥电子（002935.SZ）在 2026 年 12 月底垂直拉升前的共同特征，并可在拉升前 3~4 个交易日给出左侧评分。

---

## 先用起来（30 秒）

**记住一个入口：在手机浏览器打开 `http://<电脑IP>:8000`。**
前提：电脑上运行 `python3 server.py` 并保持不关，手机和电脑连同一个 Wi-Fi。

| 我想做的事 | 打开哪里 | 点上做什么 |
|---|---|---|
| 看今天筛出了什么 | 手机浏览器 → `http://<电脑IP>:8000` | 顶部“今日候选”标签，显示当天全市场筛出的 TOP3 |
| 跟踪我自己选的票 | 卡片右下角 **+ 加入观察** | 加入后回到“我的观察”标签，每次打开页面会自动刷到最新 |
| 不启动服务，只看一份当天结果 | 直接双击 `web_left_side_single.html`（或 `web/index.html`） | 能看，但**不会自动刷新**，只显示生成时刻的数据 |
| 每天自动筛 | 把仓库推到 GitHub 并开启 Actions | 每个交易日 15:35 自动跑一次，结果自动提交回仓库 |

首次使用前在电脑上装一次依赖：`pip install flask requests`。
如果 `server.py` 报了 `ModuleNotFoundError: flask`，就是漏了这一步。

---

## 目录结构

```
left_side_radar/
├── screener.py                  # 左侧信号筛选脚本（核心逻辑）
├── data/                        # 输入/输出数据
├── miniprogram/                 # 微信小程序源码
│   ├── app.js / app.json / app.wxss
│   ├── pages/index/             # 左侧观察列表页
│   └── utils/
│       ├── dataService.js       # 读取本地数据/接口/兜底
│       └── mockData.js          # 演示数据（结构与 result.json 一致）
├── project.config.json          # 微信开发者工具项目配置
├── web/                         # 手机网页（PWA）
├── web_left_side_single.html    # 单文件版网页（无服务时的退路）
├── server.py                    # 本地服务 + 观察池自动刷新
└── README.md
```

---

## 一、左侧信号评分规则（满分 100）

| 信号 | 权重 | 判定要点 |
|---|---|---|
| 缩量整理 / 地量横盘 | 20 | 5 日均量/20 日均量 ≤ 0.85；5 日均量/20 日峰量 ≤ 0.7；近 5 日振幅 ≤ 4.5% |
| 均线粘合 / 均价线走平 | 15 | MA5/10/20 离散度 ≤ 1.5%；MA25 斜率走平 |
| 股价贴近均价线 / 重心上移 | 15 | 收盘价贴近 MA5（-2%~+3%）；MA5 ≥ MA20 |
| 平台整理 / 接近阶段新高 | 15 | 平台天数 ≥ 5；靠近 20/60 日高点；连涨 1~4 天 |
| 短中期均线多头排列 | 10 | MA5 ≥ MA10 ≥ MA20，且收盘 ≥ MA20 |
| 主力资金持续净流入 | 10 | 近 6 日净流入天数 × 2 |
| 板块题材处于风口 | 15 | 板块强度 ≥ 65；人气值 ≥ 3000 |

**评级：** A ≥ 75 且通过 ≥ 4 项；B ≥ 60；C ≥ 45；D < 45。

**拉升前 3~4 天回溯：** 程序会自动检测最近 10 个交易日中单日涨幅 ≥ 5% 的“拉升日”，再回退到拉升前 3~4 天，计算当时的左侧评分。如果当时评分较高，会标记为 `pre_breakout`，并写明 `days_before_breakout`（距离拉升还有几天）。

---

## 二、运行筛选器

```bash
# 1) 用内置演示数据跑一遍，生成 result.json
python3 screener.py --demo --output data/result.json

# 2) 用你自己的数据跑
python3 screener.py --input data/stocks.json --output data/result.json

# 可选：指定截止日期 / 最低分数
python3 screener.py --input data/stocks.json --as-of 2026-12-28 --min-score 60
```

输入 JSON 格式见 `screener.py` 顶部注释，最少需要 40~60 根日 K。

---

## 三、在小程序中查看结果

### 方式 A：直接用演示数据（最快）
1. 打开微信开发者工具，导入本项目根目录（`project.config.json` 所在目录）。
2. 填写你自己的小程序 AppID（或选择“测试号”）。
3. 编译，即可看到 3 只示例股票的左侧信号卡片。

### 方式 B：替换为真实筛选结果
1. 运行筛选器生成 `data/result.json`。
2. 将内容复制为 `miniprogram/utils/result.js`，写成 `module.exports = { ... };` 形式（在 result.json 外面套一层导出）。
3. 重新编译，`dataService.js` 会优先读取它。

`miniprogram/utils/result.js` 示例：

```js
module.exports = { /* result.json 的全部内容 */ };
```

### 方式 C：接后端接口
把筛选器包成 HTTP 服务（返回 JSON），修改 `miniprogram/utils/dataService.js` 里的 `url`，并注意小程序后台配置合法域名。

---

## 四、“我的观察”功能

- 点击卡片上的 **加入观察 / 已观察** 按钮，即可把该股票加入本机观察清单（`wx.setStorageSync` 持久化）。
- 顶部筛选切换到 **我的观察**，只展示你关注的股票。
- 撤回方式：再次点击按钮。

---

## 五、接入真实数据

### 一键自动补（推荐）
```bash
# 单只
python3 fetch_data.py --codes 603138
# 两只
python3 fetch_data.py --codes 603138,002935
# 自己的观察池（JSON：[{code,name,sector?}, ...]）
python3 fetch_data.py --watchlist my_watchlist.json
```
- ① 日K线：腾讯行情免费接口，默认 240 根前复权
- ② 主力资金流：新浪个股资金流接口，统计近 6 日 `r0_net > 0` 的天数
- ③ 板块强度 / 人气：自选池 ≥ 5 只时按近 20 日涨幅百分位排名；不足 5 只时统一给 60 分（避免 0/100 误判）

每次运行会自动覆盖 `data/result.json` 与小程序 `miniprogram/utils/result.js`。

### 手工方式
1. **日线数据**：可用 akshare / tushare / 券商 QMT / 聚宽等拉取，至少 60 根日 K。
2. **资金流**：用大单净流入或主力净流入统计近 6 日净流入天数，写入 `capital_net_inflow_days`。
3. **板块强度**：可用所属概念最近 3 日涨幅分位数映射到 0~100，写入 `sector_strength`。
4. **人气值**：东财股吧/雪球热度或自定义关注度，写入 `popularity`。

### 每天收盘后跑一次

```bash
# 默认：全市场快筛前 90 只，产出 TOP3 候选，同时刷新观察池
python3 daily_scan.py --prefilter 90 --top 3
```

### 两阶段扫描（15:35 之前 vs 15:35 之后）

```bash
# 默认：按当前北京时间自动选阶段（<15:35 只更新观察池；≥15:35 做全市场筛选）
python3 daily_scan.py --stage auto

# 第一阶段：只更新已加入观察的股票（15:35 前跑）
python3 daily_scan.py --stage watch

# 第二阶段：全市场 5000 只筛选 TOP3（15:35 后跑）
python3 daily_scan.py --stage scan

# 强制再做一次全市场筛选（忽略“今天已筛选过”的记录，一般不用）
python3 daily_scan.py --stage scan --force-scan
```

行为说明：
- **15:35 之前**：只读取 `data/watchlist.json`，刷新观察池里每只票的日K/资金流/评分，写入 `watch` 字段；`today` 保持为空。
- **15:35**：拉取全 A 股约 5000 只，快筛 → 精细评分，产出当天最有价值的 `--top` 只（默认 3 只）写入 `today`；已经在观察池的股票直接略过，同时刷新观察池。
- **每天 24 小时内只做一次全市场筛选**：`daily_scan.py` 会在 `data/scan_state.json` 记录当天是否已筛选。无论 `--stage auto/scan`，当天第二次运行都会**跳过 5000 只全市场筛选**，只更新观察池，并**保留当天已筛出的 TOP 候选**。

GitHub Actions 定时任务：
- 北京时间 **15:35**（07:35 UTC）每个交易日自动执行 `--stage auto` → 触发唯一一次全市场筛选。
- 当天其它任何时间运行（或被触发）都会进入“只更新观察池”模式，不会重复筛选。

### 如果当天没有筛出候选

在弱势或震荡市里，全市场快筛后的精细评分可能**没有任何一只股票达到阈值**（默认 `--min-score 45`）。脚本会：
- 保留 `today: []`（**不会把旧候选塞进来**）
- 照常刷新 `data/watchlist.json` 中的观察池到 `watch`
- 页面会显示：**“今天没有筛出符合条件的候选股票 · 已继续更新你的观察池”**，并自动切到“我的观察”标签

结果结构新增字段 `today_empty` 和 `stage`：

```json
{
  "generated_at": "2027-01-01 17:10:00",
  "as_of": "2026-12-31",
  "stage": "scan",
  "today_empty": true,
  "today": [],
  "watch": [{"code":"000969.SZ", "name":"安泰科技", "score":78, "grade":"A", ...}]
}
```

### 定时执行（可选）

仓库里已带 `.github/workflows/daily.yml`：每个交易日在 **15:20** 与 **15:35**（北京时间）各自动跑一次并提交结果。
放到 GitHub 仓库后，把 Pages 指向仓库根目录/`web` 目录，手机打开链接即可每天看到最新内容。

---

## 六、提速说明（已内置）

脚本里做了三件事，不需要任何配置：

| 优化 | 效果（实测） |
|---|---|
| **磁盘缓存** `data/_cache/` | 非交易时段（15:05 之后 / 周末 / 盘前 9:15 之前）拉到的日K+资金流会缓存；同一天再打开页面/再跑脚本直接命中，单只从 ~1s 降到 **<1ms**。盘中（9:15–15:05）不写也不读缓存，保证数据是实时的。 |
| **并发拉取** | 观察池刷新从串行改为并发（最多 8 路）；全市场列表从 8 路提到 12 路；精细评分默认并发 `--workers 12` |
| **强制重拉** | 想绕过缓存：命令行加 `--force-fetch`；接口传 `{"force": true}`；`GET /api/refresh?force=1` |

边界说明：
- 缓存在**同一天内**有效；跨天（第二天开盘后）自动失效，因为盘中不读缓存、盘后重新拉的数据覆盖旧文件。
- 缓存按 `代码 + K线根数 + flow_days` 存档，`flow_days` 变了会重新拉，不会拿到错的资金流天数。
- 想清干净就删掉 `data/_cache/`，不影响其他功能。

---

## 七、常见问题（按现象查）

### 1. 手机打不开 `http://<电脑IP>:8000`
三个条件缺一不可：① 电脑上 `python3 server.py` 还开着（关掉终端就会停）；② 手机和电脑连的是同一个 Wi-Fi，不是手机流量；③ 用的是电脑的**局域网 IP**，不是 `127.0.0.1`。
查自己电脑 IP：Windows 运行 `ipconfig` 看“IPv4 地址”；macOS/Linux 运行 `ifconfig | grep inet`。

### 2. 打开能看到列表，但“我的观察”不更新
页面上的自动刷新依赖 `server.py`。如果你打开的是本地文件（`file://`）或 GitHub Pages 的静态页面，页面**没有后端可调**，只会显示生成时刻的数据。
- 想自动刷新 → 走 `server.py` 这条。
- 只在手机看 → GitHub Pages + 每天定时任务也可以，只是要等第二天才有新数据。

### 3. 点了“+ 加入观察”，刷新后又没了
观察名单存在两处：浏览器 `localStorage` 和 `data/watchlist.json`。
- 用 `server.py` 提供页面时，点按钮会同时写回 `data/watchlist.json`。
- 用本地文件 / GitHub Pages 打开时写不回电脑，需要点页面右下角“导出观察名单 JSON”，把它放到 `data/watchlist.json`。
- 换浏览器或清缓存会丢 `localStorage`，但 `data/watchlist.json` 还在。

### 4. 今天没有候选股票
弱势或震荡市里全市场可能一只都达不到阈值（默认最低分 45）。页面会提示“今天没有筛出符合条件的候选股票”，并自动切到“我的观察”。这不是故障，`today` 就是空的，观察池照常更新。

### 5. 数据没变 / 还停在昨天
- 每天的全市场筛选**只在 15:35 后做一次**，当天第二次运行不会重筛，只更新观察池。
- 看页面顶部“数据日期”（`as_of`）是不是 2026-12-31 这种最后一个交易日。
- 手动触发一次：`python3 daily_scan.py --stage scan`。想强制重筛加 `--force-scan`。

### 6. 页面显示“我的观察 0”，但 data/watchlist.json 里有票
正常现象。页面顶部“我的观察”统计的是当前浏览器的 `localStorage`（你在这个手机上点过“加入观察”的票）。浏览器清缓存、换手机/换浏览器都会显示为 0，但 `data/watchlist.json` 里的名单不会丢。你只要在新设备上重新点一次“+ 加入观察”，或者导入 JSON，就会恢复。

### 7. 小程序里显示的是演示数据
小程序读取 `miniprogram/utils/result.js`（由 `daily_scan.py` 生成）。如果它没被更新，或小程序在“测试号”下跑，看到的可能是 `mockData.js`。先在电脑上跑一次 `daily_scan.py`，确认 `miniprogram/utils/result.js` 里的 `generated_at` 是今天。

### 8. 端口 8000 被占用
`RADAR_PORT=8001 python3 server.py`，然后手机改用 `http://<电脑IP>:8001`。

### 9. Android 手机 / iPhone 布局错乱
页面用了 `env(safe-area-inset-*)`，必须 `<meta name="viewport" ... viewport-fit=cover>` 生效。若在微信内置浏览器打开有奇怪灰条，请用系统浏览器（Safari / Chrome）打开，效果更稳。

### 10. 改完代码没生效
`server.py` 默认 `debug=False` 且不自动重载，改完要手动重启（Ctrl+C 再运行）。

---

## 八、风险提示

> 程序只做形态统计学筛选，不构成投资建议。左侧信号是概率，不是确定性。实盘务必结合大盘环境、板块持续性与仓位管理，并设好止损。

### 打开网页自动刷新观察池（本地服务）

静态页面只能显示生成时刻的数据，要让“已加入观察”的股票每次打开网页都自动更新到最新，需要启动本地服务：

```bash
python3 server.py
```

然后：
- 电脑浏览器打开 `http://127.0.0.1:8000`
- 手机同一 Wi-Fi 下打开 `http://<电脑IP>:8000`

效果：
- 每次打开/刷新页面，会自动 POST `/api/refresh` 刷新观察池里的每只股票（只拉它们的日K/资金流，不做全市场 5000 只筛选）。
- 页面内嵌数据 + 本地 localStorage 观察名单会同步更新。
- 点 `+ 加入观察 / 已观察` 会自动把名单写回 `data/watchlist.json`，让本地服务下次刷新时刷得到。

服务接口：

| 接口 | 说明 |
|---|---|
| `GET /api/result` | 当前结果（today + watch） |
| `GET /api/watchlist` | 当前观察名单 |
| `POST /api/watchlist` | 保存观察名单（与本机 localStorage 同步） |
| `POST /api/refresh` | 立即刷新观察池最新数据 |

不想启动服务？页面会回退到内嵌数据，只是不会自动刷新观察池。
