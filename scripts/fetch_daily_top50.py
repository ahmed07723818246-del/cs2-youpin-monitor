#!/usr/bin/env python3
"""
悠悠有品 CS2 饰品每日价格监测 & 每日涨幅/跌幅 Top 50 云端抓取脚本

支持三种运行模式（自动检测环境变量）：
1. CSQAQ 模式（推荐，填入 GitHub Secret: CSQAQ_API_TOKEN）
   - 自动调用 /api/v1/sys/bind_local_ip 绑定当前云端运行 IP
   - 拉取全市场悠悠有品饰品行情，过滤低流动性噪音后提取：
     * 每日涨幅最多前 50 件 (top50_gainers)
     * 每日跌幅最多前 50 件 (top50_losers)
     * 每日振幅最大前 50 件 (top50_volatile)
2. SteamDT 模式（填入 GitHub Secret: STEAMDT_API_KEY）
   - 按内置热门 CS2 饰品目录批量拉取悠悠有品、BUFF、Steam 实时底价，
     对比历史快照计算日涨跌幅并排序输出 Top 50。
3. 演示模式（未配置密钥时自动运行）
   - 基于 130 件真实热门 CS2 饰品目录生成/推进每日仿真行情，确保网页立即可预览，
     一旦你在 GitHub Secrets 填入免费密钥即可无缝切换为真实行情。
"""

from __future__ import annotations

import datetime
import html as html_mod
import json
import math
import os
import random
import smtplib
import time
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from pathlib import Path
from typing import Any
import urllib.error
import urllib.request

ROOT_DIR = Path(__file__).resolve().parent.parent


def http_post_json(url: str, headers: dict[str, str], payload: dict[str, Any] | list[Any], timeout: int = 30) -> tuple[int, str]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as err:
        err_body = ""
        try:
            err_body = err.read().decode("utf-8", errors="ignore")[:300]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {err.code} {err.reason}: {err_body}") from err


def http_patch_json(url: str, headers: dict[str, str], payload: dict[str, Any], timeout: int = 25) -> tuple[int, str]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="PATCH")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as err:
        err_body = ""
        try:
            err_body = err.read().decode("utf-8", errors="ignore")[:300]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {err.code} {err.reason}: {err_body}") from err


def http_get_json(url: str, headers: dict[str, str], timeout: int = 25) -> tuple[int, str]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as err:
        err_body = ""
        try:
            err_body = err.read().decode("utf-8", errors="ignore")[:300]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {err.code} {err.reason}: {err_body}") from err


DATA_DIR = ROOT_DIR / "data"
LATEST_FILE = DATA_DIR / "latest.json"
WATCHLIST_FILE = DATA_DIR / "watchlist.json"
CATALOG_FILE = DATA_DIR / "catalog.json"
VOLUME_CACHE_FILE = DATA_DIR / "volume_cache.json"
YYYP_ID_MAP_FILE = DATA_DIR / "yyyp_id_map.json"
YYYP_PRICE_HISTORY_FILE = DATA_DIR / "yyyp_price_history.json"
STICKER_PRICES_FILE = DATA_DIR / "sticker_prices.json"

# 油猴脚本快捷跳转覆盖的 10 把热门枪
HOT_STICKER_GUNS = [
    "AK-47",
    "M4A1消音版",
    "M4A4",
    "AWP",
    "USP消音版",
    "格洛克18型",
    "沙漠之鹰",
    "MP9",
    "MAC-10",
    "加利尔 AR",
]

MIN_PRICE = float(os.getenv("MIN_PRICE", "5"))
MIN_SELL_NUM = int(os.getenv("MIN_SELL_NUM", "10"))
MAX_CHART_VOL_FETCH = int(os.getenv("MAX_CHART_VOL_FETCH", "80"))
MAX_CHART_SECONDS = int(os.getenv("MAX_CHART_SECONDS", "120"))
MAX_YYYP_ID_FETCH = int(os.getenv("MAX_YYYP_ID_FETCH", "180"))
MAX_HISTORY_DAYS = 30

# 北京时间 UTC+8
BJ_TZ = datetime.timezone(datetime.timedelta(hours=8))


def now_bj() -> datetime.datetime:
    return datetime.datetime.now(BJ_TZ)


def today_str() -> str:
    return now_bj().strftime("%Y-%m-%d")


def round2(val: Any) -> float:
    try:
        return round(float(val), 2)
    except (TypeError, ValueError):
        return 0.0


def infer_stattrak(name: str, quality: str = "") -> str:
    text = f"{name} {quality}"
    if "StatTrak" in text or "暗金" in text:
        return "stattrak"
    if "纪念品" in text or "Souvenir" in text:
        return "souvenir"
    return "normal"


_QUALITY_TOKENS = (
    "（★ StatTrak™）",
    "（StatTrak™）",
    "（★）",
    "（纪念品）",
    "(★ StatTrak™)",
    "(StatTrak™)",
    "(★)",
    "(纪念品)",
    "StatTrak™",
    "★",
)

_WEAPON_ALIASES = {
    "M4A1 消音版": "M4A1消音版",
    "M4A1 消音型": "M4A1消音版",
    "USP 消音版": "USP消音版",
    "格洛克 18 型": "格洛克18型",
    "CZ75": "CZ75自动型",
    "CZ75 自动型": "CZ75自动型",
    "加利尔AR": "加利尔 AR",
}

_NON_WEAPON_PREFIXES = (
    "印花",
    "布章",
    "涂鸦",
    "封存的涂鸦",
    "音乐盒",
    "挂件",
    "武器箱",
    "纪念包",
    "胶囊",
    "亲笔签名胶囊",
    "收藏品",
    "收藏胸章",
    "胸章",
    "通行证",
    "观众通行证",
    "工具",
    "钥匙",
    "标签",
    "礼物",
)


def _strip_quality_tokens(text: str) -> str:
    out = text
    for token in _QUALITY_TOKENS:
        out = out.replace(token, "")
    return out.strip()


def infer_weapon(name: str) -> str:
    if "|" in name:
        left = _strip_quality_tokens(name.split("|", 1)[0])
        return _WEAPON_ALIASES.get(left, left)
    # 原皮刀（无 "|" 但含 "★"，如 "爪子刀（★ StatTrak™）"）
    if "★" in name:
        left = _strip_quality_tokens(name)
        return _WEAPON_ALIASES.get(left, left)
    return ""


def infer_category(name: str, raw_type: str = "") -> str:
    raw_type_clean = (raw_type or "").strip()
    prefix = _strip_quality_tokens(name.split("|", 1)[0]) if "|" in name else _strip_quality_tokens(name)

    # 1. 优先识别非武器品类（防止 "布章 | 刺刀青蛙"、"印花 | Hello P90" 等涂装/贴纸名里的武器字眼误判）
    if any(prefix.startswith(p) for p in _NON_WEAPON_PREFIXES):
        return "印花/箱子"
    if any(k in raw_type_clean for k in ("印花", "布章", "涂鸦", "音乐盒", "挂件", "武器箱", "胶囊", "纪念包", "收藏品", "通行证", "工具", "钥匙", "胸章", "Sticker", "Patch", "Graffiti", "Music Kit", "Charm", "Container")):
        return "印花/箱子"
    if "|" not in name and any(k in name for k in ("武器箱", "胶囊", "纪念包", "音乐盒", "胸章", "通行证", "钥匙", "工具", "名称标签", "涂鸦", "布章", "印花", "挂件", "Case", "Capsule", "Package", "Music Kit")):
        return "印花/箱子"

    # 2. 仅基于"|"左侧的武器前缀和官方类型字段判断武器大类（绝不匹配右侧涂装名称）
    target = f"{prefix} {raw_type_clean}"
    if any(k in target for k in ("手套", "裹手", "手部束带", "Gloves", "Wraps")):
        return "手套"
    if any(k in target for k in ("刀", "匕首", "双匕", "刺刀", "弯刀", "短剑", "Knife", "Bayonet", "Karambit", "Daggers", "Stiletto")):
        return "刀具"
    if any(k in target for k in ("AWP", "SSG", "G3SG1", "SCAR", "狙击")):
        return "狙击枪"
    if any(k in target for k in ("AK-47", "M4A1", "M4A4", "AUG", "SG 553", "法玛斯", "加利尔", "FAMAS", "Galil", "步枪")):
        return "步枪"
    if any(k in target for k in ("沙鹰", "沙漠之鹰", "USP", "格洛克", "Glock", "P250", "P2000", "FN57", "Five-SeveN", "Tec-9", "CZ75", "R8", "贝瑞塔", "电击枪", "Zeus", "手枪")):
        return "手枪"
    if any(k in target for k in ("MP9", "MAC-10", "UMP-45", "P90", "MP7", "PP-野牛", "MP5", "XM1014", "MAG-7", "新星", "截短霰弹", "霰弹", "M249", "内格夫", "微型冲锋枪", "机枪")):
        return "微冲/霰弹"
    if any(k in target for k in ("探员", "Agent", "反恐精英", "恐怖分子", "精英", "海军", "海豹", "指挥官", "博士", "达里尔", "迈阿密", "萨莉", "特工", "上校", "上尉", "中尉", "少尉", "准尉", "军官", "军士长", "中队长", "特种兵", "士兵", "叛军", "反抗者", "捕兽者", "教授", "爵士", "防害", "专家", "罗曼诺夫", "麦考伊", "铅弹", "列赞", "克拉斯沃特", "马克西姆斯", "德拉戈米尔", "奥西瑞斯", "薇帕姐", "黑狼", "波兹曼", "老K", "枪手", "执行者", "小凯夫", "弹弓", "亚诺", "赛弗斯", "戴劳", "卡斯克")):
        return "探员"
    return "印花/箱子"


def infer_rarity(category: str, price: float) -> str:
    if category in ("刀具", "手套"):
        return "gold"
    if price >= 500:
        return "red"
    if price >= 100:
        return "pink"
    if price >= 25:
        return "purple"
    return "blue"


def load_existing_data() -> dict[str, Any]:
    if LATEST_FILE.exists():
        try:
            return json.loads(LATEST_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def build_seed_catalog() -> list[dict[str, Any]]:
    """内置 130 件 CS2 热门饰品池（用于演示模式和 SteamDT 批量监控）。"""
    knives = [
        ("蝴蝶刀 | 渐变之色", "★ Butterfly Knife | Fade", 23180),
        ("蝴蝶刀 | 多普勒 (P2)", "★ Butterfly Knife | Doppler", 24800),
        ("蝴蝶刀 | 虎牙", "★ Butterfly Knife | Tiger Tooth", 13200),
        ("蝴蝶刀 | 澄澈之水", "★ Butterfly Knife | Bright Water", 7450),
        ("蝴蝶刀 | 自动化", "★ Butterfly Knife | Autotronic", 9800),
        ("蝴蝶刀 | 传说", "★ Butterfly Knife | Lore", 11200),
        ("蝴蝶刀 | 伽玛多普勒", "★ Butterfly Knife | Gamma Doppler", 22400),
        ("爪子刀 | 多普勒 (P2)", "★ Karambit | Doppler", 14680),
        ("爪子刀 | 渐变大理石", "★ Karambit | Marble Fade", 11600),
        ("爪子刀 | 虎牙", "★ Karambit | Tiger Tooth", 8750),
        ("爪子刀 | 致命紫罗兰", "★ Karambit | Ultraviolet", 5120),
        ("爪子刀 | 表面淬火", "★ Karambit | Case Hardened", 7890),
        ("M9 刺刀 | 伽玛多普勒", "★ M9 Bayonet | Gamma Doppler", 13900),
        ("M9 刺刀 | 渐变之色", "★ M9 Bayonet | Fade", 12400),
        ("M9 刺刀 | 传说", "★ M9 Bayonet | Lore", 7650),
        ("M9 刺刀 | 自动化", "★ M9 Bayonet | Autotronic", 7380),
        ("M9 刺刀 | 红网", "★ M9 Bayonet | Crimson Web", 6120),
        ("骷髅匕首 | 渐变之色", "★ Skeleton Knife | Fade", 9650),
        ("骷髅匕首 | 屠夫", "★ Skeleton Knife | Slaughter", 6420),
        ("骷髅匕首 | 表面淬火", "★ Skeleton Knife | Case Hardened", 4380),
        ("锯齿爪刀 | 多普勒", "★ Talon Knife | Doppler", 8150),
        ("锯齿爪刀 | 虎牙", "★ Talon Knife | Tiger Tooth", 5420),
        ("刺刀 | 多普勒", "★ Bayonet | Doppler", 5280),
        ("刺刀 | 虎牙", "★ Bayonet | Tiger Tooth", 4150),
        ("折叠刀 | 多普勒", "★ Flip Knife | Doppler", 3860),
        ("廓尔喀弯刀 | 渐变之色", "★ Kukri Knife | Fade", 5180),
        ("廓尔喀弯刀 | 屠夫", "★ Kukri Knife | Slaughter", 3420),
        ("流浪者匕首 | 渐变之色", "★ Nomad Knife | Fade", 6280),
    ]
    gloves = [
        ("运动手套 | 潘多拉之盒", "★ Sport Gloves | Pandora's Box", 36800),
        ("运动手套 | 树篱迷宫", "★ Sport Gloves | Hedge Maze", 31200),
        ("运动手套 | 迈阿密风云", "★ Sport Gloves | Vice", 8840),
        ("运动手套 | 超导体", "★ Sport Gloves | Superconductor", 19400),
        ("运动手套 | 弹弓", "★ Sport Gloves | Slingshot", 5460),
        ("运动手套 | 双栖", "★ Sport Gloves | Amphibious", 4850),
        ("运动手套 | 欧米伽", "★ Sport Gloves | Omega", 3280),
        ("运动手套 | 猩红头巾", "★ Sport Gloves | Scarlet Shamagh", 2380),
        ("专业手套 | 渐变之色", "★ Specialist Gloves | Fade", 3450),
        ("专业手套 | 翠绿之网", "★ Specialist Gloves | Emerald Web", 4920),
        ("专业手套 | 老虎精英", "★ Specialist Gloves | Tiger Strike", 2840),
        ("专业手套 | 渐变大理石", "★ Specialist Gloves | Marble Fade", 2420),
        ("驾驶手套 | 王蛇", "★ Driver Gloves | King Snake", 2960),
        ("驾驶手套 | 雪豹", "★ Driver Gloves | Snow Leopard", 3840),
        ("驾驶手套 | 绯红之网", "★ Driver Gloves | Crimson Weave", 2120),
        ("摩托手套 | 终点线", "★ Moto Gloves | Finish Line", 1420),
        ("摩托手套 | 薄荷", "★ Moto Gloves | Spearmint", 12800),
        ("裹手 | 钴蓝骷髅", "★ Hand Wraps | Cobalt Skulls", 3180),
        ("裹手 | 屠夫", "★ Hand Wraps | Slaughter", 1860),
        ("狂牙手套 | 翡翠", "★ Broken Fang Gloves | Jade", 920),
    ]
    rifles = [
        ("AK-47 | 野荷", "AK-47 | Wild Lotus", 58600),
        ("AK-47 | 黄金藤蔓", "AK-47 | Gold Arabesque", 17900),
        ("AK-47 | 火蛇", "AK-47 | Fire Serpent", 6420),
        ("AK-47 | X 射线", "AK-47 | X-Ray", 7850),
        ("AK-47 | 水栽竹", "AK-47 | Hydroponic", 8920),
        ("AK-47 | 血腥运动", "AK-47 | Bloodsport", 960),
        ("AK-47 | 皇后", "AK-47 | The Empress", 328),
        ("AK-47 | 二西莫夫", "AK-47 | Asiimov", 241.5),
        ("AK-47 | 火神", "AK-47 | Vulcan", 1860),
        ("AK-47 | 红线", "AK-47 | Redline", 158),
        ("AK-47 | 燃料喷射器", "AK-47 | Fuel Injector", 1280),
        ("AK-47 | 霓虹骑士", "AK-47 | Neon Rider", 415),
        ("AK-47 | 传承", "AK-47 | Inheritance", 685),
        ("AK-47 | 黄金年代", "AK-47 | Leet Museo", 218),
        ("AK-47 | 氮化处理", "AK-47 | Jet Set", 2680),
        ("AK-47 | 荒野反叛", "AK-47 | Wasteland Rebel", 245),
        ("AK-47 | 墨岩", "AK-47 | Slate", 26.8),
        ("AK-47 | 幻影破坏者", "AK-47 | Phantom Disruptor", 49.5),
        ("M4A1 消音型 | 欢迎来到丛林", "M4A1-S | Welcome to the Jungle", 11400),
        ("M4A1 消音型 | 骑士", "M4A1-S | Knight", 21600),
        ("M4A1 消音型 | 蓝磷", "M4A1-S | Blue Phosphor", 5620),
        ("M4A1 消音型 | 紧迫危险", "M4A1-S | Imminent Danger", 4890),
        ("M4A1 消音型 | 印花集", "M4A1-S | Printstream", 1648),
        ("M4A1 消音型 | 炽热之炎", "M4A1-S | Hot Rod", 7820),
        ("M4A1 消音型 | 机械工业", "M4A1-S | Mecha Industries", 248),
        ("M4A1 消音型 | 暴怒野兽", "M4A1-S | Hyper Beast", 295),
        ("M4A1 消音型 | 二号玩家", "M4A1-S | Player Two", 216),
        ("M4A1 消音型 | 蒸汽波", "M4A1-S | Vaporwave", 462),
        ("M4A1 消音型 | 渐层", "M4A1-S | Fade", 3480),
        ("M4A4 | 咆哮", "M4A4 | Howl", 32500),
        ("M4A4 | 荷鲁斯之眼", "M4A4 | Eye of Horus", 2840),
        ("M4A4 | 皇帝", "M4A4 | The Emperor", 165),
        ("M4A4 | 黑色魅影", "M4A4 | Neo-Noir", 68.5),
        ("M4A4 | 合纵", "M4A4 | The Coalition", 298),
        ("M4A4 | 死寂空间", "M4A4 | Desolate Space", 74.2),
        ("M4A4 | 龙王", "M4A4 | 龍王 (Dragon King)", 92.5),
        ("AUG | 秋叶原之选", "AUG | Akihabara Accept", 14200),
        ("SG 553 | 意式拉力", "SG 553 | Integrale", 368),
    ]
    snipers = [
        ("AWP | 巨龙传说", "AWP | Dragon Lore", 48500),
        ("AWP | 永恒之枪", "AWP | Gungnir", 62800),
        ("AWP | 王子", "AWP | The Prince", 24600),
        ("AWP | 美杜莎", "AWP | Medusa", 17800),
        ("AWP | 沙漠九头蛇", "AWP | Desert Hydra", 13200),
        ("AWP | 渐变之色", "AWP | Fade", 6980),
        ("AWP | 雷击", "AWP | Lightning Strike", 4180),
        ("AWP | 鬼退治", "AWP | Oni Taiji", 2680),
        ("AWP | 冲出重围", "AWP | Containment Breach", 745),
        ("AWP | 野火", "AWP | Wildfire", 468),
        ("AWP | 二西莫夫", "AWP | Asiimov", 812.5),
        ("AWP | 红线", "AWP | Redline", 278),
        ("AWP | 黑色魅影", "AWP | Neo-Noir", 182),
        ("AWP | 树蝰", "AWP | Atheris", 28.4),
        ("AWP | 镀铬大炮", "AWP | Chrome Cannon", 238),
        ("AWP | 印花集", "AWP | Printstream", 562),
        ("SSG 08 | 血槽", "SSG 08 | Blood in the Water", 392),
        ("SSG 08 | 巨龙之火", "SSG 08 | Dragonfire", 112),
    ]
    pistols = [
        ("沙漠之鹰 | 炽烈之炎", "Desert Eagle | Blaze", 4890),
        ("沙漠之鹰 | 翡翠巨蟒", "Desert Eagle | Emerald Jörmungandr", 2480),
        ("沙漠之鹰 | 印花集", "Desert Eagle | Printstream", 318),
        ("沙漠之鹰 | 红色代号", "Desert Eagle | Code Red", 186),
        ("沙漠之鹰 | 海洋驱动", "Desert Eagle | Ocean Drive", 142),
        ("沙漠之鹰 | 机械工业", "Desert Eagle | Mecha Industries", 48.6),
        ("USP 消音版 | 印花集", "USP-S | Printstream", 368),
        ("USP 消音版 | 枪响人亡", "USP-S | Kill Confirmed", 412),
        ("USP 消音版 | 倒吊人", "USP-S | The Traitor", 118),
        ("USP 消音版 | 黑色魅影", "USP-S | Neo-Noir", 145),
        ("USP 消音版 | 猎户", "USP-S | Orion", 365),
        ("USP 消音版 | 白色盲点", "USP-S | Whiteout", 228),
        ("格洛克 18 型 | 渐变之色", "Glock-18 | Fade", 11850),
        ("格洛克 18 型 | 伽玛多普勒", "Glock-18 | Gamma Doppler", 385),
        ("格洛克 18 型 | 子弹皇后", "Glock-18 | Bullet Queen", 82.5),
        ("格洛克 18 型 | 黑色魅影", "Glock-18 | Neo-Noir", 94.0),
        ("格洛克 18 型 | 水灵", "Glock-18 | Water Elemental", 46.2),
        ("P250 | 核子威胁", "P250 | Nuclear Threat", 540),
    ]
    cases = [
        ("反恐精英武器箱", "CS:GO Weapon Case", 785),
        ("英勇武器箱", "Operation Bravo Case", 368),
        ("九头蛇大行动武器箱", "Operation Hydra Case", 162),
        ("突围大行动武器箱", "Operation Breakout Weapon Case", 58.5),
        ("激流大行动武器箱", "Operation Riptide Case", 49.2),
        ("狂牙大行动武器箱", "Operation Broken Fang Case", 42.8),
        ("梦魇武器箱", "Dreams & Nightmares Case", 13.6),
        ("千瓦武器箱", "Kilowatt Case", 6.4),
    ]

    wears_by_cat = {
        "刀具": ["崭新出厂", "略有磨损", "久经沙场"],
        "手套": ["久经沙场", "略有磨损", "破损不堪"],
        "步枪": ["久经沙场", "略有磨损", "崭新出厂"],
        "狙击枪": ["久经沙场", "略有磨损", "崭新出厂"],
        "手枪": ["崭新出厂", "略有磨损", "久经沙场"],
        "印花/箱子": ["无涂装"],
    }
    wear_en = {
        "崭新出厂": " (Factory New)",
        "略有磨损": " (Minimal Wear)",
        "久经沙场": " (Field-Tested)",
        "破损不堪": " (Well-Worn)",
        "无涂装": "",
    }

    groups = [
        (knives, "刀具", "gold"),
        (gloves, "手套", "gold"),
        (rifles, "步枪", "red"),
        (snipers, "狙击枪", "red"),
        (pistols, "手枪", "pink"),
        (cases, "印花/箱子", "purple"),
    ]

    today = now_bj().date()
    catalog: list[dict[str, Any]] = []
    idx = 0
    for items, cat, rarity in groups:
        for name, base_hash, base_price in items:
            idx += 1
            wears = wears_by_cat[cat]
            wear = wears[idx % len(wears)]
            hash_name = base_hash + wear_en[wear]

            rng = random.Random(f"seed-{today.isoformat()}-{idx}")
            is_up = (idx % 2 == 0)
            mag = (0.075 + rng.random() * 0.165) if (idx % 9 == 0) else (0.008 + rng.random() * 0.068)
            daily_ratio = mag if is_up else -mag * 0.85

            today_sell = round2(base_price * (1 + (rng.random() - 0.5) * 0.03))
            prev_sell = round2(today_sell / (1 + daily_ratio))

            history = []
            cur = prev_sell * (1 - daily_ratio * 0.7)
            for d in range(13, -1, -1):
                ds = (today - datetime.timedelta(days=d)).isoformat()
                if d == 0:
                    p = today_sell
                elif d == 1:
                    p = prev_sell
                else:
                    jitter = math.sin(idx * 2.3 + d * 1.4) * 0.024
                    cur = max(1.0, cur * (1 + jitter + daily_ratio * 0.1))
                    p = round2(cur)
                history.append({
                    "date": ds,
                    "youpinSell": p,
                    "youpinBuy": round2(p * 0.945),
                    "buffSell": round2(p * (0.988 + (idx % 5) * 0.006)),
                    "steamSell": round2(p * 1.31),
                    "source": "演示",
                })

            catalog.append({
                "id": f"mkt_{idx}",
                "name": name,
                "wear": wear,
                "hashName": hash_name,
                "csqaqId": str(1000 + idx),
                "category": cat,
                "rarity": rarity,
                "sellNum": max(15, int((50000 / (base_price + 150)) * (0.65 + rng.random() * 0.7))),
                "dailyLease": 0 if cat == "印花/箱子" else round2(today_sell * 0.00125),
                "history": history,
            })
    return catalog


def extract_row_rate(g: dict[str, Any]) -> float:
    rate = g.get("yyyp_sell_price_rate_1")
    if rate is None:
        rate = g.get("sell_price_rate_1")
    if rate is None:
        sell = float(g.get("yyyp_sell_price") or g.get("buff_sell_price") or 0)
        diff1 = float(g.get("sell_price_1") or 0)
        if sell - diff1 > 0:
            rate = (diff1 / (sell - diff1)) * 100.0
        else:
            rate = 0.0
    return float(rate)


def fetch_csqaq_rank_batch(
    headers: dict[str, str],
    sort_key: str,
    pages: int = 1,
    page_size: int = 300,
    min_price: float = 5,
    min_sell_num: int = 10,
    type_filter: list[str] | None = None,
    quality_filter: list[str] | None = None,
    label: str = "全部",
) -> tuple[str, list[dict[str, Any]]]:
    """按 CSQAQ 官方全市场、指定品类及计数器类别排序键拉取前 pages*page_size 条真实排行数据。"""
    url = "https://api.csqaq.com/api/v1/info/get_rank_list"
    rows_out: list[dict[str, Any]] = []
    matched_msg = ""

    for page in range(1, pages + 1):
        time.sleep(1.1)
        flt: dict[str, Any] = {
            "排序": [sort_key],
            "价格最低价": min_price,
            "在售最少": min_sell_num,
        }
        if type_filter:
            flt["类型"] = type_filter
        if quality_filter:
            flt["类别"] = quality_filter

        try:
            _, raw_text = http_post_json(
                url,
                headers=headers,
                payload={
                    "page_index": page,
                    "page_size": page_size,
                    "show_recently_price": False,
                    "filter": flt,
                },
                timeout=35,
            )
            payload = json.loads(raw_text)
            msg = str(payload.get("msg") or "")
            rows = (payload.get("data") or {}).get("data") or []
            if page == 1:
                matched_msg = msg
                sample_rates = [round(extract_row_rate(r), 2) for r in rows[:3]]
                print(f"[CSQAQ] [{label}] {sort_key} | msg={msg} | 返回={len(rows)}条 | 样本={sample_rates}")
            if not rows:
                break
            rows_out.extend(rows)
        except Exception as exc:
            print(f"[CSQAQ] [{label}] {sort_key} 第 {page} 页请求异常: {exc}")
            break

    return matched_msg, rows_out


def load_yyyp_price_history() -> dict[str, dict[str, float]]:
    """读取持久化的悠悠有品每日真实底价历史库 data/yyyp_price_history.json（{csqaq_id: {YYYY-MM-DD: yyyp_sell_price}}）。"""
    out: dict[str, dict[str, float]] = {}
    if YYYP_PRICE_HISTORY_FILE.exists():
        try:
            raw = json.loads(YYYP_PRICE_HISTORY_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for cid, dmap in raw.items():
                    if not cid or not isinstance(dmap, dict):
                        continue
                    cleaned = {}
                    for d, p in dmap.items():
                        pv = round2(p)
                        if d and pv > 0:
                            cleaned[str(d)] = pv
                    if cleaned:
                        out[str(cid)] = cleaned
        except Exception:
            pass
    return out


def save_yyyp_price_history(hist_map: dict[str, dict[str, float]], keep_days: int = 16) -> None:
    cutoff = (now_bj().date() - datetime.timedelta(days=keep_days)).isoformat()
    cleaned: dict[str, dict[str, float]] = {}
    for cid, dmap in hist_map.items():
        if not isinstance(dmap, dict):
            continue
        sub = {d: round2(p) for d, p in sorted(dmap.items()) if d >= cutoff and round2(p) > 0}
        if sub:
            cleaned[str(cid)] = sub
    YYYP_PRICE_HISTORY_FILE.write_text(
        json.dumps(cleaned, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )


def record_yyyp_price(hist_map: dict[str, dict[str, float]], cid: str, date_str: str, price: float) -> None:
    p = round2(price)
    if cid and date_str and p > 0:
        hist_map.setdefault(str(cid), {})[date_str] = p


def resolve_real_yyyp_7d_price(
    cid: str,
    yyyp_hist: dict[str, dict[str, float]] | None,
    t_str: str,
) -> tuple[float | None, str]:
    """
    从悠悠有品真实底价库查询 7 天前底价（对应 CS2 7天交易冷却周期）。
    优先取精确 7 天前日期，若当日漏扫则仅允许 ±1 天（第 6 或第 8 天）；建库未满 7 天时返回 (None, "") 留空。
    """
    if not yyyp_hist or cid not in yyyp_hist:
        return None, ""
    try:
        t_date = datetime.date.fromisoformat(t_str)
    except ValueError:
        t_date = now_bj().date()
    dmap = yyyp_hist[cid]
    for offset in (7, 8, 6):
        cand_d = (t_date - datetime.timedelta(days=offset)).isoformat()
        pv = round2(dmap.get(cand_d) or 0)
        if pv > 0:
            return pv, cand_d
    return None, ""


def extract_official_yyyp_prev(g: dict[str, Any], today_sell: float) -> float | None:
    """仅从 CSQAQ 明确标注为悠悠有品的字段（yyyp_sell_price_1 / yyyp_sell_price_rate_1）计算昨日悠悠价，绝不混用 BUFF 的 sell_price_rate_1。"""
    diff1 = g.get("yyyp_sell_price_1")
    if diff1 is not None and str(diff1).strip() != "":
        try:
            prev = round2(today_sell - float(diff1))
            if prev > 0:
                return prev
        except (TypeError, ValueError):
            pass
    rate1 = g.get("yyyp_sell_price_rate_1")
    if rate1 is not None and str(rate1).strip() != "":
        try:
            r = float(rate1)
            if (1.0 + r / 100.0) > 0.05:
                prev = round2(today_sell / (1.0 + r / 100.0))
                if prev > 0:
                    return prev
        except (TypeError, ValueError):
            pass
    return None


def resolve_real_yyyp_prev_price(
    g: dict[str, Any],
    cid: str,
    today_sell: float,
    yyyp_hist: dict[str, dict[str, float]] | None,
    prev_item: dict[str, Any] | None,
    t_str: str,
    y_str: str,
) -> tuple[float, str, str]:
    """
    严格按「悠悠有品自身价格」确定昨日底价（彻底隔绝 BUFF / Steam 涨跌幅污染）：
    1. 官方悠悠字段 yyyp_sell_price_1 / yyyp_sell_price_rate_1（/api/v1/info/good 返回）
    2. 本地持久化的悠悠有品昨日实录底价 data/yyyp_price_history.json（y_str 或最近 3 天内前一日）
    3. 既有 latest.json 中带 yyyp_real / yyyp_api 标记的前一日历史价
    4. 新收录且无悠悠昨日记录时，返回今日价（0% 变动），今日起记入历史库，绝不用 BUFF 涨跌幅伪造！
    """
    # 1. 官方悠悠 1日差值 / 涨跌幅字段
    api_prev = extract_official_yyyp_prev(g, today_sell)
    if api_prev is not None:
        if yyyp_hist is not None:
            record_yyyp_price(yyyp_hist, cid, y_str, api_prev)
        return api_prev, y_str, "yyyp_api"

    # 2. 持久化悠悠有品每日真实底价历史库
    if yyyp_hist and cid in yyyp_hist:
        dmap = yyyp_hist[cid]
        if y_str in dmap and dmap[y_str] > 0:
            return round2(dmap[y_str]), y_str, "yyyp_real"
        cutoff_3d = (now_bj().date() - datetime.timedelta(days=3)).isoformat()
        prior_dates = sorted(d for d in dmap if cutoff_3d <= d < t_str and dmap[d] > 0)
        if prior_dates:
            best_d = prior_dates[-1]
            return round2(dmap[best_d]), best_d, "yyyp_real"

    # 3. 历史 latest.json 中已验证的悠悠昨日记录（跳过旧版 BUFF 反推记录）
    if prev_item and prev_item.get("prevSource") in ("yyyp_real", "yyyp_api"):
        for pt in reversed(prev_item.get("history") or []):
            pd = str(pt.get("date") or "")
            pp = round2(pt.get("youpinSell") or 0)
            if pd and pd < t_str and pp > 0:
                return pp, pd, "yyyp_real"

    # 4. 首次见到且无官方悠悠昨日价：不拿 BUFF 涨跌幅硬套，置为今日价等待次日真实对比
    return today_sell, y_str, "new_today"


def normalize_csqaq_item(
    g: dict[str, Any],
    existing_by_id: dict[str, dict[str, Any]],
    t_str: str,
    y_str: str,
    forced_cat: str | None = None,
    yyyp_hist: dict[str, dict[str, float]] | None = None,
    require_yyyp: bool = True,
) -> dict[str, Any] | None:
    raw_yyyp = round2(g.get("yyyp_sell_price") or 0)
    if require_yyyp:
        sell = raw_yyyp
    else:
        sell = raw_yyyp or round2(g.get("buff_sell_price") or g.get("sell_price") or 0)
    sell_num = int(g.get("yyyp_sell_num") or 0) if raw_yyyp > 0 else int(g.get("buff_sell_num") or 0)
    buy_num = int(g.get("yyyp_buy_num") or 0) if raw_yyyp > 0 else int(g.get("buff_buy_num") or 0)
    rank_num = int(g.get("rank_num") or 0)
    if sell <= 0:
        return None

    gid = str(g.get("id") or "")
    if not gid:
        return None
    item_id = f"csqaq_{gid}"
    name = str(g.get("name") or "").strip()
    if not name:
        return None

    # 将今日真实悠悠有品在售底价记入每日历史库（仅记录真实 yyyp_sell_price）
    if yyyp_hist is not None and raw_yyyp > 0:
        record_yyyp_price(yyyp_hist, gid, t_str, raw_yyyp)

    wear = str(g.get("exterior_localized_name") or "").strip()
    if not wear and "(" in name and ")" in name:
        wear = name.split("(")[-1].rstrip(")").strip()
    hash_name = str(g.get("market_hash_name") or "")
    cat = forced_cat or infer_category(name, str(g.get("type_localized_name") or ""))
    rarity = infer_rarity(cat, sell)
    stattrak = infer_stattrak(name, str(g.get("quality_localized_name") or ""))
    weapon = infer_weapon(name)

    prev_item = existing_by_id.get(item_id)
    prev_sell, prev_date, prev_source = resolve_real_yyyp_prev_price(
        g, gid, sell, yyyp_hist, prev_item, t_str, y_str
    )

    buy = round2(g.get("yyyp_buy_price") or g.get("buff_buy_price") or sell * 0.94)
    buff = round2(g.get("buff_sell_price") or sell)
    steam = round2(g.get("steam_sell_price") or sell * 1.3)
    lease = round2(g.get("yyyp_lease_price") or 0)

    raw_vol1d = g.get("turnover_number")
    vol1d = int(round(float(raw_vol1d))) if raw_vol1d is not None and str(raw_vol1d).strip() != "" else None

    # 基于真实悠悠每日历史库构建干净的多日走势（彻底清除旧版 BUFF 伪造的昨日价）
    history: list[dict[str, Any]] = []
    if yyyp_hist and gid in yyyp_hist:
        prior_days = sorted(d for d in yyyp_hist[gid] if d < t_str and yyyp_hist[gid][d] > 0)[-(MAX_HISTORY_DAYS - 1):]
        for pd in prior_days:
            pp = round2(yyyp_hist[gid][pd])
            history.append({
                "date": pd,
                "youpinSell": pp,
                "youpinBuy": round2(pp * 0.94),
                "buffSell": buff,
                "steamSell": steam,
                "source": "CSQAQ",
            })

    if not history:
        history.append({
            "date": prev_date,
            "youpinSell": prev_sell,
            "youpinBuy": round2(prev_sell * 0.94),
            "buffSell": buff,
            "steamSell": steam,
            "source": "CSQAQ",
        })
    elif history[-1]["date"] == prev_date:
        history[-1]["youpinSell"] = prev_sell
        history[-1]["youpinBuy"] = round2(prev_sell * 0.94)

    today_pt = {
        "date": t_str,
        "youpinSell": sell,
        "youpinBuy": buy,
        "buffSell": buff,
        "steamSell": steam,
        "source": "CSQAQ",
    }
    history.append(today_pt)
    history = history[-MAX_HISTORY_DAYS:]

    price_7d_ago, date_7d_ago = resolve_real_yyyp_7d_price(gid, yyyp_hist, t_str)

    yyyp_id = _safe_int_val(g.get("yyyp_id"))
    if not yyyp_id and prev_item:
        yyyp_id = _safe_int_val(prev_item.get("yyypId"))

    item_out: dict[str, Any] = {
        "id": item_id,
        "name": name,
        "wear": wear or "无涂装",
        "hashName": hash_name,
        "csqaqId": gid,
        "yyypId": yyyp_id if yyyp_id and yyyp_id > 0 else None,
        "prevSource": prev_source,
        "price7dAgo": price_7d_ago,
        "category": cat,
        "weapon": weapon,
        "stattrak": stattrak,
        "rarity": rarity,
        "sellNum": sell_num,
        "buyNum": buy_num,
        "rankNum": rank_num,
        "vol1d": vol1d if vol1d is not None else (prev_item.get("vol1d") if prev_item else None),
        "vol7d": prev_item.get("vol7d") if prev_item else None,
        "vol7dSource": prev_item.get("vol7dSource", "") if prev_item else "",
        "dailyLease": lease,
        "history": history,
    }
    if date_7d_ago:
        item_out["price7dDate"] = date_7d_ago
    return item_out


def _safe_int_val(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        n = float(val)
        if math.isnan(n) or math.isinf(n) or n < 0:
            return None
        return int(round(n))
    except (TypeError, ValueError):
        return None


def fetch_csqaq_7d_volume_chart(
    headers: dict[str, str],
    csqaq_id: str,
    use_str_params: list[bool] | None = None,
    debug_log: bool = False,
) -> tuple[int, int] | None:
    """调用 CSQAQ /api/v1/info/chart 拉取单件饰品近7天 Steam 真实日成交量并求和。"""
    url = "https://api.csqaq.com/api/v1/info/chart"
    # 官方示例使用字符串格式 good_id & period（如 "7310", "7"）
    str_mode = True if use_str_params is None else bool(use_str_params[0])

    def _request(as_str: bool, period_days: int = 7) -> tuple[dict[str, Any], str]:
        time.sleep(1.1)
        gid_val: Any = str(csqaq_id) if as_str else (int(csqaq_id) if str(csqaq_id).isdigit() else str(csqaq_id))
        period_val: Any = str(period_days) if as_str else period_days
        _, raw_text = http_post_json(
            url,
            headers=headers,
            payload={
                "good_id": gid_val,
                "key": "turnover_number",
                "platform": 3,
                "period": period_val,
                "style": "all_style",
            },
            timeout=18,
        )
        return json.loads(raw_text), raw_text

    payload: dict[str, Any] = {}
    raw_sample = ""
    last_err = ""
    try:
        payload, raw_sample = _request(str_mode, 7)
        md = (payload.get("data") or {}).get("main_data") if isinstance(payload.get("data"), dict) else None
        if (payload.get("code") != 200 or not md) and debug_log:
            print(f"[CSQAQ] chart 首次模式(str={str_mode}) id={csqaq_id} 返回: {raw_sample[:240]}")
        if payload.get("code") != 200 or not md:
            alt_payload, alt_raw = _request(not str_mode, 7)
            alt_md = (alt_payload.get("data") or {}).get("main_data") if isinstance(alt_payload.get("data"), dict) else None
            if alt_payload.get("code") == 200 and alt_md:
                payload, raw_sample = alt_payload, alt_raw
                if use_str_params is not None:
                    use_str_params[0] = not str_mode
            elif debug_log:
                print(f"[CSQAQ] chart 备用模式(str={not str_mode}) id={csqaq_id} 返回: {alt_raw[:240]}")
    except Exception as exc:
        last_err = str(exc)

    if last_err or payload.get("code") != 200:
        if debug_log:
            print(f"[CSQAQ] chart 探测失败 id={csqaq_id}: err={last_err} payload={raw_sample[:200]}")
        return None
    main_data = (payload.get("data") or {}).get("main_data")
    if not isinstance(main_data, list):
        if debug_log:
            print(f"[CSQAQ] chart 无 main_data id={csqaq_id}: raw={raw_sample[:240]}")
        return None
    nums = [v for v in (_safe_int_val(x) for x in main_data) if v is not None]
    if debug_log:
        print(f"[CSQAQ] chart 实测 id={csqaq_id}: 原始点数={len(nums)} | 近7天={nums[-7:]} | 求和={sum(nums[-7:]) if nums else 0}")
    if not nums:
        return (0, 0)
    last7 = nums[-7:]
    return (sum(last7), last7[-1])


def fetch_csqaq_daily_volume_map(
    headers: dict[str, str],
    collected_rows: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, int], bool]:
    """用 get_rank_list (page_size=500) 按 Steam 日成交量倒序分类+全网扫榜，覆盖全部武器大类、高价印花与活跃饰品至日成交=1。"""
    url = "https://api.csqaq.com/api/v1/info/get_rank_list"
    vol_map: dict[str, int] = {}
    reached_low = False

    sweep_plans: list[tuple[str, dict[str, Any], int]] = [
        ("刀具成交榜", {"排序": ["成交量_Steam日成交量"], "类型": ["不限_匕首"], "价格最低价": 100, "在售最少": 3}, 4),
        ("手套成交榜", {"排序": ["成交量_Steam日成交量"], "类型": ["不限_手套"], "价格最低价": 100, "在售最少": 3}, 2),
        ("步枪成交榜", {"排序": ["成交量_Steam日成交量"], "类型": ["AK-47", "M4A1 消音版", "M4A4", "AUG", "SG 553", "法玛斯", "加利尔AR"], "价格最低价": 5, "在售最少": 3}, 5),
        ("狙击枪成交榜", {"排序": ["成交量_Steam日成交量"], "类型": ["AWP", "SSG 08", "SCAR-20", "G3SG1"], "价格最低价": 5, "在售最少": 3}, 3),
        ("手枪成交榜", {"排序": ["成交量_Steam日成交量"], "类型": ["不限_手枪"], "价格最低价": 5, "在售最少": 3}, 5),
        ("微冲霰弹成交榜", {"排序": ["成交量_Steam日成交量"], "类型": ["不限_微型冲锋枪", "XM1014", "MAG-7", "截短霰弹枪", "新星", "M249", "内格夫"], "价格最低价": 5, "在售最少": 3}, 5),
        ("探员成交榜", {"排序": ["成交量_Steam日成交量"], "类型": ["不限_探员"], "价格最低价": 5}, 1),
        ("高价印花成交榜", {"排序": ["成交量_Steam日成交量"], "类型": ["印花"], "价格最低价": 50, "在售最少": 1}, 4),
        ("高价印花波动榜", {"排序": ["价格_价格上升(金额)_近1天"], "类型": ["印花"], "价格最低价": 100, "在售最少": 1}, 2),
        ("全网5元以上成交榜", {"排序": ["成交量_Steam日成交量"], "价格最低价": 5, "在售最少": 3}, 8),
    ]

    for plan_name, flt, max_pages in sweep_plans:
        plan_count = 0
        plan_min: int | None = None
        is_vol_plan = flt.get("排序") == ["成交量_Steam日成交量"]
        for page in range(1, max_pages + 1):
            time.sleep(1.1)
            try:
                _, raw_text = http_post_json(
                    url,
                    headers=headers,
                    payload={
                        "page_index": page,
                        "page_size": 500,
                        "show_recently_price": False,
                        "filter": flt,
                    },
                    timeout=35,
                )
                payload = json.loads(raw_text)
                msg = str(payload.get("msg") or "").strip()
                rows = (payload.get("data") or {}).get("data") or []
                if not rows:
                    if plan_name == "全网5元以上成交榜":
                        reached_low = True
                    break

                page_min: int | None = None
                sample_vals: list[int] = []
                for r in rows:
                    gid = str(r.get("id") or "")
                    if not gid:
                        continue
                    if collected_rows is not None and gid not in collected_rows:
                        collected_rows[gid] = r
                    if not is_vol_plan:
                        plan_count += 1
                        continue
                    v: int | None = None
                    for key in (msg, "turnover_number", "steam_turnover_number", "steam_volume", "volume"):
                        if key and key in r:
                            v = _safe_int_val(r.get(key))
                            if v is not None:
                                break
                    if v is not None:
                        vol_map[gid] = v
                        plan_count += 1
                        page_min = v if page_min is None else min(page_min, v)
                        plan_min = v if plan_min is None else min(plan_min, v)
                        if len(sample_vals) < 3:
                            sample_vals.append(v)

                if page == 1:
                    print(f"[CSQAQ] [{plan_name}] 第1页: msg={msg} | 返回={len(rows)}条 | 头部成交={sample_vals}")
                    if is_vol_plan and not sample_vals:
                        break
                if len(rows) < 500 or (is_vol_plan and page_min is not None and page_min <= 0):
                    if plan_name == "全网5元以上成交榜":
                        reached_low = True
                    break
            except Exception as exc:
                print(f"[CSQAQ] [{plan_name}] 第 {page} 页异常: {exc}")
                break
        print(f"[CSQAQ] [{plan_name}] 扫描完毕：命中 {plan_count} 条 | 最低成交={plan_min}")

    print(f"[CSQAQ] Steam成交量全品类扫榜完成：去重覆盖 {len(vol_map)} 件活跃饰品 (触底={reached_low})")
    return vol_map, reached_low


def load_volume_cache() -> dict[str, dict[str, Any]]:
    if VOLUME_CACHE_FILE.exists():
        try:
            data = json.loads(VOLUME_CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_volume_cache(cache: dict[str, dict[str, Any]]) -> None:
    cutoff = (now_bj().date() - datetime.timedelta(days=14)).isoformat()
    cleaned: dict[str, dict[str, Any]] = {}
    for cid, entry in cache.items():
        if not isinstance(entry, dict):
            continue
        daily = entry.get("daily")
        if isinstance(daily, dict):
            daily = {d: v for d, v in daily.items() if d >= cutoff}
            entry["daily"] = daily
        if entry.get("date", "") >= cutoff or (isinstance(daily, dict) and daily):
            cleaned[cid] = entry
    VOLUME_CACHE_FILE.write_text(json.dumps(cleaned, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def _item_daily_pct(item: dict[str, Any]) -> float:
    hist = item.get("history") or []
    if len(hist) < 2:
        return 0.0
    prev = float(hist[-2].get("youpinSell") or 0)
    curr = float(hist[-1].get("youpinSell") or 0)
    return ((curr - prev) / prev * 100.0) if prev > 0 else 0.0


def _item_daily_delta(item: dict[str, Any]) -> float:
    hist = item.get("history") or []
    if len(hist) < 2:
        return 0.0
    prev = float(hist[-2].get("youpinSell") or 0)
    curr = float(hist[-1].get("youpinSell") or 0)
    return curr - prev


def is_fake_ask_item(item: dict[str, Any]) -> bool:
    """与前端 index.html 的 getFakeAskReasons 保持 100% 一致的虚标判定规则。"""
    hist = item.get("history") or []
    if not hist:
        return True
    latest = hist[-1]
    sell = float(latest.get("youpinSell") or 0)
    buff = float(latest.get("buffSell") or 0)
    buy = float(latest.get("youpinBuy") or 0)
    v7 = item.get("vol7d")
    buy_num = item.get("buyNum")

    if sell < 13000 and isinstance(v7, int) and v7 <= 3:
        return True
    if buff > 0 and sell > buff * 1.30:
        return True
    if isinstance(buy_num, int) and buy_num == 0 and sell >= 20:
        return True
    if buy > 0 and sell > buy * 1.45:
        return True
    return False


def prune_market_pool(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    智能池裁剪：在保证网页加载速度的同时，确保无论用户切到哪个品类、是否带计数器、
    是否勾选「过滤疑似虚标」、还是筛选成交量/在售量/价位/磨损，涨跌幅 Top 50 都能拉满 50 件！
    """
    keep_ids: set[str] = set()

    def _keep_top_both(subset: list[dict[str, Any]], limit: int = 55) -> None:
        if not subset:
            return
        up = [r for r in subset if _item_daily_pct(r) > 0]
        dn = [r for r in subset if _item_daily_pct(r) < 0]
        up.sort(key=_item_daily_pct, reverse=True)
        dn.sort(key=_item_daily_pct)
        for r in up[:limit]:
            keep_ids.add(r["id"])
        for r in dn[:limit]:
            keep_ids.add(r["id"])

    clean_all = [r for r in records if not is_fake_ask_item(r)]

    # 1. 全局 + 8 大品类 × (全部 / 普通 / 暗金)：分别保底 raw、过滤虚标、不同成交量/在售量档位 Top 55
    cats = [None, "刀具", "手套", "步枪", "狙击枪", "手枪", "微冲/霰弹", "印花/箱子", "探员"]
    st_modes = [None, "normal", "stattrak", "souvenir"]
    for cat in cats:
        cat_raw = records if cat is None else [r for r in records if r.get("category") == cat]
        cat_clean = clean_all if cat is None else [r for r in clean_all if r.get("category") == cat]
        for st_m in st_modes:
            sub_raw = cat_raw if st_m is None else [r for r in cat_raw if r.get("stattrak") == st_m]
            sub_clean = cat_clean if st_m is None else [r for r in cat_clean if r.get("stattrak") == st_m]
            if not sub_raw:
                continue
            _keep_top_both(sub_raw, 55)
            _keep_top_both(sub_clean, 55)
            _keep_top_both([r for r in sub_clean if (r.get("vol7d") or 0) >= 5], 55)
            _keep_top_both([r for r in sub_clean if (r.get("vol7d") or 0) >= 15], 55)
            _keep_top_both([r for r in sub_clean if (r.get("vol7d") or 0) >= 50], 55)
            if st_m is None:
                _keep_top_both([r for r in sub_clean if (r.get("vol7d") or 0) >= 200], 55)
                _keep_top_both([r for r in sub_clean if (r.get("sellNum") or 0) >= 50], 55)
                _keep_top_both([r for r in sub_clean if (r.get("sellNum") or 0) >= 100], 55)

    # 2. 排除印花/箱子后的全网组合（raw + clean + 成交量档位）
    no_sticker_raw = [r for r in records if r.get("category") != "印花/箱子"]
    no_sticker_clean = [r for r in clean_all if r.get("category") != "印花/箱子"]
    _keep_top_both(no_sticker_raw, 55)
    _keep_top_both(no_sticker_clean, 55)
    _keep_top_both([r for r in no_sticker_clean if (r.get("vol7d") or 0) >= 50], 55)

    # 3. 5 个快捷价位区间 × (raw + clean)
    price_bands = [
        lambda p: p < 100,
        lambda p: 100 <= p < 500,
        lambda p: 500 <= p < 2000,
        lambda p: 2000 <= p < 10000,
        lambda p: p >= 10000,
    ]
    for pred in price_bands:
        _keep_top_both([r for r in records if r.get("history") and pred(float(r["history"][-1].get("youpinSell") or 0))], 55)
        _keep_top_both([r for r in clean_all if r.get("history") and pred(float(r["history"][-1].get("youpinSell") or 0))], 55)

    # 4. 6 种磨损 × (raw + clean)
    for wear_name in ("崭新出厂", "略有磨损", "久经沙场", "破损不堪", "战痕累累", "无涂装"):
        _keep_top_both([r for r in records if r.get("wear") == wear_name], 55)
        _keep_top_both([r for r in clean_all if r.get("wear") == wear_name], 55)

    # 5. 涨跌金额榜 Top 55 (raw + clean) & 振幅榜 Top 55
    for pool in (records, clean_all):
        for r in sorted(pool, key=lambda x: abs(_item_daily_delta(x)), reverse=True)[:55]:
            keep_ids.add(r["id"])
        for r in sorted(pool, key=lambda x: abs(_item_daily_pct(x)), reverse=True)[:55]:
            keep_ids.add(r["id"])

    kept = [r for r in records if r["id"] in keep_ids]
    print(f"[CSQAQ] 智能多筛选保底裁剪：原始候选 {len(records)} 件 -> 保留 {len(kept)} 件（确保各品类/暗金/防虚标/成交量筛选均尽量满 50 件）")
    return kept


def enrich_7d_volumes(
    headers: dict[str, str],
    records: list[dict[str, Any]],
    cloud_watchlist: list[dict[str, Any]],
) -> tuple[int, int, dict[str, dict[str, Any]]]:
    """为榜单与云端自选补充真实近7天成交量（全品类日成交扫榜 + 14天滚动日缓存自动累计为精确7日总和）。"""
    t_str = today_str()
    week_cutoff = (now_bj().date() - datetime.timedelta(days=7)).isoformat()
    cache = load_volume_cache()

    # 1. 全品类 Steam 日成交量扫榜（覆盖全部武器大类 + 高价印花 + 探员 + 全网5元以上活跃饰品）
    swept_rows: dict[str, dict[str, Any]] = {}
    daily_map, _ = fetch_csqaq_daily_volume_map(headers, collected_rows=swept_rows)

    all_items = list(cloud_watchlist) + list(records)
    by_cid: dict[str, list[dict[str, Any]]] = {}
    for item in all_items:
        cid = str(item.get("csqaqId") or "")
        if not cid:
            continue
        by_cid.setdefault(cid, []).append(item)
        entry = cache.setdefault(cid, {})
        daily = entry.setdefault("daily", {})
        if cid in daily_map:
            daily[t_str] = daily_map[cid]
            entry["vol1d"] = daily_map[cid]
        elif t_str not in daily:
            daily[t_str] = 0
            entry["vol1d"] = 0

    # 同步保存高价印花与热门枪的日成交量进缓存
    for gid, v in daily_map.items():
        if gid not in by_cid:
            entry = cache.setdefault(gid, {})
            entry.setdefault("daily", {})[t_str] = v
            entry["vol1d"] = v

    # 2. 回填到每一条记录（累计满 4 天自动升级为真实多日累计，否则以真实 24h 成交 × 7 估算）
    exact_count = 0
    est_count = 0
    for cid, items_list in by_cid.items():
        entry = cache.get(cid) or {}
        v1 = entry.get("vol1d")
        daily = entry.get("daily") or {}
        week_vals = [int(v) for d, v in daily.items() if d >= week_cutoff and v is not None]

        if len(week_vals) >= 4:
            v7 = sum(week_vals[-7:])
            src = "accum"
            exact_count += 1
        elif v1 is not None:
            v7 = int(v1) * 7
            src = "est"
            est_count += 1
        else:
            v7 = 0
            v1 = 0
            src = "est"
            est_count += 1

        for it in items_list:
            it["vol1d"] = int(v1) if v1 is not None else 0
            it["vol7d"] = v7
            it["vol7dSource"] = src

    save_volume_cache(cache)
    print(f"[CSQAQ] 近7天成交量补充完成：多日真实累计={exact_count}件 | 24h扫榜估算={est_count}件 | 扫榜原始记录={len(swept_rows)}件")
    return exact_count, est_count, swept_rows


def _is_real_sticker_name(name: str) -> bool:
    s = (name or "").strip()
    return s.startswith("印花") or s.startswith("Sticker |")


def _sticker_effect_label(name: str) -> str:
    if "（全息）" in name or "(全息)" in name or "(Holo)" in name:
        return "全息"
    if "（金色）" in name or "(金色)" in name or "(Gold)" in name:
        return "金色"
    if "（闪亮）" in name or "(闪亮)" in name or "(Foil)" in name:
        return "闪亮"
    if "（闪耀）" in name or "(闪耀)" in name or "(Glitter)" in name:
        return "闪耀"
    if "（透镜）" in name or "(透镜)" in name or "(Lenticular)" in name:
        return "透镜"
    return "普通"


def _sticker_copy_keyword(name: str) -> str:
    s = (name or "").strip()
    for prefix in ("印花 | ", "印花| ", "印花 |", "印花|", "Sticker | "):
        if s.startswith(prefix):
            return s[len(prefix) :].strip()
    return s


def _calc_vol7d_from_cache(cid: str, vol_cache: dict[str, dict[str, Any]], fallback_vol1d: int | None = None) -> int:
    week_cutoff = (now_bj().date() - datetime.timedelta(days=7)).isoformat()
    entry = vol_cache.get(cid) or {}
    daily = entry.get("daily") or {}
    week_vals = [int(v) for d, v in daily.items() if d >= week_cutoff and v is not None]
    if len(week_vals) >= 4:
        return sum(week_vals[-7:])
    v1 = entry.get("vol1d")
    if v1 is not None:
        return int(v1) * 7
    if fallback_vol1d is not None:
        return int(fallback_vol1d) * 7
    return 0


def _normalize_sticker_key(name: str) -> str:
    """规范化印花名称键，兼容全角/半角括号、竖线空格与是否带「印花 | 」前缀，确保油猴脚本 100% 精准命中。"""
    s = _sticker_copy_keyword(name)
    s = s.replace("（", "(").replace("）", ")").replace("｜", "|")
    s = "|".join(part.strip() for part in s.split("|"))
    s = " ".join(s.split()).strip().lower()
    return s


def build_and_save_sticker_prices(
    raw_records: list[dict[str, Any]],
    swept_rows: dict[str, dict[str, Any]] | None = None,
    watchlist_items: list[dict[str, Any]] | None = None,
) -> tuple[int, int]:
    """生成供浏览器油猴脚本使用的实时印花价目表 data/sticker_prices.json（每2小时同步 CSQAQ 实价）。"""
    yyyp_map = load_yyyp_id_map()
    vol_cache = load_volume_cache()
    hot_set = set(HOT_STICKER_GUNS)

    # key -> (price, priority_score)
    price_map: dict[str, tuple[float, int]] = {}
    gun_by_weapon: dict[str, dict[str, dict[str, Any]]] = {g: {} for g in HOT_STICKER_GUNS}

    def _ingest_entry(
        cid: str,
        name: str,
        price: float,
        sell_num: int,
        vol7d: int,
        yyyp_id: int | None,
        prio: int,
    ) -> None:
        if not name or price <= 0:
            return
        yid = yyyp_id if (yyyp_id and yyyp_id > 0) else (yyyp_map.get(cid) if cid else None)

        # 1. 印花价格表（>= ¥1 全收，高价 >= ¥100 优先保留最新实价）
        if _is_real_sticker_name(name):
            if price >= 1.0:
                k = _normalize_sticker_key(name)
                if k:
                    prev = price_map.get(k)
                    if prev is None or prio > prev[1] or (prio == prev[1] and price > 0):
                        price_map[k] = (round2(price), prio)
            return

        # 2. 10 把热门枪的已映射直达皮肤（供油猴脚本悬浮条一键切换枪皮）
        weapon = infer_weapon(name)
        if weapon in hot_set and yid and yid > 0:
            prev_g = gun_by_weapon[weapon].get(cid or name)
            if prev_g is None or sell_num > prev_g.get("sn", 0) or vol7d > prev_g.get("v7", 0):
                gun_by_weapon[weapon][cid or name] = {
                    "n": name,
                    "p": round2(price),
                    "y": int(yid),
                    "sn": int(sell_num or 0),
                    "v7": int(vol7d or 0),
                }

    # 先读历史 sticker_prices.json 做兜底保留（避免某次扫榜漏掉低频高价印花）
    if STICKER_PRICES_FILE.exists():
        try:
            old_data = json.loads(STICKER_PRICES_FILE.read_text(encoding="utf-8"))
            old_prices = old_data.get("prices") if isinstance(old_data, dict) else None
            if isinstance(old_prices, dict):
                for k, v in old_prices.items():
                    pv = round2(v)
                    if k and pv >= 1.0:
                        price_map[str(k)] = (pv, 0)
        except Exception:
            pass

    # 来源 1：本地词典 catalog.json（优先级 1）
    if CATALOG_FILE.exists():
        try:
            cat_rows = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
            if isinstance(cat_rows, list):
                for row in cat_rows:
                    if not isinstance(row, dict):
                        continue
                    cid = str(row.get("id") or "").strip()
                    name = str(row.get("n") or "").strip()
                    price = round2(row.get("p") or 0)
                    yid = _safe_int_val(row.get("y"))
                    _ingest_entry(cid, name, price, 0, _calc_vol7d_from_cache(cid, vol_cache), yid, prio=1)
        except Exception:
            pass

    # 来源 2：本轮规范化记录 + 自选监控（优先级 2）
    for it in list(raw_records) + list(watchlist_items or []):
        cid = str(it.get("csqaqId") or "").strip()
        hist = it.get("history") or []
        sell = round2(hist[-1].get("youpinSell") or 0) if hist else 0.0
        _ingest_entry(
            cid,
            str(it.get("name") or ""),
            sell,
            int(it.get("sellNum") or 0),
            int(it.get("vol7d") or _calc_vol7d_from_cache(cid, vol_cache)),
            _safe_int_val(it.get("yyypId")),
            prio=2,
        )

    # 来源 3：最新扫榜原始行（含高价印花专属扫榜，最高优先级 3）
    for gid, g in (swept_rows or {}).items():
        name = str(g.get("name") or "").strip()
        sell = round2(g.get("yyyp_sell_price") or g.get("buff_sell_price") or g.get("sell_price") or 0)
        sell_num = int(g.get("yyyp_sell_num") or g.get("buff_sell_num") or 0)
        v1 = _safe_int_val(g.get("turnover_number"))
        v7 = _calc_vol7d_from_cache(gid, vol_cache, fallback_vol1d=v1)
        yid = _safe_int_val(g.get("yyyp_id"))
        _ingest_entry(gid, name, sell, sell_num, v7, yid, prio=3)

    prices_out = {k: v[0] for k, v in sorted(price_map.items(), key=lambda kv: kv[1][0], reverse=True)}
    ge100_count = sum(1 for p in prices_out.values() if p >= 100.0)

    # 每把热门枪保留最多 12 款带真实悠悠直达链接的热门/高流动性皮肤，供油猴脚本快捷切换
    hot_guns_out: dict[str, list[dict[str, Any]]] = {}
    for gname in HOT_STICKER_GUNS:
        items = sorted(
            gun_by_weapon[gname].values(),
            key=lambda x: (x.get("sn", 0), x.get("v7", 0), -x.get("p", 0)),
            reverse=True,
        )[:12]
        hot_guns_out[gname] = [{"n": x["n"], "p": x["p"], "y": x["y"]} for x in items]

    payload = {
        "updatedAt": now_bj().strftime("%Y-%m-%d %H:%M:%S (北京时间)"),
        "count": len(prices_out),
        "ge100Count": ge100_count,
        "prices": prices_out,
        "hotGuns": hot_guns_out,
    }
    STICKER_PRICES_FILE.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"[StickerPrices] 油猴贴纸价目表已生成：共 {len(prices_out)} 张印花（其中 >=100元 {ge100_count} 张）")
    return len(prices_out), ge100_count


def load_yyyp_id_map() -> dict[str, int]:
    """读取持久化缓存 data/yyyp_id_map.json（CSQAQ ID -> 悠悠有品真实 templateId，永久有效）。"""
    out: dict[str, int] = {}
    if YYYP_ID_MAP_FILE.exists():
        try:
            raw = json.loads(YYYP_ID_MAP_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    iv = _safe_int_val(v)
                    if k and iv and iv > 0:
                        out[str(k)] = iv
        except Exception:
            pass
    return out


def save_yyyp_id_map(mp: dict[str, int]) -> None:
    YYYP_ID_MAP_FILE.write_text(
        json.dumps(mp, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
        encoding="utf-8",
    )


def enrich_yyyp_ids(
    headers: dict[str, str],
    records: list[dict[str, Any]],
    watchlist_items: list[dict[str, Any]],
    max_single_fetch: int = MAX_YYYP_ID_FETCH,
    yyyp_hist: dict[str, dict[str, float]] | None = None,
) -> tuple[int, int]:
    """为饰品回填悠悠有品真实 templateId（yyyp_id），同时顺手回收官方 yyyp_sell_price_1 补齐昨日悠悠底价。"""
    id_map = load_yyyp_id_map()
    all_items = records + watchlist_items
    by_cid_items: dict[str, list[dict[str, Any]]] = {}
    for it in all_items:
        cid = str(it.get("csqaqId") or "").strip()
        if cid:
            by_cid_items.setdefault(cid, []).append(it)
            yid = _safe_int_val(it.get("yyypId"))
            if yid and yid > 0:
                id_map[cid] = yid

    # 1. 尝试利用 CSQAQ /api/v1/info/exchange_detail 批量接口快速收割一批 yyyp_id（每次只需 ~1 秒）
    bulk_added = 0
    for page_idx in range(1, 7):
        try:
            time.sleep(1.1)
            _, raw_text = http_post_json(
                "https://api.csqaq.com/api/v1/info/exchange_detail",
                headers=headers,
                payload={
                    "page_index": page_idx,
                    "res": 0,
                    "platforms": "BUFF-YYYP",
                    "sort_by": 0,
                    "min_price": 1,
                    "max_price": 500000,
                    "turnover": 1,
                },
                timeout=20,
            )
            payload = json.loads(raw_text)
            if payload.get("code") != 200:
                break
            rows = payload.get("data")
            if not isinstance(rows, list) or not rows:
                break
            for row in rows:
                if not isinstance(row, dict):
                    continue
                cid = str(row.get("id") or "").strip()
                yid = _safe_int_val(row.get("yyyp_id"))
                if cid and yid and yid > 0 and cid not in id_map:
                    id_map[cid] = yid
                    bulk_added += 1
        except Exception as exc:
            print(f"[CSQAQ] exchange_detail 批量收割第 {page_idx} 页跳过: {exc}")
            break

    # 2. 按优先级队列，对尚未缓存 yyyp_id 的高优先级饰品逐个查 /api/v1/info/good（永久缓存，查一次终身受用）
    priority_cids: list[str] = []
    seen_q: set[str] = set()

    def _enqueue(items_seq: list[dict[str, Any]]) -> None:
        for it in items_seq:
            cid = str(it.get("csqaqId") or "").strip()
            if cid and cid not in id_map and cid not in seen_q:
                seen_q.add(cid)
                priority_cids.append(cid)

    # 优先级 1：所有用户自选监控饰品（100% 优先直达）
    _enqueue(watchlist_items)

    # 优先级 2：全市场涨幅 Top 60 + 跌幅 Top 60（含“过滤疑似虚标”后的 Top 60）
    clean_records = [r for r in records if not is_fake_ask_item(r)]
    _enqueue(sorted(clean_records, key=_item_daily_pct, reverse=True)[:60])
    _enqueue(sorted(clean_records, key=_item_daily_pct)[:60])
    _enqueue(sorted(records, key=_item_daily_pct, reverse=True)[:60])
    _enqueue(sorted(records, key=_item_daily_pct)[:60])

    # 优先级 3：8 大品类各自涨跌前排轮询补齐，几轮自动更新后即可覆盖全池
    cats = ["刀具", "手套", "步枪", "狙击枪", "手枪", "微冲/霰弹", "印花/箱子", "探员"]
    cat_buckets: list[list[dict[str, Any]]] = []
    for c in cats:
        sub = [r for r in clean_records if r.get("category") == c]
        if not sub:
            sub = [r for r in records if r.get("category") == c]
        top_g = sorted(sub, key=_item_daily_pct, reverse=True)[:50]
        top_l = sorted(sub, key=_item_daily_pct)[:50]
        merged_c: list[dict[str, Any]] = []
        for idx_i in range(max(len(top_g), len(top_l))):
            if idx_i < len(top_g):
                merged_c.append(top_g[idx_i])
            if idx_i < len(top_l):
                merged_c.append(top_l[idx_i])
        cat_buckets.append(merged_c)
    max_bucket_len = max((len(b) for b in cat_buckets), default=0)
    for idx_i in range(max_bucket_len):
        for b in cat_buckets:
            if idx_i < len(b):
                _enqueue([b[idx_i]])

    y_str = (now_bj().date() - datetime.timedelta(days=1)).isoformat()
    single_added = 0
    prev_backfilled = 0
    consecutive_errors = 0
    start_ts = time.monotonic()
    for cid in priority_cids[:max_single_fetch]:
        if time.monotonic() - start_ts > 220:
            break
        try:
            time.sleep(1.05)
            url = f"https://api.csqaq.com/api/v1/info/good?id={urllib.request.quote(cid)}"
            _, raw_text = http_get_json(url, headers=headers, timeout=20)
            payload = json.loads(raw_text)
            if payload.get("code") != 200:
                consecutive_errors += 1
                if consecutive_errors >= 4:
                    print(f"[CSQAQ] yyyp_id 单品补齐连续异常，提前结束本轮: {raw_text[:120]}")
                    break
                continue
            info = (payload.get("data") or {}).get("goods_info") or payload.get("data")
            if isinstance(info, dict):
                yid = _safe_int_val(info.get("yyyp_id"))
                if yid and yid > 0:
                    id_map[cid] = yid
                    single_added += 1
                # 顺手利用单品详情返回的官方悠悠昨日变动，补齐昨日悠悠底价
                curr_yy = round2(info.get("yyyp_sell_price") or 0)
                if curr_yy > 0:
                    api_prev = extract_official_yyyp_prev(info, curr_yy)
                    if api_prev is not None:
                        if yyyp_hist is not None:
                            record_yyyp_price(yyyp_hist, cid, y_str, api_prev)
                        for it in by_cid_items.get(cid, []):
                            if it.get("prevSource") == "new_today" and len(it.get("history") or []) >= 2:
                                it["history"][-2]["youpinSell"] = api_prev
                                it["history"][-2]["youpinBuy"] = round2(api_prev * 0.94)
                                it["prevSource"] = "yyyp_api"
                                prev_backfilled += 1
            consecutive_errors = 0
        except Exception as exc:
            consecutive_errors += 1
            if consecutive_errors >= 4:
                print(f"[CSQAQ] yyyp_id 单品补齐网络异常，提前结束本轮: {exc}")
                break

    save_yyyp_id_map(id_map)

    # 回填到内存中的所有饰品对象
    covered = 0
    for it in all_items:
        cid = str(it.get("csqaqId") or "").strip()
        if cid and cid in id_map:
            it["yyypId"] = id_map[cid]
            covered += 1

    print(f"[CSQAQ] 悠悠有品商品直达 ID(yyyp_id) 同步完成：本轮批量+{bulk_added} / 单品+{single_added} / 顺手补齐悠悠昨日价+{prev_backfilled} | 缓存总计={len(id_map)} | 当前池已覆盖={covered}/{len(all_items)}")
    return covered, len(id_map)


def fetch_csqaq_single_good(
    headers: dict[str, str],
    csqaq_id: str,
    existing_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """按 CSQAQ 商品 ID 精准拉取单件饰品的悠悠有品实时行情与近7天成交量（用于追踪不在 Top 50 里的自选饰品）。"""
    time.sleep(1.1)
    url = f"https://api.csqaq.com/api/v1/info/good?id={urllib.request.quote(str(csqaq_id))}"
    _, raw_text = http_get_json(url, headers=headers, timeout=25)
    payload = json.loads(raw_text)
    if payload.get("code") != 200:
        raise RuntimeError(f"CSQAQ good?id={csqaq_id} 返回异常: {raw_text[:200]}")
    info = (payload.get("data") or {}).get("goods_info") or payload.get("data")
    if not isinstance(info, dict):
        return None
    t_str = today_str()
    y_str = (now_bj().date() - datetime.timedelta(days=1)).isoformat()
    item = normalize_csqaq_item(info, existing_by_id, t_str, y_str, require_yyyp=False)
    if item:
        res = fetch_csqaq_7d_volume_chart(headers, str(csqaq_id))
        if res is not None:
            v7, v1 = res
            item["vol7d"] = v7
            item["vol1d"] = item.get("vol1d") if item.get("vol1d") is not None else v1
            item["vol7dSource"] = "chart"
    return item


def load_watchlist_config() -> list[dict[str, Any]]:
    if WATCHLIST_FILE.exists():
        try:
            data = json.loads(WATCHLIST_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    return []


def fetch_cloud_watchlist(
    headers: dict[str, str],
    by_id: dict[str, dict[str, Any]],
    existing_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """拉取 data/watchlist.json 中用户自定义关注的所有饰品（即使不在 Top 50 中也每2小时精准追踪）。"""
    cfg = load_watchlist_config()
    if not cfg:
        return []
    out: list[dict[str, Any]] = []
    for entry in cfg:
        cid = str(entry.get("csqaqId") or "").strip()
        if not cid:
            continue
        item_id = f"csqaq_{cid}"
        if item_id in by_id:
            item = dict(by_id[item_id])
        else:
            try:
                fetched = fetch_csqaq_single_good(headers, cid, existing_by_id)
                if fetched:
                    item = fetched
                    print(f"[CSQAQ] 自选单品追踪成功: {item['name']} -> ¥{item['history'][-1]['youpinSell']}")
                elif item_id in existing_by_id:
                    item = dict(existing_by_id[item_id])
                else:
                    continue
            except Exception as exc:
                print(f"[CSQAQ] 自选单品 id={cid} 拉取失败: {exc}")
                if item_id in existing_by_id:
                    item = dict(existing_by_id[item_id])
                else:
                    continue
        item["cloudWatchMeta"] = {
            "cost": round2(entry.get("cost") or 0),
            "buyAlert": round2(entry.get("buyAlert") or 0),
            "sellAlert": round2(entry.get("sellAlert") or 0),
        }
        out.append(item)
    return out


def update_searchable_catalog(records: list[dict[str, Any]], watchlist_items: list[dict[str, Any]]) -> int:
    """将每次抓取见过的真实饰品累积保存到紧凑词典 data/catalog.json，供前端自选页全库搜索使用。"""
    existing_map: dict[str, dict[str, Any]] = {}
    if CATALOG_FILE.exists():
        try:
            old = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
            if isinstance(old, list):
                for row in old:
                    if isinstance(row, dict) and row.get("id"):
                        existing_map[str(row["id"])] = row
        except Exception:
            pass

    yyyp_map = load_yyyp_id_map()
    for r in records + watchlist_items:
        cid = str(r.get("csqaqId") or "")
        if not cid:
            continue
        latest_price = r["history"][-1]["youpinSell"] if r.get("history") else 0
        old_entry = existing_map.get(cid) or {}
        yid = _safe_int_val(r.get("yyypId")) or yyyp_map.get(cid) or _safe_int_val(old_entry.get("y"))
        entry = {
            "id": cid,
            "n": r["name"],
            "w": r.get("wear", ""),
            "c": r.get("category", ""),
            "s": r.get("stattrak", "normal"),
            "p": latest_price,
        }
        if yid and yid > 0:
            entry["y"] = yid
        existing_map[cid] = entry

    # 给词典里尚未写入 y 的历史条目也同步补上已缓存的 yyyp_id
    for cid, entry in existing_map.items():
        if not entry.get("y") and cid in yyyp_map:
            entry["y"] = yyyp_map[cid]

    catalog_list = sorted(existing_map.values(), key=lambda x: x.get("p", 0), reverse=True)
    CATALOG_FILE.write_text(json.dumps(catalog_list, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return len(catalog_list)


def fetch_csqaq_real(api_token: str, existing_by_id: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int, str]:
    """从 CSQAQ 免费开放排行榜 API 分别对全市场及 8 大细分品类、区分普通/暗金(StatTrak™)各自拉取真正的每日涨幅 Top 50 与跌幅 Top 50。"""
    headers = {"ApiToken": api_token, "Content-Type": "application/json"}

    # 1. 自动绑定当前云端运行 IP 到白名单
    try:
        bind_status, bind_text = http_post_json(
            "https://api.csqaq.com/api/v1/sys/bind_local_ip",
            headers=headers,
            payload={},
            timeout=15,
        )
        print(f"[CSQAQ] 绑定白名单 IP 状态: {bind_status} -> {bind_text[:180]}")
    except Exception as exc:
        print(f"[CSQAQ] 自动绑定 IP 提示（继续尝试拉取）: {exc}")

    # 2. 全市场 + 8大品类（区分不带计数器[普通] vs 带计数器[暗金 StatTrak™]）深度直排抓取计划
    #    每次单请求拉取 300~500 条（不增加 API 请求次数！），确保过滤虚标/成交量/在售量/价位后依然稳稳满 50 件
    #    tuple: (label, forced_cat, type_filter, quality_filter, min_price, min_sell_num, page_size)
    category_plans: list[tuple[str, str | None, list[str] | None, list[str] | None, float, int, int]] = [
        ("全部-普通", None, None, ["normal", "unusual"], MIN_PRICE, MIN_SELL_NUM, 500),
        ("全部-暗金", None, None, ["strange", "unusual_strange"], MIN_PRICE, 5, 500),
        ("刀具-普通", "刀具", ["不限_匕首"], ["unusual"], 100, 5, 450),
        ("刀具-暗金", "刀具", ["不限_匕首"], ["unusual_strange"], 100, 3, 500),
        ("手套", "手套", ["不限_手套"], ["unusual"], 100, 5, 350),
        ("步枪-普通", "步枪", ["AK-47", "M4A1 消音版", "M4A4", "AUG", "SG 553", "法玛斯", "加利尔AR"], ["normal"], 5, 10, 400),
        ("步枪-暗金", "步枪", ["AK-47", "M4A1 消音版", "M4A4", "AUG", "SG 553", "法玛斯", "加利尔AR"], ["strange"], 5, 5, 400),
        ("狙击枪-普通", "狙击枪", ["AWP", "SSG 08", "SCAR-20", "G3SG1"], ["normal"], 5, 10, 350),
        ("狙击枪-暗金", "狙击枪", ["AWP", "SSG 08", "SCAR-20", "G3SG1"], ["strange"], 5, 5, 350),
        ("手枪-普通", "手枪", ["不限_手枪"], ["normal"], 5, 10, 400),
        ("手枪-暗金", "手枪", ["不限_手枪"], ["strange"], 5, 5, 400),
        ("微冲/霰弹-普通", "微冲/霰弹", ["不限_微型冲锋枪", "XM1014", "MAG-7", "截短霰弹枪", "新星", "M249", "内格夫"], ["normal"], 5, 10, 400),
        ("微冲/霰弹-暗金", "微冲/霰弹", ["不限_微型冲锋枪", "XM1014", "MAG-7", "截短霰弹枪", "新星", "M249", "内格夫"], ["strange"], 5, 5, 400),
        ("印花/箱子", "印花/箱子", ["不限_武器箱", "印花", "音乐盒", "收藏品", "布章", "通行证"], None, 5, 20, 500),
        ("探员", "探员", ["不限_探员"], None, 5, 5, 100),
    ]

    tagged_rows: list[tuple[str | None, dict[str, Any]]] = []
    for cat_label, forced_cat, type_filter, quality_filter, min_p, min_n, p_size in category_plans:
        for sort_key in ("价格_价格上升(百分比)_近1天", "价格_价格下降(百分比)_近1天"):
            _, rows = fetch_csqaq_rank_batch(
                headers,
                sort_key,
                pages=1,
                page_size=p_size,
                min_price=min_p,
                min_sell_num=min_n,
                type_filter=type_filter,
                quality_filter=quality_filter,
                label=cat_label,
            )
            for r in rows:
                tagged_rows.append((forced_cat, r))

    # 额外补充全市场 1日涨跌金额（¥）Top 250（过滤虚标后依然稳稳满 50）
    for sort_key in ("价格_价格上升(金额)_近1天", "价格_价格下降(金额)_近1天"):
        _, rows = fetch_csqaq_rank_batch(
            headers,
            sort_key,
            pages=1,
            page_size=250,
            min_price=100,
            min_sell_num=5,
            type_filter=None,
            quality_filter=None,
            label="全网金额",
        )
        for r in rows:
            tagged_rows.append((None, r))

    if not tagged_rows:
        raise RuntimeError("CSQAQ /api/v1/info/get_rank_list 未返回有效数据，请检查 ApiToken 权限与频率限制")

    t_str = today_str()
    y_str = (now_bj().date() - datetime.timedelta(days=1)).isoformat()
    yyyp_hist = load_yyyp_price_history()
    by_id: dict[str, dict[str, Any]] = {}

    for forced_cat, g in tagged_rows:
        gid = str(g.get("id") or "")
        if not gid:
            continue
        item_id = f"csqaq_{gid}"
        if item_id in by_id:
            if forced_cat and by_id[item_id]["category"] != forced_cat:
                by_id[item_id]["category"] = forced_cat
            continue
        norm = normalize_csqaq_item(g, existing_by_id, t_str, y_str, forced_cat=forced_cat, yyyp_hist=yyyp_hist, require_yyyp=True)
        if norm:
            by_id[item_id] = norm

    # 3. 同步拉取本地 watchlist.json 与 Supabase 多用户云端自选清单中的自定义饰品（支持不在 Top 50 里的任意饰品！）
    cloud_watchlist = fetch_cloud_watchlist(headers, by_id, existing_by_id)
    sb_watched_items = fetch_supabase_multiuser_watchlist(headers, by_id, existing_by_id)
    for w_it in cloud_watchlist + sb_watched_items:
        w_cid = str(w_it.get("csqaqId") or "")
        w_hist = w_it.get("history") or []
        if w_cid and w_hist:
            record_yyyp_price(yyyp_hist, w_cid, t_str, w_hist[-1].get("youpinSell") or 0)

    raw_records = list(by_id.values())

    # 4. 全品类 Steam 成交量扫榜回填（用于近7天成交量展示、防虚标筛选，并同时并入全网活跃悠悠有品饰品，避免漏掉悠悠独涨/独跌饰品）
    exact_vol_cnt, est_vol_cnt, swept_rows = enrich_7d_volumes(headers, raw_records, cloud_watchlist + sb_watched_items)

    # 4.1 将全品类扫榜拉到的活跃悠悠饰品也记入悠悠历史库并并入候选池，按真实悠悠昨日价计算涨跌幅！
    vol_cache = load_volume_cache()
    swept_added = 0
    for gid, g in swept_rows.items():
        raw_yy = round2(g.get("yyyp_sell_price") or 0)
        if raw_yy <= 0:
            continue
        record_yyyp_price(yyyp_hist, gid, t_str, raw_yy)
        item_id = f"csqaq_{gid}"
        if item_id in by_id:
            continue
        norm = normalize_csqaq_item(g, existing_by_id, t_str, y_str, forced_cat=None, yyyp_hist=yyyp_hist, require_yyyp=True)
        if norm:
            v1_raw = _safe_int_val(g.get("turnover_number"))
            norm["vol1d"] = v1_raw if v1_raw is not None else 0
            norm["vol7d"] = _calc_vol7d_from_cache(gid, vol_cache, fallback_vol1d=v1_raw)
            norm["vol7dSource"] = "exact" if len((vol_cache.get(gid) or {}).get("daily") or {}) >= 4 else "est"
            by_id[item_id] = norm
            swept_added += 1

    raw_records = list(by_id.values())
    real_prev_cnt = sum(1 for r in raw_records if r.get("prevSource") in ("yyyp_real", "yyyp_api"))
    print(f"[CSQAQ] 悠悠有品真实昨日价校准完成：并入活跃扫榜+{swept_added}件 | 总候选={len(raw_records)}件 | 已验证悠悠昨日价={real_prev_cnt}/{len(raw_records)}件")

    # 4.2 回填悠悠有品真实 templateId（yyyp_id）并顺手用官方 yyyp_sell_price_1 补齐昨日价
    yyyp_covered, yyyp_total = enrich_yyyp_ids(headers, raw_records, cloud_watchlist + sb_watched_items, yyyp_hist=yyyp_hist)

    # 4.25 持久化今日所有饰品的真实悠悠有品在售底价（供明日精准对比，绝不混用 BUFF 涨跌幅）
    save_yyyp_price_history(yyyp_hist)

    # 4.3 生成供浏览器油猴脚本使用的实时印花价目表 data/sticker_prices.json
    build_and_save_sticker_prices(raw_records, swept_rows, cloud_watchlist + sb_watched_items)

    # 4.5 若已配置 Supabase，把所有注册用户关注的饰品最新实价写回 public.watched_prices，并检查是否触发「预期出售价」邮件提醒
    upsert_supabase_watched_prices(sb_watched_items)
    check_and_send_target_sell_emails(raw_records + sb_watched_items)

    # 5. 先把全部扫描到的数千件真实饰品录入本地搜索词典 data/catalog.json，再执行多筛选满50保底裁剪
    catalog_total = update_searchable_catalog(raw_records, cloud_watchlist + sb_watched_items)
    records = prune_market_pool(raw_records)

    cat_counts: dict[str, int] = {}
    st_counts = {"normal": 0, "stattrak": 0, "souvenir": 0}
    for r in records:
        cat_counts[r["category"]] = cat_counts.get(r["category"], 0) + 1
        st_counts[r["stattrak"]] = st_counts.get(r["stattrak"], 0) + 1

    scope_desc = f"全市场深度扫描 {len(raw_records)} 件（精选入库 {len(records)} 件 · 严格按悠悠有品自身昨/今底价对比）· 8大品类区分普通/暗金满 50 保底"
    print(f"[CSQAQ] 深度抓取完成：扫描 {len(raw_records)} 件 -> 入库 {len(records)} 件 | 分类={cat_counts} | 计数器={st_counts} | 成交量(累计={exact_vol_cnt}/24h估算={est_vol_cnt}) | 悠悠直达ID(池={yyyp_covered}/总缓存={yyyp_total}) | 多用户自选={len(sb_watched_items)} | 词典总计={catalog_total}")
    return records, cloud_watchlist, len(raw_records), scope_desc


def _get_supabase_admin_cfg() -> tuple[str, str]:
    sb_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    sb_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not sb_url:
        cfg_file = DATA_DIR / "auth_config.json"
        if cfg_file.exists():
            try:
                sb_url = str(json.loads(cfg_file.read_text(encoding="utf-8")).get("supabaseUrl") or "").strip().rstrip("/")
            except Exception:
                pass
    return sb_url, sb_key


def _sb_admin_headers(sb_key: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    h = {"apikey": sb_key, "Content-Type": "application/json"}
    # 新版 sb_secret_ 密钥不能放在 Authorization: Bearer（非 JWT），旧版 eyJ... service_role JWT 才需要 Bearer
    if not sb_key.startswith("sb_secret_"):
        h["Authorization"] = f"Bearer {sb_key}"
    if extra:
        h.update(extra)
    return h


def fetch_supabase_multiuser_watchlist(
    headers: dict[str, str],
    by_id: dict[str, dict[str, Any]],
    existing_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """读取 Supabase user_watchlists 中所有注册用户关注的去重饰品 ID，并拉取不在今日池中的最新悠悠实价。"""
    sb_url, sb_key = _get_supabase_admin_cfg()
    if not sb_url or not sb_key:
        return []
    sb_headers = _sb_admin_headers(sb_key)
    try:
        _, raw = http_get_json(f"{sb_url}/rest/v1/user_watchlists?select=csqaq_id", headers=sb_headers, timeout=20)
        rows = json.loads(raw)
        cids = sorted({str(r.get("csqaq_id") or "").strip() for r in rows if isinstance(r, dict) and r.get("csqaq_id")})
    except Exception as exc:
        print(f"[Supabase] 读取多用户自选清单异常（跳过）: {exc}")
        return []

    if not cids:
        return []
    print(f"[Supabase] 发现所有注册用户共关注 {len(cids)} 件去重饰品，开始同步最新悠悠实价...")
    out: list[dict[str, Any]] = []
    extra_fetched = 0
    for cid in cids:
        item_id = f"csqaq_{cid}"
        if item_id in by_id:
            out.append(dict(by_id[item_id]))
            continue
        if extra_fetched >= 80:
            if item_id in existing_by_id:
                out.append(dict(existing_by_id[item_id]))
            continue
        try:
            fetched = fetch_csqaq_single_good(headers, cid, existing_by_id)
            if fetched:
                out.append(fetched)
                extra_fetched += 1
        except Exception as exc:
            print(f"[Supabase] 单品 id={cid} 拉取失败: {exc}")
    print(f"[Supabase] 多用户自选实价拉取完成：命中池内 {len(out) - extra_fetched} 件 + 单独实时拉取 {extra_fetched} 件")
    return out


def upsert_supabase_watched_prices(items: list[dict[str, Any]]) -> None:
    """将多用户自选饰品的最新行情写回 Supabase public.watched_prices，供所有登录用户秒开查看。"""
    if not items:
        return
    sb_url, sb_key = _get_supabase_admin_cfg()
    if not sb_url or not sb_key:
        return
    sb_headers = _sb_admin_headers(sb_key, {"Prefer": "resolution=merge-duplicates"})
    now_iso = now_bj().isoformat()
    payload = [
        {"csqaq_id": str(it["csqaqId"]), "item_json": it, "updated_at": now_iso}
        for it in items
        if it.get("csqaqId")
    ]
    for i in range(0, len(payload), 100):
        chunk = payload[i : i + 100]
        try:
            http_post_json(f"{sb_url}/rest/v1/watched_prices?on_conflict=csqaq_id", headers=sb_headers, payload=chunk, timeout=25)
        except Exception as exc:
            print(f"[Supabase] 写回 watched_prices 第 {i // 100 + 1} 批失败: {exc}")
    print(f"[Supabase] 已将 {len(payload)} 件多用户自选实时行情写回 watched_prices")


def _infer_smtp_host_port(smtp_user: str) -> tuple[str, int]:
    domain = smtp_user.split("@")[-1].lower().strip() if "@" in smtp_user else ""
    presets = {
        "qq.com": ("smtp.qq.com", 465),
        "foxmail.com": ("smtp.qq.com", 465),
        "163.com": ("smtp.163.com", 465),
        "126.com": ("smtp.126.com", 465),
        "yeah.net": ("smtp.yeah.net", 465),
        "gmail.com": ("smtp.gmail.com", 465),
        "outlook.com": ("smtp.office365.com", 587),
        "hotmail.com": ("smtp.office365.com", 587),
        "live.com": ("smtp.office365.com", 587),
        "icloud.com": ("smtp.mail.me.com", 587),
    }
    return presets.get(domain, ("", 465))


def send_email_notification(to_email: str, subject: str, html_body: str, text_body: str) -> bool:
    """发送提醒邮件：优先使用免费的 SMTP（QQ/163/Gmail等，自动识别服务器），也兼容 Resend API。"""
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_pass = os.getenv("SMTP_PASS", "").strip()
    resend_key = os.getenv("RESEND_API_KEY", "").strip()

    if smtp_user and smtp_pass:
        host = os.getenv("SMTP_HOST", "").strip()
        port_raw = os.getenv("SMTP_PORT", "").strip()
        auto_host, auto_port = _infer_smtp_host_port(smtp_user)
        host = host or auto_host
        port = int(port_raw) if port_raw.isdigit() else auto_port
        if not host:
            print(f"[Email] 无法根据 {smtp_user} 自动识别 SMTP 服务器，请在 GitHub Secrets 补充 SMTP_HOST")
            return False

        msg = MIMEMultipart("alternative")
        msg["Subject"] = str(Header(subject, "utf-8"))
        msg["From"] = formataddr((str(Header("悠悠有品 CS2 行情监控", "utf-8")), smtp_user))
        msg["To"] = to_email
        msg.attach(MIMEText(text_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=20) as srv:
                srv.login(smtp_user, smtp_pass)
                srv.sendmail(smtp_user, [to_email], msg.as_string())
        else:
            with smtplib.SMTP(host, port, timeout=20) as srv:
                srv.ehlo()
                srv.starttls()
                srv.login(smtp_user, smtp_pass)
                srv.sendmail(smtp_user, [to_email], msg.as_string())
        return True

    if resend_key:
        email_from = os.getenv("EMAIL_FROM", "").strip() or "CS2 悠悠行情监控 <onboarding@resend.dev>"
        http_post_json(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {resend_key}", "Content-Type": "application/json"},
            payload={
                "from": email_from,
                "to": [to_email],
                "subject": subject,
                "html": html_body,
                "text": text_body,
            },
            timeout=20,
        )
        return True

    return False


def _fetch_supabase_user_emails_map(sb_url: str, sb_key: str) -> dict[str, str]:
    """兜底读取 Supabase Auth 用户 ID -> 注册邮箱映射（用于兼容未写入 user_email 的旧自选行）。"""
    out: dict[str, str] = {}
    headers = {"apikey": sb_key, "Authorization": f"Bearer {sb_key}", "Content-Type": "application/json"}
    try:
        _, raw = http_get_json(f"{sb_url}/auth/v1/admin/users?page=1&per_page=1000", headers=headers, timeout=20)
        data = json.loads(raw)
        users = data.get("users") if isinstance(data, dict) else data
        if isinstance(users, list):
            for u in users:
                if isinstance(u, dict) and u.get("id") and u.get("email"):
                    out[str(u["id"])] = str(u["email"]).strip()
    except Exception as exc:
        print(f"[Email] 兜底读取 auth/admin/users 提示: {exc}")
    return out


def check_and_send_target_sell_emails(all_items: list[dict[str, Any]]) -> None:
    """检查所有注册用户设置了「预期出售价」的自选饰品，达到目标价时向注册邮箱发送提醒邮件（24小时内同目标不重复发送）。"""
    sb_url, sb_key = _get_supabase_admin_cfg()
    if not sb_url or not sb_key:
        return

    has_email_cfg = bool((os.getenv("SMTP_USER", "").strip() and os.getenv("SMTP_PASS", "").strip()) or os.getenv("RESEND_API_KEY", "").strip())
    sb_headers = _sb_admin_headers(sb_key)

    # 读取所有设置了 sell_alert > 0 的记录
    try:
        _, raw = http_get_json(
            f"{sb_url}/rest/v1/user_watchlists?sell_alert=gt.0&select=id,user_id,csqaq_id,skin_name,wear,cost,sell_alert,user_email,last_alert_target,last_alert_sent_at",
            headers=sb_headers,
            timeout=20,
        )
        rows = json.loads(raw)
    except Exception as exc:
        # 兼容尚未执行增量 ALTER TABLE 的旧表
        if "42703" in str(exc) or "column" in str(exc):
            try:
                _, raw = http_get_json(
                    f"{sb_url}/rest/v1/user_watchlists?sell_alert=gt.0&select=id,user_id,csqaq_id,skin_name,wear,cost,sell_alert",
                    headers=sb_headers,
                    timeout=20,
                )
                rows = json.loads(raw)
            except Exception as exc2:
                print(f"[Email] 读取预期出售价监控列表失败: {exc2}")
                return
        else:
            print(f"[Email] 读取预期出售价监控列表失败: {exc}")
            return

    if not isinstance(rows, list) or not rows:
        return

    price_by_cid: dict[str, dict[str, Any]] = {}
    for it in all_items:
        cid = str(it.get("csqaqId") or "").strip()
        if cid and it.get("history"):
            price_by_cid[cid] = it

    now_dt = now_bj()
    now_iso = now_dt.isoformat()
    auth_email_map: dict[str, str] | None = None
    grouped_hits: dict[str, list[dict[str, Any]]] = {}

    for row in rows:
        cid = str(row.get("csqaq_id") or "").strip()
        target = float(row.get("sell_alert") or 0)
        if not cid or target <= 0:
            continue
        item = price_by_cid.get(cid)
        if not item:
            continue
        latest_pt = item["history"][-1]
        curr_price = float(latest_pt.get("youpinSell") or 0)
        if curr_price < target:
            continue

        # 24 小时内同一目标价防重复骚扰
        last_target = float(row.get("last_alert_target") or 0)
        last_sent_raw = str(row.get("last_alert_sent_at") or "").strip()
        if last_sent_raw and abs(last_target - target) < 0.01:
            try:
                last_dt = datetime.datetime.fromisoformat(last_sent_raw.replace("Z", "+00:00"))
                if (now_dt.astimezone(datetime.timezone.utc) - last_dt.astimezone(datetime.timezone.utc)).total_seconds() < 24 * 3600:
                    continue
            except Exception:
                pass

        to_email = str(row.get("user_email") or "").strip()
        if not to_email:
            if auth_email_map is None:
                auth_email_map = _fetch_supabase_user_emails_map(sb_url, sb_key)
            to_email = auth_email_map.get(str(row.get("user_id") or ""), "")
        if not to_email:
            continue

        grouped_hits.setdefault(to_email, []).append({
            "row": row,
            "item": item,
            "curr_price": curr_price,
            "target": target,
            "cost": float(row.get("cost") or 0),
        })

    if not grouped_hits:
        print(f"[Email] 已巡检 {len(rows)} 条预期出售价监控，暂无新触发到价提醒。")
        return

    if not has_email_cfg:
        total_hits = sum(len(v) for v in grouped_hits.values())
        print(f"[Email] 检测到 {total_hits} 条饰品已达预期出售价，但 GitHub Secrets 尚未配置 SMTP_USER/SMTP_PASS（或 RESEND_API_KEY），跳过发信。")
        return

    site_url = os.environ.get("SITE_URL", "").strip() or "https://xgod.dpdns.org/"
    sent_users = 0
    for to_email, hits in grouped_hits.items():
        first_name = hits[0]["item"]["name"]
        if len(hits) == 1:
            subject = f"🎯 到价提醒：{first_name} 已达预期出售价 ¥{hits[0]['curr_price']:.2f}！"
        else:
            subject = f"🎯 到价提醒：你有 {len(hits)} 件 CS2 自选饰品已达预期出售价！"

        rows_html = []
        lines_txt = [f"你好！以下自选 CS2 饰品在悠悠有品的最新底价已达到你设定的预期出售价（检测时间：{now_dt.strftime('%Y-%m-%d %H:%M 北京时间')}）：\n"]
        for h in hits:
            it = h["item"]
            curr_p = h["curr_price"]
            tgt_p = h["target"]
            cost_p = h["cost"]
            vol7 = it.get("vol7d")
            vol_str = f"~{vol7} 件" if isinstance(vol7, int) else "--"
            if cost_p > 0:
                pnl = curr_p - cost_p
                roi = (pnl / cost_p) * 100.0
                pnl_html = f"<b style='color:{'#dc2626' if pnl >= 0 else '#16a34a'};'>{pnl:+.2f} ({roi:+.1f}%)</b><br/><span style='color:#6b7280;font-size:12px;'>购入 ¥{cost_p:.2f}</span>"
                pnl_txt = f" | 购入 ¥{cost_p:.2f} | 预计盈亏 {pnl:+.2f} ({roi:+.1f}%)"
            else:
                pnl_html = "<span style='color:#6b7280;'>未填购入价</span>"
                pnl_txt = ""

            rows_html.append(
                f"<tr>"
                f"<td style='padding:10px;border-bottom:1px solid #e5e7eb;'><b>{html_mod.escape(it['name'])}</b><br/><span style='color:#6b7280;font-size:12px;'>{html_mod.escape(it.get('wear', ''))}</span></td>"
                f"<td style='padding:10px;border-bottom:1px solid #e5e7eb;text-align:right;font-weight:700;color:#dc2626;'>¥{curr_p:.2f}</td>"
                f"<td style='padding:10px;border-bottom:1px solid #e5e7eb;text-align:right;'>≥ ¥{tgt_p:.2f}</td>"
                f"<td style='padding:10px;border-bottom:1px solid #e5e7eb;text-align:right;'>{pnl_html}</td>"
                f"<td style='padding:10px;border-bottom:1px solid #e5e7eb;text-align:right;color:#4b5563;'>{vol_str}</td>"
                f"</tr>"
            )
            lines_txt.append(f"- {it['name']} ({it.get('wear', '')})：当前 ¥{curr_p:.2f}（预期 ≥ ¥{tgt_p:.2f}）{pnl_txt} | 近7天成交 {vol_str}")

        lines_txt.append(f"\n查看完整实时看板：{site_url}")
        html_body = f"""
        <div style="font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;max-width:680px;margin:0 auto;padding:20px;color:#111827;">
          <h2 style="margin:0 0 8px;">🎯 悠悠有品 CS2 到价出售提醒</h2>
          <p style="margin:0 0 16px;color:#4b5563;font-size:14px;">检测时间：{now_dt.strftime('%Y-%m-%d %H:%M')}（北京时间）· 以下自选饰品已到达你设定的预期出售价：</p>
          <table style="width:100%;border-collapse:collapse;font-size:14px;border:1px solid #e5e7eb;border-radius:8px;overflow:hidden;">
            <thead>
              <tr style="background:#f9fafb;color:#374151;text-align:left;">
                <th style="padding:10px;border-bottom:1px solid #e5e7eb;">饰品 / 磨损</th>
                <th style="padding:10px;border-bottom:1px solid #e5e7eb;text-align:right;">悠悠当前底价</th>
                <th style="padding:10px;border-bottom:1px solid #e5e7eb;text-align:right;">预期出售价</th>
                <th style="padding:10px;border-bottom:1px solid #e5e7eb;text-align:right;">预计盈亏</th>
                <th style="padding:10px;border-bottom:1px solid #e5e7eb;text-align:right;">近7天成交</th>
              </tr>
            </thead>
            <tbody>{''.join(rows_html)}</tbody>
          </table>
          <div style="margin-top:18px;">
            <a href="{site_url}" style="display:inline-block;background:#2563eb;color:#ffffff;text-decoration:none;padding:10px 18px;border-radius:8px;font-weight:600;font-size:14px;">打开我的自选监控看板 ↗</a>
          </div>
          <p style="margin-top:16px;font-size:12px;color:#6b7280;">提示：同一目标价 24 小时内仅提醒一次；如需调整预期出售价或关闭提醒，可登录后在自选列表直接修改。</p>
        </div>
        """

        try:
            ok = send_email_notification(to_email, subject, html_body, "\n".join(lines_txt))
            if ok:
                sent_users += 1
                print(f"[Email] 已成功发送到价提醒邮件给 {to_email}（命中 {len(hits)} 件）")
                for h in hits:
                    row_id = h["row"].get("id")
                    if row_id is not None:
                        try:
                            http_patch_json(
                                f"{sb_url}/rest/v1/user_watchlists?id=eq.{row_id}",
                                headers=sb_headers,
                                payload={"last_alert_target": h["target"], "last_alert_sent_at": now_iso},
                                timeout=15,
                            )
                        except Exception as p_exc:
                            print(f"[Email] 更新去重标记失败 id={row_id}: {p_exc}")
        except Exception as exc:
            print(f"[Email] 发送到价邮件给 {to_email} 失败: {exc}")

    print(f"[Email] 本轮到价提醒邮件巡检完成：共发送 {sent_users} 位用户")


def fetch_steamdt_real(api_key: str, existing_market: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """从 SteamDT 开放平台批量查询内置 130 件热门饰品在悠悠有品的价格。"""
    market = existing_market if len(existing_market) >= 50 else build_seed_catalog()
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    t_str = today_str()

    hash_names = [m["hashName"] for m in market if m.get("hashName")]
    updated = 0
    for i in range(0, len(hash_names), 100):
        chunk = hash_names[i : i + 100]
        _, raw_text = http_post_json(
            "https://open.steamdt.com/open/cs2/v1/price/batch",
            headers=headers,
            payload={"marketHashNames": chunk},
            timeout=30,
        )
        payload = json.loads(raw_text)
        if not payload.get("success"):
            raise RuntimeError(f"SteamDT 返回错误: {payload}")
        for entry in payload.get("data") or []:
            target = next((m for m in market if m.get("hashName") == entry.get("marketHashName")), None)
            if not target:
                continue
            plats = {str(d.get("platform", "")).upper(): d for d in (entry.get("dataList") or [])}
            yy = plats.get("YOUPIN") or plats.get("YOUPIN898") or plats.get("UUYP") or {}
            buff = plats.get("BUFF") or plats.get("BUFF163") or {}
            steam = plats.get("STEAM") or {}
            sell = round2(yy.get("sellPrice") or 0)
            if sell <= 0:
                continue
            updated += 1
            target["sellNum"] = int(yy.get("sellCount") or target.get("sellNum") or 0)
            hist = target.setdefault("history", [])
            pt = {
                "date": t_str,
                "youpinSell": sell,
                "youpinBuy": round2(yy.get("biddingPrice") or sell * 0.94),
                "buffSell": round2(buff.get("sellPrice") or (hist[-1]["buffSell"] if hist else sell)),
                "steamSell": round2(steam.get("sellPrice") or (hist[-1]["steamSell"] if hist else sell * 1.3)),
                "source": "SteamDT",
            }
            if hist and hist[-1]["date"] == t_str:
                hist[-1] = pt
            else:
                hist.append(pt)
            target["history"] = hist[-MAX_HISTORY_DAYS:]

    print(f"[SteamDT] 成功更新 {updated}/{len(market)} 件饰品的悠悠有品价格")
    return market, len(market)


def compute_item_metrics(item: dict[str, Any]) -> tuple[float, float, float, float]:
    hist = item.get("history") or []
    latest = hist[-1]["youpinSell"] if hist else 0.0
    prev = hist[-2]["youpinSell"] if len(hist) >= 2 else latest
    delta = round2(latest - prev)
    pct = round((delta / prev) * 100.0, 2) if prev > 0 else 0.0
    return latest, prev, delta, pct


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    existing = load_existing_data()
    existing_market = existing.get("market") or []
    existing_by_id = {m["id"]: m for m in existing_market if isinstance(m, dict) and m.get("id")}
    prev_logs = existing.get("syncLogs") if isinstance(existing.get("syncLogs"), list) else []

    csqaq_token = os.getenv("CSQAQ_API_TOKEN", "").strip()
    steamdt_key = os.getenv("STEAMDT_API_KEY", "").strip()

    now_dt = now_bj()
    now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S (北京时间)")
    now_ts_ms = int(now_dt.timestamp() * 1000)

    mode = "demo"
    provider = "Demo"
    provider_label = "模拟演示数据（未接入真实 API）"
    total_scanned = 0
    market: list[dict[str, Any]] = []
    cloud_watchlist: list[dict[str, Any]] = existing.get("cloudWatchlist") or []
    verification: dict[str, Any] = {
        "verified": False,
        "status": "demo_unconfigured",
        "apiEndpoint": "未调用（未检测到 CSQAQ_API_TOKEN 或 STEAMDT_API_KEY）",
        "httpStatus": "未调用",
        "message": "当前仓库尚未配置真实行情 API Key，页面展示的是内置 130 件热门饰品的仿真行情，仅供体验功能。配置免费 CSQAQ ApiToken 后即可自动切换为悠悠有品真实价格。",
    }

    if csqaq_token:
        print("[MODE] 检测到 CSQAQ_API_TOKEN，开始由服务端对全市场+8大品类(含普通/暗金独立排行)抓取真实 Top 50...")
        try:
            existing_watch_by_id = {m["id"]: m for m in cloud_watchlist if isinstance(m, dict) and m.get("id")}
            merged_existing = {**existing_by_id, **existing_watch_by_id}
            market, cloud_watchlist, total_scanned, scope_desc = fetch_csqaq_real(csqaq_token, merged_existing)
            mode = "live"
            provider = "CSQAQ"
            provider_label = "CSQAQ 全品类+暗金直排（悠悠有品实价）"
            verification = {
                "verified": True,
                "status": "verified_live",
                "apiEndpoint": "https://api.csqaq.com/api/v1/info/get_rank_list",
                "httpStatus": "200 OK",
                "scope": scope_desc,
                "message": f"本次已通过 CSQAQ 服务端对全网 20,000+ 饰品按品类与计数器(普通/暗金)分别直排，收录 {total_scanned} 件异动饰品 + {len(cloud_watchlist)} 件自定义云端追踪饰品。",
            }
        except Exception as exc:
            print(f"[ERROR] CSQAQ 拉取失败: {exc}")
            market = existing_market if len(existing_market) >= 50 else build_seed_catalog()
            total_scanned = len(market)
            mode = "demo"
            provider = "CSQAQ (拉取异常)"
            provider_label = "接口拉取失败（保留上次数据）"
            verification = {
                "verified": False,
                "status": "fallback_error",
                "apiEndpoint": "https://api.csqaq.com/api/v1/info/get_rank_list",
                "httpStatus": "ERROR",
                "message": f"检测到 CSQAQ_API_TOKEN，但本次拉取失败：{exc}。请检查 Token 是否正确或额度是否有效。",
            }
    elif steamdt_key:
        print("[MODE] 检测到 STEAMDT_API_KEY，开始批量拉取悠悠有品真实行情...")
        try:
            market, total_scanned = fetch_steamdt_real(steamdt_key, existing_market)
            mode = "live"
            provider = "SteamDT"
            provider_label = "SteamDT 实时行情（悠悠有品实价）"
            verification = {
                "verified": True,
                "status": "verified_live",
                "apiEndpoint": "https://open.steamdt.com/open/cs2/v1/price/batch",
                "httpStatus": "200 OK",
                "message": f"本次已成功通过 SteamDT 官方开放接口批量拉取 {total_scanned} 件饰品的悠悠有品真实底价。",
            }
        except Exception as exc:
            print(f"[ERROR] SteamDT 拉取失败: {exc}")
            market = existing_market if len(existing_market) >= 50 else build_seed_catalog()
            total_scanned = len(market)
            mode = "demo"
            provider = "SteamDT (拉取异常)"
            provider_label = "接口拉取失败（保留上次数据）"
            verification = {
                "verified": False,
                "status": "fallback_error",
                "apiEndpoint": "https://open.steamdt.com/open/cs2/v1/price/batch",
                "httpStatus": "ERROR",
                "message": f"检测到 STEAMDT_API_KEY，但本次拉取失败：{exc}。请检查 Key 是否有效。",
            }
    else:
        print("[MODE] 未检测到 API Key，生成 130 件热门 CS2 饰品演示行情快照...")
        market = build_seed_catalog()
        total_scanned = len(market)

    # 计算涨幅 Top 50 和跌幅 Top 50 摘要
    ranked_rows = []
    for m in market:
        latest, prev, delta, pct = compute_item_metrics(m)
        ranked_rows.append((pct, delta, m["id"]))

    top50_gainers_ids = [r[2] for r in sorted(ranked_rows, key=lambda x: x[0], reverse=True)[:50]]
    top50_losers_ids = [r[2] for r in sorted(ranked_rows, key=lambda x: x[0])[:50]]

    # 计算下次 2 小时整点更新时间（北京时间偶数整点）
    next_hour = ((now_dt.hour // 2) + 1) * 2
    if next_hour >= 24:
        next_dt = (now_dt + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        next_dt = now_dt.replace(hour=next_hour, minute=0, second=0, microsecond=0)

    log_entry = {
        "time": now_str,
        "mode": mode,
        "provider": provider,
        "status": verification["httpStatus"],
        "scanned": total_scanned,
        "note": "真实悠悠有品行情同步成功" if mode == "live" else ("API 报错回退" if verification["status"] == "fallback_error" else "演示模式快照"),
    }
    sync_logs = ([log_entry] + prev_logs)[:12]

    output = {
        "mode": mode,
        "verified": bool(verification["verified"]),
        "provider": provider,
        "providerLabel": provider_label,
        "updateIntervalHours": 2,
        "updatedAt": now_str,
        "updatedTimestampMs": now_ts_ms,
        "nextUpdateAt": next_dt.strftime("%Y-%m-%d %H:%M (北京时间)"),
        "nextUpdateTimestampMs": int(next_dt.timestamp() * 1000),
        "date": today_str(),
        "totalScanned": total_scanned,
        "verification": verification,
        "syncLogs": sync_logs,
        "top50GainersIds": top50_gainers_ids,
        "top50LosersIds": top50_losers_ids,
        "cloudWatchlist": cloud_watchlist,
        "market": market,
    }

    LATEST_FILE.write_text(json.dumps(output, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"[DONE] 已写入 {LATEST_FILE} | 模式={mode} | 真实校验={verification['verified']} | 扫描总数={total_scanned}")


if __name__ == "__main__":
    main()

