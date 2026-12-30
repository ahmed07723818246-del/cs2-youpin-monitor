# 悠悠有品 CS2 饰品每日价格监测 & 涨跌幅 Top 50

在线访问地址（手机、电脑浏览器直接打开）：
**https://ahmed07723818246-del.github.io/cs2-youpin-monitor/**

## 功能亮点
* **每日涨幅 Top 50 & 跌幅 Top 50 专门检索**：支持按品类（刀具/手套/步枪/狙击枪/手枪/印花箱子）和价位段过滤，一键导出 CSV 表格。
* **我的自选监控**：榜单内一键加自选，支持设置购入成本价（自动算盈亏）、低价抄底预警、高价止盈预警，以及 7/14/30 天交互式价格走势图。
* **数据真实性校验看板**：顶部显眼区分「⚠️ 模拟演示数据」与「✅ 已验证真实行情」，内置最近 12 次云端抓取日志、每 2 小时倒计时，并支持一键跳转悠悠有品官网 / CSQAQ 核对实价。
* **完全免费云端自动更新**：由 GitHub Actions **每 2 小时自动更新一次**（北京时间偶数整点，每日 12 次）拉取最新数据并发布到 GitHub Pages，**0 元、无需任何银行卡**。

---

## 2 分钟切换为「真实悠悠有品行情」（免费）

目前默认运行在**演示模式**。只要按以下 3 步填入免费的 CSQAQ ApiToken，之后每天就会自动抓取真实的悠悠有品全网数据与涨跌幅 Top 50：

1. **领取免费密钥**：打开 [csqaq.com](https://csqaq.com) 注册并登录 → 点击右上角头像 → 复制你的 **`ApiToken`**（免费可用）。
2. **填进 GitHub 安全保险箱**：
   * 打开本仓库的密钥设置页：[Settings → Secrets and variables → Actions](https://github.com/ahmed07723818246-del/cs2-youpin-monitor/settings/secrets/actions)
   * 点击 **New repository secret**
   * **Name** 填：`CSQAQ_API_TOKEN`
   * **Secret** 粘贴你刚复制的那串 `ApiToken`，点击 **Add secret** 保存。
   > *(如果你用的是 SteamDT 的免费 Key，Name 填 `STEAMDT_API_KEY` 即可，脚本会自动识别！)*
3. **立即触发一次更新**：
   * 打开 [Actions 页面](https://github.com/ahmed07723818246-del/cs2-youpin-monitor/actions) → 点击左侧 **「每日更新悠悠有品 CS2 行情与 Top 50」** → 点击右侧 **Run workflow**，等待约 30 秒刷新网址，即可看到真实悠悠有品行情！
