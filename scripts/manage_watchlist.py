#!/usr/bin/env python3
"""
云端自选关注管理脚本（由 GitHub Issue 触发，或手动命令行运行）

用法：
  python scripts/manage_watchlist.py "watch:AK-47 | 二西莫夫 (久经沙场)"
  python scripts/manage_watchlist.py "watch:7310"
  python scripts/manage_watchlist.py "unwatch:7310"

功能：
1. 自动将当前云端运行 IP 绑定到 CSQAQ 白名单
2. 如果是中文/英文关键词，自动调用 CSQAQ /api/v1/search/suggest 在全网 20,000+ 饰品中精准检索 ID
3. 立即调用 /api/v1/info/good 获取该饰品的真实悠悠有品实时底价
4. 自动写入 data/watchlist.json 并同步刷新 data/latest.json 的 cloudWatchlist，
   之后每 2 小时定时任务会自动持续追踪这件饰品，并在所有设备上同步显示！
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "scripts"))

import fetch_daily_top50 as core  # noqa: E402

REPLY_FILE = Path("/tmp/watchlist_reply.md")


def save_watchlist_config(cfg: list[dict]) -> None:
    core.WATCHLIST_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def search_csqaq_suggest(headers: dict[str, str], query: str) -> list[dict]:
    time.sleep(1.1)
    url = f"https://api.csqaq.com/api/v1/search/suggest?text={urllib.parse.quote(query)}"
    _, raw_text = core.http_get_json(url, headers=headers, timeout=20)
    payload = json.loads(raw_text)
    data = payload.get("data") or []
    return data if isinstance(data, list) else []


def write_reply(text: str) -> None:
    REPLY_FILE.write_text(text, encoding="utf-8")
    print(text)


def main() -> None:
    if len(sys.argv) < 2:
        write_reply("缺少指令参数，例如：`watch:蝴蝶刀 | 渐变之色 (崭新出厂)` 或 `unwatch:7310`")
        sys.exit(1)

    raw_cmd = sys.argv[1].strip()
    lower = raw_cmd.lower()
    if lower.startswith("watch:"):
        action = "watch"
        target = raw_cmd[6:].strip()
    elif lower.startswith("unwatch:"):
        action = "unwatch"
        target = raw_cmd[8:].strip()
    else:
        write_reply(f"未识别的指令：`{raw_cmd}`，标题请以 `watch:` 或 `unwatch:` 开头。")
        sys.exit(0)

    if not target:
        write_reply("饰品名称或 ID 不能为空。")
        sys.exit(1)

    cfg = core.load_watchlist_config()
    latest = core.load_existing_data()
    cloud_watch = list(latest.get("cloudWatchlist") or [])

    if action == "unwatch":
        cid = target.replace("csqaq_", "").strip()
        before = len(cfg)
        cfg = [x for x in cfg if str(x.get("csqaqId")) != cid and x.get("name") != target]
        cloud_watch = [x for x in cloud_watch if str(x.get("csqaqId")) != cid and x.get("name") != target]
        save_watchlist_config(cfg)
        if latest:
            latest["cloudWatchlist"] = cloud_watch
            core.LATEST_FILE.write_text(json.dumps(latest, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        if len(cfg) < before:
            write_reply(f"✅ 已取消云端追踪 `{target}`，约 30 秒后网页刷新即可生效。")
        else:
            write_reply(f"未在云端自选列表中找到 `{target}`（可能已经移除）。")
        return

    # action == "watch"
    token = os.getenv("CSQAQ_API_TOKEN", "").strip()
    if not token:
        write_reply("❌ 仓库未配置 `CSQAQ_API_TOKEN`，无法在云端检索全库饰品。")
        sys.exit(1)

    headers = {"ApiToken": token, "Content-Type": "application/json"}
    try:
        core.http_post_json("https://api.csqaq.com/api/v1/sys/bind_local_ip", headers=headers, payload={}, timeout=15)
    except Exception as exc:
        print(f"[WARN] bind_local_ip: {exc}")

    # 解析 ID（支持直接传数字 ID、csqaq_1234，或传中文/英文饰品名自动搜索）
    clean_id = target.replace("csqaq_", "").strip()
    candidates_note = ""
    if clean_id.isdigit():
        csqaq_id = clean_id
    else:
        # 如果带有 "名称 | id=1234" 格式
        if "id=" in target:
            maybe_id = target.split("id=")[-1].strip().split()[0]
            if maybe_id.isdigit():
                csqaq_id = maybe_id
            else:
                csqaq_id = ""
        else:
            csqaq_id = ""

        if not csqaq_id:
            matches = search_csqaq_suggest(headers, target)
            if not matches:
                write_reply(f"❌ 在 CSQAQ 全库中未检索到「`{target}`」，请检查饰品名称拼写（建议带上磨损，例如：`AK-47 | 二西莫夫 (久经沙场)`）后重试。")
                sys.exit(0)
            # 优先精确匹配，否则取第一条
            best = next((m for m in matches if str(m.get("value", "")).strip() == target), matches[0])
            csqaq_id = str(best.get("id"))
            if len(matches) > 1:
                others = "\n".join([f"- `{m.get('id')}`：{m.get('value')}" for m in matches[:6]])
                candidates_note = f"\n\n如果这不是你想要的具体磨损/暗金版本，可以用下方精确 ID 重新提交 `watch:<ID>`：\n{others}"

    existing_by_id = {m["id"]: m for m in (latest.get("market") or []) + cloud_watch if isinstance(m, dict) and m.get("id")}
    item = core.fetch_csqaq_single_good(headers, csqaq_id, existing_by_id)
    if not item:
        write_reply(f"❌ 已定位商品 ID `{csqaq_id}`，但拉取悠悠有品实价失败，请稍后重试。")
        sys.exit(1)

    # 写入 data/watchlist.json（去重）
    found = False
    for entry in cfg:
        if str(entry.get("csqaqId")) == csqaq_id:
            entry["name"] = item["name"]
            found = True
            break
    if not found:
        cfg.append({
            "csqaqId": csqaq_id,
            "name": item["name"],
            "cost": 0,
            "buyAlert": 0,
            "sellAlert": 0,
        })
    save_watchlist_config(cfg)

    # 立即写入 data/latest.json 的 cloudWatchlist + 更新词典
    item["cloudWatchMeta"] = {"cost": 0, "buyAlert": 0, "sellAlert": 0}
    cloud_watch = [x for x in cloud_watch if str(x.get("csqaqId")) != csqaq_id]
    cloud_watch.insert(0, item)
    if latest:
        latest["cloudWatchlist"] = cloud_watch
        latest["updatedAt"] = core.now_bj().strftime("%Y-%m-%d %H:%M:%S (北京时间)")
        core.LATEST_FILE.write_text(json.dumps(latest, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    core.update_searchable_catalog(latest.get("market") or [], cloud_watch)

    latest_pt = item["history"][-1]
    prev_pt = item["history"][-2] if len(item["history"]) >= 2 else latest_pt
    pct = round((latest_pt["youpinSell"] - prev_pt["youpinSell"]) / prev_pt["youpinSell"] * 100, 2) if prev_pt["youpinSell"] > 0 else 0
    sign = "+" if pct > 0 else ""

    vol7_str = f"{item['vol7d']} 件" if item.get("vol7d") is not None else "暂无"
    write_reply(
        f"✅ **已成功加入云端每 2 小时自动追踪！**\n\n"
        f"- **饰品名称**：{item['name']}（{item['wear']}）\n"
        f"- **CSQAQ ID**：`{csqaq_id}`\n"
        f"- **当前悠悠有品底价**：**¥{latest_pt['youpinSell']}**（较昨日 `{sign}{pct}%`）\n"
        f"- **悠悠求购价 / BUFF 参考**：¥{latest_pt['youpinBuy']} / ¥{latest_pt['buffSell']}\n"
        f"- **近 7 天真实成交量（Steam）**：**{vol7_str}**\n\n"
        f"约 **30–40 秒**后刷新你的监控网页，该饰品就会自动出现在「我的自选监控」中，所有设备同步生效！"
        f"{candidates_note}"
    )


if __name__ == "__main__":
    main()
