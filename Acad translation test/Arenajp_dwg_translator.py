"""
Japanese DWG/DXF Translator  -  free, offline, no ODA File Converter

How DWG files are handled (picked automatically):
  1. AutoCAD / BricsCAD / ZWCAD / GstarCAD, if installed. The CAD program itself
     converts DWG <-> DXF.
  2. LibreDWG 0.15 (free, open source). The drawing is loaded, only its text is
     changed, and it is written back in the same DWG version it came in.
  3. DXF input needs neither.

Translation: glossary first, then the FuguMT neural model on your own computer.
Results that may be wrong are marked CHECK, and you can correct every translation
before the drawing is saved. Corrections go into your glossary and are reused.

Needs 64-bit Python 3.10 or newer.

Setup:   python jp_dwg_translator.py --setup          (or the Set up button)
GUI:     python jp_dwg_translator.py
Batch:   python jp_dwg_translator.py drawing1.dwg folder -o output_folder

Not translated: text inside images, OLE objects, proxy objects and XREF files
(translate each XREF as its own drawing), text that was exploded into lines, and
layer/block/style names. Always review the result before production use. If your CAD
program reports errors when it opens a translated DWG, use the DXF file instead.

Downloads made by the setup: LibreDWG (GPLv3, github.com/LibreDWG) and the FuguMT
model by s-taka (CC BY-SA 4.0, huggingface.co/staka/fugumt-ja-en).
"""

import argparse
import collections
import csv
import ctypes
import difflib
import functools
import hashlib
import importlib.util
import json
import math
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unicodedata
import urllib.request
import zipfile
from pathlib import Path
from struct import unpack

APP_TITLE = "Japanese DWG Translator"
APP_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "JapaneseDwgTranslator"
SETTINGS_FILE = APP_DIR / "settings.json"
GLOSSARY_FILE = APP_DIR / "glossary.csv"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SET_UP_HINT = "Click 'Set up' in the window, or run: python jp_dwg_translator.py --setup"

LIBREDWG_VERSION = "0.15"
LIBREDWG_DIR = APP_DIR / ("libredwg-" + LIBREDWG_VERSION)
LIBREDWG_URL = "https://github.com/LibreDWG/libredwg/releases/download/0.15/libredwg-0.15-win64.zip"
LIBREDWG_SHA256 = "d1470a554df855d6adc6423e6e6dc564ff1ac64506d552c34816ce6b454e23da"

MODEL_DIR = APP_DIR / "fugumt-ja-en"
MODEL_URL = ("https://huggingface.co/pankotaro/fugumt-ja-en-ct2-int8/resolve/"
             "791ad4b3304250f06c1da4fb92258dfaf1483df4/")
MODEL_FILES = {
    "config.json": "72901fbd8abd89fb5cf4a388f26fc681f5c4c58a1e1a88b30b879f107270e7ee",
    "shared_vocabulary.json": "8ec24c01d9ef082bc8d1d888b42aee197b1d48589ee43b22d8884fc86a2d8bc9",
    "source.spm": "2b75a55d81ba5be08d5cc971eecbb03d8efaf66382f2a4f9f0a5fe2fca2b6741",
    "target.spm": "2b75a55d81ba5be08d5cc971eecbb03d8efaf66382f2a4f9f0a5fe2fca2b6741",
    "model.bin": "d024a5c05ee549c08032b8c7aec5950b3e6da28514d153f56ceb705e49199e56",
}


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------------------
# Glossary: checked before machine translation. Your own entries in glossary.csv
# are added to these and win when both have the same Japanese text.
# ---------------------------------------------------------------------------
DEFAULT_GLOSSARY = """
図面=Drawing|図面番号=Drawing No.|図番=Drawing No.|図面名称=Drawing title|図名=Drawing title|名称=Name
品名=Part name|品番=Part No.|部品=Part|部品名=Part name|部品番号=Part No.|部品表=Parts list|部番=Item No.
番号=No.|符号=Symbol|記号=Symbol|記事=Remarks|備考=Remarks|注記=Notes|注意=Caution|注=Note|特記事項=Special notes
材質=Material|材料=Material|数量=Quantity|個数=Quantity|員数=Quantity|質量=Mass|重量=Weight|単位=Unit
尺度=Scale|縮尺=Scale|寸法=Dimension|公差=Tolerance|一般公差=General tolerance|普通公差=General tolerance
投影法=Projection|第三角法=Third-angle projection|第一角法=First-angle projection
承認=Approved|検図=Checked|製図=Drawn|設計=Designed|作成=Prepared|照査=Checked|担当=Person in charge
日付=Date|年月日=Date|改訂=Revision|訂正=Correction|変更=Change|版=Revision|会社名=Company name
表面処理=Surface treatment|表面粗さ=Surface roughness|熱処理=Heat treatment|塗装=Painting|焼入れ=Quenching
溶接=Welding|めっき=Plating|メッキ=Plating|研磨=Polishing|研削=Grinding|仕上げ=Finish|加工=Machining
直径=Diameter|半径=Radius|長さ=Length|幅=Width|高さ=Height|厚さ=Thickness|板厚=Plate thickness|深さ=Depth
角度=Angle|面取り=Chamfer|穴=Hole|貫通=Through|貫通穴=Through hole|長穴=Slot|ザグリ=Counterbore|座ぐり=Counterbore
皿もみ=Countersink|タップ=Tap|ねじ=Thread|ネジ=Thread|ボルト=Bolt|ナット=Nut|座金=Washer|ワッシャ=Washer
平座金=Plain washer|ばね座金=Spring washer|六角ボルト=Hexagon bolt|軸=Shaft|軸受=Bearing|歯車=Gear|ばね=Spring
正面図=Front view|平面図=Plan view|側面図=Side view|右側面図=Right side view|左側面図=Left side view
背面図=Rear view|底面図=Bottom view|断面図=Section view|断面=Section|詳細図=Detail view|詳細=Detail
立面図=Elevation|配置図=Layout plan|組立図=Assembly drawing|部品図=Part drawing|系統図=System diagram
配管図=Piping drawing|配線図=Wiring diagram|回路図=Circuit diagram|展開図=Development view|参考図=Reference drawing
参考=Reference|以上=or more|以下=or less|未満=less than|左右対称=Symmetrical|反対側=Opposite side
配管=Piping|配線=Wiring|電源=Power supply|制御盤=Control panel|操作盤=Operation panel|分電盤=Distribution board
電動機=Motor|モーター=Motor|モータ=Motor|ポンプ=Pump|弁=Valve|バルブ=Valve|フランジ=Flange|継手=Fitting
入口=Inlet|出口=Outlet|給水=Water supply|排水=Drain|給気=Supply air|排気=Exhaust|圧力=Pressure|温度=Temperature
流量=Flow rate|容量=Capacity|電圧=Voltage|電流=Current|出力=Output|入力=Input|接地=Grounding
基礎=Foundation|柱=Column|梁=Beam|床=Floor|壁=Wall|天井=Ceiling|屋根=Roof|階段=Stairs|鉄骨=Steel frame
コンクリート=Concrete|鉄筋=Rebar|道路=Road|平面=Plan|立面=Elevation|側面=Side|上面=Top|下面=Bottom
中心線=Center line|基準線=Reference line|基準面=Datum plane|勾配=Slope|通り芯=Grid line
鋼板=Steel plate|ステンレス=Stainless steel|アルミ=Aluminum|鋳鉄=Cast iron|鋳物=Casting|樹脂=Resin|ゴム=Rubber
点検口=Access opening|取付=Mounting|取付穴=Mounting hole|支給品=Supplied item|購入品=Purchased part|予備=Spare
すみ肉溶接=Fillet weld|隅肉溶接=Fillet weld|突合せ溶接=Butt weld|突合わせ溶接=Butt weld|開先=Groove|全周溶接=All-around weld
スポット溶接=Spot weld|断続溶接=Intermittent weld|現場溶接=Field weld|溶接部=Weld|溶接記号=Welding symbol
締付トルク=Tightening torque|締付けトルク=Tightening torque|増し締め=Retightening|内径=Inner diameter|外径=Outer diameter
呼び径=Nominal diameter|ピッチ=Pitch|有効深さ=Effective depth|下穴=Pilot hole|通し穴=Clearance hole|止まり穴=Blind hole
キー溝=Keyway|溝=Groove|板金=Sheet metal|曲げ半径=Bend radius|曲げR=Bend radius|銘板=Nameplate|ガスケット=Gasket
パッキン=Packing|止めねじ=Set screw|六角穴付きボルト=Hexagon socket head bolt|植込みボルト=Stud bolt|ブラケット=Bracket
カバー=Cover|ハンドル=Handle|ストッパー=Stopper|溶融亜鉛めっき=Hot-dip galvanizing|亜鉛めっき=Zinc plating
三価クロメート=Trivalent chromate|ユニクロ=Bright chromate zinc plating|黒染め=Black oxide finish|アルマイト=Anodizing
材料表=Material list|溶接構造用圧延鋼材=Rolled steel for welded structures|一般構造用圧延鋼材=Rolled steel for general structures
アンカーボルト=Anchor bolt|ケミカルアンカー=Chemical anchor|あと施工アンカー=Post-installed anchor|ベースプレート=Base plate
高力ボルト=High-strength bolt|補強筋=Reinforcing bars|主筋=Main bar|帯筋=Hoop|あばら筋=Stirrup|配筋図=Rebar arrangement drawing
配筋=Rebar arrangement|かぶり厚さ=Concrete cover|かぶり=Concrete cover|捨てコンクリート=Blinding concrete|捨てコン=Blinding concrete
型枠=Formwork|砕石=Crushed stone|割栗石=Rubble stone|モルタル=Mortar|無収縮モルタル=Non-shrink mortar|シール材=Sealant
シーリング=Sealing|目地=Joint|伸縮目地=Expansion joint|打継目地=Construction joint|防水=Waterproofing|断熱材=Insulation
開口部=Opening|開口=Opening|スリーブ=Sleeve|鉄筋コンクリート造=Reinforced concrete structure|鉄骨造=Steel structure
耐火被覆=Fireproofing|耐火構造=Fire-resistant construction|防火区画=Fire compartment|防火戸=Fire door|貫通部=Penetration
墨出し=Marking-out|根切り=Excavation|埋戻し=Backfill|地盤面=Ground level|地盤=Ground|杭=Pile|地中梁=Foundation beam
敷地境界線=Site boundary|隣地境界線=Adjacent property line|道路境界線=Road boundary|敷地面積=Site area|建築面積=Building area
延床面積=Total floor area|延べ面積=Total floor area|案内図=Location map|求積図=Area calculation drawing|仕上表=Finish schedule
建具表=Door and window schedule|建具=Doors and windows|矩計図=Wall section drawing|伏図=Framing plan|軸組図=Framing elevation
天井伏図=Reflected ceiling plan|天井高=Ceiling height|床仕上=Floor finish|外壁=Exterior wall|内壁=Interior wall|間仕切壁=Partition wall
手摺=Handrail|手すり=Handrail|庇=Canopy|笠木=Coping|巾木=Baseboard|見切り=Trim|石膏ボード=Gypsum board
ALC版=ALC panel|ALC板=ALC panel|合板=Plywood|軽量鉄骨=Light gauge steel|長尺塩ビシート=Vinyl sheet flooring|タイル=Tile
玄関=Entrance|廊下=Corridor|便所=Toilet|男子便所=Men's toilet|女子便所=Women's toilet|事務室=Office|会議室=Meeting room
機械室=Machine room|空調機械室=HVAC machine room|電気室=Electrical room|ポンプ室=Pump room|倉庫=Storage|更衣室=Changing room
湯沸室=Kitchenette|エレベーター=Elevator|搬入口=Delivery entrance|搬出入口=Loading entrance|駐車場=Parking area|屋上=Rooftop
受水槽=Water receiving tank|高架水槽=Elevated water tank|給水管=Water supply pipe|給湯管=Hot water pipe|排水管=Drain pipe
汚水管=Sewage pipe|雑排水=Gray water|雨水=Rainwater|通気管=Vent pipe|冷媒管=Refrigerant pipe|ドレン管=Condensate drain pipe
消火栓=Fire hydrant|スプリンクラー=Sprinkler|ダクト=Duct|換気扇=Ventilation fan|空調機=Air conditioner|室外機=Outdoor unit
室内機=Indoor unit|防火ダンパー=Fire damper|逆止弁=Check valve|仕切弁=Gate valve|玉形弁=Globe valve|電磁弁=Solenoid valve
圧力計=Pressure gauge|温度計=Thermometer|流量計=Flow meter|保温=Thermal insulation|支持金具=Support bracket|吊りボルト=Hanger rod
マンホール=Manhole|側溝=Side ditch|集水桝=Catch basin|桝=Catch basin|擁壁=Retaining wall|縁石=Curb|舗装=Pavement|歩道=Sidewalk
車道=Roadway|橋脚=Pier|橋台=Abutment|護岸=Revetment|盛土=Embankment|切土=Cut slope|計画高=Design level|現況=Existing condition
ケーブルラック=Cable rack|電線管=Conduit|幹線=Main feeder|動力盤=Power panel|受変電設備=Substation equipment|変圧器=Transformer
遮断器=Circuit breaker|漏電遮断器=Earth leakage breaker|端子台=Terminal block|端子=Terminal|スイッチ=Switch|コンセント=Outlet
照明器具=Lighting fixture|非常照明器具=Emergency lighting fixture|誘導灯=Exit sign|感知器=Detector|接地極=Grounding electrode
単線結線図=Single-line diagram|結線図=Connection diagram|操作回路=Control circuit|主回路=Main circuit|押しボタン=Push button
継電器=Relay|リレー=Relay|センサー=Sensor|インバータ=Inverter|盤=Panel|単相=Single phase|三相=Three phase
既設=Existing|新設=New|撤去=Removal|既設撤去=Remove existing|増設=Extension|別途工事=Separate contract work|別途=Separate contract
本工事=This contract work|現場合わせ=Fit on site|現場調整=Adjust on site|図示=As shown|同上=Same as above|左右勝手違い=Opposite hand
勝手違い=Opposite hand|承認図=Approval drawing|施工図=Shop drawing|完成図=As-built drawing|竣工図=As-built drawing|標準図=Standard drawing
原図=Original drawing|図示の通り=As shown|特記なき限り=Unless otherwise noted|特記無き限り=Unless otherwise noted
指示なき角部は=Unspecified corners:|面取りのこと=chamfer|指示なき寸法公差は=Tolerances not indicated:|バリなきこと=No burrs
溶接しないこと=Do not weld|塗装しないこと=Do not paint|塗装不要=No painting required|加工しないこと=Do not machine|全数検査=100% inspection
全数検査のこと=100% inspection required|キリ=Drill|キリ穴=Drilled hole|リーマ=Reamer|リーマ穴=Reamed hole|通し=Through|深サ=Depth|高サ=Height
長サ=Length|深座ぐり=Deep counterbore|深ザグリ=Deep counterbore|皿ザグリ=Countersink|皿ネジ=Countersunk screw|段付き=Stepped|研磨仕上げ=Polished finish
焼入れ焼戻し=Quenching and tempering|焼入焼戻=Quenching and tempering|焼入=Quenching|焼戻し=Tempering|焼なまし=Annealing|焼きなまし=Annealing
焼ならし=Normalizing|浸炭焼入れ=Carburizing and quenching|高周波焼入れ=Induction hardening|高周波焼入=Induction hardening|窒化=Nitriding|硬度=Hardness
硬質クロムめっき=Hard chrome plating|無電解ニッケルめっき=Electroless nickel plating|脱脂=Degreasing|歯数=Number of teeth|圧力角=Pressure angle
緩み止め=Locking|緩み止め剤=Thread-locking adhesive|ゆるみ止め剤=Thread-locking adhesive|接着剤=Adhesive|グリース=Grease|保温材=Thermal insulation
縦横比=Aspect ratio|外周=Outer circumference|内周=Inner circumference|両端=Both ends|両面=Both sides|片面=One side|裏面=Back side|表面=Surface
東側立面図=East elevation|西側立面図=West elevation|南側立面図=South elevation|北側立面図=North elevation|東立面図=East elevation|西立面図=West elevation
南立面図=South elevation|北立面図=North elevation|各階平面図=Floor plans|屋根伏図=Roof plan|基礎伏図=Foundation plan|床伏図=Floor framing plan
部分詳細図=Partial detail view|拡大図=Enlarged view|拡大=Enlarged|矢視図=View along arrow|矢視=View|外形図=Outline drawing|外形寸法=Outline dimensions
配筋詳細図=Rebar arrangement detail|据付図=Installation drawing|据付=Installation|搬入経路=Delivery route|電線=Electric wire|制御=Control|信号=Signal
変更履歴=Revision history|改訂履歴=Revision history|改定=Revision|工事名称=Project name|工事名=Project name|件名=Project name|縮尺率=Scale|図番号=Drawing No.
発行日=Issue date|作成日=Date prepared|頁=Page|枚数=Number of sheets|規格=Standard|型式=Model|型番=Model No.|仕様=Specification|メーカー=Manufacturer
指示なき限り=Unless otherwise specified|有害な傷=Harmful scratches|有害な欠陥=Harmful defects|ステンレス鋼板=Stainless steel plate|ステンレス鋼=Stainless steel|ステンレス鋼管=Stainless steel pipe|鋼管=Steel pipe|番号を入力=Enter number|図面番号を入力=Enter drawing number
承認を得ること=Obtain approval|緩み止め剤=Threadlocker|ゆるみ止め剤=Threadlocker|高圧注意=Caution: high pressure|高電圧注意=Caution: high voltage|感電注意=Caution: electric shock
高温注意=Caution: hot surface|塗装色=Paint color|指定色=Specified color|増し締めを行うこと=Retighten|増し締めのこと=Retighten|錆びないこと=Must not rust|部詳細=detail|部詳細図=detail view
引込位置=Entry position|左右勝手違い各1個製作=Make 1 pc each, opposite hand|火気厳禁=No open flames|立入禁止=No entry|関係者以外立入禁止=Authorized personnel only|頭上注意=Watch your head|足元注意=Watch your step
バリ取りのこと=Deburr|バリ取り=Deburring|バリ=Burr|錆止め=Rust prevention|錆止め塗装=Anti-rust paint|溶接後加工=Machine after welding
"""

# Too general to force into a machine-translated sentence.
GENERAL_TERMS = set("以上 以下 未満 参考 平面 立面 側面 上面 下面 注意 変更 詳細 名称 番号 加工 作成 設計 予備 単位 入力 出力 "
                    "仕上げ 記号 符号 材料 部品 承認 担当 訂正 既設 新設 別途 図示 貫通 取付 撤去 防水 保温 カバー 増設 "
                    "高さ 長さ 深さ 厚さ 断面 現況 地盤 給水 排水 入口 出口 配線 塗装 開口 図面 寸法 溶接".split())

# Counters, used only directly after a number: 4本 -> 4 pcs
COUNTERS = {"本": "pcs", "個": "pcs", "枚": "sheets", "台": "units", "箇所": "places", "ヶ所": "places", "カ所": "places",
            "か所": "places", "ケ所": "places", "ヵ所": "places", "式": "set", "組": "sets", "面": "sides", "階": "F", "相": "phase",
            "線式": "-wire", "極": "poles", "段": "stages", "列": "rows", "回": "times", "人": "persons", "名": "persons",
            "芯": "cores", "階建": "stories", "階建て": "stories", "以上": "or more", "以下": "or less", "本組": "pcs/set",
            "山": "threads", "巻": "turns", "分": "min", "秒": "s", "時間": "h", "日": "days", "度": "deg", "倍": "times",
            "個所": "places", "カ所": "places", "ミリ": "mm", "円": "yen", "通": "copies", "部": "copies"}


def default_glossary():
    return dict(p.split("=", 1) for line in DEFAULT_GLOSSARY.split("\n") for p in line.split("|") if "=" in p)


def read_user_glossary():
    entries = {}
    if GLOSSARY_FILE.exists():
        raw = GLOSSARY_FILE.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:          # saved by Japanese Excel
            text = raw.decode("cp932", "replace")
        for row in csv.reader(text.splitlines()):
            if len(row) >= 2 and has_japanese(row[0]) and row[1].strip():
                entries[row[0].strip()] = row[1].strip()
    return entries


def save_user_glossary(entries):
    GLOSSARY_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        with GLOSSARY_FILE.open("w", encoding="utf-8-sig", newline="") as fp:
            w = csv.writer(fp)
            w.writerow(["Japanese", "English"])
            w.writerows(entries.items())
    except PermissionError:
        raise RuntimeError("Cannot save the glossary. Is glossary.csv open in Excel? Close it and try again.")


def remember(corrections):
    """Add corrected translations to the user's glossary, for later drawings."""
    entries = read_user_glossary()
    for japanese, english in corrections.items():
        core, english = TextTranslator.core(japanese), english.strip()
        item = split_opening(core)[0]
        mark = item.strip().replace("\u30fb", "-")
        if item and english.startswith(mark) and english != mark:       # "3. ..." is useful without its number
            core, english = core[len(item):], english[len(mark):].strip()
        if has_japanese(core):
            entries[core] = english
    save_user_glossary(entries)


def load_glossary():
    entries = {**default_glossary(), **read_user_glossary()}
    return {normalize(k): v for k, v in entries.items()}


# ---------------------------------------------------------------------------
# Text handling
# ---------------------------------------------------------------------------
JP = r"\u3005-\u3007\u3040-\u30fa\u30fc-\u30ff\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f"
JP_RE = re.compile(f"[{JP}]")
# A Japanese phrase, including punctuation and spaces between Japanese characters.
JP_RUN_RE = re.compile(f"[{JP}](?:[{JP}\u3001\u3002\u300c\u300d\u30fb ]*[{JP}\u3002])?")
FULLWIDTH_RE = re.compile(r"[\uff01-\uff9f\u3000]+")
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
CODE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-]*")
MARKS = "\u25cf\u25cb\u25ce\u25b3\u25b2\u25bd\u25bc\u25a1\u25a0\u2606\u2605\u203b\u2460\u2461\u2462\u2463\u2464\u2465\u2466\u2467\u2468\u2469"
SYMBOLS = "\u03c6\u03a6\u00d8\u00f8\u00b1\u2266\u2267\u2264\u2265\u00d7\u00b0%"
SPELLED = dict(zip("1 2 3 4 5 6 7 8 9 10".split(),
                   ("one|single|first", "two|double|both|second|twice", "three|triple|third|tri", "four", "five", "six", "seven",
                    "eight", "nine", "ten")))
NEGATIVE_JA = re.compile("なき|無き|なし|無し|(?<!少)ない|ません|禁止|不可|不要|厳禁|べからず|(?<!必)(?<!は)(?<!ま)ず(?:に|、|。|$)")
NEGATIVE_EN = re.compile(r"\b(?:no|not|non\w*|never|without|cannot|prohibit\w*|forbid\w*|forbidden|avoid\w*|free|unless|none|absence|"
                         r"unnecessary|omit\w*|un(?!d|it|til|iform|ion|iq|iv)\w+)\b|n't\b|-free|less\b", re.I)
NOT_EN = re.compile(r"\b(?:not|never|cannot)\b|n't\b", re.I)
NEGATIVE_KANJI = re.compile("[なずん無非未不禁止防以外]")
PUNCTUATION = str.maketrans({"\u3001": ", ", "\u3002": ". ", "\u300c": '"', "\u300d": '"', "\u30fb": ".", "\u301c": "~",
                             "\u3010": "[", "\u3011": "]", "\u300e": '"', "\u300f": '"'})


def has_japanese(s):
    return bool(JP_RE.search(s or ""))


def normalize(s):
    """Full-width ASCII -> ASCII, half-width katakana -> normal katakana."""
    return FULLWIDTH_RE.sub(lambda m: unicodedata.normalize("NFKC", m.group()), s)


def normalize_dates(s):
    """2024年3月15日 and 令和6年3月15日 -> 2024-03-15"""
    def date(m):
        year = int(m.group(2)) if m.group(2) != "元" else 1
        year += {"令和": 2018, "平成": 1988, "昭和": 1925}.get(m.group(1), 0)
        return "-".join(["%04d" % year] + ["%02d" % int(x) for x in m.group(3, 4) if x])
    s = re.sub(r"(令和|平成|昭和)\s*(\d{1,2}|元)\s*年(?:\s*(\d{1,2})\s*月(?:\s*(\d{1,2})\s*日)?)?", date, s)
    return re.sub(r"()(\d{4})\s*年\s*(\d{1,2})\s*月(?:\s*(\d{1,2})\s*日)?", date, s)


def decode_escapes(s):
    r"""Decode AutoCAD \U+XXXX and Shift-JIS \M+1XXXX escapes."""
    def mif(m):
        try:
            return bytes.fromhex(m.group(1)).decode("cp932")
        except UnicodeDecodeError:
            return m.group()
    s = re.sub(r"\\U\+([0-9A-Fa-f]{4})", lambda m: chr(int(m.group(1), 16)), s)
    return re.sub(r"\\M\+1([0-9A-Fa-f]{4})", mif, s)


def to_ascii_escapes(s):
    r"""Encode everything outside ASCII as \U+XXXX, which AutoCAD displays normally."""
    out = []
    for ch in s:
        if ord(ch) < 128:
            out.append(ch)
        else:
            u = ch.encode("utf-16-be", "surrogatepass")
            out += ["\\U+%02X%02X" % (u[i], u[i + 1]) for i in range(0, len(u), 2)]
    return "".join(out)


# Codes that must survive untouched, together with their number (%%c12, 45%%d). "visible" ones take up room next to text.
PLAIN_TOKEN = re.compile(r"(?P<visible>%%[cCpP]\d+(?:\.\d+)?|\d+(?:\.\d+)?%%[dD]|%%[cCdDpP%]|%%\d{3}|<>|\[\])|(?P<format>%%[uUoOkK]|\n)")
MTEXT_TOKEN = re.compile(
    r"(?P<visible>%%[cCpP]\d+(?:\.\d+)?|\d+(?:\.\d+)?%%[dD]|%%[cCdDpP%]|%%\d{3}|<>|\[\]|\\S[^;]*;|\\[\\{}])"
    r"|(?P<format>%%[uUoOkK]|\\[ACHQTWfFp][^;]*;|\\[PXNLlOoKk]|\^[IJM]|[{}\n])"
    r"|(?P<space>\\~)"
)
SYMBOL_FONT = re.compile(r"\\[fF][^;]*(gdt|symbol|wingding|webding)", re.I)


def tokenize(s, mtext):
    """-> list of [kind, text]; kind is 'text', 'visible', 'format' or 'space'."""
    tokens, pos = [], 0
    for m in (MTEXT_TOKEN if mtext else PLAIN_TOKEN).finditer(s):
        if m.start() > pos:
            tokens.append(["text", s[pos:m.start()]])
        tokens.append([m.lastgroup, m.group()])
        pos = m.end()
    if pos < len(s):
        tokens.append(["text", s[pos:]])
    if mtext and not SYMBOL_FONT.search(s):
        # Japanese MTEXT often switches font in the middle of a sentence. Drop those
        # switches so the sentence is translated as a whole.
        i = 1
        while i < len(tokens) - 1:
            a, b, c = tokens[i - 1:i + 2]
            if (b[0] == "format" and b[1][:2] in ("\\f", "\\F") and a[0] == c[0] == "text"
                    and (has_japanese(a[1]) or has_japanese(c[1]))):
                tokens[i - 1:i + 2] = [["text", a[1] + c[1]]]
            else:
                i += 1
    return tokens


def numbers(s):
    return sorted(NUMBER_RE.findall(normalize(s)))


def join_words(parts):
    """Join pieces, adding a space only where two words or numbers would touch."""
    out = ""
    for p in parts:
        if out and p and re.search(r"[\w.:\)]$", out) and re.match(r"[\w(]", p):
            out += " "
        out += p
    return out


def split_sentences(text):
    """Split after Japanese full stops, and cut very long text at a comma or 200 characters."""
    out = []
    for s in re.findall("[^\u3002\uff01\uff1f]*[\u3002\uff01\uff1f]+|[^\u3002\uff01\uff1f]+", text):
        while len(s) > 200:
            cut = s.rfind("\u3001", 0, 200) + 1 or 200
            out.append(s[:cut])
            s = s[cut:]
        out.append(s)
    return [s.strip() for s in out if s.strip()] or [text]


# ---------------------------------------------------------------------------
# Translation
# ---------------------------------------------------------------------------
# Drawing notes end in "...koto" (to be done). The model turns that into "the act of
# doing", but it translates a request ("...te kudasai") as a normal instruction.
KUDASAI = "\u3066\u304f\u3060\u3055\u3044"
INSTRUCTIONS = [(re.compile(a + "\u3053\u3068(?=[\u3002.]?$)"), b) for a, b in (
    ("(?<=[\u3066\u3067])\u3044\u308b", "\u3044\u306a\u3051\u308c\u3070\u306a\u308a\u307e\u305b\u3093"),        # -te iru koto
    ("\u304c(?:\u306a\u3044|\u7121\u3044)", "\u304c\u3042\u3063\u3066\u306f\u306a\u308a\u307e\u305b\u3093"),       # ga nai koto
    ("\u3092\u7528\u3044\u308b", "\u3092\u4f7f\u7528\u3057" + KUDASAI),                                  # wo mochiiru koto
    ("(?<!\u3067)(?<!\u306f)\u306a\u3044", "\u306a\u3044\u3067\u304f\u3060\u3055\u3044"),        # nai koto
    ("(?<=[\u3400-\u9fff\u30a0-\u30ff])(?:\u3059\u308b|\u306e)", "\u3057" + KUDASAI),                # suru koto, no koto
    ("(?<=[\u3068\u306b])\u3059\u308b", "\u3057" + KUDASAI),                                           # to suru koto
    ("(?<=[\u3400-\u9fff])\u3059", "\u3057" + KUDASAI),                                                 # -su koto
    ("(?<=[\u3400-\u9fff])\u304f", "\u3044" + KUDASAI),                                                 # -ku koto
    ("(?<=[\u3400-\u9fff])[\u3046\u3064]", "\u3063" + KUDASAI),                                        # -u, -tsu koto
    ("(?<=[\u3048\u3051\u305b\u306d\u3078\u3081\u308c\u3052\u305c\u3067\u3079])\u308b", KUDASAI),   # -eru koto
    ("(?<=[\u3066\u5f97\u7528])(?<!\u3063\u3066)\u308b", KUDASAI), ("(?<=\u7528)\u3044\u308b", "\u3044" + KUDASAI))]


# Standard openings of drawing notes, translated separately from the rest of the sentence.
OPENINGS = [(re.compile("^" + a + "(?:\u9650\u308a|\u5834\u5408)(?:\u306f|\u3001|,| )*"), b) for a, b in (
    ("\u7279\u8a18(?:\u306a\u304d|\u7121\u304d|(?:\u306e|\u304c)?\u306a\u3044)", "Unless otherwise noted, "),
    ("(?:\u6307\u793a|\u6307\u5b9a)(?:\u306a\u304d|\u7121\u304d|(?:\u306e|\u304c)?\u306a\u3044)", "Unless otherwise specified, "))]


# Item numbers and bullets: "1. ", "(2)", "3)", a circled number, a dot or a reference mark
ITEM_RE = re.compile(f"(?:\\(\\d{{1,2}}\\)|\\d{{1,2}}[.)](?=[ {JP}])|[\u2460-\u2473\u30fb\u25cf\u25cb\u25a0\u25a1\u203b*-](?![\u5370\\d])) *")


def split_opening(s):
    """-> (item number, English opening, rest of the sentence)"""
    m = ITEM_RE.match(s)
    item, s = (m.group(), s[m.end():]) if m and has_japanese(s[m.end():]) else ("", s)
    for rx, english in OPENINGS:
        m = rx.match(s)
        if m and has_japanese(s[m.end():]):
            return item, english, s[m.end():]
    return item, "", s


def as_instruction(s):
    for rx, new in INSTRUCTIONS:
        if rx.search(s):
            return rx.sub(new, s)
    return s


def is_looping(s):
    words = s.lower().split()
    return any(words[i:i + 1] * 3 == words[i:i + 3] for i in range(len(words) - 2))


class FuguMT:
    """Japanese -> English neural model, run on this computer by CTranslate2."""

    def __init__(self, folder=MODEL_DIR):
        try:
            import ctranslate2
            import sentencepiece
        except ImportError as exc:
            raise RuntimeError("The translation packages are missing or cannot start. " + SET_UP_HINT + "\n"
                               "If it still fails after that, install the Microsoft Visual C++ Redistributable "
                               "(https://aka.ms/vs/17/release/vc_redist.x64.exe).\n(%s)" % exc)
        if not model_ready(folder):
            raise RuntimeError("The Japanese-English model is not installed. " + SET_UP_HINT)
        # Loaded from memory, because the libraries cannot open paths with Japanese letters.
        data = {name: (Path(folder) / name).read_bytes() for name in MODEL_FILES}
        self.source = sentencepiece.SentencePieceProcessor(model_proto=data.pop("source.spm"))
        self.target = sentencepiece.SentencePieceProcessor(model_proto=data.pop("target.spm"))
        self.model = ctranslate2.Translator("fugumt", device="cpu", compute_type="int8", files=data,
                                            intra_threads=os.cpu_count() or 4)

    def run(self, texts, **options):
        batch = [self.source.encode(t, out_type=str) + ["</s>"] for t in texts]
        results = self.model.translate_batch(batch, beam_size=5, max_batch_size=1024, batch_type="tokens",
                                             max_decoding_length=256, **options)
        return [self.target.decode(r.hypotheses[0]).replace("\u2581", " ").strip() for r in results]

    def __call__(self, texts):
        """list of Japanese strings -> list of English strings"""
        out = self.run([as_instruction(t) for t in texts])
        stuck = [i for i, s in enumerate(out) if is_looping(s)]
        if stuck:                                   # "through through through ..."
            for i, s in zip(stuck, self.run([as_instruction(texts[i]) for i in stuck], no_repeat_ngram_size=3)):
                out[i] = s
        return out


def model_ready(folder=MODEL_DIR):
    return all((Path(folder) / name).is_file() for name in MODEL_FILES)


def char_class(ch):
    for cls in ("\u3005\u4e00-\u9fff", "\u30a1-\u30fa\u30fc"):
        if re.match("[%s]" % cls, ch):
            return cls
    return ""


class TextTranslator:
    """Glossary first, then the machine translator, with safety checks and a cache."""

    def __init__(self, machine, glossary):
        self.machine = machine      # callable: list of str -> list of str
        self.cache = {}             # Japanese phrase -> (English, status)
        self.raw = {}               # machine results
        self.set_glossary(glossary)

    def set_glossary(self, glossary):
        self.glossary = glossary
        self.terms = sorted(glossary, key=len, reverse=True)
        # Terms that machine translation has to respect. They only match as whole words.
        self.checked_terms = []
        mixed = [t for t in self.terms if has_japanese(t) and re.search("[A-Za-z]", t)]     # ALC板
        self.run_re = re.compile("|".join(["(?<![A-Za-z])" + re.escape(t) for t in mixed] + [JP_RUN_RE.pattern]))
        for t in self.terms:
            if len(t) > 1 and t not in GENERAL_TERMS and has_japanese(t) and not re.search("[はのこときを]$", t):
                a, b = char_class(t[0]), char_class(t[-1])
                self.checked_terms.append((t, re.compile((f"(?<![{a}])" if a else "") + re.escape(t)
                                                         + (f"(?![{b}])" if b else ""))))

    # --- glossary ---------------------------------------------------------
    def from_glossary(self, s):
        """Translate s if it consists entirely of glossary terms, else None."""
        if s.strip() in self.glossary:
            return self.glossary[s.strip()]
        key = re.sub(r"(?<=[^\x00-\x7f]) +(?=[^\x00-\x7f])", "", s.strip())   # 図 面 -> 図面
        if key in self.glossary:
            return self.glossary[key]
        stop = "." if key.endswith("\u3002") else ""
        key = key.rstrip("\u3002")
        words, i = [], 0
        while i < len(key):
            term = next((t for t in self.terms if key.startswith(t, i)), None)
            if term is None:
                return None
            words.append(self.glossary[term])
            i += len(term)
        if not words:
            return None
        return " ".join([words[0]] + [w if w[:2].isupper() else w[0].lower() + w[1:] for w in words[1:]]) + stop

    def known(self, core):
        """Translation without the machine: all Japanese parts are glossary terms or counters."""
        out = self.from_glossary(core)
        if out is None:
            parts, complete = self.by_parts(core, machine=False)
            out = parts if complete else None
        return out

    def by_parts(self, core, machine=True):
        """Keep numbers and codes where they are and translate only the Japanese between them."""
        core = re.sub(r"(\d+(?:[.,/]\d+)*(?: ?[A-Za-z\u00b0%]+)?)\u672a\u6e80", r"less than \1", core)
        parts, pos, complete = [], 0, True
        for m in self.run_re.finditer(core):
            run, before = m.group(), core[pos:m.start()]
            parts.append(before)
            en = COUNTERS.get(run) if re.search(r"\d ?$", before) else None
            en = en or self.from_glossary(run) or (self.tidy(run, self.translate_raw(run)) if machine else None)
            if en is None or numbers(en) != numbers(run):
                en, complete = run, False
                if not machine:
                    return "", False
            parts.append(en)
            pos = m.end()
        parts.append(core[pos:])
        return " ".join(join_words(parts).translate(PUNCTUATION).split()), complete

    # --- machine translation ----------------------------------------------
    def warm(self, texts, tick=lambda f: None):
        """Translate many texts in batches, which is several times faster than one by one."""
        todo = sorted({t for t in texts if t not in self.raw}, key=len)
        for i in range(0, len(todo), 48):
            tick(i / len(todo))
            chunk = [split_sentences(t) for t in todo[i:i + 48]]
            flat = iter(self.machine([s for c in chunk for s in c]))
            for text, sentences in zip(todo[i:i + 48], chunk):
                self.raw[text] = " ".join(next(flat) for _ in sentences)
        tick(1)

    def translate_raw(self, s):
        self.warm([s])
        return self.raw[s]

    def tidy(self, core, out):
        """Clean up machine output. None if it is unusable."""
        out = " ".join((out or "").translate(PUNCTUATION).split())
        out = re.sub(r"(^|[.!] )please ([a-z])", lambda m: m.group(1) + m.group(2).upper(), out, flags=re.I)
        if out.count("(") != out.count(")"):
            out = out.strip("()")
        if not out or is_looping(out) or has_japanese(out) or "\u2047" in out or "<unk>" in out:
            return None
        if out.isupper() and len(out) > 8 and not re.search("[A-Za-z]", core):
            out = out.capitalize()
        # The model writes "less than 5" for "5 or less", which matters on a drawing.
        for ja, never, bad, good in (("\u4ee5\u4e0b", "\u672a\u6e80", "less|under|below", "or less"),
                                     ("\u4ee5\u4e0a", "\u8d85", "more|over|above|greater", "or more")):
            if ja in core and never not in core:
                out = re.sub(r"\b(?:%s)(?: than)? ((?:[A-Z\u03c6\u00b1-]{0,2})\d+(?:[.,/]\d+)*(?: ?(?:mm|cm|m|%%|kN|N|MPa|kg|\u00b0C|\u00b0|degrees(?: Celsius)?))?)(?![\w/])" % bad,
                             r"\1 " + good, out)
        if not re.search(r"[\u3002.\uff0e]$", core):
            out = out.rstrip(".")
        if out[:1].islower() and not core.startswith(out[:2]):
            out = out[0].upper() + out[1:]
        return out or None

    def find_terms(self, core):
        found, taken = [], [False] * len(core)
        for t, rx in self.checked_terms:
            if t in core:
                for m in rx.finditer(core):
                    if not any(taken[m.start():m.end()]):
                        taken[m.start():m.end()] = [True] * len(t)
                        found.append((m.start(), t))
        return found

    def missing_terms(self, core, out):
        """Glossary terms whose English word does not show up in the translation."""
        words = re.findall(r"[a-z0-9']+", (out or "").lower())
        missing = []
        for pos, t in self.find_terms(core):
            for w in re.findall(r"[a-z0-9']+", self.glossary[t].lower()):
                stem = w if len(w) < 5 else w[:max(4, len(w) - 3)]
                if len(w) > 2 and not any(x.startswith(stem) for x in words):
                    missing.append((pos, t))
                    break
        return missing

    def with_terms(self, core, missing):
        """Put the English glossary words into the Japanese sentence, so the machine uses them."""
        for pos, t in sorted(missing, reverse=True):
            en = self.glossary[t]
            en = en if en[:2].isupper() else en[0].lower() + en[1:]
            before = " " if re.search(r"[A-Za-z0-9]$", core[:pos]) else ""
            after = " " if re.match(r"[A-Za-z0-9]", core[pos + len(t):]) else ""
            core = core[:pos] + before + en + after + core[pos + len(t):]
        return core

    def repair_terms(self, out, missing):
        """The machine sometimes misspells an inserted word: 'filledet weld' -> 'fillet weld'."""
        words = (out or "").split()
        for _, t in missing:
            en = self.glossary[t]
            n = len(en.split())
            for i in range(len(words) - n + 1):
                have = " ".join(words[i:i + n])
                bare = have.rstrip(".,;:")
                ratio = difflib.SequenceMatcher(None, bare.lower(), en.lower()).ratio()
                if 0.8 <= ratio < 1 and bare.lower() not in (en.lower() + "s", en.lower() + "es"):
                    words[i:i + n] = [(en if i == 0 else en.lower()) + have[len(bare):]]
                    break
        return " ".join(words)

    def damage(self, core, out):
        """Numbers, codes and symbols must never change. -> True if they did."""
        if not out:
            return True
        want, have = collections.Counter(numbers(core)), collections.Counter(numbers(out))
        if have - want:
            return True
        low = out.lower()
        for n in want - have:
            if not re.search(r"\b(?:%s)" % SPELLED.get(n, "$^"), low):
                return True
        flat = re.sub(r"[\s,]", "", out)
        for code in CODE_RE.findall(core):
            code = code.strip(".-")
            if re.search("[A-Za-z]", code):
                if (code if re.search("[A-Z]", code) else code.lower()) not in (flat if re.search("[A-Z]", code) else flat.lower()):
                    return True
        return any(c in core and c not in out for c in SYMBOLS)

    def doubt(self, core, out):
        """-> reason to look at this translation, or ''"""
        if NEGATIVE_JA.search(core) and not NEGATIVE_EN.search(out):
            return "a 'not' or 'no' may be missing"
        if NOT_EN.search(out) and not NEGATIVE_KANJI.search(core):
            return "'not' was added"
        missing = self.missing_terms(core, out)
        if missing:
            return "expected " + ", ".join("'%s'" % self.glossary[t] for _, t in missing)
        marks = [c for c in MARKS if c in core and c not in out and not (c == "\u203b" and "*" in out)]
        if marks:
            return "the mark %s is missing" % marks[0]
        # Is anything left in the English besides the glossary terms?
        rest, words = core, set(re.findall("[a-z]+", out.lower()))
        for _, t in self.find_terms(core):
            rest = rest.replace(t, "")
            words -= set(re.findall("[a-z]+", self.glossary[t].lower()))
        if len(core) >= 12 and len(out) < len(core) * 0.7 or len(re.findall("[\u3400-\u9fff\u30a1-\u30fa]", rest)) > 1 and not words:
            return "part of the text may be missing"
        return ""

    def by_machine(self, core):
        plain = self.tidy(core, self.translate_raw(core))
        good = None if self.damage(core, plain) else plain
        if good and not self.doubt(core, good):
            return good, "machine"
        missing = self.missing_terms(core, plain)
        if missing:
            second = self.tidy(core, self.repair_terms(self.translate_raw(self.with_terms(core, missing)), missing))
            if not self.damage(core, second):
                if not self.doubt(core, second):
                    return second, "machine"
                if good is None or len(self.missing_terms(core, second)) < len(missing):
                    good = second
        if good:
            return good, "CHECK: " + self.doubt(core, good)
        out, complete = self.by_parts(core)
        return out, "CHECK: translated in parts" if complete else "CHECK: not fully translated"

    # --- public -------------------------------------------------------------
    @staticmethod
    def core(s):
        return normalize_dates(normalize(s)).strip()

    def phrase(self, s):
        """Translate one run of visible text. -> (english, status)"""
        if s not in self.cache:
            src, core = normalize(s), self.core(s)
            item, opening, rest = ("", "", core) if core in self.glossary else split_opening(core)
            out, status = (self.known(rest), "glossary") if has_japanese(core) else (core, "date")
            if out is None:
                out, status = self.by_machine(rest)
            if opening:
                out = opening + (out if re.match("[A-Z0-9]{2}|[A-Z][^a-z]", out) else out[0].lower() + out[1:])
            if item:
                out = item.strip().replace("\u30fb", "-") + " " + out
            lead = src[:len(src) - len(src.lstrip())]
            self.cache[s] = (lead + out + src[len(src.rstrip()):], status)
        return self.cache[s]

    def prepare(self, items, tick=lambda f: None):
        """Translate all phrases of a drawing at once. items: (raw text, is_mtext). -> list of new phrases"""
        phrases = {}
        for raw, mtext in items:
            s = decode_escapes(raw)
            if has_japanese(s):
                for kind, text in tokenize(s, mtext):
                    if kind == "text" and has_japanese(text) and text not in self.cache:
                        phrases[text] = self.core(text)
        cores = [c for c in dict.fromkeys(split_opening(p)[2] for p in phrases.values()) if has_japanese(c) and self.known(c) is None]
        self.warm(cores, lambda f: tick(f * 0.7))
        retry = []
        for c in cores:
            missing = self.missing_terms(c, self.tidy(c, self.raw[c]))
            if missing:
                retry.append(self.with_terms(c, missing))
        self.warm(retry, lambda f: tick(0.7 + f * 0.3))
        for p in phrases:
            self.phrase(p)
        return list(phrases)

    def correct(self, s, english):
        """Use the user's translation for phrase s."""
        src = normalize(s)
        lead = src[:len(src) - len(src.lstrip())]
        self.cache[s] = (lead + english.strip() + src[len(src.rstrip()):], "corrected")

    def translate(self, raw, mtext):
        """-> (new_raw, status) or None when there is no Japanese."""
        s = decode_escapes(raw)
        if not has_japanese(s):
            return None
        tokens = tokenize(s, mtext)
        status, out, prev = "", "", None           # prev = last visible token
        for kind, text in tokens:
            translated = kind == "text" and has_japanese(text)
            if translated:
                text, st = self.phrase(text)
                if not status or st.startswith("CHECK") or status in ("glossary", "date"):
                    status = status if status.startswith("CHECK") else st
                if mtext:
                    text = re.sub(r"([\\{}])", r"\\\1", text)
            if kind in ("text", "visible") and prev and (translated or prev[1]):
                if re.search(r"[\w.:]$|>$", prev[0]) and re.match(r"\w|<>|%%[cCpP]|\\S", text):
                    text = " " + text
            out += text
            if kind in ("text", "visible"):
                prev = (text, translated)
            elif kind == "space" or text in ("\\P", "\\X", "\\N", "\n", "^J"):
                prev = None
        return out, status or "glossary"


# ---------------------------------------------------------------------------
# DWG text editing with the LibreDWG library. The drawing is loaded, only text
# is changed, and it is written back in its own version. This runs in a helper
# process (see worker_main), so Cancel works at once and a crash inside LibreDWG
# cannot take the app down.
# ---------------------------------------------------------------------------
PLAIN_TYPES = {"TEXT", "ATTRIB", "ATTDEF"}
DWG_VERSIONS = {"AC1012": "R13", "AC1014": "R14", "AC1015": "2000", "AC1018": "2004", "AC1021": "2007", "AC1024": "2010",
                "AC1027": "2013", "AC1032": "2018"}
# Used when LibreDWG cannot re-read what it wrote in the original version.
DWG_FALLBACKS = {"AC1018": ("r2010",), "AC1021": ("r2018",), "AC1024": ("r2018",), "AC1027": ("r2018",)}
DWG_CODEPAGES = {2: "latin-1", 11: "cp437", 12: "cp850", 22: "cp932", 24: "cp950", 25: "cp949", 27: "cp866", 28: "cp1250",
                 29: "cp1251", 30: "cp1252", 31: "gbk", 32: "cp1253", 33: "cp1254", 34: "cp1255", 35: "cp1256", 36: "cp1257",
                 37: "cp874", 38: "cp932", 39: "gbk", 40: "cp949", 41: "cp950", 42: "johab", 44: "cp1258"}
R_2000, R_2007, R_2010, DWG_CRITICAL = 25, 34, 36, 128


class DwgField(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("type", ctypes.c_char_p), ("size", ctypes.c_ushort),
                ("offset", ctypes.c_ushort), ("bits", ctypes.c_ushort), ("dxf", ctypes.c_short)]


class DwgHeader(ctypes.Structure):          # start of Dwg_Data
    _fields_ = [("version", ctypes.c_int), ("from_version", ctypes.c_int), ("release", ctypes.c_ubyte),
                ("zero", ctypes.c_ubyte), ("entity_sections", ctypes.c_ushort), ("vars", ctypes.c_ushort),
                ("thumbnail", ctypes.c_uint32), ("dwg_version", ctypes.c_ubyte), ("maint_version", ctypes.c_ubyte),
                ("old", ctypes.c_uint32 * 6), ("codepage", ctypes.c_ushort), ("unknown", ctypes.c_ubyte),
                ("app_version", ctypes.c_ubyte), ("app_maint", ctypes.c_ubyte), ("addresses", ctypes.c_uint32 * 5),
                ("sections", ctypes.c_uint32), ("num_sections", ctypes.c_uint32)]


class DwgHandle(ctypes.Structure):
    _fields_ = [("code", ctypes.c_ubyte), ("size", ctypes.c_ubyte), ("value", ctypes.c_uint64), ("shared", ctypes.c_ubyte)]


class DwgRef(ctypes.Structure):
    _fields_ = [("obj", ctypes.c_void_p), ("handle", DwgHandle), ("absolute", ctypes.c_uint64)]


class DwgObject(ctypes.Structure):          # start of Dwg_Object
    _fields_ = [("size", ctypes.c_uint32), ("address", ctypes.c_size_t), ("type", ctypes.c_ushort),
                ("index", ctypes.c_uint32), ("fixedtype", ctypes.c_int), ("name", ctypes.c_char_p),
                ("dxfname", ctypes.c_char_p), ("supertype", ctypes.c_int), ("common", ctypes.c_void_p), ("handle", DwgHandle),
                ("parent", ctypes.c_void_p), ("klass", ctypes.c_void_p), ("bitsize", ctypes.c_uint32),
                ("bitsize_pos", ctypes.c_size_t), ("hdlpos", ctypes.c_size_t), ("bitsize_set", ctypes.c_ubyte),
                ("has_strings", ctypes.c_ubyte), ("stringstream", ctypes.c_uint32), ("handlestream", ctypes.c_uint64),
                ("common_size", ctypes.c_size_t), ("num_raw_bits", ctypes.c_uint32)]


class DwgLibrary:
    """The LibreDWG functions this program needs. Struct layouts come from the library's own field tables."""

    def __init__(self, path):
        path = Path(path).resolve()
        if os.name == "nt":
            os.add_dll_directory(str(path.parent))
        self.lib = lib = ctypes.CDLL(str(path))
        ptr, text = ctypes.c_void_p, ctypes.c_char_p
        for name, result, args in (
                ("dwg_read_file", ctypes.c_int, (text, ptr)), ("dwg_write_file", ctypes.c_int, (text, ptr)),
                ("dwg_free", None, (ptr,)), ("dwg_version_as", ctypes.c_int, (text,)),
                ("dwg_get_num_objects", ctypes.c_uint32, (ptr,)), ("dwg_get_object", ctypes.POINTER(DwgObject), (ptr, ctypes.c_uint32)),
                ("dwg_dynapi_entity_fields", ctypes.POINTER(DwgField), (text,)),
                ("dwg_dynapi_subclass_fields", ctypes.POINTER(DwgField), (text,)),
                ("dwg_dynapi_common_entity_fields", ctypes.POINTER(DwgField), ()),
                ("dwg_dynapi_subclass_size", ctypes.c_int, (text,)),
                ("dwg_dynapi_entity_set_value", ctypes.c_bool, (ptr, text, text, ptr, ctypes.c_bool)),
                ("dwg_dynapi_subclass_set_value", ctypes.c_bool, (ptr, ptr, text, text, ptr, ctypes.c_bool))):
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = result, args
        self.tables = {}

    def fields(self, struct):
        """-> {field name: DwgField} for an entity, an object or a nested struct"""
        if struct not in self.tables:
            table = (self.lib.dwg_dynapi_common_entity_fields() if struct == "*" else
                     self.lib.dwg_dynapi_entity_fields(struct.encode()) or self.lib.dwg_dynapi_subclass_fields(struct.encode()))
            out, i = {}, 0
            while table and table[i].name:
                out[table[i].name.decode()] = table[i]
                i += 1
            self.tables[struct] = out
        return self.tables[struct]

    def size(self, struct):
        return self.lib.dwg_dynapi_subclass_size(struct.encode())


class Drawing:
    """One DWG file in memory."""

    def __init__(self, library, filename):
        self.L, self.lib = library, library.lib
        self.buffer = ctypes.create_string_buffer(1 << 20)         # more than any Dwg_Data needs
        self.data = ctypes.addressof(self.buffer)
        self.header = DwgHeader.from_buffer(self.buffer)
        error = self.lib.dwg_read_file(filename.encode(), self.data)
        self.count = self.lib.dwg_get_num_objects(self.data)
        if error >= DWG_CRITICAL or not self.count:
            raise RuntimeError("LibreDWG cannot read this drawing (error %d)." % error)
        self.wide = self.header.from_version >= R_2007
        self.codec = DWG_CODEPAGES.get(self.header.codepage, "cp932")
        self.objects, self.records, self.lent = [], {}, []
        for i in range(self.count):
            o = self.lib.dwg_get_object(self.data, i)
            if o and o.contents.name and o.contents.common:
                c = o.contents
                body = ctypes.c_void_p.from_address(c.common + 8).value
                if body:
                    self.objects.append((c.name.decode("ascii", "replace"), body, c.handle.value, c.supertype == 0, c.common))
                    self.records[body] = c

    def close(self):
        for slot, original, _ in self.lent:         # LibreDWG must not free Python's memory
            slot.value = original
        self.lib.dwg_free(self.data)

    # --- fields -------------------------------------------------------------
    def number(self, at, struct, field, ctype=None):
        f = self.L.fields(struct).get(field)
        if f is None:
            return 0
        ctype = ctype or {1: ctypes.c_ubyte, 2: ctypes.c_ushort, 4: ctypes.c_uint32}[f.size]
        return ctype.from_address(at + f.offset)

    def child(self, at, struct, field):
        """-> (address, struct name) of an embedded struct"""
        f = self.L.fields(struct)[field]
        return at + f.offset, f.type.decode().replace("Dwg_", "", 1)

    def children(self, at, struct, field, count):
        """-> [(address, struct name)] of an array of structs"""
        f, n = self.L.fields(struct)[field], self.number(at, struct, count).value
        start, name = ctypes.c_void_p.from_address(at + f.offset).value, f.type.decode().replace("Dwg_", "", 1).rstrip("*")
        size = self.L.size(name)
        return [(start + i * size, name) for i in range(n)] if start and size > 0 else []

    def get(self, at, struct, field):
        f = self.L.fields(struct).get(field)
        p = f and ctypes.c_void_p.from_address(at + f.offset).value
        if not p:
            return ""
        if field == "data_date":                    # raw value of a table cell: UTF-16 with a byte count
            if self.number(at, struct, "data_type").value not in (4, 512):
                return ""
            size = self.number(at, struct, "data_size").value
            return ctypes.string_at(p, size & ~1).decode("utf-16-le", "replace").rstrip("\0")
        if not self.wide:
            return ctypes.string_at(p).decode(self.codec, "replace")
        if ctypes.sizeof(ctypes.c_wchar) == 2:
            return ctypes.wstring_at(p)
        n = 0
        while ctypes.c_ushort.from_address(p + 2 * n).value:
            n += 1
        return ctypes.string_at(p, 2 * n).decode("utf-16-le", "replace")

    def set(self, at, struct, field, text, nested):
        if field == "data_date":
            size, slot = self.number(at, struct, "data_size"), ctypes.c_void_p.from_address(at + self.L.fields(struct)[field].offset)
            old, end = ctypes.string_at(slot.value, size.value), b"\0\0"
            raw = text.encode("utf-16-le", "surrogatepass") + (end if old.endswith(end) else b"")
            buffer = ctypes.create_string_buffer(raw, len(raw) + 2)
            self.lent.append((slot, slot.value, buffer))
            slot.value, size.value = ctypes.addressof(buffer), len(raw)
            return
        if self.wide:
            raw = "".join(c if ord(c) < 0x10000 else to_ascii_escapes(c) for c in text).encode("utf-8")
        else:
            raw = b"".join(c.encode(self.codec) if _encodable(c, self.codec) else to_ascii_escapes(c).encode() for c in text)
        value = ctypes.c_char_p(raw)
        if nested:
            ok = self.lib.dwg_dynapi_subclass_set_value(self.data, at, struct.encode(), field.encode(), ctypes.byref(value), True)
        else:
            ok = self.lib.dwg_dynapi_entity_set_value(at, struct.encode(), field.encode(), ctypes.byref(value), True)
        if not ok:
            raise RuntimeError("LibreDWG refused to change %s.%s." % (struct, field))

    # --- text ---------------------------------------------------------------
    def places(self, name, body):
        """-> [(address, struct, field, is_mtext, nested)] of all translatable text in one object"""
        fields = self.L.fields(name)
        if name in ("TEXT", "ATTRIB"):
            out = [(body, name, "text_value", False, False)]
        elif name == "ATTDEF":
            out = [(body, name, "default_value", False, False), (body, name, "prompt", False, False)]
        elif name == "MTEXT":
            return [(body, name, "text", True, False)]
        elif name == "TOLERANCE":
            return [(body, name, "text_value", True, False)]
        elif "user_text" in fields:
            return [(body, name, "user_text", True, False)]
        elif name == "MULTILEADER":
            at, struct = self.child(body, name, "ctx")
            if not self.number(at, struct, "has_content_txt").value:
                return []
            at, struct = self.child(at, struct, "content")
            at, struct = self.child(at, struct, "txt")
            return [(at, struct, "default_text", True, True)]
        elif name in ("TABLE", "TABLECONTENT"):
            out = []
            if "cells" in fields:
                for at, struct in self.children(body, name, "cells", "num_cells"):
                    out.append((at, struct, "text_value", True, True))
                    at, struct = self.child(at, struct, "value")
                    out += [(at, struct, f, True, True) for f in ("data_string", "data_date", "value_string")]
            at, struct = self.child(body, name, "tdata")
            for row in self.children(at, struct, "rows", "num_rows"):
                for cell in self.children(*row, "cells", "num_cells"):
                    for at, struct in self.children(*cell, "cell_contents", "num_cell_contents"):
                        out += [(a, s, "value", True, True) for a, s in self.children(at, struct, "attrs", "num_attrs")]
                        at, struct = self.child(at, struct, "value")
                        out += [(at, struct, f, True, True) for f in ("data_string", "data_date", "value_string")]
            return out
        else:
            return []
        if "mtext" in fields:                       # multi-line attributes
            at, struct = self.child(body, name, "mtext")
            out.append((at, struct, "text", True, True))
        return out

    def texts(self):
        """-> [(index, name, body, handle, place, common)], always in the same order for the same drawing"""
        i = 0
        for name, body, handle, _, common in self.objects:
            for place in self.places(name, body):
                yield i, name, body, handle, place, common
                i += 1

    def locations(self):
        """-> function that names the layout or block an entity is in"""
        blocks, layouts, owners = {}, {}, {}
        for name, body, handle, is_entity, common in self.objects:
            if name == "BLOCK_HEADER":
                blocks[handle] = self.get(body, name, "name")
            elif name == "LAYOUT":
                f = self.L.fields(name).get("block_header")
                ref = f and ctypes.c_void_p.from_address(body + f.offset).value
                if ref:
                    layouts[DwgRef.from_address(ref).absolute] = self.get(body, name, "layout_name")
            elif name in ("INSERT", "MINSERT"):
                owners[handle] = common

        def where(common, depth=0):
            mode = self.number(common, "*", "entmode").value
            if mode:
                return "Model" if mode == 2 else "Layout"
            ref = ctypes.c_void_p.from_address(common + self.L.fields("*")["ownerhandle"].offset).value
            owner = DwgRef.from_address(ref).absolute if ref else 0
            if owner in owners and depth < 5:
                return where(owners[owner], depth + 1)
            name = blocks.get(owner, "")
            if name.upper().startswith(("*MODEL_SPACE", "*PAPER_SPACE")):
                return layouts.get(owner) or name.strip("*")
            return "Block " + name if name else ""
        return where

    def squeeze(self, name, body, scale):
        """Narrow a single-line text."""
        f = self.L.fields(name)
        if name not in PLAIN_TYPES or self.number(body, name, "horiz_alignment").value in (3, 5):
            return
        width = ctypes.c_double.from_address(body + f["width_factor"].offset)
        width.value = round((width.value or 1.0) * scale, 4)
        if self.header.from_version >= R_2000:
            flags = self.number(body, name, "dataflags")
            flags.value &= ~0x10                    # 0x10 = "width factor not stored"

    # --- checking -------------------------------------------------------------
    def counts(self):
        return collections.Counter(o[0] for o in self.objects if o[3])

    COORDINATES = {"BD", "RD", "BT", "2RD", "2BD", "3RD", "3BD", "BE", "2DPOINT", "3DPOINT"}

    def fingerprints(self):
        """-> {handle: coordinates, sizes and angles}, to prove that a rewritten drawing kept its geometry"""
        out, layout = {}, {}
        for name, body, handle, is_entity, _ in self.objects:
            if not is_entity:
                continue
            if name not in layout:
                table = self.L.fields(name)
                fields = [f for n, f in table.items() if f.type.decode() in self.COORDINATES
                          and not (n == "width_factor" and name in PLAIN_TYPES)]
                size = max([f.offset + f.size for f in fields], default=0)
                mask = bytearray(size)
                for f in fields:
                    mask[f.offset:f.offset + f.size] = b"\xff" * f.size
                points = table.get("points")
                points = points if points and points.type.decode() in ("2RD*", "3BD*", "3DPOINT*", "2DPOINT*") else None
                layout[name] = size, int.from_bytes(mask, "little"), points
            size, mask, points = layout[name]
            value = (int.from_bytes(ctypes.string_at(body, size), "little") & mask).to_bytes(size, "little")
            if points:
                at, n = ctypes.c_void_p.from_address(body + points.offset).value, self.number(body, name, "num_points").value
                value += ctypes.string_at(at, n * 8 * int(points.type.decode()[0])) if at else b""
            out[handle] = name, value
        return out


def same_numbers(a, b):
    """Equal apart from rounding in the last digits?"""
    if a == b:
        return True
    n = len(a) // 8
    return len(a) == len(b) and all(math.isclose(x, y, rel_tol=1e-9, abs_tol=1e-9) or x != x
                                    for x, y in zip(unpack("<%dd" % n, a[:8 * n]), unpack("<%dd" % n, b[:8 * n])))


def worker_read(library, src, result):
    d = Drawing(library, src)
    texts, where, cache = [], d.locations(), {}
    for i, name, body, handle, (at, struct, field, mtext, nested), common in d.texts():
        raw = d.get(at, struct, field)
        if raw and has_japanese(decode_escapes(raw)):
            if common not in cache:
                cache[common] = where(common) if name != "TABLECONTENT" else ""
            texts.append([i, name, "%X" % handle, cache[common], mtext, raw])
    xrefs = [d.get(b, n, "xref_pname") or d.get(b, n, "name") for n, b, *_ in d.objects
             if n == "BLOCK_HEADER" and d.number(b, n, "blkisxref").value]
    result.update(texts=texts, counts=d.counts(), xrefs=xrefs)


def worker_write(library, src, edits, dst, version, result):
    d = Drawing(library, src)
    before, geometry, expected = d.counts(), d.fingerprints(), {}
    changed = []
    for i, name, body, handle, (at, struct, field, mtext, nested), _ in d.texts():
        if str(i) in edits:
            text, scale = edits[str(i)]
            changed.append((name, body, at, struct, field, text, nested, scale))
            expected[i] = text
    for name, body, at, struct, field, text, nested, scale in changed:
        d.set(at, struct, field, text, nested)
        if name not in ("TABLE", "TABLECONTENT") or d.header.from_version >= R_2010:
            d.records[body].num_raw_bits = 0        # else LibreDWG writes its raw copy of multileaders and tables
        if scale < 0.99:
            d.squeeze(name, body, scale)
    if version:
        d.header.from_version = d.header.version
        d.header.version = library.lib.dwg_version_as(version.encode())
    if d.header.version > R_2000:
        # Counts from the old file. LibreDWG refuses to write when they are above 28.
        d.header.sections = d.header.num_sections = 0
    if d.header.version == R_2010:
        # LibreDWG writes the layout of the later AutoCAD 2010 updates. Say so in both places
        # of the file header, or other programs read it wrongly.
        d.header.release, d.header.maint_version = max(4, d.header.release), max(4, d.header.maint_version)
    error = library.lib.dwg_write_file(dst.encode(), d.data)
    if error >= DWG_CRITICAL or not Path(dst).is_file():
        raise RuntimeError("LibreDWG could not write the drawing (error %d)." % error)
    d.close()

    d = Drawing(library, dst)
    after = d.counts()
    result["lost"] = {k: v - after[k] for k, v in before.items() if after[k] < v}
    now = d.fingerprints()
    result["moved"] = collections.Counter(k for h, (k, v) in geometry.items() if h in now and not same_numbers(v, now[h][1]))
    if not version:
        texts = {i: decode_escapes(d.get(p[0], p[1], p[2])) for i, _, _, _, p, _ in d.texts() if i in expected}
        result["unchanged"] = [i for i, t in expected.items() if decode_escapes(t) != texts.get(i)]


def worker_main(library, job_file):
    """Entry point of the helper process. Files are named relative to the current folder."""
    job, result = json.loads(Path(job_file).read_text("utf-8")), {}
    try:
        library = DwgLibrary(library)
        if job["task"] == "read":
            worker_read(library, job["src"], result)
        else:
            worker_write(library, job["src"], job["edits"], job["dst"], job["version"], result)
    except Exception as exc:
        result["error"] = str(exc) if isinstance(exc, RuntimeError) else traceback.format_exc()
    Path(job_file + ".out").write_text(json.dumps(result), "utf-8")
    if sys.stdout:
        sys.stdout.flush()
    os._exit(0)             # skip LibreDWG's own clean-up


# ---------------------------------------------------------------------------
# One drawing: results, notes and progress
# ---------------------------------------------------------------------------
def width_scale(old, new, mtext=False):
    """Factor that keeps English text about as wide as the Japanese was (min 0.6)."""
    def size(s):
        s = "".join(t for kind, t in tokenize(s, mtext) if kind in ("text", "visible"))
        return sum(1.0 if ord(c) > 0x2e7f and not 0xff61 <= ord(c) <= 0xff9f else 0.55 for c in re.sub(r"%%[a-zA-Z]", "", s))
    a, b = size(decode_escapes(old)), size(new)
    return max(0.6, a / b) if b > a else 1.0


class Session:
    """Collects results for one drawing."""

    def __init__(self, translator, fit_width=True, log=print, progress=None, cancel=None):
        self.translator, self.fit_width, self.log = translator, fit_width, log
        self.progress = progress or (lambda fraction: None)
        self.cancel = cancel or threading.Event()
        self.rows, self.notes = [], []

    def copy(self):
        return Session(self.translator, self.fit_width, self.log, None, self.cancel)

    def tick(self, fraction):
        if self.cancel.is_set():
            raise Cancelled()
        self.progress(min(1.0, fraction))

    def text(self, raw, mtext, kind, where, handle):
        """-> (new text, width factor) or None when there is no Japanese in it"""
        res = self.translator.translate(raw, mtext)
        if res is None:
            return None
        new, status = res
        row = (where, kind, handle, decode_escapes(raw), new, status)
        if not (kind in TABLE_TYPES and row in self.rows[-3:]):     # table cells store their text twice
            self.rows.append(row)
        scale = width_scale(raw, new, mtext) if self.fit_width else 1.0
        if mtext:
            if scale < 0.99 and kind in ("MTEXT", "MULTILEADER", "MLEADER") and "\\W" not in raw:
                new = "\\W%.2f;%s" % (scale, new)
            scale = 1.0
        return new, scale


class Collector(Session):
    """Only lists the texts of a drawing, so that they can be translated together."""

    def __init__(self, session):
        super().__init__(session.translator, False, session.log, None, session.cancel)
        self.items = []

    def text(self, raw, mtext, kind, where, handle):
        self.items.append((raw, mtext))


# ---------------------------------------------------------------------------
# DXF editor: changes text values only, all other lines stay byte-identical
# ---------------------------------------------------------------------------
DIM_TYPES = {"DIMENSION", "ARC_DIMENSION", "LARGE_RADIAL_DIMENSION", "TOLERANCE"}
LEADER_TYPES = {"MULTILEADER", "MLEADER"}
TABLE_TYPES = {"ACAD_TABLE", "TABLE", "TABLECONTENT"}
DXF_TEXT_TYPES = PLAIN_TYPES | DIM_TYPES | LEADER_TYPES | {"ACAD_TABLE", "TABLECONTENT", "MTEXT"}
# Entities with the same name in DWG and DXF, compared after a conversion
DXF_CHECKED = ("TEXT MTEXT ATTRIB ATTDEF LINE ARC CIRCLE LWPOLYLINE INSERT HATCH SPLINE ELLIPSE 3DSOLID REGION LEADER MULTILEADER "
               "POINT SOLID TRACE 3DFACE MLINE WIPEOUT TOLERANCE IMAGE MESH RAY XLINE HELIX LIGHT OLE2FRAME VIEWPORT").split()
CODEPAGES = {"ANSI_932": "cp932", "DOS932": "cp932", "ANSI_936": "gbk", "ANSI_949": "cp949", "ANSI_950": "cp950"}


def dxf_encoding(tags_head):
    """tags_head: list of raw lines from the start of the file."""
    text = [ln.strip().decode("ascii", "replace") for ln in tags_head]

    def var(name):
        return text[text.index(name) + 2] if name in text and text.index(name) + 2 < len(text) else ""
    if var("$ACADVER") >= "AC1021":
        return "utf-8"
    page = var("$DWGCODEPAGE").upper()
    return CODEPAGES.get(page) or ("cp" + page[5:] if re.fullmatch(r"ANSI_\d+", page) else "cp932")


def translate_dxf(src, dst, session):
    """dst None: only read. -> number of entities of each type"""
    data = Path(src).read_bytes()
    if data.startswith(b"AutoCAD Binary DXF"):
        raise RuntimeError("This is a binary DXF. Save it as an ASCII DXF or a DWG and try again.")
    eol = b"\r\n" if b"\r\n" in data[:4096] else b"\n"
    lines = data.split(b"\n")
    del data
    enc = dxf_encoding(lines[:4000])
    codes = [ln.strip() for ln in lines[0::2]]
    if codes and codes[-1] == b"" and len(lines) % 2:
        codes.pop()
    n = min(len(codes), len(lines) // 2)

    def value(i):
        raw = lines[2 * i + 1].rstrip(b"\r")
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            return raw.decode("cp932" if enc == "utf-8" else "utf-8", "replace")

    def encode(s):
        try:
            return s.encode(enc)
        except UnicodeEncodeError:
            return b"".join(c.encode(enc) if _encodable(c, enc) else to_ascii_escapes(c).encode() for c in s)

    replace = {}        # tag index -> list of replacement tags (code, text); [] deletes
    counts = collections.Counter()

    def emit(group, code_more, code_last, text):
        """Write text into the tags of group, split in 240 character chunks."""
        chunks = [text]
        if len(text) > 250:
            chunks = re.findall(r"(?s).{1,240}", text)
        for i in group:
            replace[i] = []
        replace[group[0]] = [(code_more, c) for c in chunks[:-1]] + [(code_last, chunks[-1])]

    def entity(start, end, typ, where):
        handle, layout = "", where
        # Regions: main part, then an embedded MTEXT object (code 101). Stop at XDATA.
        regions, region = [], []
        for i in range(start + 1, end):
            c = codes[i]
            if c == b"5" and not handle:
                handle = value(i)
            elif c == b"410":
                layout = value(i)
            elif c == b"101":
                regions.append(region)
                region = []
            elif len(c) == 4 and c >= b"1000":
                break
            region.append(i)
        regions.append(region)

        for r_no, region in enumerate(regions):
            if typ == "MTEXT" and r_no:
                break
            mtext = typ not in PLAIN_TYPES or r_no > 0
            chunked = {b"1": (b"3",)} if mtext and typ in ("MTEXT", *PLAIN_TYPES) else {b"1": ()}
            if typ in LEADER_TYPES:
                chunked = {b"304": (), b"302": ()}
            elif typ in TABLE_TYPES:
                chunked = {b"1": (b"2", b"3"), b"302": (b"303",)}
            elif typ == "ATTDEF" and not r_no:
                chunked = {b"1": (), b"3": ()}
            pos = 0
            while pos < len(region):
                i = region[pos]
                last = codes[i]
                if last not in chunked:
                    pos += 1
                    continue
                group = [i]
                back = pos - 1
                while back >= 0 and codes[region[back]] in chunked[last] and region[back] == group[0] - 1:
                    group.insert(0, region[back])
                    back -= 1
                result = session.text("".join(value(j) for j in group), mtext, typ, layout, handle)
                pos += 1
                if result is None:
                    continue
                new, scale = result
                more = codes[group[0]] if len(group) > 1 else (chunked[last] or (last,))[-1]
                if typ in PLAIN_TYPES and not mtext or not chunked[last]:
                    replace[i] = [(last, new)]
                else:
                    emit(group, more, last, new)
                if typ in PLAIN_TYPES and not mtext and last == b"1":
                    fit(region, i, scale)

    def fit(region, text_tag, scale):
        if scale >= 0.99:
            return
        justify = next((value(j).strip() for j in region if codes[j] == b"72"), "0")
        if justify in ("3", "5"):               # Aligned / Fit already scale themselves
            return
        old = next((j for j in region if codes[j] == b"41"), None)
        if old is None:
            replace[text_tag].append((b" 41", "%.4f" % scale))
        else:
            replace[old] = [(b" 41", "%.4f" % (float(value(old)) * scale))]

    section, where, start, typ = "", "Model", None, ""
    xrefs, step = [], max(1, n // 200)
    next_tick = 0
    for i in range(n + 1):
        if i < n and codes[i] != b"0":
            continue
        if start is not None and i >= next_tick:
            session.tick(i / n)
            next_tick = i + step
        if start is not None:
            if typ == "SECTION" and start + 1 < n:
                section = value(start + 1).strip()
                where = "Model"
            elif section in ("BLOCKS", "ENTITIES"):
                counts[typ] += 1
                if typ == "BLOCK":
                    tags = {codes[j]: value(j) for j in range(start + 1, i)}
                    name = tags.get(b"2", "")
                    where = {"*MODEL_SPACE": "Model", "*PAPER_SPACE": "Layout"}.get(name.upper(), "Block " + name)
                    try:
                        if int(tags.get(b"70", "0")) & 4:
                            xrefs.append(tags.get(b"1") or name)
                    except ValueError:
                        pass
            if typ in DXF_TEXT_TYPES and section in ("BLOCKS", "ENTITIES", "OBJECTS"):
                entity(start, i, typ, where)
        if i < n:
            start, typ = i, value(i).strip()
    if typ != "EOF":
        raise RuntimeError("The DXF file is incomplete or damaged (no EOF marker).")
    add_notes(session, counts, xrefs)

    if dst:
        with open(dst, "wb") as fp:
            for i in range(n):
                if i not in replace:
                    fp.write(lines[2 * i] + b"\n" + lines[2 * i + 1])
                    if 2 * i + 2 < len(lines):
                        fp.write(b"\n")
                else:
                    for code, text in replace[i]:
                        fp.write(code.rjust(3) + eol + encode(text) + eol)
    return counts


def _encodable(c, enc):
    try:
        c.encode(enc)
        return True
    except UnicodeEncodeError:
        return False


def add_notes(session, counts, xrefs):
    """Mention what cannot be translated in this drawing."""
    if xrefs:
        names = dict.fromkeys(re.split(r"[\\/]", x)[-1] for x in xrefs)
        session.notes.append("External references (translate these files separately): " + ", ".join(names))
    for types, label in ((("ACAD_PROXY_ENTITY", "PROXY_ENTITY", "UNKNOWN_ENT"), "special (proxy) object(s)"),
                         (("OLE2FRAME", "OLEFRAME"), "OLE object(s)"), (("IMAGE",), "image(s)")):
        n = sum(counts.get(t, 0) for t in types)
        if n:
            session.notes.append("%d %s in the drawing; any text inside is not translated." % (n, label))


def describe(items):
    items = sorted(items.items(), key=lambda i: -i[1])
    return ", ".join("%d %s" % (v, k) for k, v in items[:6]) + (" and more" if len(items) > 6 else "")


def move(src, dst):
    try:
        Path(dst).write_bytes(Path(src).read_bytes())
    except PermissionError:
        raise RuntimeError("Cannot write %s. Is it open in AutoCAD? Close it and try again." % dst)


def run_process(command, cwd, cancel, seconds=1800):
    """Run a program without a window. Cancel stops it at once. -> (exit code, end of its output)"""
    with tempfile.TemporaryFile() as out:
        p = subprocess.Popen([str(c) for c in command], cwd=str(cwd) if cwd else None, stdin=subprocess.DEVNULL,
                             stdout=out, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        end = time.time() + seconds
        try:
            while p.poll() is None:
                if cancel.is_set():
                    raise Cancelled()
                if time.time() > end:
                    raise RuntimeError("%s did not finish within %d minutes." % (Path(command[0]).name, seconds // 60))
                time.sleep(0.05)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        out.seek(max(0, out.seek(0, 2) - 3000))
        return p.returncode, out.read().decode("utf-8", "replace")


# ---------------------------------------------------------------------------
# Engines. A job handles one drawing in two steps: load() lists its texts and
# save() writes the results, so that translations can be reviewed in between.
# ---------------------------------------------------------------------------
class DxfJob:
    """DXF in, DXF out. Needs no other program."""

    def __init__(self, src, out_dxf, out_dwg, session, engine=None):
        self.src, self.out_dxf, self.out_dwg = Path(src), out_dxf, out_dwg
        self.session, self.engine = session, engine
        self.folder = tempfile.TemporaryDirectory(prefix="jpdwg_", ignore_cleanup_errors=True)
        self.tmp = Path(self.folder.name)

    def close(self):
        self.folder.cleanup()

    def dxf_texts(self, path):
        collector = Collector(self.session)
        translate_dxf(path, None, collector)
        return collector.items

    def load(self):
        return self.dxf_texts(self.src)

    def save(self):
        translate_dxf(self.src, self.tmp / "out.dxf", self.session)
        move(self.tmp / "out.dxf", self.out_dxf)
        if self.out_dwg:
            self.session.notes.append("DXF input was saved as DXF only. Open it in your CAD program and use Save As to get a DWG.")
        return [self.out_dxf]


class LibreDwgJob(DxfJob):
    def load(self):
        self.version = Path(self.src).read_bytes()[:6].decode("ascii", "replace")
        if not re.fullmatch(r"AC\d{4}|AC\d\.\d+", self.version):
            raise RuntimeError("This is not a DWG file, or it is damaged.")
        if self.version > max(DWG_VERSIONS):
            raise RuntimeError("This DWG version (%s) is newer than LibreDWG supports. Save it as an AutoCAD 2018 DWG "
                               "and try again." % self.version)
        (self.tmp / "in.dwg").write_bytes(self.src.read_bytes())
        self.session.log("  Reading AutoCAD %s DWG..." % DWG_VERSIONS.get(self.version, "R12 or older"))
        self.has_dxf = bool(self.out_dxf)
        if self.version < "AC1014" or "." in self.version:
            self.has_dxf, self.found = True, None
            self.out_dxf = self.out_dxf or self.out_dwg.with_suffix(".dxf")
            return self.make_dxf()
        self.found = self.engine.helper(dict(task="read", src="in.dwg"), self.tmp, self.session.cancel)
        items = [(t[5], t[4]) for t in self.found["texts"]]
        if self.has_dxf:
            try:
                items += self.make_dxf()
            except RuntimeError as exc:
                if not self.out_dwg:
                    raise
                self.has_dxf = False
                self.session.notes.append("WARNING: DXF NOT SAVED. " + " ".join(str(exc).split())[:300])
        return items

    def make_dxf(self):
        tool = self.engine.folder / ("dwg2dxf.exe" if os.name == "nt" else "dwg2dxf")
        code, output = run_process([tool, "-y", "-o", "in.dxf", "in.dwg"], self.tmp, self.session.cancel)
        if not (self.tmp / "in.dxf").is_file():
            raise RuntimeError("LibreDWG could not convert this drawing to DXF (exit code %s).\n%s" % (code, output[-600:]))
        return self.dxf_texts(self.tmp / "in.dxf")

    def save_dwg(self):
        """-> version written, or None when no reliable DWG could be made"""
        session, edits = self.session, {}
        for i, kind, handle, where, mtext, raw in self.found["texts"]:
            result = session.text(raw, mtext, kind, where, handle)
            if result:
                edits[i] = result
        problem = ""
        for version in (None, *DWG_FALLBACKS.get(self.version, ())):
            session.tick(0.3)
            (self.tmp / "out.dwg").unlink(missing_ok=True)
            try:
                res = self.engine.helper(dict(task="write", src="in.dwg", dst="out.dwg", edits=edits, version=version),
                                         self.tmp, session.cancel)
            except RuntimeError as exc:
                problem = problem or str(exc)
                continue
            if not res["lost"] and not res["moved"]:
                if res.get("unchanged"):
                    cells = {t[2] for t in self.found["texts"] if t[0] in res["unchanged"]}
                    session.notes.append(
                        "WARNING: %d table(s) (handle %s) show English, but the cells behind them are still Japanese, because "
                        "LibreDWG cannot rewrite tables in this old DWG version. Editing the table in CAD would bring the "
                        "Japanese back. The DXF output has the cells translated too." % (len(cells), ", ".join(sorted(cells)[:5])))
                return "AutoCAD " + (version[1:] if version else DWG_VERSIONS[self.version])
            problem = "; ".join(p for p in ("missing " + describe(res["lost"]) if res["lost"] else "",
                                            "changed " + describe(res["moved"]) if res["moved"] else "") if p)
        session.notes.append("WARNING: DWG NOT SAVED, because the new DWG did not pass the check (%s). Use the DXF output: open it "
                             "in your CAD program and save it as DWG." % problem.strip().splitlines()[-1][:300])
        return None

    def save(self):
        session, written = self.session, []
        if not self.found:
            translate_dxf(self.tmp / "in.dxf", self.tmp / "out.dxf", session)
            move(self.tmp / "out.dxf", self.out_dxf)
            session.notes.append("WARNING: this DWG is from AutoCAD R13 or older, which LibreDWG reads only partly. OBJECTS MAY BE "
                                 "MISSING from the DXF, and no DWG was written. Compare it with the original. For a safe result, "
                                 "save the drawing as AutoCAD 2000 or newer in a CAD program first.")
            return [self.out_dxf]
        add_notes(session, self.found["counts"], self.found["xrefs"])
        if self.out_dwg:
            session.log("  Writing DWG...")
            version = self.save_dwg()
            if version:
                same = version.endswith(DWG_VERSIONS[self.version])
                session.log("  Checked: all %d entities are in the new DWG, with unchanged geometry. Format: %s%s."
                            % (sum(self.found["counts"].values()), version, ", as before" if same else ""))
                if not same:
                    session.notes.append("The DWG was saved in %s format, because LibreDWG could not write it as AutoCAD %s."
                                         % (version, DWG_VERSIONS[self.version]))
                move(self.tmp / "out.dwg", self.out_dwg)
                written.append(self.out_dwg)
            elif not self.has_dxf:
                self.make_dxf()
                self.has_dxf, self.out_dxf = True, self.out_dwg.with_suffix(".dxf")
        if self.has_dxf:
            target = session.copy() if self.out_dwg else session
            session.log("  Writing DXF...")
            found, before = translate_dxf(self.tmp / "in.dxf", self.tmp / "out.dxf", target), self.found["counts"]
            lost = {k: before[k] - found[k] for k in DXF_CHECKED if before.get(k, 0) > found[k]}
            if lost:
                session.notes.append("WARNING: the DXF is missing " + describe(lost) + ". Prefer the DWG output.")
            if any(k.endswith("SURFACE") for k in before):
                session.notes.append("WARNING: 3D surfaces can be incomplete in the DXF. Prefer the DWG output.")
            move(self.tmp / "out.dxf", self.out_dxf)
            written.append(self.out_dxf)
        return written


class LibreDwg:
    name, job = "LibreDWG", LibreDwgJob

    def __init__(self, folder, library):
        self.folder, self.library = Path(folder).resolve(), Path(library).resolve()

    @staticmethod
    def find(extra=None):
        here = Path(__file__).resolve().parent
        folders = [extra] if extra else [LIBREDWG_DIR, here / LIBREDWG_DIR.name, here / "libredwg"] + [
            Path(p) for p in os.environ.get("PATH", "").split(os.pathsep) if p]
        tool, pattern = ("dwg2dxf.exe", "libredwg*.dll") if os.name == "nt" else ("dwg2dxf", "libredwg.so*")
        for f in map(Path, folders):
            if (f / tool).is_file() and (f == LIBREDWG_DIR or LibreDwg.is_new(f / tool)):
                for lib in (f, f.parent / "lib", f.parent / "lib64"):
                    found = sorted(lib.glob(pattern))
                    if found:
                        return LibreDwg(f, found[0])
        return None

    @staticmethod
    @functools.lru_cache(None)
    def is_new(tool):
        """The library changes with every version. Older ones than LIBREDWG_VERSION cannot be used."""
        try:
            text = subprocess.run([str(tool), "--version"], stdin=subprocess.DEVNULL, capture_output=True, timeout=20,
                                  creationflags=NO_WINDOW).stdout.decode("ascii", "replace")
        except (OSError, subprocess.SubprocessError):
            return False
        have = re.search(r"\b(\d+)\.(\d+)", text)
        return bool(have) and tuple(map(int, have.groups())) >= tuple(map(int, LIBREDWG_VERSION.split(".")))

    def helper(self, job, folder, cancel):
        """Run worker_main in its own process. File names are relative, so Japanese folder names are no problem."""
        (folder / "job.json").write_text(json.dumps(job), "utf-8")
        result = folder / "job.json.out"
        result.unlink(missing_ok=True)
        me = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, Path(__file__).resolve()]
        code, output = run_process([*me, "--worker", self.library, "job.json"], folder, cancel)
        if not result.is_file():
            raise RuntimeError("LibreDWG crashed on this drawing (exit code %s). %s" % (code, output[-600:]))
        data = json.loads(result.read_text("utf-8"))
        if "error" in data:
            raise RuntimeError(data["error"])
        return data

    def stop(self):
        pass


class CadJob(DxfJob):
    """The CAD program converts DWG to DXF and back. Only the DXF is edited."""

    def load(self):
        self.engine.start(self.session.log)
        self.dxf, self.version = self.src, ""
        if self.src.suffix.lower() == ".dwg":
            data = self.src.read_bytes()
            self.version = data[:6].decode("ascii", "replace")
            (self.tmp / "in.dwg").write_bytes(data)
            self.session.log("  Reading DWG with %s..." % self.engine.name)
            self.dxf = self.tmp / "in.dxf"
            self.engine.convert(self.tmp / "in.dwg", self.dxf, self.engine.DXF_FORMATS)
        return self.dxf_texts(self.dxf)

    def save(self):
        session, written = self.session, []
        translate_dxf(self.dxf, self.tmp / "out.dxf", session)
        if self.out_dxf:
            move(self.tmp / "out.dxf", self.out_dxf)
            written.append(self.out_dxf)
        if self.out_dwg:
            session.log("  Writing DWG with %s..." % self.engine.name)
            formats = self.engine.DWG_FORMATS
            same = [f for f in formats if f[0] == DWG_VERSIONS.get(self.version)]
            label = self.engine.convert(self.tmp / "out.dxf", self.tmp / "out.dwg", same + formats[:3])
            session.log("  Saved as AutoCAD %s DWG." % label)
            move(self.tmp / "out.dwg", self.out_dwg)
            written.append(self.out_dwg)
        return written


class CadProgram:
    """An installed CAD program, controlled through Windows COM automation."""
    job = CadJob
    PROGRAMS = [("AutoCAD.Application", "AutoCAD"), ("BricscadApp.AcadApplication", "BricsCAD"),
                ("ZWCAD.Application", "ZWCAD"), ("GStarCAD.Application", "GstarCAD"), ("GCAD.Application", "GstarCAD")]
    # (label, type) from the AcSaveAsType enumeration
    DWG_FORMATS = [("2018", 64), ("2013", 60), ("2010", 48), ("2007", 36), ("2004", 24), ("2000", 12)]
    DXF_FORMATS = [("2018", 65), ("2013", 61), ("2010", 49)]

    def __init__(self, progid, name):
        self.progid, self.name, self.app = progid, name, None
        self.fallback = None        # LibreDwg to use if automation fails
        self.cancel = threading.Event()

    @staticmethod
    def find():
        if os.name != "nt":
            return None
        import winreg
        for progid, name in CadProgram.PROGRAMS:
            try:
                winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid + "\\CLSID"))
                return CadProgram(progid, name)
            except OSError:
                continue
        return None

    def call(self, fn, seconds=180):
        """CAD programs reject calls while busy, so keep trying for a while."""
        end = time.time() + seconds
        while True:
            try:
                return fn()
            except Exception as exc:
                busy = getattr(exc, "hresult", None) in (-2147418111, -2147417846) or isinstance(exc, AttributeError)
                if not busy or time.time() > end:
                    raise
                if self.cancel.is_set() and seconds > 30:       # still wait when closing drawings
                    raise Cancelled()
                time.sleep(0.5)

    def start(self, log):
        if self.app is not None:
            return
        try:
            import pythoncom
            import win32com.client
        except ImportError:
            raise RuntimeError("pywin32 is needed to use %s. %s" % (self.name, SET_UP_HINT))
        pythoncom.CoInitialize()
        log("Starting a separate %s window (this can take a minute; do not use that window)..." % self.name)
        self.app = win32com.client.DispatchEx(self.progid)
        self.call(lambda: self.app.Documents.Count)
        self.app.Visible = True         # so that any question it asks can be answered

    def stop(self):
        if self.app is not None:
            try:
                self.call(self.app.Quit, 30)
            except Exception:
                pass
            self.app = None

    def convert(self, src, dst, formats):
        """-> label of the format that was saved"""
        if self.app is None:
            raise RuntimeError("it was closed after an earlier error")
        doc = self.call(lambda: self.app.Documents.Open(str(src), True))
        try:
            error = None
            for label, code in formats:
                try:
                    self.call(lambda: doc.SaveAs(str(dst), code))
                    if Path(dst).is_file():
                        return label
                except Exception as exc:        # older program: try an older format
                    error = exc
            raise RuntimeError("%s could not save the drawing: %s" % (self.name, error))
        finally:
            try:
                self.call(lambda: doc.Close(False), 30)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Job control, shared by the GUI and the command line
# ---------------------------------------------------------------------------
def pick_engine(choice, libredwg_folder=None):
    """choice: 'auto', 'cad' or 'libredwg'"""
    cad = CadProgram.find() if choice in ("auto", "cad") else None
    if cad and choice == "auto":
        cad.fallback = LibreDwg.find(libredwg_folder)
        if cad.fallback and not importlib.util.find_spec("win32com"):
            return cad.fallback
    if cad or choice == "cad":
        return cad
    return LibreDwg.find(libredwg_folder)


def output_names(files, out_dir):
    """-> {drawing: output path without extension}"""
    names, used = {}, set()
    for src in files:
        stem, k = src.stem + "_English", 2
        while stem.lower() in used:
            stem, k = "%s_English_%d" % (src.stem, k), k + 1
        used.add(stem.lower())
        names[src] = Path(out_dir) / stem
    return names


def translate_files(files, out_dir, translator, engine, want_dxf=True, want_dwg=True, fit_width=True,
                    log=print, progress=None, cancel=None, review=None):
    """review: function that gets [(Japanese, English, status)] and returns {Japanese: corrected English}.
    -> (successful, failed, successful with warnings) lists"""
    files = [Path(f) for f in files]
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    names, cancel, progress = output_names(files, out_dir), cancel or threading.Event(), progress or (lambda f: None)
    good, bad, warned, jobs = [], [], [], {}
    state = {"engine": engine}

    def failed(src, exc):
        log("  FAILED: %s" % exc)
        if not isinstance(exc, RuntimeError):
            log(traceback.format_exc())
        bad.append(src)

    def new_job(src, tick, use):
        session, base = Session(translator, fit_width, log, tick, cancel), names[src]
        out_dxf, out_dwg = [base.with_name(base.name + ext) for ext in (".dxf", ".dwg")]
        is_dwg = src.suffix.lower() == ".dwg"
        if is_dwg and use is None:
            raise RuntimeError("DWG files need LibreDWG (free) or AutoCAD. " + SET_UP_HINT)
        if is_dwg or want_dwg and isinstance(use, CadProgram):
            return use.job(src, out_dxf if want_dxf else None, out_dwg if want_dwg else None, session, use)
        return DxfJob(src, out_dxf, out_dwg if want_dwg else None, session)

    def step(src, action, tick):
        """Run load or save. When the CAD program fails, continue without it."""
        try:
            if action == "load":
                jobs[src] = new_job(src, tick, state["engine"])
            jobs[src].session.progress = tick
            return getattr(jobs[src], action)()
        except Cancelled:
            raise
        except Exception as exc:
            cad = jobs[src].engine if isinstance(jobs.get(src), CadJob) else None
            if not cad or src.suffix.lower() == ".dwg" and not cad.fallback:
                raise
            log("  %s did not work (%s). Continuing without it." % (cad.name, exc))
            if cad.fallback and state["engine"] is cad:
                cad.stop()
                state["engine"] = cad.fallback
            jobs[src].close()
            jobs[src] = new_job(src, tick, cad.fallback)
            items = jobs[src].load()
            if action == "load":
                return items
            translator.prepare(items)
            return jobs[src].save()

    def scaled(lo, hi):
        def tick(fraction):
            if cancel.is_set():
                raise Cancelled()
            progress(lo + (hi - lo) * fraction)
        return tick

    def finish(src, written):
        session = jobs[src].session
        check = sum(r[5].startswith("CHECK") for r in session.rows)
        log("  Translated %d texts, %d marked CHECK." % (len(session.rows), check))
        for note in session.notes:
            log("  " + note)
        report = names[src].with_name(names[src].name + "_report.csv")
        write_report(report, session)
        for w in written + [report]:
            log("  Saved: %s" % w)
        good.append(src)
        if any(note.startswith("WARNING") for note in session.notes):
            warned.append(src)

    n = len(files)
    if isinstance(engine, CadProgram):
        engine.cancel = cancel
    try:
        if review:
            items = []
            for no, src in enumerate(files):
                log("[%d/%d] %s" % (no + 1, n, src.name))
                try:
                    items += step(src, "load", scaled(0.3 * no / n, 0.3 * (no + 1) / n))
                except Cancelled:
                    raise
                except Exception as exc:
                    failed(src, exc)
            log("Translating...")
            phrases = translator.prepare(items, scaled(0.3, 0.7))
            if phrases:
                log("Waiting for you to check %d translations..." % len(phrases))
                for japanese, english in review([(p, *translator.phrase(p)) for p in phrases]).items():
                    translator.correct(japanese, english)
        for no, src in enumerate(files):
            if src in bad:
                continue
            log("[%d/%d] %s" % (no + 1, n, src.name))
            try:
                if review:
                    written = step(src, "save", scaled(0.7 + 0.3 * no / n, 0.7 + 0.3 * (no + 1) / n))
                else:
                    items = step(src, "load", scaled(no / n, (no + 0.3) / n))
                    log("  Translating...")
                    translator.prepare(items, scaled((no + 0.3) / n, (no + 0.7) / n))
                    written = step(src, "save", scaled((no + 0.7) / n, (no + 1) / n))
                finish(src, written)
            except Cancelled:
                raise
            except Exception as exc:
                failed(src, exc)
            finally:
                if src in jobs:
                    jobs[src].close()
    finally:
        for job in jobs.values():
            job.close()
        if state["engine"]:
            state["engine"].stop()
    return good, bad, warned


def write_report(path, session):
    def safe(s):
        return "'" + s if s[:1] in "=+-@" else s        # stop Excel reading text as a formula
    try:
        with open(path, "w", encoding="utf-8-sig", newline="") as fp:
            w = csv.writer(fp)
            w.writerow(["Status", "Japanese", "English", "Type", "Location", "Handle"])
            for note in session.notes:
                w.writerow(["NOTE", note])
            for where, kind, handle, old, new, status in sorted(session.rows, key=lambda r: not r[5].startswith("CHECK")):
                w.writerow([status, safe(old), safe(new), kind, where, handle])
    except PermissionError:
        session.log("  Could not write the report. Is %s open in Excel?" % path)


def collect(paths, subfolders=False):
    """Drawings in the given files and folders. Earlier results (*_English) in folders are skipped."""
    files = []
    for p in map(Path, paths):
        found = sorted(p.rglob("*") if subfolders else p.iterdir()) if p.is_dir() else [p]
        for f in found:
            if f.suffix.lower() in (".dwg", ".dxf") and f not in files and (
                    f == p or not re.search(r"_English(_\d+)?$", f.stem)):
                files.append(f)
    return files


# ---------------------------------------------------------------------------
# Set up: Python packages, translation model and LibreDWG
# ---------------------------------------------------------------------------
def download(url, sha256, dst, log, progress, cancel):
    """Download to dst. Nothing is installed when the checksum is wrong."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part, digest, done = dst.with_name(dst.name + ".part"), hashlib.sha256(), 0
    try:
        with urllib.request.urlopen(url, timeout=60) as r, part.open("wb") as fp:
            size = int(r.headers.get("Content-Length") or 0)
            while True:
                chunk = r.read(1 << 18)
                if not chunk:
                    break
                if cancel.is_set():
                    raise Cancelled()
                fp.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                progress(done / size if size else 0)
        if digest.hexdigest() != sha256:
            raise RuntimeError("The download of %s is damaged or was changed (checksum mismatch). Nothing was installed. "
                               "Try again." % dst.name)
        os.replace(part, dst)
    except OSError as exc:
        raise RuntimeError("Could not download %s. Check your internet connection.\n(%s)" % (url, exc))
    finally:
        part.unlink(missing_ok=True)


def missing_packages():
    wanted = {"ctranslate2": "ctranslate2", "sentencepiece": "sentencepiece"}
    if CadProgram.find():
        wanted["win32com"] = "pywin32"
    return [pip for module, pip in wanted.items() if not importlib.util.find_spec(module)]


def set_up(log=print, progress=lambda f: None, cancel=None):
    """Install whatever is missing. Safe to run again."""
    cancel = cancel or threading.Event()
    if sys.maxsize < 2 ** 32:
        raise RuntimeError("This needs 64-bit Python. Install it from python.org and run the app with that.")
    packages = missing_packages()
    if packages:
        if getattr(sys, "frozen", False):
            raise RuntimeError("These Python packages are missing from this build: " + ", ".join(packages))
        log("Installing Python packages: %s ..." % ", ".join(packages))
        code, output = run_process([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", *packages], None, cancel)
        if code:
            raise RuntimeError("pip failed:\n" + output[-1500:])
        import site
        for folder in [*site.getsitepackages(), site.getusersitepackages()]:    # no restart needed
            if os.path.isdir(folder):
                site.addsitedir(folder)
        importlib.invalidate_caches()
    for name, sha256 in MODEL_FILES.items():
        if not (MODEL_DIR / name).is_file():
            log("Downloading the translation model: %s ..." % name)
            download(MODEL_URL + name, sha256, MODEL_DIR / name, log, progress, cancel)
    if not LibreDwg.find():
        if os.name != "nt":
            log("LibreDWG was not found. Install version %s or newer to open DWG files." % LIBREDWG_VERSION)
        else:
            log("Downloading LibreDWG %s from github.com/LibreDWG ..." % LIBREDWG_VERSION)
            archive = LIBREDWG_DIR / "download.zip"
            download(LIBREDWG_URL, LIBREDWG_SHA256, archive, log, progress, cancel)
            with zipfile.ZipFile(archive) as z:
                for name in z.namelist():
                    if "/" not in name.strip("/") and name.lower().endswith((".exe", ".dll")) or name.upper().startswith("COPYING"):
                        (LIBREDWG_DIR / Path(name).name).write_bytes(z.read(name))
            archive.unlink()
    log("Checking the translator...")
    FuguMT()(["\u56f3\u9762"])
    log("Set up is complete. Everything now works offline.")


def set_up_state():
    """-> list of things that are still missing"""
    todo = missing_packages()
    if not model_ready():
        todo.append("translation model")
    if not LibreDwg.find() and not CadProgram.find():
        todo.append("LibreDWG")
    return todo


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
def run_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox

    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)      # sharp text on high-resolution screens
        except (AttributeError, OSError):
            pass

    def scrolled(widget, parent, row=0, rows=1):
        """Grid widget with a vertical scrollbar in columns 0 and 1."""
        widget.grid(row=row, column=0, rowspan=rows, sticky="nsew")
        bar = ttk.Scrollbar(parent, command=widget.yview)
        bar.grid(row=row, column=1, rowspan=rows, sticky="ns")
        widget.configure(yscrollcommand=bar.set)
        return widget

    class Review(tk.Toplevel):
        """Lists all new translations. self.result: {Japanese: corrected English}, or None when cancelled."""

        def __init__(self, app, items):
            super().__init__(app)
            self.title("Check the translations")
            self.geometry(app.size(980, 620))
            self.items = sorted(items, key=lambda i: not i[2].startswith("CHECK"))
            self.changes, self.result = {}, None
            self.columnconfigure(0, weight=1)
            self.rowconfigure(1, weight=1)
            checks = sum(i[2].startswith("CHECK") for i in items)

            top = ttk.Frame(self, padding=(12, 10, 12, 6))
            top.grid(row=0, column=0, columnspan=2, sticky="ew")
            top.columnconfigure(1, weight=1)
            ttk.Label(top, text="%d different texts, %d marked CHECK. Click a line, correct the English below and press Enter."
                      % (len(items), checks)).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
            ttk.Label(top, text="Search").grid(row=1, column=0, padx=(0, 6))
            self.search, self.only = tk.StringVar(), tk.BooleanVar(value=False)
            ttk.Entry(top, textvariable=self.search).grid(row=1, column=1, sticky="ew")
            ttk.Checkbutton(top, text="Only CHECK", variable=self.only, command=self.fill).grid(row=1, column=2, padx=(12, 0))
            self.search.trace_add("write", lambda *a: self.fill())

            self.tree = scrolled(ttk.Treeview(self, columns=("ja", "en", "status"), show="headings", selectmode="browse"), self, 1)
            for name, text, width in (("ja", "Japanese", 320), ("en", "English", 380), ("status", "Status", 240)):
                self.tree.heading(name, text=text)
                self.tree.column(name, width=int(width * app.zoom), stretch=True)
            self.tree.tag_configure("check", background="#fff1d6", foreground="#5c3300")
            self.tree.tag_configure("changed", background="#dff3e3", foreground="#12401f")
            self.tree.bind("<<TreeviewSelect>>", lambda e: self.show())

            low = ttk.Frame(self, padding=12)
            low.grid(row=2, column=0, columnspan=2, sticky="ew")
            low.columnconfigure(1, weight=1)
            self.japanese, self.english = tk.StringVar(), tk.StringVar()
            ttk.Label(low, text="Japanese").grid(row=0, column=0, sticky="w", padx=(0, 8))
            ttk.Entry(low, textvariable=self.japanese, state="readonly").grid(row=0, column=1, sticky="ew")
            ttk.Label(low, text="English").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=6)
            self.entry = ttk.Entry(low, textvariable=self.english)
            self.entry.grid(row=1, column=1, sticky="ew")
            self.entry.bind("<Return>", lambda e: self.apply(True))
            buttons = ttk.Frame(low)
            buttons.grid(row=2, column=0, columnspan=2, sticky="ew")
            buttons.columnconfigure(0, weight=1)
            self.keep = tk.BooleanVar(value=True)
            ttk.Checkbutton(buttons, text="Add my corrections to the glossary for later drawings", variable=self.keep
                            ).grid(row=0, column=0, sticky="w")
            ttk.Button(buttons, text="Save drawings", command=self.accept).grid(row=0, column=1, padx=8)
            ttk.Button(buttons, text="Cancel", command=self.destroy).grid(row=0, column=2)

            self.current = None
            self.fill()
            self.transient(app)
            self.grab_set()
            self.lift()

        def fill(self):
            self.apply()
            self.current = None
            self.tree.delete(*self.tree.get_children())
            find = self.search.get().lower()
            for i, (japanese, english, status) in enumerate(self.items):
                english = self.changes.get(japanese, english)
                if (not find or find in (japanese + "\n" + english).lower()) and (
                        not self.only.get() or status.startswith("CHECK")):
                    tag = "changed" if japanese in self.changes else "check" if status.startswith("CHECK") else ""
                    self.tree.insert("", "end", iid=str(i), values=self.shown(i), tags=(tag,))
            first = self.tree.get_children()[:1]
            self.tree.selection_set(first)
            if not first:
                self.japanese.set("")
                self.english.set("")

        def shown(self, i):
            japanese, english, status = self.items[i]
            return (japanese.strip(), self.changes.get(japanese, english).strip(),
                    "corrected" if japanese in self.changes else status)

        def show(self):
            self.apply()
            chosen = self.tree.selection()
            if chosen:
                self.current = int(chosen[0])
                japanese, english, _ = self.shown(self.current)
                self.japanese.set(japanese)
                self.english.set(english)

        def apply(self, go_on=False):
            """Keep what was typed for the current line."""
            if self.current is None:
                return
            i = self.current
            japanese, english, status = self.items[i]
            typed = " ".join(self.english.get().split())
            if typed and typed != self.shown(i)[1]:
                self.changes[japanese] = typed
                if typed == english.strip():
                    del self.changes[japanese]
            if self.tree.exists(str(i)):
                tag = "changed" if japanese in self.changes else "check" if status.startswith("CHECK") else ""
                self.tree.item(str(i), values=self.shown(i), tags=(tag,))
                after = self.tree.next(str(i))
                if go_on and after:
                    self.tree.selection_set(after)
                    self.tree.see(after)
                    self.entry.focus_set()
                    self.after_idle(lambda: self.entry.selection_range(0, "end"))

        def accept(self):
            self.apply()
            self.result = self.changes
            self.destroy()

    class App(tk.Tk):
        ENGINES = {"Automatic (recommended)": "auto", "Installed CAD program": "cad", "LibreDWG": "libredwg"}

        def __init__(self):
            super().__init__()
            self.zoom = max(1.0, self.winfo_fpixels("1i") / 96)
            ttk.Style(self).configure("Treeview", rowheight=int(22 * self.zoom))
            self.title(APP_TITLE)
            self.geometry(self.size(820, 700))
            self.minsize(int(720 * self.zoom), int(600 * self.zoom))
            self.files, self.busy = [], False
            self.events, self.cancel = queue.Queue(), threading.Event()
            try:
                saved = json.loads(SETTINGS_FILE.read_text("utf-8"))
            except (OSError, ValueError):
                saved = {}
            saved = saved if isinstance(saved, dict) else {}
            engine = saved.get("engine")
            self.out_var = tk.StringVar(value=saved.get("output", ""))
            self.engine_var = tk.StringVar(value=engine if engine in self.ENGINES else next(iter(self.ENGINES)))
            self.dwg_var = tk.BooleanVar(value=saved.get("dwg", True))
            self.dxf_var = tk.BooleanVar(value=saved.get("dxf", True))
            self.fit_var = tk.BooleanVar(value=saved.get("fit", True))
            self.review_var = tk.BooleanVar(value=saved.get("review", True))
            self.status_var = tk.StringVar(value="Ready")
            self.engine_info, self.set_up_info = tk.StringVar(), tk.StringVar()
            self.build()
            self.show_engine()
            self.protocol("WM_DELETE_WINDOW", self.on_close)
            self.after(100, self.poll)

        def size(self, width, height):
            return "%dx%d" % (min(width * self.zoom, self.winfo_screenwidth() - 40),
                              min(height * self.zoom, self.winfo_screenheight() - 90))

        def build(self):
            root = ttk.Frame(self, padding=14)
            root.pack(fill="both", expand=True)
            root.columnconfigure(0, weight=1)
            ttk.Label(root, text=APP_TITLE, font=("Segoe UI", 17, "bold")).grid(sticky="w")
            ttk.Label(root, text="Translates Japanese text in DWG and DXF drawings to English, offline."
                      ).grid(sticky="w", pady=(0, 8))
            self.buttons = []

            def box(title):
                f = ttk.LabelFrame(root, text=title, padding=8)
                f.grid(sticky="nsew", pady=5)
                f.columnconfigure(0, weight=1)
                return f

            def button(parent, text, command, **grid):
                b = ttk.Button(parent, text=text, command=command)
                b.grid(**grid)
                self.buttons.append(b)
                return b

            f = box("1. Drawings")
            self.listbox = scrolled(tk.Listbox(f, height=6, selectmode="extended", activestyle="none"), f, 0, 3)
            button(f, "Add files...", self.add_files, row=0, column=2, sticky="ew", padx=(8, 0))
            button(f, "Add folder...", self.add_folder, row=1, column=2, sticky="ew", padx=(8, 0), pady=3)
            button(f, "Remove", self.remove, row=2, column=2, sticky="ew", padx=(8, 0))

            f = box("2. Output")
            ttk.Entry(f, textvariable=self.out_var).grid(row=0, column=0, sticky="ew")
            button(f, "Browse...", self.pick_output, row=0, column=1, padx=(8, 0))
            opts = ttk.Frame(f)
            opts.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
            for text, var in (("Save DWG", self.dwg_var), ("Save DXF", self.dxf_var),
                              ("Narrow long text to fit", self.fit_var),
                              ("Let me check the translations before saving", self.review_var)):
                ttk.Checkbutton(opts, text=text, variable=var).pack(side="left", padx=(0, 16))

            f = box("3. Program parts")
            row = ttk.Frame(f)
            row.grid(sticky="ew")
            row.columnconfigure(2, weight=1)
            ttk.Label(row, text="Open DWG files with").grid(row=0, column=0, padx=(0, 8))
            combo = ttk.Combobox(row, textvariable=self.engine_var, values=list(self.ENGINES), state="readonly", width=26)
            combo.grid(row=0, column=1, sticky="w")
            combo.bind("<<ComboboxSelected>>", lambda e: self.show_engine())
            button(row, "Edit glossary", self.edit_glossary, row=0, column=2, sticky="e")
            self.set_up_btn = button(row, "Set up", self.set_up, row=0, column=3, padx=(8, 0))
            for var in (self.engine_info, self.set_up_info):
                ttk.Label(f, textvariable=var, wraplength=int(750 * self.zoom)).grid(sticky="w", pady=(5, 0))

            row = ttk.Frame(root)
            row.grid(sticky="ew", pady=8)
            row.columnconfigure(2, weight=1)
            button(row, "TRANSLATE", self.start, row=0, column=0)
            self.cancel_btn = ttk.Button(row, text="Cancel", command=self.cancel.set, state="disabled")
            self.cancel_btn.grid(row=0, column=1, padx=8)
            self.bar = ttk.Progressbar(row, maximum=1.0)
            self.bar.grid(row=0, column=2, sticky="ew")
            ttk.Label(row, textvariable=self.status_var, width=12).grid(row=0, column=3, padx=8)
            ttk.Button(row, text="Open output folder", command=self.open_output).grid(row=0, column=4)

            f = box("Activity log")
            root.rowconfigure(f.grid_info()["row"], weight=1)
            f.rowconfigure(0, weight=1)
            self.log_box = scrolled(tk.Text(f, height=8, wrap="word", state="disabled", font=("Consolas", 9)), f)
            ttk.Label(root, text="Machine translation can be wrong. Review the drawing and the report before "
                                 "production use.", foreground="#8a4b08").grid(sticky="w")

        # Worker threads never touch widgets; they put events in a queue.
        def log(self, msg):
            self.events.put(("log", msg))

        def show_progress(self, fraction):
            self.events.put(("progress", fraction))

        def poll(self):
            try:
                while True:
                    kind, value = self.events.get_nowait()
                    if kind == "log":
                        self.log_box.configure(state="normal")
                        self.log_box.insert("end", str(value).rstrip() + "\n")
                        self.log_box.see("end")
                        self.log_box.configure(state="disabled")
                    elif kind == "progress":
                        self.bar["value"] = value
                        self.status_var.set("%d%%" % (value * 100))
                    elif kind == "review":
                        self.show_review(*value)
                    else:
                        self.finish(kind, value)
            except queue.Empty:
                pass
            self.after(100, self.poll)

        def show_review(self, items, answer):
            window = Review(self, items)

            def closed(event):
                if event.widget is window:
                    answer.put((window.result, window.keep_value))
            window.keep_value = True
            window.keep.trace_add("write", lambda *a: setattr(window, "keep_value", window.keep.get()))
            window.bind("<Destroy>", closed)

        def review(self, items):
            """Called from the worker thread. Waits until the user is done."""
            answer = queue.Queue()
            self.events.put(("review", (items, answer)))
            changes, keep = answer.get()
            if changes is None:
                raise Cancelled()
            if changes:
                self.log("%d translations corrected." % len(changes))
                if keep:
                    try:
                        remember(changes)
                    except (OSError, RuntimeError) as exc:
                        self.log("Your corrections are used now, but could not be added to the glossary: %s" % exc)
            return changes

        def run(self, work):
            if self.busy:
                return
            self.busy = True
            self.cancel.clear()
            for b in self.buttons:
                b.configure(state="disabled")
            self.cancel_btn.configure(state="normal")
            self.status_var.set("Working...")

            def worker():
                try:
                    self.events.put(("done", work()))
                except Cancelled:
                    self.events.put(("cancelled", None))
                except Exception as exc:
                    if not isinstance(exc, RuntimeError):
                        self.log(traceback.format_exc())
                    self.events.put(("error", str(exc)))
            threading.Thread(target=worker, daemon=True).start()

        def finish(self, kind, value):
            self.busy = False
            for b in self.buttons:
                b.configure(state="normal")
            self.cancel_btn.configure(state="disabled")
            self.bar["value"] = 0
            self.status_var.set({"done": "Done", "cancelled": "Cancelled", "error": "Error"}[kind])
            self.show_engine()
            if kind == "error":
                self.log("ERROR: " + value)
                messagebox.showerror("Error", value)
            elif kind == "cancelled":
                self.log("Cancelled.")
            elif isinstance(value, tuple):
                good, bad, warned = value
                text = "%d drawing(s) translated, %d failed." % (len(good), len(bad))
                if warned:
                    text += "\n%d with warnings. Read the activity log." % len(warned)
                text += "\n\nOutput folder:\n" + self.out_var.get()
                (messagebox.showwarning if bad or warned else messagebox.showinfo)("Finished", text)

        def show_engine(self):
            choice = self.ENGINES[self.engine_var.get()]
            engine = pick_engine(choice)
            if isinstance(engine, CadProgram):
                info = "DWG files: %s will open and save them." % engine.name
            elif engine:
                info = "DWG files: LibreDWG will be used. Drawings keep their DWG version (R14 to 2018)."
            elif choice == "cad":
                info = "DWG files: no supported CAD program found. AutoCAD LT cannot be automated; use LibreDWG."
            else:
                info = "DWG files: LibreDWG is not installed yet. DXF files work without it."
            self.engine_info.set(info)
            todo = set_up_state()
            self.set_up_info.set("Still missing: %s. Click 'Set up' (once, needs internet, about 120 MB)." % ", ".join(todo) if todo
                                 else "Set up is complete.")
            if not self.busy:
                self.set_up_btn.configure(state="normal" if todo else "disabled")

        def set_up(self):
            self.run(lambda: set_up(self.log, self.show_progress, self.cancel))

        def add(self, paths):
            for p in paths:
                if p not in self.files:
                    self.files.append(p)
                    self.listbox.insert("end", str(p))
            if self.files and not self.out_var.get():
                self.out_var.set(str(self.files[0].parent / "Translated"))

        def add_files(self):
            self.add(collect(filedialog.askopenfilenames(filetypes=[("Drawings", "*.dwg *.dxf"), ("All files", "*.*")])))

        def add_folder(self):
            p = filedialog.askdirectory()
            if p:
                files, everything = collect([p]), collect([p], True)
                more = len(everything) - len(files)
                if more and messagebox.askyesno("Subfolders", "Also add %d drawing(s) from the subfolders?" % more):
                    files = everything
                self.add(files)
                if not files:
                    messagebox.showinfo("No drawings", "No DWG or DXF files were found in this folder.")

        def remove(self):
            chosen = self.listbox.curselection()
            if not chosen and self.files:
                if not messagebox.askyesno("Remove", "No drawing is selected. Remove all from the list?"):
                    return
                chosen = range(len(self.files))
            for i in reversed(chosen):
                self.listbox.delete(i)
                del self.files[i]

        def pick_output(self):
            p = filedialog.askdirectory()
            if p:
                self.out_var.set(p)

        def open_path(self, path):
            if os.name == "nt":
                os.startfile(path)
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])

        def open_output(self):
            folder = Path(self.out_var.get().strip() or ".")
            if self.out_var.get().strip() and folder.is_dir():
                self.open_path(folder)
            else:
                messagebox.showinfo("Output folder", "The output folder does not exist yet.")

        def edit_glossary(self):
            try:
                if not GLOSSARY_FILE.exists():
                    save_user_glossary({})
                self.log("Glossary: %s\nAdd your own terms (Japanese, English), save and close the file, then translate again. "
                         "They are used before the %d built-in terms." % (GLOSSARY_FILE, len(default_glossary())))
                self.open_path(GLOSSARY_FILE)
            except (OSError, RuntimeError) as exc:
                messagebox.showerror("Glossary", str(exc))

        def save_settings(self):
            data = {"output": self.out_var.get(), "engine": self.engine_var.get(), "dwg": self.dwg_var.get(),
                    "dxf": self.dxf_var.get(), "fit": self.fit_var.get(), "review": self.review_var.get()}
            try:
                APP_DIR.mkdir(parents=True, exist_ok=True)
                SETTINGS_FILE.write_text(json.dumps(data), "utf-8")
            except OSError:
                pass

        def on_close(self):
            if self.busy and not messagebox.askyesno("Still working", "A job is running. Stop it and close?"):
                return
            self.cancel.set()       # also ends a running helper process or CAD program
            self.save_settings()
            end = time.time() + 5
            while self.busy and time.time() < end and threading.active_count() > 1:
                time.sleep(0.05)
            self.destroy()

        def start(self):
            files, out = list(self.files), self.out_var.get().strip()
            dwg, dxf, fit = self.dwg_var.get(), self.dxf_var.get(), self.fit_var.get()
            review = self.review if self.review_var.get() else None
            if not files:
                return messagebox.showwarning("No drawings", "Add at least one DWG or DXF file.")
            if not out:
                return messagebox.showwarning("No output folder", "Choose an output folder.")
            if not (dwg or dxf):
                return messagebox.showwarning("No output format", "Tick Save DWG, Save DXF, or both.")
            choice, has_dwg = self.ENGINES[self.engine_var.get()], any(f.suffix.lower() == ".dwg" for f in files)
            if choice == "cad" and has_dwg and not pick_engine(choice):
                return messagebox.showwarning("DWG support needed", self.engine_info.get())
            install = bool(missing_packages()) or not model_ready() or has_dwg and not pick_engine(choice)
            if install and not messagebox.askokcancel(
                    "Set up", "Some parts are still missing: %s.\n\nDownload and install them now? This is needed once "
                              "(about 120 MB)." % ", ".join(set_up_state())):
                return
            existing = [p for base in output_names(files, out).values() for p in (Path(str(base) + ".dwg"), Path(str(base) + ".dxf"))
                        if p.exists()]
            if existing and not messagebox.askokcancel(
                    "Replace files", "%d translated drawing(s) in the output folder will be replaced, for example:\n%s"
                                     % (len(existing), existing[0].name)):
                return
            self.save_settings()

            def work():
                if install:
                    set_up(self.log, self.show_progress, self.cancel)
                return translate_files(files, out, TextTranslator(FuguMT(), load_glossary()), pick_engine(choice), dxf, dwg, fit,
                                       self.log, self.show_progress, self.cancel, review)
            self.run(work)

    App().mainloop()


def main():
    if sys.version_info < (3, 10):
        sys.exit("This program needs Python 3.10 or newer. Install it from python.org.")
    if len(sys.argv) == 4 and sys.argv[1] == "--worker":
        return worker_main(sys.argv[2], sys.argv[3])
    ap = argparse.ArgumentParser(description="Translate Japanese text in DWG/DXF drawings to English.")
    ap.add_argument("inputs", nargs="*", help="DWG/DXF files or folders (none: open the window)")
    ap.add_argument("-o", "--output", default="Translated", help="output folder")
    ap.add_argument("-r", "--recursive", action="store_true", help="also look in subfolders")
    ap.add_argument("--engine", choices=("auto", "cad", "libredwg"), default="auto")
    ap.add_argument("--libredwg", help="folder that contains the LibreDWG programs")
    ap.add_argument("--no-dwg", action="store_true")
    ap.add_argument("--no-dxf", action="store_true")
    ap.add_argument("--no-fit", action="store_true", help="do not narrow long text")
    ap.add_argument("--setup", action="store_true", help="download and install the missing parts, then continue")
    args = ap.parse_args()
    if not args.inputs and not args.setup:
        return run_gui()
    if args.no_dwg and args.no_dxf:
        ap.error("--no-dwg and --no-dxf cannot be used together")
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")        # Japanese file names in a non-Japanese console
    try:
        if args.setup:
            set_up()
            if not args.inputs:
                return
        files = collect(args.inputs, args.recursive)
        missing = [str(p) for p in args.inputs if not Path(p).exists()]
        if not files or missing:
            ap.error("not found: " + ", ".join(missing) if missing else "no drawings found")
        engine = pick_engine(args.engine, args.libredwg)
        if args.libredwg and args.engine != "cad" and not LibreDwg.find(args.libredwg):
            ap.error("no LibreDWG %s programs and library in %s" % (LIBREDWG_VERSION, args.libredwg))
        _, bad, _ = translate_files(files, args.output, TextTranslator(FuguMT(), load_glossary()), engine,
                                    not args.no_dxf, not args.no_dwg, not args.no_fit)
    except RuntimeError as exc:
        sys.exit("ERROR: %s" % exc)
    except (Cancelled, KeyboardInterrupt):
        sys.exit("Cancelled.")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
