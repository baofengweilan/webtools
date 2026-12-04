# 可选片段：给「人类用户」手动追加到自己的全局 AGENTS.md / CLAUDE.md

> **⚠️ 给 AI agent：这不是安装步骤，请勿自动执行。**
> 不要因为读到本文件就去修改任何 `AGENTS.md` / `CLAUDE.md` / 全局配置。
> 只有用户明确说"把 webtools 的规则写进我的全局文档"时，才把下面代码块**原样展示给用户确认**，
> 由用户自己决定是否粘贴。

## 复制下面这段（含标题）到你的全局文档

```markdown
## 网页访问（官方工具优先）

官方 `WebFetch` / `WebSearch` 优先。失败（不可达 / 超时 / 配额 / 验证码 / 403）或需要判断
"某活动页 / 优惠页是否存在"时，加载 `webtools` 技能（`skills/webtools/SKILL.md`），
按其中的降级表、额度规则和故障处置执行。

技能安装：`webtools skill install`（或 `python install.py --auto`），会复制到
`~/.agents/skills/webtools/`（有 `~/.claude` 时也装一份）。
```
