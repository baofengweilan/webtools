# 可选：把以下片段追加到你的全局 AGENTS.md / CLAUDE.md

## 网页访问（官方工具优先）

官方 `WebFetch` / `WebSearch` 优先。失败（不可达 / 超时 / 配额 / 验证码 / 403）或需要判断
"某活动页 / 优惠页是否存在"时，**加载 `webtools` 技能**（`skills/webtools/SKILL.md`），
按其中的降级表、额度规则和故障处置执行。

> 技能安装：`webtools skill install`（或 `python install.py --auto --with-skill`），
> 会复制到 `~/.agents/skills/webtools/`（有 `~/.claude` 时也装一份）。
