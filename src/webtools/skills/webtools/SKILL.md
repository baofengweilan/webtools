---
name: webtools
description: 网页访问兜底工具链（官方 WebFetch / WebSearch 失败时使用）：多源搜索、分层抓取、站点侦察（找 noindex / 未公开的活动页、优惠页、领取页）、模组站内搜索，含额度、代理与故障处置规则。
---

# webtools — 网页访问兜底

**定位：兜底层。** 先让官方 `WebFetch` / `WebSearch` 工作；它们失败（境外站点不可达、配额耗尽、超时、被判定机器人、403 / JS 壳 / SSL 错误）后才启用本技能。

所有能力三种入口，任选其一：

- **MCP 服务器**：`python -m webtools.mcp_server`（工具 `web_search` / `web_research` / `web_fetch` / `web_recon` / `channel_status` / `quota_status`）
- **CLI**：`webtools ...` 或 `python -m webtools.cli ...`
- **Python API**：`from webtools import search, fetch, research, recon`

## 决策表

| 失败类型 | 兜底命令 |
|---|---|
| 境外搜索引擎 / 网站不可达 | `webtools search "查询词" --limit 5`（全部免费渠道：github / reddit 免费无需 key；tavily / firecrawl 各 1000/月，**两者顺序用额度、绝不并行**——默认先 tavily，耗尽（402/432/insufficient credit）自动切 firecrawl，每月初重置，`webtools status` 查看账本；1–3 秒，跨源互证自动排序。**禁止加入按次计费的纯收费 API**） |
| 网页抓取失败（403 / JS 壳 / SSL 错误） | `webtools fetch "<url>"`（三级自动降级：curl_cffi → Camoufox → Firecrawl） |
| 被站点判定为机器人（验证码 / challenge） | `webtools fetch "<url>" --browser`（Camoufox 真浏览器，45–90 秒/页） |
| 官网 / 搜索都查不到某活动页、优惠页、领取页（怀疑 noindex 或没进 sitemap） | `webtools recon "<域名>"`（sitemap 递归 + 路由抽取 + 路径枚举 + raw HTML head，标出 noindex；直连被重置加 `--relay`，1 credit/页） |
| 想借用本机浏览器的登录态直接搜 | `python -m webtools.cookie_search --cookies <导出文件> --engine bing "查询词"` |
| 模组站内搜索（Nexus / mod.io / GitHub） | `webtools search "查询词" --sites nexus:skyrimspecialedition,modio:valheim,github` |
| 需要和页面交互（点击 / 输入 / 翻页） | `webtools visit "<url>" --wait 8 --act click --text "登录"` |

## 核心规则

- **索引里没有 ≠ 不存在**：sitemap 和搜索引擎只覆盖站点愿意公开的部分，活动页常是 `noindex` 或不进 sitemap（实例：agentrun.ai/credits，2026-12-02）。判断"某活动 / 页面是否存在"必须先跑 `webtools recon`；只有 `interesting` 为空 **且** `blocked` 为空，才可以说"公开渠道没有"，否则只能说"没搜到"。一手源优先级：官方社媒 / 创始人账号 > 官网页面 > 搜索引擎。
- 脚本失败时如实报告，不要编造内容；`network:unreachable` 类失败不要重试。
- 搜索 API key：`~/.webtools/keys/{tavily,firecrawl,nexus}.key` 或环境变量；全部可选，缺 key 的渠道自动跳过。
- 不设远程 MCP：Tavily 远程 MCP 与本地渠道引擎 / 额度相同，速度打平、能力更弱（单渠道），白白多一层重启依赖和代理证书风险。
- 代理：自动识别系统代理（含 Watt Toolkit 这类 MITM，CA 在 Windows 证书库；curl_cffi 走它需 `verify=False`，脚本内部已处理）。规则：**加速域名（github / githubusercontent / nexusmods / mod.io）代理优先**，其余域名直连优先、代理兜底。
- 加速域名**禁止**走 tavily / firecrawl 中转（用户规则）。抓取路由：GitHub → GitHub API/raw 走代理（raw.githubusercontent 直连会被 reset）；Nexus → Camoufox 浏览器（Cloudflare 人机验证约 18–30 秒自动过，纯 HTTP 客户端一律 403）；mod.io → 若 Watt 上游 502 则任何路径都不通，如实报告失败。
- 模组站内搜索（不走 tavily / firecrawl）：nexus 用浏览器打开 `/games/{游戏}/mods?title=<词>` 并读卡片；mod.io 用 `/g/{游戏}?q=<词>`（网络通时可用）；github 走官方搜索 API（免费）。
- Reddit：reddit.com 本体国内不可达（Watt 也不加速）。渠道走 arctic-shift 存档 API（`arctic-shift.photon-reddit.com`），**默认参与每次搜索**（用户要求）：走 Watt 代理优先，服务随机 422 / timeout，代码每子版块重试 2 次并接受部分结果；`sort` 只认 asc / desc。平均把单次搜索拉长到 10–15 秒，属预期代价。
- GitHub 仓库走 GitHub API（token 在 `~/.git-credentials`，格式 `https://<user>:<token>@github.com`）。
- 官方文档站（learn.microsoft.com 等）用 tier0 直抓即可，不需要浏览器。
- 模组站页面抓取：`webtools fetch "<url>"` 自动处理。Nexus 已配个人 API key 时约 1.6 秒取元数据 + 描述；无 key 或 API 失败时退回 Camoufox 过 CF（约 15 秒）。Nexus v1 API 没有搜索端点（`/mods/search` 会被当作 mod id 解析），站内搜索走浏览器。

## 常用命令

```bash
webtools search "查询词" --limit 5
webtools search "skyui" --sites nexus:skyrimspecialedition
webtools status
webtools fetch "<url>"
webtools fetch "<url>" --browser
webtools research "问题" --top 4
webtools recon "<域名>"
webtools recon "<域名>" --relay --max 10
webtools visit "<url>" --act click --text "登录"
webtools doctor --json
```

等价模块形式：`python -m webtools.cli search ...`。中文输出统一用 UTF-8 模板（Windows / pwsh）：

```powershell
pwsh -NoProfile -Command "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Set-Location <项目目录>; webtools search '查询词' --limit 5"
```

## 故障处置

| 现象 | 处置 |
|---|---|
| `search` 返回结果但某渠道在 `provider_errors` | 正常降级：用返回的结果，报告时说明哪个渠道失败 |
| 所有渠道都空 + 网络错误 | 先 `webtools status` 看账本，再单独试剩余渠道；仍失败就如实报告 |
| `fetch` 返回 `blocked=challenge` | `--browser` 重试一次；仍失败 → 报告"被站点人机验证拦截" |
| `fetch` 返回 `blocked=all-tiers-failed` | 换来源（搜索缓存 / GitHub 镜像 / 官方文档站），不要对同一 URL 反复重试 |
| Nexus 抓取慢（15 秒+） | 正常：无 key 时走浏览器过 CF；配好 `nexus.key` 后走 API 约 1.6 秒 |
| mod.io 返回 502 / 空 | Watt 上游故障，当前不可用，如实报告 |
| reddit 渠道报错 / 超时 | 已知不稳定，接受部分结果，不要因此判定整体失败 |
| 中文乱码 | 用上面的 UTF-8 模板，或 `chcp 65001` |

## 环境事实（省得每次重查）

- Camoufox：`pip install -e ".[browser]"` 后 `python -m camoufox fetch` 下载二进制。服务端口 9377（`camofox_server.py`），`webtools fetch --browser` / `webtools visit` 会按需自动拉起（pythonw 常驻）。
- 全套手册与文件清单：仓库 `README.md`。

**底线**：任何渠道失败都必须如实转述错误；不得编造搜索结果、不得把 snippet 当原文引用、不得声称"已核实"而没有实际抓取。
