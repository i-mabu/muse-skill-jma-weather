#!/usr/bin/env python3
# 📌 気象庁 bosai 非公式JSONを対話確認用に引く自前スクリプト（キー不要・読み取り専用）
# 💡 参考実装: b84330808/mcp-server-jma v0.1.0（MIT）。コード表と解析方針を取り込み、依存なしで再実装した
# ⚠️ 公式APIではない。緊急地震速報・アメダス・レーダー・台風進路は扱わない。本番の警報配信経路の置換に使わない

import argparse
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

# 📌 送信先は気象庁のみに固定する
BOSAI_BASE = "https://www.jma.go.jp/bosai"
ALLOWED_HOST = "www.jma.go.jp"
USER_AGENT = "muse-jma-weather/0.1.0 (+https://github.com/b84330808/mcp-server-jma)"
ATTRIBUTION = "出典：気象庁ホームページ (Source: Japan Meteorological Agency website, https://www.jma.go.jp/)"
SOURCE_NOTE = "気象庁公式サイト内部の非公式JSON（bosai配下）。公式APIではなく、予告なく変更・廃止されうる。"

# 📌 キャッシュ時間は参考実装に合わせる（秒）
TTL = {"constant": 24 * 3600, "forecast": 600, "warning": 120, "list": 60, "bulletin": 24 * 3600, "volcano": 300}
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "jma-weather"


class JmaError(Exception):
    # 💡 利用者へそのまま出せるエラー
    def __init__(self, code, message, candidates=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.candidates = candidates


class _NoCrossHostRedirect(urllib.request.HTTPRedirectHandler):
    # 🔐 気象庁以外へのリダイレクトは追わない
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        from urllib.parse import urlparse
        if urlparse(newurl).hostname != ALLOWED_HOST:
            raise JmaError("UPSTREAM_ERROR", f"気象庁以外へのリダイレクトを拒否しました: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_json(path, ttl_key):
    # 📌 bosai配下の相対パスだけを受け付け、ファイルキャッシュ付きで取得する
    if not re.fullmatch(r"[A-Za-z0-9_./-]+", path) or ".." in path:
        raise JmaError("INVALID_INPUT", f"不正なパスです: {path}")
    url = f"{BOSAI_BASE}/{path}"
    ttl = TTL[ttl_key]
    cache_file = CACHE_DIR / (hashlib.sha256(url.encode()).hexdigest() + ".json")
    try:
        if cache_file.exists() and time.time() - cache_file.stat().st_mtime < ttl:
            return json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    opener = urllib.request.build_opener(_NoCrossHostRedirect())
    try:
        with opener.open(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise JmaError("NOT_FOUND", f"気象庁に該当データがありません (404): {url}")
        raise JmaError("UPSTREAM_ERROR", f"気象庁が HTTP {e.code} を返しました: {url}")
    except (urllib.error.URLError, TimeoutError) as e:
        raise JmaError("UPSTREAM_ERROR", f"気象庁への取得に失敗しました: {e} ({url})")
    except ValueError:
        raise JmaError("UPSTREAM_ERROR", f"気象庁がJSON以外を返しました: {url}")
    if not isinstance(data, (dict, list)):
        raise JmaError("UPSTREAM_ERROR", f"気象庁がJSON以外を返しました: {url}")
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = cache_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cache_file)
    except OSError:
        pass
    return data


# 📌 文字整形ヘルパー
def tidy(text):
    if not isinstance(text, str):
        return None
    out = re.sub(r"[ \t]+", " ", unicodedata.normalize("NFKC", text)).strip()
    return out or None


def num(value):
    if value is None or value == "":
        return None
    try:
        n = float(unicodedata.normalize("NFKC", str(value)))
    except ValueError:
        return None
    return int(n) if n == int(n) and "." not in str(value) else n


def to_hiragana(text):
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


def romaji_key(text):
    if not text:
        return ""
    t = unicodedata.normalize("NFKD", text)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"\([^)]*\)", "", t)
    t = re.sub(r"[^a-z]", "", t)
    for a, b in (("ou", "o"), ("oo", "o"), ("uu", "u"), ("aa", "a"), ("ii", "i")):
        t = t.replace(a, b)
    return re.sub(r"m(?=[bp])", "n", t)


def parse_coordinate(cod):
    m = re.fullmatch(r"([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)?/?", (cod or "").strip())
    if not m:
        return {"latitude": None, "longitude": None, "depth_km": None}
    depth = abs(float(m.group(3))) / 1000 if m.group(3) else None
    return {"latitude": float(m.group(1)), "longitude": float(m.group(2)), "depth_km": depth}


# 📌 警報コード表（2026-05-28開始の新体系、参考実装 codes.ts より）
# 💡 形式: コード -> (名称, 英語名, 重要度, 警戒レベル)
WARNING_CODES = {
    "10": ("レベル２大雨注意報", "Level 2 Heavy Rain Advisory", "advisory", 2),
    "03": ("レベル３大雨警報", "Level 3 Heavy Rain Warning", "warning", 3),
    "43": ("レベル４大雨危険警報", "Level 4 Heavy Rain Urgent Warning", "urgent_warning", 4),
    "33": ("レベル５大雨特別警報", "Level 5 Heavy Rain Emergency Warning", "emergency_warning", 5),
    "29": ("レベル２土砂災害注意報", "Level 2 Landslide Advisory", "advisory", 2),
    "09": ("レベル３土砂災害警報", "Level 3 Landslide Warning", "warning", 3),
    "49": ("レベル４土砂災害危険警報", "Level 4 Landslide Urgent Warning", "urgent_warning", 4),
    "39": ("レベル５土砂災害特別警報", "Level 5 Landslide Emergency Warning", "emergency_warning", 5),
    "19": ("レベル２高潮注意報", "Level 2 Storm Surge Advisory", "advisory", 2),
    "08": ("レベル３高潮警報", "Level 3 Storm Surge Warning", "warning", 3),
    "48": ("レベル４高潮危険警報", "Level 4 Storm Surge Urgent Warning", "urgent_warning", 4),
    "38": ("レベル５高潮特別警報", "Level 5 Storm Surge Emergency Warning", "emergency_warning", 5),
    "15": ("強風注意報", "Gale Advisory", "advisory", None),
    "05": ("暴風警報", "Storm Warning", "warning", None),
    "35": ("暴風特別警報", "Storm Emergency Warning", "emergency_warning", None),
    "13": ("風雪注意報", "Gale and Snow Advisory", "advisory", None),
    "02": ("暴風雪警報", "Snowstorm Warning", "warning", None),
    "32": ("暴風雪特別警報", "Snowstorm Emergency Warning", "emergency_warning", None),
    "12": ("大雪注意報", "Heavy Snow Advisory", "advisory", None),
    "06": ("大雪警報", "Heavy Snow Warning", "warning", None),
    "36": ("大雪特別警報", "Heavy Snow Emergency Warning", "emergency_warning", None),
    "16": ("波浪注意報", "High Wave Advisory", "advisory", None),
    "07": ("波浪警報", "High Wave Warning", "warning", None),
    "37": ("波浪特別警報", "High Wave Emergency Warning", "emergency_warning", None),
    "14": ("雷注意報", "Thunderstorm Advisory", "advisory", None),
    "17": ("融雪注意報", "Snow Melting Advisory", "advisory", None),
    "20": ("濃霧注意報", "Dense Fog Advisory", "advisory", None),
    "21": ("乾燥注意報", "Dry Air Advisory", "advisory", None),
    "22": ("なだれ注意報", "Avalanche Advisory", "advisory", None),
    "23": ("低温注意報", "Low Temperature Advisory", "advisory", None),
    "24": ("霜注意報", "Frost Advisory", "advisory", None),
    "25": ("着氷注意報", "Ice Accretion Advisory", "advisory", None),
    "26": ("着雪注意報", "Snow Accretion Advisory", "advisory", None),
    "04": ("洪水警報", "Flood Warning", "warning", None),
    "18": ("洪水注意報", "Flood Advisory", "advisory", None),
}
SEVERITY_RANK = {"advisory": 1, "warning": 2, "urgent_warning": 3, "emergency_warning": 4, "unknown": 0}

# 📌 都道府県表（JISコード、参考実装 codes.ts より）
PREFECTURES = [
    ("01", "北海道", "Hokkaido", "ほっかいどう"), ("02", "青森県", "Aomori", "あおもりけん"),
    ("03", "岩手県", "Iwate", "いわてけん"), ("04", "宮城県", "Miyagi", "みやぎけん"),
    ("05", "秋田県", "Akita", "あきたけん"), ("06", "山形県", "Yamagata", "やまがたけん"),
    ("07", "福島県", "Fukushima", "ふくしまけん"), ("08", "茨城県", "Ibaraki", "いばらきけん"),
    ("09", "栃木県", "Tochigi", "とちぎけん"), ("10", "群馬県", "Gunma", "ぐんまけん"),
    ("11", "埼玉県", "Saitama", "さいたまけん"), ("12", "千葉県", "Chiba", "ちばけん"),
    ("13", "東京都", "Tokyo", "とうきょうと"), ("14", "神奈川県", "Kanagawa", "かながわけん"),
    ("15", "新潟県", "Niigata", "にいがたけん"), ("16", "富山県", "Toyama", "とやまけん"),
    ("17", "石川県", "Ishikawa", "いしかわけん"), ("18", "福井県", "Fukui", "ふくいけん"),
    ("19", "山梨県", "Yamanashi", "やまなしけん"), ("20", "長野県", "Nagano", "ながのけん"),
    ("21", "岐阜県", "Gifu", "ぎふけん"), ("22", "静岡県", "Shizuoka", "しずおかけん"),
    ("23", "愛知県", "Aichi", "あいちけん"), ("24", "三重県", "Mie", "みえけん"),
    ("25", "滋賀県", "Shiga", "しがけん"), ("26", "京都府", "Kyoto", "きょうとふ"),
    ("27", "大阪府", "Osaka", "おおさかふ"), ("28", "兵庫県", "Hyogo", "ひょうごけん"),
    ("29", "奈良県", "Nara", "ならけん"), ("30", "和歌山県", "Wakayama", "わかやまけん"),
    ("31", "鳥取県", "Tottori", "とっとりけん"), ("32", "島根県", "Shimane", "しまねけん"),
    ("33", "岡山県", "Okayama", "おかやまけん"), ("34", "広島県", "Hiroshima", "ひろしまけん"),
    ("35", "山口県", "Yamaguchi", "やまぐちけん"), ("36", "徳島県", "Tokushima", "とくしまけん"),
    ("37", "香川県", "Kagawa", "かがわけん"), ("38", "愛媛県", "Ehime", "えひめけん"),
    ("39", "高知県", "Kochi", "こうちけん"), ("40", "福岡県", "Fukuoka", "ふくおかけん"),
    ("41", "佐賀県", "Saga", "さがけん"), ("42", "長崎県", "Nagasaki", "ながさきけん"),
    ("43", "熊本県", "Kumamoto", "くまもとけん"), ("44", "大分県", "Oita", "おおいたけん"),
    ("45", "宮崎県", "Miyazaki", "みやざきけん"), ("46", "鹿児島県", "Kagoshima", "かごしまけん"),
    ("47", "沖縄県", "Okinawa", "おきなわけん"),
]
PREF_BY_CODE = {p[0]: p for p in PREFECTURES}

# 📌 震度階級
INTENSITY_SCALE = ["1", "2", "3", "4", "5-", "5+", "6-", "6+", "7"]
INTENSITY_LABELS = {"1": "震度1", "2": "震度2", "3": "震度3", "4": "震度4", "5-": "震度5弱",
                    "5+": "震度5強", "6-": "震度6弱", "6+": "震度6強", "7": "震度7"}


def intensity(value):
    if not value:
        return None
    return {"value": value, "ja": INTENSITY_LABELS.get(value, value)}


def intensity_rank(value):
    return INTENSITY_SCALE.index(value) + 1 if value in INTENSITY_SCALE else 0


# 📌 天気コード表（気象庁表示ラベル、参考実装 weatherCodes.ts より）
WEATHER_CODES = {
    '100': ('晴', 'Clear'),
    '101': ('晴時々曇', 'Partly Cloudy'),
    '102': ('晴一時雨', 'Clear, Occasional Scattered Showers'),
    '103': ('晴時々雨', 'Clear, Frequent Scattered Showers'),
    '104': ('晴一時雪', 'Clear, Snow Flurries'),
    '105': ('晴時々雪', 'Clear, Frequent Snow Flurries'),
    '106': ('晴一時雨か雪', 'Clear, Occasional Scattered Showers Or Snow Flurries'),
    '107': ('晴時々雨か雪', 'Clear, Frequent Scattered Showers Or Snow Flurries'),
    '108': ('晴一時雨か雷雨', 'Clear, Occasional Scattered Showers And/or Thunder'),
    '110': ('晴後時々曇', 'Clear, Partly Cloudy Later'),
    '111': ('晴後曇', 'Clear, Cloudy Later'),
    '112': ('晴後一時雨', 'Clear, Occasional Scattered Showers Later'),
    '113': ('晴後時々雨', 'Clear, Frequent Scattered Showers Later'),
    '114': ('晴後雨', 'Clear,Rain Later'),
    '115': ('晴後一時雪', 'Clear, Occasional Snow Flurries Later'),
    '116': ('晴後時々雪', 'Clear, Frequent Snow Flurries Later'),
    '117': ('晴後雪', 'Clear,Snow Later'),
    '118': ('晴後雨か雪', 'Clear, Rain Or Snow Later'),
    '119': ('晴後雨か雷雨', 'Clear, Rain And/or Thunder Later'),
    '120': ('晴朝夕一時雨', 'Occasional Scattered Showers In The Morning And Evening, Clear During The Day'),
    '121': ('晴朝の内一時雨', 'Occasional Scattered Showers In The Morning, Clear During The Day'),
    '122': ('晴夕方一時雨', 'Clear, Occasional Scattered Showers In The Evening'),
    '123': ('晴山沿い雷雨', 'Clear In The Plains, Rain And Thunder Near Moutainous Areas'),
    '124': ('晴山沿い雪', 'Clear In The Plains, Snow Near Moutainous Areas'),
    '125': ('晴午後は雷雨', 'Clear, Rain And Thunder In The Afternoon'),
    '126': ('晴昼頃から雨', 'Clear, Rain In The Afternoon'),
    '127': ('晴夕方から雨', 'Clear, Rain In The Evening'),
    '128': ('晴夜は雨', 'Clear, Rain In The Night'),
    '130': ('朝の内霧後晴', 'Fog In The Morning, Clear Later'),
    '131': ('晴明け方霧', 'Fog Around Dawn, Clear Later'),
    '132': ('晴朝夕曇', 'Cloudy In The Morning And Evening, Clear During The Day'),
    '140': ('晴時々雨で雷を伴う', 'Clear, Frequent Scattered Showers And Thunder'),
    '160': ('晴一時雪か雨', 'Clear, Snow Flurries Or Occasional Scattered Showers'),
    '170': ('晴時々雪か雨', 'Clear, Frequent Snow Flurries Or Scattered Showers'),
    '181': ('晴後雪か雨', 'Clear, Snow Or Rain Later'),
    '200': ('曇', 'Cloudy'),
    '201': ('曇時々晴', 'Mostly Cloudy'),
    '202': ('曇一時雨', 'Cloudy, Occasional Scattered Showers'),
    '203': ('曇時々雨', 'Cloudy, Frequent Scattered Showers'),
    '204': ('曇一時雪', 'Cloudy, Occasional Snow Flurries'),
    '205': ('曇時々雪', 'Cloudy Frequent Snow Flurries'),
    '206': ('曇一時雨か雪', 'Cloudy, Occasional Scattered Showers Or Snow Flurries'),
    '207': ('曇時々雨か雪', 'Cloudy, Frequent Sccatered Showers Or Snow Flurries'),
    '208': ('曇一時雨か雷雨', 'Cloudy, Occasional Scattered Showers And/or Thunder'),
    '209': ('霧', 'Fog'),
    '210': ('曇後時々晴', 'Cloudy, Partly Cloudy Later'),
    '211': ('曇後晴', 'Cloudy, Clear Later'),
    '212': ('曇後一時雨', 'Cloudy, Occasional Scattered Showers Later'),
    '213': ('曇後時々雨', 'Cloudy, Frequent Scattered Showers Later'),
    '214': ('曇後雨', 'Cloudy, Rain Later'),
    '215': ('曇後一時雪', 'Cloudy, Snow Flurries Later'),
    '216': ('曇後時々雪', 'Cloudy, Frequent Snow Flurries Later'),
    '217': ('曇後雪', 'Cloudy, Snow Later'),
    '218': ('曇後雨か雪', 'Cloudy, Rain Or Snow Later'),
    '219': ('曇後雨か雷雨', 'Cloudy, Rain And/or Thunder Later'),
    '220': ('曇朝夕一時雨', 'Occasional Sccatered Showers In The Morning And Evening, Cloudy During The Day'),
    '221': ('曇朝の内一時雨', 'Cloudy Occasional Sccatered Showers In The Morning'),
    '222': ('曇夕方一時雨', 'Cloudy, Occasional Sccatered Showers In The Evening'),
    '223': ('曇日中時々晴', 'Cloudy In The Morning And Evening, Partly Cloudy During The Day,'),
    '224': ('曇昼頃から雨', 'Cloudy, Rain In The Afternoon'),
    '225': ('曇夕方から雨', 'Cloudy, Rain In The Evening'),
    '226': ('曇夜は雨', 'Cloudy, Rain In The Night'),
    '228': ('曇昼頃から雪', 'Cloudy, Snow In The Afternoon'),
    '229': ('曇夕方から雪', 'Cloudy, Snow In The Evening'),
    '230': ('曇夜は雪', 'Cloudy, Snow In The Night'),
    '231': ('曇海上海岸は霧か霧雨', 'Cloudy, Fog Or Drizzling On The Sea And Near Seashore'),
    '240': ('曇時々雨で雷を伴う', 'Cloudy, Frequent Sccatered Showers And Thunder'),
    '250': ('曇時々雪で雷を伴う', 'Cloudy, Frequent Snow And Thunder'),
    '260': ('曇一時雪か雨', 'Cloudy, Snow Flurries Or Occasional Scattered Showers'),
    '270': ('曇時々雪か雨', 'Cloudy, Frequent Snow Flurries Or Scattered Showers'),
    '281': ('曇後雪か雨', 'Cloudy, Snow Or Rain Later'),
    '300': ('雨', 'Rain'),
    '301': ('雨時々晴', 'Rain, Partly Cloudy'),
    '302': ('雨時々止む', 'Showers Throughout The Day'),
    '303': ('雨時々雪', 'Rain,Frequent Snow Flurries'),
    '304': ('雨か雪', 'Rainorsnow'),
    '306': ('大雨', 'Heavyrain'),
    '308': ('雨で暴風を伴う', 'Rainstorm'),
    '309': ('雨一時雪', 'Rain,Occasional Snow'),
    '311': ('雨後晴', 'Rain,Clear Later'),
    '313': ('雨後曇', 'Rain,Cloudy Later'),
    '314': ('雨後時々雪', 'Rain, Frequent Snow Flurries Later'),
    '315': ('雨後雪', 'Rain,Snow Later'),
    '316': ('雨か雪後晴', 'Rain Or Snow, Clear Later'),
    '317': ('雨か雪後曇', 'Rain Or Snow, Cloudy Later'),
    '320': ('朝の内雨後晴', 'Rain In The Morning, Clear Later'),
    '321': ('朝の内雨後曇', 'Rain In The Morning, Cloudy Later'),
    '322': ('雨朝晩一時雪', 'Occasional Snow In The Morning And Evening, Rain During The Day'),
    '323': ('雨昼頃から晴', 'Rain, Clear In The Afternoon'),
    '324': ('雨夕方から晴', 'Rain, Clear In The Evening'),
    '325': ('雨夜は晴', 'Rain, Clear In The Night'),
    '326': ('雨夕方から雪', 'Rain, Snow In The Evening'),
    '327': ('雨夜は雪', 'Rain,Snow In The Night'),
    '328': ('雨一時強く降る', 'Rain, Expect Occasional Heavy Rainfall'),
    '329': ('雨一時みぞれ', 'Rain, Occasional Sleet'),
    '340': ('雪か雨', 'Snoworrain'),
    '350': ('雨で雷を伴う', 'Rain And Thunder'),
    '361': ('雪か雨後晴', 'Snow Or Rain, Clear Later'),
    '371': ('雪か雨後曇', 'Snow Or Rain, Cloudy Later'),
    '400': ('雪', 'Snow'),
    '401': ('雪時々晴', 'Snow, Frequent Clear'),
    '402': ('雪時々止む', 'Snowthroughout The Day'),
    '403': ('雪時々雨', 'Snow,Frequent Sccatered Showers'),
    '405': ('大雪', 'Heavysnow'),
    '406': ('風雪強い', 'Snowstorm'),
    '407': ('暴風雪', 'Heavysnowstorm'),
    '409': ('雪一時雨', 'Snow, Occasional Sccatered Showers'),
    '411': ('雪後晴', 'Snow,Clear Later'),
    '413': ('雪後曇', 'Snow,Cloudy Later'),
    '414': ('雪後雨', 'Snow,Rain Later'),
    '420': ('朝の内雪後晴', 'Snow In The Morning, Clear Later'),
    '421': ('朝の内雪後曇', 'Snow In The Morning, Cloudy Later'),
    '422': ('雪昼頃から雨', 'Snow, Rain In The Afternoon'),
    '423': ('雪夕方から雨', 'Snow, Rain In The Evening'),
    '425': ('雪一時強く降る', 'Snow, Expect Occasional Heavy Snowfall'),
    '426': ('雪後みぞれ', 'Snow, Sleet Later'),
    '427': ('雪一時みぞれ', 'Snow, Occasional Sleet'),
    '450': ('雪で雷を伴う', 'Snow And Thunder'),
}


# 🗺️ エリア解決（参考実装 areas.ts の方針を移植）
LEVELS = [("centers", "center"), ("offices", "office"), ("class10s", "class10"),
          ("class15s", "class15"), ("class20s", "class20")]
LEVEL_RANK = {"office": 0, "center": 1, "class10": 2, "class15": 3, "class20": 4}
LEVEL_DEPTH = {"center": 0, "office": 1, "class10": 2, "class15": 3, "class20": 4}
JA_SUFFIXES = ["地方", "地域", "都", "府", "県", "市", "区", "町", "村"]
KANA_SUFFIXES = {"都": ["と"], "府": ["ふ"], "県": ["けん"], "市": ["し"], "区": ["く"],
                 "町": ["ちょう", "まち"], "村": ["むら", "そん"]}
EN_SUFFIXES = re.compile(r"\b(city|town|village|ward|region|area|prefecture|islands?)\b", re.I)


def _norm_ja(text):
    return re.sub(r"\s+", "", to_hiragana(unicodedata.normalize("NFKC", text))).lower()


def _strip_ja_suffix(name):
    plain = re.sub(r"[（(][^）)]*[）)]", "", name)
    for suffix in JA_SUFFIXES:
        if len(plain) > len(suffix) + 1 and plain.endswith(suffix):
            return plain[: -len(suffix)], suffix
    return plain, None


def _score_text(q, q_base, name, name_base, min_len, depth):
    # 💡 100完全一致・90接尾辞違い・70前方一致・50部分一致・30台は住所内包含
    if not q or not name:
        return 0
    if q == name:
        return 100
    if q == name_base or q_base == name_base or q_base == name:
        return 90
    if len(q) >= min_len and name.startswith(q):
        return 70
    if len(q) >= min_len and q in name:
        return 50
    if len(name_base) >= min_len and name_base in q:
        return 30 + min(len(name_base), 15) + depth
    return 0


class AreaIndex:
    def __init__(self, raw):
        self.raw = raw
        self.records = {}
        self.keys = []
        for group, level in LEVELS:
            for code, entry in (raw.get(group) or {}).items():
                record = {"code": code, "level": level, "entry": entry}
                cur = self.records.get(code)
                if cur is None or LEVEL_RANK[level] < LEVEL_RANK[cur["level"]]:
                    self.records[code] = record
                self.keys.append(self._make_key(record, entry.get("kana")))
        # 💡 area.jsonに読みがない都道府県へ読みを補う
        for code, ja, _en, kana in PREFECTURES:
            target = self.records.get(f"{code}0000")
            if target is None and code == "01":
                target = self.records.get("010100")
            if target is None and code == "46":
                target = self.records.get("460100")
            if target is None and code == "47":
                target = self.records.get("011100")
            if target:
                self.keys.append(self._make_key(target, kana, ja))

    def _make_key(self, record, kana, name_override=None):
        name = name_override or record["entry"].get("name", "")
        base, suffix = _strip_ja_suffix(name)
        kana_norm = _norm_ja(kana) if kana else None
        kana_base = kana_norm
        if kana_norm and suffix:
            for k in KANA_SUFFIXES.get(suffix, []):
                if len(kana_norm) > len(k) + 1 and kana_norm.endswith(k):
                    kana_base = kana_norm[: -len(k)]
                    break
        en_name = record["entry"].get("enName", "")
        return {"record": record, "ja": _norm_ja(name), "ja_base": _norm_ja(base),
                "kana": kana_norm, "kana_base": kana_base,
                "en": romaji_key(en_name), "en_base": romaji_key(EN_SUFFIXES.sub("", en_name))}

    def _find_parent(self, code, child_level):
        order = list(reversed(LEVELS))
        child_idx = next(i for i, (_g, l) in enumerate(order) if l == child_level)
        for group, level in order[child_idx + 1:]:
            entry = (self.raw.get(group) or {}).get(code)
            if entry:
                return {"code": code, "level": level, "entry": entry}
        return self.records.get(code)

    def chain_from(self, start):
        chain, seen, current = [], set(), start
        while current and current["code"] not in seen:
            seen.add(current["code"])
            chain.append(current)
            parent = current["entry"].get("parent")
            if not parent:
                break
            current = self._find_parent(parent, current["level"])
        return chain

    def ancestors(self, code):
        start = self.records.get(code)
        return self.chain_from(start) if start else []

    def office_of(self, code):
        return next((r for r in self.ancestors(code) if r["level"] == "office"), None)

    def class10_of(self, code):
        return next((r for r in self.ancestors(code) if r["level"] == "class10"), None)

    def name_of(self, code):
        r = self.records.get(code)
        return {"name": r["entry"].get("name"), "name_en": r["entry"].get("enName")} if r else None

    def to_match(self, record, score):
        chain = self.chain_from(record)
        office = record if record["level"] == "office" else next(
            (r for r in chain if r["level"] == "office"), None)
        return {"code": record["code"], "level": record["level"],
                "name": record["entry"].get("name"), "name_en": record["entry"].get("enName"),
                "kana": record["entry"].get("kana"),
                "path": " > ".join(r["entry"].get("name", "") for r in reversed(chain)),
                "office_code": office["code"] if office else None,
                "office_name": office["entry"].get("name") if office else None,
                "score": score}

    def search(self, query, limit=5):
        raw = query.strip()
        if not raw:
            return []
        code_query = unicodedata.normalize("NFKC", raw)
        if re.fullmatch(r"\d{6,7}", code_query):
            exact = self.records.get(code_query)
            return [self.to_match(exact, 100)] if exact else []
        q_ja = _norm_ja(raw)
        q_ja_base = _norm_ja(_strip_ja_suffix(code_query)[0])
        q_kana = q_ja if re.fullmatch(r"[ぁ-ゖー]+", q_ja) else None
        has_latin = bool(re.search(r"[a-z]", code_query, re.I))
        q_en = romaji_key(raw) if has_latin else ""
        q_en_base = romaji_key(EN_SUFFIXES.sub("", code_query)) if has_latin else ""
        best = {}
        for key in self.keys:
            depth = LEVEL_DEPTH[key["record"]["level"]]
            if has_latin:
                score = _score_text(q_en, q_en_base, key["en"], key["en_base"], 3, depth)
            else:
                score = _score_text(q_ja, q_ja_base, key["ja"], key["ja_base"], 2, depth)
                if q_kana and key["kana"] and key["kana_base"]:
                    score = max(score, _score_text(q_kana, q_kana, key["kana"], key["kana_base"], 2, depth))
            if score == 0:
                continue
            rid = f"{key['record']['level']}:{key['record']['code']}"
            if rid not in best or best[rid][1] < score:
                best[rid] = (key["record"], score)
        ranked = sorted(best.values(),
                        key=lambda rs: (-rs[1], LEVEL_RANK[rs[0]["level"]], rs[0]["code"]))
        return [self.to_match(r, s) for r, s in ranked[:limit]]


def load_area_index():
    return AreaIndex(fetch_json("common/const/area.json", "constant"))


def resolve_for_office(query):
    index = load_area_index()
    matches = index.search(query, 8)
    if not matches:
        raise JmaError("AREA_NOT_FOUND",
                       f"「{query}」に合う気象庁エリアがありません。都道府県・市区町村名（漢字・かな・ローマ字）かエリアコードで指定してください。")
    top = matches[0]
    if top["office_code"] is None:
        center = index.records.get(top["code"])
        offices = []
        for code in (center["entry"].get("children") or []) if center else []:
            r = index.records.get(code)
            if r:
                m = index.to_match(r, top["score"])
                offices.append({"code": m["code"], "name": m["name"], "name_en": m["name_en"]})
        raise JmaError("AREA_TOO_BROAD",
                       f"「{query}」は地方区分「{top['name']}」に一致し、単一の予報がありません。府県予報区を指定してください。",
                       candidates=offices)
    others = [m for m in matches[1:] if m["score"] == top["score"] and m["office_code"] != top["office_code"]][:4]
    return index, top, others


def _candidate(m):
    return {"code": m["code"], "name": m["name"], "name_en": m["name_en"], "path": m["path"]}


def _resolved(query, match):
    return {"query": query, "code": match["code"], "level": match["level"], "name": match["name"],
            "name_en": match["name_en"], "path": match["path"]}


# 🌤️ 天気予報
def _series(report, key):
    if not report:
        return None
    return next((ts for ts in report.get("timeSeries", [])
                 if any(key in a for a in ts.get("areas", []))), None)


def _at(values, i):
    return values[i] if isinstance(values, list) and i < len(values) else None


def _str_or_none(v):
    return v if isinstance(v, str) and v != "" else None


def _pair_temps(times, values):
    # 💡 00時枠=朝の最低、09時枠=日中の最高。最高確定後の00時枠は最低ではない
    days = {}
    for i, t in enumerate(times):
        date = t[:10]
        day = days.setdefault(date, {"date": date, "min_c": None, "max_c": None, "_max_idx": -1})
        value = num(_str_or_none(_at(values, i)))
        if t[11:13] == "09":
            day["max_c"] = value
            day["_max_idx"] = i
        elif day["_max_idx"] == -1:
            day["min_c"] = value
    return [{"date": d["date"], "min_c": d["min_c"], "max_c": d["max_c"]} for d in days.values()]


def get_forecast(query):
    index, match, others = resolve_for_office(query)
    office_code = match["office_code"]
    reports = fetch_json(f"forecast/data/forecast/{office_code}.json", "forecast")
    try:
        overview = fetch_json(f"forecast/data/overview_forecast/{office_code}.json", "forecast")
    except JmaError:
        overview = None
    try:
        forecast_area = fetch_json("forecast/const/forecast_area.json", "constant").get(office_code)
    except JmaError:
        forecast_area = None
    try:
        week_area = fetch_json("forecast/const/week_area.json", "constant").get(office_code)
    except JmaError:
        week_area = None

    focus = None
    if match["level"] in ("class10", "class15", "class20"):
        c10 = index.class10_of(match["code"])
        focus = c10["code"] if c10 else None

    short = reports[0] if reports else None
    week = reports[1] if len(reports) > 1 else None
    weather_ts, pop_ts, temp_ts = _series(short, "weatherCodes"), _series(short, "pops"), _series(short, "temps")
    area_codes = [a["area"]["code"] for a in (weather_ts or {}).get("areas", [])]
    wanted = focus if focus in area_codes else None

    areas = []
    for a in (weather_ts or {}).get("areas", []):
        if wanted and a["area"]["code"] != wanted:
            continue
        days = []
        for i, t in enumerate(weather_ts.get("timeDefines", [])):
            code = _str_or_none(_at(a.get("weatherCodes"), i))
            days.append({"date": t[:10], "weather": tidy(_at(a.get("weathers"), i)),
                         "weather_code": code,
                         "weather_en": WEATHER_CODES.get(code, (None, None))[1],
                         "wind": tidy(_at(a.get("winds"), i)), "wave": tidy(_at(a.get("waves"), i))})
        pop_area = next((p for p in (pop_ts or {}).get("areas", []) if p["area"]["code"] == a["area"]["code"]), None)
        pop_times = (pop_ts or {}).get("timeDefines", [])
        pops = []
        if pop_area:
            for i, t in enumerate(pop_times):
                if i + 1 < len(pop_times):
                    to = pop_times[i + 1]
                else:
                    to = (datetime.fromisoformat(t) + timedelta(hours=6)).isoformat()
                pops.append({"from": t, "to": to, "percent": num(_str_or_none(_at(pop_area.get("pops"), i)))})
        areas.append({"code": a["area"]["code"], "name": a["area"]["name"], "days": days,
                      "precipitation_chance": pops})

    wanted_stations = {s for f in (forecast_area or []) if f.get("class10") == wanted for s in f.get("amedas", [])}
    temperatures = [{"station_code": a["area"]["code"], "station": a["area"]["name"],
                     "days": _pair_temps((temp_ts or {}).get("timeDefines", []), a.get("temps"))}
                    for a in (temp_ts or {}).get("areas", [])
                    if not wanted or not wanted_stations or a["area"]["code"] in wanted_stations]

    weekly = None
    if week:
        w_weather, w_temp = _series(week, "weatherCodes"), _series(week, "tempsMin")
        wanted_week = {w.get("week") for w in (week_area or []) if w.get("srf") == wanted}
        wanted_week_st = {w.get("amedas") for w in (week_area or []) if w.get("srf") == wanted}
        w_areas = []
        for a in (w_weather or {}).get("areas", []):
            if wanted and wanted_week and a["area"]["code"] not in wanted_week:
                continue
            days = []
            for i, t in enumerate(w_weather.get("timeDefines", [])):
                code = _str_or_none(_at(a.get("weatherCodes"), i))
                label = WEATHER_CODES.get(code, (None, None))
                days.append({"date": t[:10], "weather_code": code, "weather": label[0],
                             "weather_en": label[1],
                             "precipitation_chance_percent": num(_str_or_none(_at(a.get("pops"), i))),
                             "reliability": _str_or_none(_at(a.get("reliabilities"), i))})
            w_areas.append({"code": a["area"]["code"], "name": a["area"]["name"], "days": days})

        def keep_station(code):
            return not wanted or not wanted_week_st or code in wanted_week_st or code in wanted_stations

        def rng(lo, hi):
            lo_n, hi_n = num(_str_or_none(lo)), num(_str_or_none(hi))
            return [lo_n, hi_n] if lo_n is not None and hi_n is not None else None

        w_temps = [{"station_code": a["area"]["code"], "station": a["area"]["name"],
                    "days": [{"date": t[:10],
                              "min_c": num(_str_or_none(_at(a.get("tempsMin"), i))),
                              "min_c_range": rng(_at(a.get("tempsMinLower"), i), _at(a.get("tempsMinUpper"), i)),
                              "max_c": num(_str_or_none(_at(a.get("tempsMax"), i))),
                              "max_c_range": rng(_at(a.get("tempsMaxLower"), i), _at(a.get("tempsMaxUpper"), i))}
                             for i, t in enumerate((w_temp or {}).get("timeDefines", []))]}
                   for a in (w_temp or {}).get("areas", []) if keep_station(a["area"]["code"])]
        normals = []
        for a in ((week.get("tempAverage") or {}).get("areas") or []):
            if not keep_station(a["area"]["code"]):
                continue
            precip = next((p for p in ((week.get("precipAverage") or {}).get("areas") or [])
                           if p["area"]["code"] == a["area"]["code"]), None)
            normals.append({"station_code": a["area"]["code"], "station": a["area"]["name"],
                            "temp_min_c": num(a.get("min")), "temp_max_c": num(a.get("max")),
                            "precip_7day_total_mm": ({"min": num(precip.get("min")), "max": num(precip.get("max"))}
                                                     if precip else None)})
        weekly = {"report_datetime": week.get("reportDatetime"), "areas": w_areas,
                  "temperatures": w_temps, "normals": normals}

    return {"office": {"code": office_code, "name": match["office_name"]},
            "resolved": _resolved(query, match),
            "other_candidates": [_candidate(m) for m in others],
            "publishing_office": (short or {}).get("publishingOffice"),
            "report_datetime": (short or {}).get("reportDatetime"),
            "overview": ({"report_datetime": overview.get("reportDatetime"),
                          "headline": tidy(overview.get("headlineText")),
                          "text": tidy(overview.get("text"))} if overview else None),
            "short_term": {"areas": areas, "temperatures": temperatures},
            "weekly": weekly,
            "source_url": f"https://www.jma.go.jp/bosai/forecast/#area_type=offices&area_code={office_code}"}


# ⚠️ 警報・注意報（r8フィードは電文種別ごとの最新報だけが現在状態）
INACTIVE_STATUS = {"解除", "発表警報・注意報はなし"}


def get_warnings(query):
    index, match, others = resolve_for_office(query)
    office_code = match["office_code"]
    reports = fetch_json(f"warning/data/r8/{office_code}.json", "warning")
    reports = reports if isinstance(reports, list) else []

    focus10 = focus20 = None
    if match["level"] != "office":
        c10 = index.class10_of(match["code"])
        focus10 = c10["code"] if c10 else None
        focus20 = match["code"] if match["level"] == "class20" else None

    def keep(code, level):
        if match["level"] == "office":
            return True
        if level == "class10":
            return focus10 is None or code == focus10
        if focus20:
            return code == focus20
        if focus10 is None:
            return True
        c10 = index.class10_of(code)
        return (c10["code"] if c10 else None) == focus10

    latest = {}
    for r in reports:
        key = r.get("dataTypeCode") or "unknown"
        if key not in latest or r.get("reportDatetime", "") > latest[key].get("reportDatetime", ""):
            latest[key] = r
    current = sorted(latest.values(), key=lambda r: r.get("reportDatetime", ""), reverse=True)

    by_area, checked, headlines = {}, set(), []
    for report in current:
        has_active = False
        for items_key, level in (("class10Items", "class10"), ("class20Items", "class20")):
            for item in ((report.get("warning") or {}).get(items_key) or []):
                if not keep(item["areaCode"], level):
                    continue
                checked.add(f"{level}:{item['areaCode']}")
                for kind in item.get("kinds") or []:
                    if not kind.get("code") or kind.get("status") in INACTIVE_STATUS:
                        continue
                    has_active = True
                    key = f"{level}:{item['areaCode']}"
                    if key not in by_area:
                        names = index.name_of(item["areaCode"]) or {}
                        by_area[key] = {"code": item["areaCode"], "level": level,
                                        "name": names.get("name") or item["areaCode"],
                                        "name_en": names.get("name_en"), "warnings": []}
                    entry = by_area[key]
                    if any(w["code"] == kind["code"] for w in entry["warnings"]):
                        continue
                    info = WARNING_CODES.get(kind["code"])
                    entry["warnings"].append({
                        "code": kind["code"],
                        "name": info[0] if info else f"不明なコード {kind['code']}",
                        "name_en": info[1] if info else f"Unknown code {kind['code']}",
                        "severity": info[2] if info else "unknown",
                        "alert_level": info[3] if info else None,
                        "status": kind.get("status"), "additions": kind.get("additions") or [],
                        "issued_in_report": report.get("reportDatetime")})
        text = tidy(report.get("headlineText"))
        if has_active and text:
            headlines.append({"report_datetime": report.get("reportDatetime"), "text": text})

    areas = sorted(by_area.values(),
                   key=lambda a: (0 if a["level"] == "class10" else 1, a["code"]))
    for a in areas:
        a["warnings"].sort(key=lambda w: (-SEVERITY_RANK.get(w["severity"], 0), w["code"]))

    distinct = {}
    for area in areas:
        for w in area["warnings"]:
            d = distinct.setdefault(w["code"], {"code": w["code"], "name": w["name"],
                                                "name_en": w["name_en"], "severity": w["severity"],
                                                "alert_level": w["alert_level"],
                                                "region_count": 0, "municipality_count": 0})
            d["region_count" if area["level"] == "class10" else "municipality_count"] += 1

    return {"office": {"code": office_code, "name": match["office_name"]},
            "resolved": _resolved(query, match),
            "other_candidates": [_candidate(m) for m in others],
            "latest_report_datetime": max((r.get("reportDatetime") for r in reports), default=None),
            "in_effect": sorted(distinct.values(),
                                key=lambda d: (-SEVERITY_RANK.get(d["severity"], 0), d["code"])),
            "headlines": headlines, "areas": areas, "areas_checked": len(checked),
            "source_url": f"https://www.jma.go.jp/bosai/warning/#area_type=offices&area_code={office_code}"}


# 🌋 地震（直近数週間のみ。1事象に複数電文があり最新を正とし不足を旧報で補う）
def summarize_events(entries):
    by_event = {}
    for e in entries:
        by_event.setdefault(e.get("eid"), []).append(e)
    events = []
    for eid, bulletins in by_event.items():
        bulletins.sort(key=lambda b: b.get("ctt", ""), reverse=True)
        latest = bulletins[0]

        def pick(key):
            for b in bulletins:
                v = b.get(key)
                if v not in (None, "", []):
                    return v
            return None

        with_int = next((b for b in bulletins if b.get("int")), None)
        detail_src = (next((b for b in bulletins if b.get("ttl") == "震源・震度情報"), None)
                      or with_int or latest)
        prefectures = []
        for p in (with_int or {}).get("int") or []:
            pref = PREF_BY_CODE.get(p.get("code"))
            prefectures.append({"code": p.get("code"), "name": pref[1] if pref else p.get("code"),
                                "name_en": pref[2] if pref else None,
                                "max_intensity": intensity(p.get("maxi"))})
        events.append({
            "event_id": eid, "origin_time": pick("at"),
            "latest_report": {"title": latest.get("ttl"), "title_en": latest.get("en_ttl"),
                              "report_datetime": latest.get("rdt"), "info_type": latest.get("ift")},
            "epicenter": {"name": tidy(pick("anm")), "name_en": tidy(pick("en_anm")),
                          **parse_coordinate(pick("cod"))},
            "magnitude": num(pick("mag")), "max_intensity": intensity(pick("maxi")),
            "prefectures": prefectures, "detail_id": detail_src.get("json")})
    events.sort(key=lambda e: e["origin_time"] or "", reverse=True)
    return events


def list_earthquakes(limit=10, min_intensity=None, min_magnitude=None, since_hours=None):
    entries = fetch_json("quake/data/list.json", "list")
    all_events = summarize_events(entries if isinstance(entries, list) else [])
    since = None
    if since_hours is not None:
        since = datetime.now(timezone.utc) - timedelta(hours=since_hours)
    filtered = []
    for e in all_events:
        if min_intensity and intensity_rank((e["max_intensity"] or {}).get("value")) < intensity_rank(min_intensity):
            continue
        if min_magnitude is not None and (e["magnitude"] is None or e["magnitude"] < min_magnitude):
            continue
        if since is not None:
            if not e["origin_time"] or datetime.fromisoformat(e["origin_time"]) < since:
                continue
        filtered.append(e)
    return {"earthquakes": filtered[:limit], "matched": len(filtered),
            "list_covers_from": all_events[-1]["origin_time"] if all_events else None,
            "source_url": "https://www.jma.go.jp/bosai/map.html#contents=earthquake_map"}


def get_earthquake(detail_id=None, event_id=None, include_stations=False):
    if not detail_id:
        if not event_id:
            raise JmaError("INVALID_INPUT", "--detail-id か --event-id のどちらかを指定してください。")
        entries = fetch_json("quake/data/list.json", "list")
        found = summarize_events([e for e in entries if e.get("eid") == event_id]) \
            if isinstance(entries, list) else []
        if not found:
            raise JmaError("EVENT_NOT_FOUND",
                           f"地震 {event_id} は直近一覧にありません（一覧は直近数週間のみ）。quakes で有効な event_id を確認してください。")
        detail_id = found[0]["detail_id"]
    if not re.fullmatch(r"[0-9A-Za-z_]+\.json", detail_id or ""):
        raise JmaError("INVALID_INPUT", "detail_id は '20261008041755_20261008041355_VXSE5k_1.json' 形式で指定してください。")
    detail = fetch_json(f"quake/data/{detail_id}", "bulletin")
    head, body = detail.get("Head") or {}, detail.get("Body") or {}
    eq = body.get("Earthquake")
    eq = eq[0] if isinstance(eq, list) and eq else (eq if isinstance(eq, dict) else {})
    area = ((eq.get("Hypocenter") or {}).get("Area") or {})
    obs = ((body.get("Intensity") or {}).get("Observation") or {})
    comments = body.get("Comments") or {}

    def comment(c):
        if not c or (not c.get("Text") and not c.get("enText")):
            return None
        return {"ja": tidy(c.get("Text")), "en": tidy(c.get("enText"))}

    prefs = []
    for p in obs.get("Pref") or []:
        areas = []
        for a in p.get("Area") or []:
            cities = []
            for c in a.get("City") or []:
                city = {"code": c.get("Code"), "name": c.get("Name"),
                        "max_intensity": intensity(c.get("MaxInt"))}
                if include_stations:
                    city["stations"] = [{"name": s.get("Name"), "name_en": s.get("enName"),
                                         "intensity": intensity(s.get("Int")),
                                         "latitude": (s.get("latlon") or {}).get("lat"),
                                         "longitude": (s.get("latlon") or {}).get("lon")}
                                        for s in c.get("IntensityStation") or []]
                cities.append(city)
            cities.sort(key=lambda c: -intensity_rank((c["max_intensity"] or {}).get("value")))
            areas.append({"code": a.get("Code"), "name": a.get("Name"), "name_en": a.get("enName"),
                          "max_intensity": intensity(a.get("MaxInt")), "cities": cities})
        prefs.append({"code": p.get("Code"), "name": p.get("Name"), "name_en": p.get("enName"),
                      "max_intensity": intensity(p.get("MaxInt")), "areas": areas})
    other = [c for c in [comment(comments.get("VarComment"))] if c]
    return {"event_id": head.get("EventID"), "title": head.get("Title"),
            "report_datetime": head.get("ReportDateTime"),
            "headline": tidy((head.get("Headline") or {}).get("Text")),
            "origin_time": eq.get("OriginTime"),
            "epicenter": ({"name": tidy(area.get("Name")), "name_en": tidy(area.get("enName")),
                           **parse_coordinate(area.get("Coordinate"))} if area else None),
            "magnitude": num(eq.get("Magnitude")), "max_intensity": intensity(obs.get("MaxInt")),
            "tsunami_comment": comment(comments.get("ForecastComment")),
            "other_comments": other, "intensity_by_prefecture": prefs,
            "detail_id": detail_id,
            "source_url": "https://www.jma.go.jp/bosai/map.html#contents=earthquake_map"}


# 🌊 津波
TSUNAMI_LEVELS = {"52": "major_warning", "53": "major_warning", "51": "warning",
                  "62": "advisory", "71": "forecast", "72": "forecast", "73": "forecast"}
TSUNAMI_RANK = {"none": 0, "forecast": 1, "advisory": 2, "warning": 3, "major_warning": 4}


def get_tsunami(limit=3):
    entries = fetch_json("tsunami/data/list.json", "list")
    latest = {}
    for e in entries if isinstance(entries, list) else []:
        if e.get("eid") not in latest or e.get("ctt", "") > latest[e["eid"]].get("ctt", ""):
            latest[e["eid"]] = e
    recent = sorted((e for e in latest.values() if re.fullmatch(r"[0-9A-Za-z_]+\.json", e.get("json") or "")),
                    key=lambda e: e.get("ctt", ""), reverse=True)[:limit]
    now = datetime.now(timezone.utc)
    bulletins = []
    for e in recent:
        detail = fetch_json(f"tsunami/data/{e['json']}", "bulletin")
        head, body = detail.get("Head") or {}, detail.get("Body") or {}
        valid_until = head.get("ValidDateTime")
        expired = bool(valid_until) and datetime.fromisoformat(valid_until) <= now
        groups, highest = {}, "none"
        for item in (((body.get("Tsunami") or {}).get("Forecast") or {}).get("Item") or []):
            kind = ((item.get("Category") or {}).get("Kind") or {})
            name = kind.get("Name") or "不明"
            level = TSUNAMI_LEVELS.get(kind.get("Code"), "none")
            if TSUNAMI_RANK[level] > TSUNAMI_RANK[highest]:
                highest = level
            group = groups.setdefault(name, {"category": name, "category_en": kind.get("enName"),
                                             "level": level, "areas": []})
            group["areas"].append({
                "code": (item.get("Area") or {}).get("Code"), "name": (item.get("Area") or {}).get("Name"),
                "name_en": (item.get("Area") or {}).get("enName"),
                "max_height": tidy((item.get("MaxHeight") or {}).get("TsunamiHeight")
                                   or (item.get("MaxHeight") or {}).get("Condition")),
                "first_wave": tidy((item.get("FirstHeight") or {}).get("ArrivalTime")
                                   or (item.get("FirstHeight") or {}).get("Condition"))})
        observations = []
        for item in (((body.get("Tsunami") or {}).get("Observation") or {}).get("Item") or []):
            for s in item.get("Station") or []:
                observations.append({
                    "station": s.get("Name"),
                    "max_height": tidy((s.get("MaxHeight") or {}).get("TsunamiHeight")
                                       or (s.get("MaxHeight") or {}).get("Condition")),
                    "observed_at": (s.get("MaxHeight") or {}).get("DateTime"),
                    "first_wave": tidy((s.get("FirstHeight") or {}).get("ArrivalTime")
                                       or (s.get("FirstHeight") or {}).get("Condition")
                                       or (s.get("FirstHeight") or {}).get("Initial"))})
        eq = body.get("Earthquake")
        eq = eq[0] if isinstance(eq, list) and eq else (eq if isinstance(eq, dict) else None)
        area = ((eq or {}).get("Hypocenter") or {}).get("Area") or {}
        warn_comment = (body.get("Comments") or {}).get("WarningComment")
        bulletins.append({
            "event_id": head.get("EventID"), "title": head.get("Title"),
            "report_datetime": head.get("ReportDateTime"), "valid_until": valid_until,
            "in_effect": highest != "none" and not expired, "highest_level": highest,
            "headline": tidy((head.get("Headline") or {}).get("Text")),
            "earthquake": ({"origin_time": eq.get("OriginTime"), "epicenter": tidy(area.get("Name")),
                            "epicenter_en": tidy(area.get("enName")),
                            **parse_coordinate(area.get("Coordinate")),
                            "magnitude": num(eq.get("Magnitude"))} if eq else None),
            "comment": ({"ja": tidy(warn_comment.get("Text")), "en": tidy(warn_comment.get("enText"))}
                        if warn_comment else None),
            "categories": sorted(groups.values(), key=lambda g: -TSUNAMI_RANK[g["level"]]),
            "observations": observations})
    return {"any_warning_in_effect": any(b["in_effect"] and TSUNAMI_RANK[b["highest_level"]] >= 2
                                         for b in bulletins),
            "any_in_effect": any(b["in_effect"] for b in bulletins),
            "bulletins": bulletins,
            "source_url": "https://www.jma.go.jp/bosai/map.html#contents=tsunami"}


# 🌋 火山（噴火警報）
def _matches_volcano(query, code, name_jp, name_en):
    q = unicodedata.normalize("NFKC", query).strip()
    if q == code:
        return True
    if re.search(r"[a-z]", q, re.I):
        key = romaji_key(q)
        return len(key) >= 3 and key in romaji_key(name_en or "")
    return bool(q) and to_hiragana(q) in to_hiragana(unicodedata.normalize("NFKC", name_jp or ""))


def get_volcano(query=None):
    warnings = fetch_json("volcano/data/warning.json", "volcano")
    try:
        vlist = fetch_json("volcano/const/volcano_list.json", "constant")
    except JmaError:
        vlist = []
    meta = {v.get("code"): v for v in vlist if isinstance(v, dict)}
    volcanoes = []
    for w in warnings if isinstance(warnings, list) else []:
        infos = w.get("volcanoInfos") or []
        target = next((i for i in infos if "対象火山" in (i.get("type") or "")), None)
        item = ((target or {}).get("items") or [None])[0]
        if not item:
            continue
        code = ((item.get("areas") or [{}])[0].get("code")) or w.get("eventId")
        v = meta.get(code) or {}
        muni = next((i for i in infos if (i.get("type") or "").endswith("（対象市町村等）")), None)
        action = next((i for i in infos if "防災対応" in (i.get("type") or "")), None)
        municipalities = [{"warning": tidy(i.get("name")) or i.get("name"),
                           "names": [a.get("name") for a in i.get("areas") or []]}
                          for i in (muni or {}).get("items") or []]
        m = re.search(r"レベル(\d)", unicodedata.normalize("NFKC", item.get("name") or ""))
        latlon = v.get("latlon") or [None, None]
        volcanoes.append({
            "volcano_code": code, "name": v.get("name_jp") or (item.get("areas") or [{}])[0].get("name") or code,
            "name_en": v.get("name_en"),
            "latitude": num(latlon[0]) if len(latlon) > 0 else None,
            "longitude": num(latlon[1]) if len(latlon) > 1 else None,
            "alert_level": int(m.group(1)) if m else None,
            "status": tidy(item.get("name")) or item.get("name"),
            "change": item.get("condition"),
            "warning_in_effect": (any(not mm["warning"].startswith("噴火予報") for mm in municipalities)
                                  if municipalities else True),
            "municipalities": municipalities,
            "actions": [tidy(i.get("name")) or i.get("name") for i in (action or {}).get("items") or []],
            "report_datetime": w.get("reportDatetime")})
    volcanoes.sort(key=lambda v: (not v["warning_in_effect"], -(v["alert_level"] or 0),
                                  tuple(-ord(c) for c in (v["report_datetime"] or ""))))
    without = []
    if query:
        volcanoes = [v for v in volcanoes
                     if _matches_volcano(query, v["volcano_code"], v["name"], v["name_en"])]
        listed = {v["volcano_code"] for v in volcanoes}
        without = [{"volcano_code": v.get("code"), "name": v.get("name_jp"), "name_en": v.get("name_en")}
                   for v in vlist if isinstance(v, dict) and v.get("code") != "900"
                   and v.get("code") not in listed
                   and _matches_volcano(query, v.get("code"), v.get("name_jp"), v.get("name_en"))]
    return {"volcanoes": volcanoes, "query_matches_without_warning": without,
            "source_url": "https://www.jma.go.jp/bosai/map.html#contents=volcano"}


# 📌 CLI
def main(argv=None):
    parser = argparse.ArgumentParser(description="気象庁 bosai 非公式JSONの対話確認用取得（キー不要・読み取り専用）")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("find-area", help="地名・かな・ローマ字・コードからエリア候補")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=5)
    for name, help_text in (("forecast", "天気予報（3日＋週間＋概況）"), ("warnings", "発表中の警報・注意報")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("area")
    p = sub.add_parser("quakes", help="直近の地震一覧（直近数週間のみ）")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--min-intensity", choices=INTENSITY_SCALE)
    p.add_argument("--min-magnitude", type=float)
    p.add_argument("--since-hours", type=float)
    p = sub.add_parser("quake", help="地震1件の詳細")
    p.add_argument("--detail-id")
    p.add_argument("--event-id")
    p.add_argument("--stations", action="store_true")
    p = sub.add_parser("tsunami", help="津波警報・注意報・予報")
    p.add_argument("--limit", type=int, default=3)
    p = sub.add_parser("volcano", help="噴火警報")
    p.add_argument("volcano", nargs="?")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "find-area":
            if not 1 <= args.limit <= 20:
                raise JmaError("INVALID_INPUT", "--limit は1〜20で指定してください。")
            data = {"query": args.query, "matches": load_area_index().search(args.query, args.limit)}
        elif args.cmd == "forecast":
            data = get_forecast(args.area)
        elif args.cmd == "warnings":
            data = get_warnings(args.area)
        elif args.cmd == "quakes":
            if not 1 <= args.limit <= 50:
                raise JmaError("INVALID_INPUT", "--limit は1〜50で指定してください。")
            data = list_earthquakes(args.limit, args.min_intensity, args.min_magnitude, args.since_hours)
        elif args.cmd == "quake":
            data = get_earthquake(args.detail_id, args.event_id, args.stations)
        elif args.cmd == "tsunami":
            if not 1 <= args.limit <= 10:
                raise JmaError("INVALID_INPUT", "--limit は1〜10で指定してください。")
            data = get_tsunami(args.limit)
        else:
            data = get_volcano(args.volcano)
    except JmaError as e:
        err = {"code": e.code, "message": e.message}
        if e.candidates is not None:
            err["candidates"] = e.candidates
        print(json.dumps({"success": False, "error": err, "attribution": ATTRIBUTION,
                          "source_note": SOURCE_NOTE}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({"success": True, "data": data, "attribution": ATTRIBUTION,
                      "source_note": SOURCE_NOTE}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
