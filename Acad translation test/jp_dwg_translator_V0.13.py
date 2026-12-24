"""
Japanese DWG/DXF Translator  -  free, offline, no ODA File Converter
Created by PRATHVIRAJ-ADL MCD

How DWG files are handled (picked automatically):
  1. AutoCAD / BricsCAD / ZWCAD / GstarCAD, if installed. Best result: the CAD
     program itself converts DWG <-> DXF and the output DWG is a 2018/2013/2010 file.
  2. LibreDWG (free, open source). One click downloads it. Output DWG is always
     AutoCAD 2000 format, which every later AutoCAD opens.
  3. DXF input needs neither.

Only text values are changed. Every other byte of the drawing data is left as it was.

Optional: tick "Convert Ra values" (or use --convert-ra) to change the values in surface
roughness symbols with the RA_VALUES table below. Converted numbers become brown.
Dimensions and notes with the same numbers are never touched.

Setup:   pip install argostranslate pywin32      (or use the buttons in the app)
GUI:     python jp_dwg_translator.py
Batch:   python jp_dwg_translator.py drawing1.dwg folder -o output_folder
         (folders include subfolders; files named *_English are skipped)

Not translated: text inside images, OLE objects and XREF files
(translate each XREF as its own drawing), text that was exploded into lines, and
layer/block/style names. Always review the result before production use.
"""

import argparse
import collections
import csv
import hashlib
import json
import os
import queue
import re
import socket
import struct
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

VERSION = "2.9"
AUTHOR = "PRATHVIRAJ-ADL MCD"
APP_TITLE = "Japanese DWG Translator"
APP_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "JapaneseDwgTranslator"
SETTINGS_FILE = APP_DIR / "settings.json"
GLOSSARY_FILE = APP_DIR / "glossary.csv"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

LIBREDWG_URL = "https://github.com/LibreDWG/libredwg/releases/download/0.14/libredwg-0.14-win64.zip"
LIBREDWG_SHA256 = "1ad7e15344d20b3426c3435b078d82fb84b35062815946b2cca9c5fc9810fea8"


# Surface roughness: Shoda value -> AMS value. Used only when "Convert Ra values" is ticked.
RA_VALUES = {"25": "3.2", "12.5": "1.6", "6.3": "0.8", "3.2": "0.4"}
RA_COLOR = (232, 113, 8)            # brown. A number in this colour counts as already converted.
RA_CLASS = "ACMSURFSYM"             # AutoCAD Mechanical surface texture symbol
RA_KIND = "SURFACE SYMBOL (Ra)"


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------------------
# Glossary: checked before machine translation. Users edit glossary.csv.
# ---------------------------------------------------------------------------
DEFAULT_GLOSSARY = """
図面=Drawing|図面番号=Drawing No.|図番=Drawing No.|図面名称=Drawing title|図名=Drawing title|名称=Name
品名=Part name|品番=Part No.|部品=Part|部品名=Part name|部品番号=Part No.|部品表=Parts list|部番=Item No.
番号=No.|符号=Symbol|記号=Symbol|記事=Remarks|備考=Remarks|注記=Notes|注意=Caution|注=Note|特記事項=Special notes
材質=Material|材料=Material|数量=Quantity|個数=Quantity|員数=Quantity|質量=Mass|重量=Weight|単位=Unit
尺度=Scale|縮尺=Scale|寸法=Dimension|公差=Tolerance|一般公差=General tolerance|普通公差=General tolerance
投影法=Projection|第三角法=Third-angle projection|第一角法=First-angle projection
承認=Approved|検図=Checked|製図=Drawn|設計=Designed|作成=Prepared|照査=Checked|担当=In charge
日付=Date|年月日=Date|改訂=Revision|訂正=Revision|変更=Change|版=Revision|会社名=Company name
表面処理=Surface treatment|表面粗さ=Surface roughness|熱処理=Heat treatment|塗装=Painting|焼入れ=Quenching
溶接=Welding|めっき=Plating|メッキ=Plating|研磨=Polishing|研削=Grinding|仕上げ=Finish|加工=Machining
直径=Diameter|半径=Radius|長さ=Length|幅=Width|高さ=Height|厚さ=Thickness|板厚=Plate thickness|深さ=Depth
角度=Angle|面取り=Chamfer|穴=Hole|貫通=Through|貫通穴=Through hole|長穴=Slotted hole|ザグリ=Counterbore|座ぐり=Counterbore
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
基準=Datum|履歴=History|形=type|型=type|グリースニップル=Grease nipple|グリスニップル=Grease nipple|矢視=View
機名=Machine|訂正記事=Revision description|訂正担当=Revised by|訂正承認=Revision approved|訂正日=Revision date
検図日=Checked date|設計日=Designed date|製図日=Drawn date|検図日付=Checked date|設計日付=Designed date|製図日付=Drawn date|出図印=Issue stamp|サイズ=Size|図枠=frame|図枠サイズ=Frame size
第三角法=Third-angle projection|三角法=Third-angle projection|第一角法=First-angle projection|一角法=First-angle projection
精級=Fine|中級=Medium|粗級=Coarse|呼び寸法区分=Nominal size range|寸法差=Tolerance|許容差=Tolerance|寸法許容差=Tolerance
削り加工の寸法差=Machining tolerance|削り加工の普通寸法差=General machining tolerance|普通寸法差=General tolerance
普通加工の許容差=General machining tolerance|キリ=drill|きり=drill|キリ穴=Drilled hole|リーマ=Ream|イヌキ=Cored opening
イヌキ穴=Cored hole|鋳抜き=Cored opening|鋳抜き穴=Cored hole|この斜面のイヌキ穴=Cored hole in this slope|切り欠き=Notch|切欠き=Notch
両面=Both sides|片面=One side|及び=and|のみ=only|追加=added|追加工=Additional machining|追加工図=Additional machining drawing
溶接不可=Do not weld|熔接不可=Do not weld|熔接=Welding|ナット溶接=welded nut|ナット熔接=welded nut|平鋼=Flat bar|丸鋼=Round bar
肉厚=Wall thickness|リブ=Rib|カバー=Cover|フレーム=Frame|ブラケット=Bracket|ハッチ=Hatch|フロントカバー=Front cover
リヤカバー=Rear cover|リアカバー=Rear cover|固定側ブラケット=Fixed-side bracket|移動側ブラケット=Moving-side bracket
ボールネジ=Ball screw|ボールねじ=Ball screw|ボールネジカバー=Ball screw cover|中前=Middle front|中後=Middle rear|左右=Left/right|横=Side
ギヤボックス=Gearbox|ギヤボックス取付座変更=Gearbox mounting seat changed|NCルータ=NC router|NCルーター=NC router
ルータ=router|ルーター=router|購入品図有=Purchased part drawing available|無=None|有=Yes
抜差隠し蝶番=Lift-off concealed hinge|抜差隠し蝶番追加工図=Lift-off concealed hinge additional machining drawing|栃木屋=Tochigiya
注記修正=Notes corrected|穴注記修正=Hole note corrected|穴表記修正=Hole callout corrected|寸法訂正=Dimensions corrected
寸法変更=Dimensions changed|穴寸法変更=Hole dimensions changed|構造変更=Structure changed|塗装表記変更=Painting notation changed
塗装表記変更により図枠更新=Drawing frame updated due to painting notation change
塗装表記変更により新規CAD図面化=New CAD drawing due to painting notation change
深穴=Deep hole|丸穴=Round hole|角穴=Square hole|横穴=Side hole|穴径=Hole diameter|穴あけ=Drilling holes|穴明け=Drilling holes|穴開け=Drilling holes
ピン角=Sharp corner|通し番号=Serial No.|溶接ナット=Weld nut|溶接ボルト=Weld bolt|溶接後加工=Machine after welding|溶接後機械加工=Machine after welding|組立後加工=Machine after assembly
溶接後=After welding|加工後=After machining|塗装後=After painting|組立後=After assembly|熱処理後=After heat treatment|溶接前=Before welding|加工前=Before machining|塗装前=Before painting
全ネジ=Fully threaded|全ねじ=Fully threaded|左ネジ=Left-hand thread|左ねじ=Left-hand thread|右ネジ=Right-hand thread|細目=Fine thread|並目=Coarse thread|細目ネジ=Fine thread|並目ネジ=Coarse thread
有効深さ=Effective depth|有効長=Effective length|塗装不可=Do not paint|加工不可=Do not machine|塗装禁止=Do not paint|溶接禁止=Do not weld|キリコ=Chips|切粉=Chips|仕切り板=Partition plate|仕切板=Partition plate
水抜き穴=Drain hole|水抜穴=Drain hole|ガス抜き穴=Gas vent hole|空気抜き穴=Air vent hole|空気穴=Air hole|型番=Model No.|型式=Model|形状=Shape
裏面=Back side|表面=Surface|裏面ヨリ=from back side|裏面より=from back side|裏ヨリ=from back side|裏より=from back side|反対側ヨリ=from opposite side|反対側より=from opposite side
皿=Countersink|サラ=Countersink|座グリ=Counterbore|深座グリ=Deep counterbore|スポットフェース=Spot face|キリ加工=Drilling|キリモミ=Drilling|キリもみ=Drilling|バカ穴=Clearance hole|ばか穴=Clearance hole|下穴=Pilot hole
通し=through|通シ=through|トオシ=through|通し穴=Through hole|貫通穴=Through hole|止まり穴=Blind hole|深サ=depth|フカサ=depth|深=depth
タップ穴=Tapped hole|ネジ穴=Threaded hole|ねじ穴=Threaded hole|ネジ切り=Threading|リーマ穴=Reamed hole|リーマ通し=ream through
ザグリ穴=Counterbored hole|深ザグリ=Deep counterbore|深座ぐり=Deep counterbore|皿ザグリ=Countersink|サラモミ=Countersink|皿モミ=Countersink|皿穴=Countersunk hole
ヌスミ=Relief|ニゲ=Relief|逃げ=Relief|逃ゲ=Relief|逃がし=Relief|ヌキ=Cutout|抜き=Cutout|打抜き=Punching|割り=Split|スリ割り=Slit|すり割り=Slit
キー溝=Keyway|キー=Key|溝=Groove|段付き=Stepped|テーパ=Taper|テーパー=Taper|ローレット=Knurl|ピン=Pin|ノックピン=Dowel pin|ノック穴=Dowel hole
平行ピン=Parallel pin|スプリングピン=Spring pin|割りピン=Split pin|イモネジ=Set screw|止めネジ=Set screw|止めねじ=Set screw|六角穴付ボルト=Hexagon socket head bolt
キャップボルト=Cap bolt|皿ネジ=Countersunk screw|皿ビス=Countersunk screw|ビス=Screw|アイボルト=Eye bolt|ヘリサート=Helical insert|リベット=Rivet
バリ=Burr|バリ取り=Deburring|バリなきこと=No burrs allowed|カエリ=Burr|糸面取り=Light chamfer|糸面=Light chamfer|角=Corner|隅=Corner|エッジ=Edge
ケガキ=Marking line|ケガキ線=Marking line|罫書き=Marking line|ポンチ=Punch mark|刻印=Stamp mark|合マーク=Match mark|合いマーク=Match mark
現合=Match on assembly|現物合わせ=Match on assembly|現合加工=Machine to match on assembly|共加工=Machine together|組立時加工=Machine on assembly
ミガキ=Polished|磨き=Polishing|バフ研磨=Buffing|ラップ=Lapping|キサゲ=Scraping|キサゲ加工=Scraping|旋削=Turning|フライス加工=Milling|フライス=Milling
曲げ=Bend|曲ゲ=Bend|曲げR=Bend R|板金=Sheet metal|プレス=Press|レーザー切断=Laser cutting|ガス切断=Gas cutting|溶断=Flame cutting|切断=Cutting
全周溶接=All-around weld|点溶接=Spot weld|スポット溶接=Spot weld|断続溶接=Intermittent weld|連続溶接=Continuous weld|隅肉溶接=Fillet weld|スミ肉溶接=Fillet weld
突合せ溶接=Butt weld|現場溶接=Field weld|仮付け=Tack weld|ロウ付け=Brazing|ロー付け=Brazing|圧入=Press fit|焼ばめ=Shrink fit|カシメ=Crimp
焼入=Quenching|焼戻し=Tempering|焼入れ焼戻し=Quenching and tempering|高周波焼入=Induction hardening|高周波焼入れ=Induction hardening|浸炭焼入れ=Case hardening
調質=Quenched and tempered|窒化=Nitriding|黒染め=Black oxide|黒染=Black oxide|四三酸化鉄皮膜=Black oxide|ユニクロ=Clear zinc plating|ユニクロメッキ=Clear zinc plating|ユニクロめっき=Clear zinc plating
亜鉛メッキ=Zinc plating|溶融亜鉛メッキ=Hot-dip galvanizing|クロームメッキ=Chrome plating|硬質クロムメッキ=Hard chrome plating|無電解ニッケルメッキ=Electroless nickel plating
アルマイト=Anodizing|白アルマイト=Clear anodizing|黒アルマイト=Black anodizing|焼付塗装=Baked paint|錆止め=Rust prevention|錆止め塗装=Rust-preventive paint|黒皮=Mill scale
丸棒=Round bar|角棒=Square bar|角パイプ=Square pipe|パイプ=Pipe|アングル=Angle bar|チャンネル=Channel|山形鋼=Angle steel|溝形鋼=Channel steel|縞鋼板=Checkered plate
プレート=Plate|ベース=Base|ベース板=Base plate|底板=Bottom plate|側板=Side plate|天板=Top plate|当て板=Backing plate|補強板=Reinforcing plate|座板=Seat plate|取付座=Mounting seat
スペーサ=Spacer|スペーサー=Spacer|シム=Shim|カラー=Collar|ブッシュ=Bushing|ローラ=Roller|ローラー=Roller|レール=Rail|テーブル=Table|コラム=Column|サドル=Saddle
ベッド=Bed|主軸=Spindle|ハウジング=Housing|ケース=Case|フタ=Lid|蓋=Lid|ドア=Door|取手=Handle|ハンドル=Handle|レバー=Lever|蝶番=Hinge|パッキン=Packing|ガスケット=Gasket
オイルシール=Oil seal|Oリング=O-ring|グリース=Grease|給油口=Oil inlet|油穴=Oil hole|エア抜き=Air vent|ドレン=Drain|プラグ=Plug|ホース=Hose|継ぎ手=Fitting
上=Top|下=Bottom|左=Left|右=Right|前=Front|後=Rear|中=Middle|内側=Inside|外側=Outside|表=Front|裏=Back|手前=Front side|奥=Far side|内径=Inside diameter|外径=Outside diameter
等分=equal divisions|上下=Top and bottom|前後=Front and rear|後加工=Post-machining|前加工=Pre-machining|等配=equally spaced|対称=Symmetrical|同一平面=Coplanar|平行度=Parallelism|直角度=Perpendicularity|平面度=Flatness|同軸度=Coaxiality|振れ=Runout
各=Each|各部=Each part|全面=All over|全周=All around|一式=1 set|無し=None|なし=None|有り=Yes|あり=Yes|不要=Not required|要=Required|禁止=Prohibited|支給=Supplied
図示=As shown|指示無き=Unless otherwise specified|別図=Separate drawing|別図参照=See separate drawing|図参照=See drawing|新規=New|新規作成=Newly created|削除=Deleted|修正=Corrected|廃止=Discontinued
歪取り焼鈍=Stress-relief annealing|歪取焼鈍=Stress-relief annealing|焼鈍=Annealing|庄田鉄工株式会社=Shoda Iron Works Co., Ltd.|SHODA株式会社=SHODA Corporation
溶前=before welding|溶後=after welding|溶接時=during welding|製缶=Fabrication|製缶前=before fabrication|製缶後=after fabrication|製缶図=Fabrication drawing|製作=Fabrication
マド=Window|窓=Window|ノミ=only|口元=hole mouth|板=Plate|鉄板=Steel plate|レール部=Rail section|レール面=Rail surface|取付面=Mounting surface|加工面=Machined surface|塗装面=Painted surface
下穴貫通=Pilot hole through|下穴貫通可=Pilot hole may go through|下穴貫通不可=Pilot hole must not go through|貫通可=may go through|貫通不可=must not go through
水漏れなき=Watertight|水漏れなきこと=Watertight|水漏れ無き=Watertight|水漏れ無きこと=Watertight|水漏れ不可=Watertight|水密=Watertight|油漏れなき=Oil-tight|油漏れなきこと=Oil-tight|油漏れ無きこと=Oil-tight
内周=Inner periphery|外周=Outer periphery|外周部=Outer periphery|ビード=Weld bead|ビード除去=Remove weld bead|開先=Groove|開先溶接=Groove welding|裏当て金=Backing strip|隅肉=Fillet
箇所=places|個所=places|ヶ所=places|ケ所=places|カ所=places|か所=places|水平=horizontal|垂直=vertical|傾斜=inclined|斜面=Slope|視=view|座=seat|対面=opposite face|対面同寸法=Same dimensions on opposite face|反対面同寸法=Same dimensions on opposite face|同寸法=Same dimensions
発泡型=Foam pattern|発砲型=Foam pattern|焼鈍処理=Annealing|鋳型=Mold|木型=Wooden pattern|大石憲弘=Oishi|杉山彰宏=Sugiyama
設計変更=Design change|曲げ加工=Bending|平面研削=Surface grinding|円筒研削=Cylindrical grinding|研磨仕上=Ground finish|研磨仕上げ=Ground finish|切削仕上=Machined finish|切削仕上げ=Machined finish|切削加工=Machining|機械加工=Machining
両側=Both sides|両側共=Both sides|両面共=Both sides|左右共=Left and right|勝手違い=Opposite hand|左右勝手違い=Left/right opposite hand|左勝手=Left hand|右勝手=Right hand|本図=As drawn|本図ト対称=Symmetrical to this drawing|本図と対称=Symmetrical to this drawing|本図ノ対称=Symmetrical to this drawing
反対側同じ=Same on opposite side|反対側も同じ=Same on opposite side|反対側モ同ジ=Same on opposite side|反対側同様=Same on opposite side|裏面同じ=Same on back side|裏面も同じ=Same on back side|裏面同様=Same on back side|他同じ=Others same|他=Others
相当=equivalent|相当品=or equivalent|同等品=or equivalent|脚長=Leg length|のど厚=Throat thickness|裏波溶接=Penetration bead welding|本溶接=Final welding|仮溶接=Tack welding|仮組=Trial assembly|仮組み=Trial assembly|ロウ付=Brazing|接着=Adhesive bonding|接着剤=Adhesive|シール材=Sealant|コーキング=Caulking
塗装色=Paint color|マンセル=Munsell|下塗り=Undercoat|上塗り=Topcoat|錆止塗装=Rust-preventive paint|浸炭=Carburizing|浸炭深さ=Case depth|三価クロメート=Trivalent chromate|黒染メ=Black oxide|焼入焼戻し=Quenching and tempering|焼入焼戻=Quenching and tempering|硬度=Hardness
概略寸法=Approximate dimension|参考値=Reference value|参考図面=Reference drawing|寸法公差=Dimensional tolerance|幾何公差=Geometrical tolerance|取付ボルト=Mounting bolt|取付ネジ=Mounting screw|銘板=Nameplate|銘板取付穴=Nameplate mounting hole|本=pcs|個=pcs|枚=pcs|台=units|個以上=pcs or more|台分=machine set(s)
左図=Left figure|右図=Right figure|上図=Upper figure|下図=Lower figure|ピッチ=Pitch|等分=equal divisions|管用ネジ=Pipe thread|管用ねじ=Pipe thread|管用テーパネジ=Taper pipe thread|管用テーパねじ=Taper pipe thread|管用平行ネジ=Parallel pipe thread
油溝=Oil groove|給脂穴=Greasing hole|給脂=Greasing|吊りボルト=Lifting bolt|吊りボルト穴=Lifting bolt hole|吊ボルト=Lifting bolt|吊り穴=Lifting hole|アイボルト用タップ=Tap for eye bolt|現合リーマ=Ream on assembly|ボルト頭=Bolt head|六角穴付きボルト=Hexagon socket head bolt|六角穴付ボルト=Hexagon socket head bolt|皿小ネジ=Countersunk head screw|皿小ねじ=Countersunk head screw|鍋小ネジ=Pan head screw|六角ナット=Hexagon nut|全長=Overall length|有効ネジ長=Effective thread length|有効ねじ長=Effective thread length|ネジ深さ=Thread depth|止まり=Blind
原点側=Origin side|操作側=Operator side|反操作側=Opposite of operator side|正面=Front|背面=Rear|上部=Upper part|下部=Lower part|右側=Right side|左側=Left side|上側=Upper side|下側=Lower side|前側=Front side|後側=Rear side|両端=Both ends|片側=One side|一端=One end|内面=Inner surface|外面=Outer surface|端面=End face|底面=Bottom surface|側板面=Side plate surface|合せ面=Mating surface|合わせ面=Mating surface|当り面=Contact surface|当たり面=Contact surface|摺動面=Sliding surface|ガス切断面=Gas-cut surface|切断面=Cut surface|主軸頭=Spindle head|頭部=Head
中心=Center|中心振分=Symmetrical about center|中心振分け=Symmetrical about center|振分=Symmetrical about center|振り分け=Symmetrical about center|芯々=Center to center|芯=Center|隙間=Clearance|スキマ=Clearance|方向=Direction|位置=Position|補強リブ=Stiffening rib|補強=Reinforcement|丸パイプ=Round pipe|板金展開=Sheet metal development|展開=Development|展開寸法=Developed dimension
別紙=Separate sheet|別紙参照=See separate sheet|部品表参照=See parts list|改定=Revision|誤記訂正=Error corrected|誤記修正=Error corrected|図面化=Drawing created|以下余白=Blank below|組立時調整=Adjust on assembly|組立時=On assembly|現地調整=Adjust on site|組付後=After assembly|組付=Assembly|注意=Caution|手袋禁止=No gloves|火気厳禁=No open flames
バリ、カエリ無きこと=No burrs allowed|バリカエリ無きこと=No burrs allowed|バリ無きこと=No burrs allowed|バリ、カエリなきこと=No burrs allowed|印部=marked portion|印寸法=marked dimensions|印寸法は参考値=marked dimensions are for reference|印=mark|寸法変更のため=Due to dimension change|形状変更のため=Due to shape change|構造変更のため=Due to structure change
"""


# Built-in translations that were improved later. A copy of the old one in glossary.csv is not a user's choice.
OLD_TERMS = {"担当": "Person in charge", "機名": "Machine name", "訂正": "Correction", "長穴": "Slot", "スリ割り": "Slot",
             "ユニクロ": "Unichrome plating", "抜差隠し蝶番追加工図": "Lift-off concealed hinge, additional machining", "塗装表記変更により新規CAD図面化": "Redrawn in CAD due to painting notation change", "庄田鉄工株式会社": "SHODA Corporation"}
# Names keep their capital letter in the middle of a text.
PROPER = ("SHODA", "Shoda", "Tochigiya", "NC ")


def _built_in():
    return dict(p.split("=", 1) for line in DEFAULT_GLOSSARY.split("\n") for p in line.split("|") if "=" in p)


def load_glossary():
    """Built-in terms plus the user's own. The user's win; empty English switches a term off."""
    entries = _built_in()
    if GLOSSARY_FILE.exists():
        try:
            raw = GLOSSARY_FILE.read_bytes()
        except OSError as exc:
            raise RuntimeError("Cannot read the glossary. Is it open in Excel? Close it and try again.\n%s" % exc)
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:          # saved by Japanese Excel
            text = raw.decode("cp932", "replace")
        for row in csv.reader(text.splitlines()):
            if len(row) >= 2 and has_japanese(row[0]) and OLD_TERMS.get(row[0].strip()) != row[1].strip():
                entries[row[0].strip()] = row[1].strip()
    out = {}
    for k, v in entries.items():
        out.pop(glossary_key(k), None)
        out[glossary_key(k)] = v
    return out


def save_glossary(entries):
    try:
        GLOSSARY_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = GLOSSARY_FILE.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8-sig", newline="") as fp:
            w = csv.writer(fp)
            w.writerow(["Japanese", "English"])
            w.writerows(entries.items())
        os.replace(tmp, GLOSSARY_FILE)
    except OSError as exc:
        raise RuntimeError("Cannot save the glossary. Is it open in Excel? Close it and try again.\n%s" % exc)


def glossary_key(s):
    """Same key for full/half width and for spaced-out text such as \u56f3 \u9762."""
    return re.sub(r"(?<=[^\x00-\x7f]) +(?=[^\x00-\x7f])", "", normalize(s).strip())


# ---------------------------------------------------------------------------
# Text handling
# ---------------------------------------------------------------------------
JP = r"\u3005-\u3007\u3040-\u30ff\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f"
JP_RE = re.compile(f"[{JP}]")
# A Japanese phrase, including punctuation and spaces between Japanese characters.
JP_RUN_RE = re.compile(f"[{JP}](?:[{JP}\u3001\u3002\u300c\u300d ]*[{JP}\u3002])?")
FULLWIDTH_RE = re.compile(r"[\uff01-\uff9f\u3000]+")
# 16を超え63以下 -> over 16 to 63,  1以上4以下 -> 1 to 4  (tolerance tables)
RANGE_RE = re.compile(r"(\d+(?:\.\d+)?) *(?:([をヲ]? *[超越こコ][えエゆユ]?(?:る|ル)?)|以上) *[、,]? *(\d+(?:\.\d+)?) *(?:以下|まで|マデ)")
# Standard drawing sentences. Tried on text with full-width ASCII and extra spaces normalized.
_UNLESS = "指示の?[な無]き"
_UNLESS_ANY = "指示[のが]?(?:[な無](?:き|い|し)|ない)"
_END = "(?:の事|のこと|とする|とすること|であること)?。?"
SENTENCES = [(re.compile(a + "$"), b) for a, b in [
    (_UNLESS + r"(?:鋭角部|角部|エッジ部?)は[、,]? *(?:全て|すべて|総て) *(C *\d+(?:\.\d+)?) *(?:面取り?)?(?:する)?" + _END,
     r"Unless otherwise specified, chamfer all sharp edges \1"),
    (_UNLESS + r"(?:鋭角部|角部|エッジ部?)は[、,]? *(C *\d+(?:\.\d+)?) *(?:面取り?)?(?:する)?" + _END,
     r"Unless otherwise specified, chamfer sharp edges \1"),
    (_UNLESS + r"(?:角|隅)?R部?は[、,]? *(R *\d[\d.]*(?:[~-]R? *\d[\d.]*)?)" + _END, r"Unless otherwise specified, radii are \1"),
    (_UNLESS + r"肉厚は?[、,]? *(\d+(?:\.\d+)? *(?:mm)?)" + _END, r"Unless otherwise specified, wall thickness is \1"),
    (_UNLESS + r"板厚は?[、,]? *(\d+(?:\.\d+)? *(?:mm)?)" + _END, r"Unless otherwise specified, plate thickness is \1"),
    (_UNLESS + r"公差は[、,]? *([±\d.]+ *(?:mm)?)" + _END, r"Unless otherwise specified, tolerance is \1"),
    (_UNLESS + r"肉厚は?[、,]? *(t *=? *\d+(?:\.\d+)? *(?:mm)?)" + _END, r"Unspecified wall thickness: \1"),
    (_UNLESS + r"板厚は?[、,]? *(t *=? *\d+(?:\.\d+)? *(?:mm)?)" + _END, r"Unless otherwise specified, plate thickness is \1"),
    (_UNLESS + r"(?:隅)?R部?[、,・] *(?:鋭角部|角部)は[、,]? *(R *\d[\d.]*(?:[~-]R? *\d[\d.]*)?)" + _END,
     r"Unspecified radii and sharp corners: \1"),
    (_UNLESS_ANY + r"加工面は[、,]? *塗装(?:不可|禁止|しない)" + _END, "Do not paint machined surfaces unless specified"),
    (r"加工面は[、,]? *塗装(?:不可|禁止)" + _END, "Do not paint machined surfaces"),
    (r"溶接" + _UNLESS_ANY + r"(?:箇所|個所|部)は[、,]? *任意に?溶接可" + _END,
     "Where no weld is specified, welding is optional"),
    (_UNLESS_ANY + r"外周部?は[、,]? *ビードを?除去(?:する)?(?:こと|事)?" + _END,
     "Remove weld beads on outer periphery unless specified"),
    (r"特記事項?(?:が|の)?[な無][きい](?:箇所|個所)は[、,]? *[制製]作設備に応じ[、,]? *展開[、,]?",
     "If not specified, flat pattern to suit equipment"),
    (r"溶接方法を?[、,]? *任意(?:に|の)?変更を?(?:許可|可)(?:する)?" + _END, "and welding method may be changed freely"),
    (r"内周部?は[、,]? *塗装" + _END, "Paint inner periphery"),
    (r"発[泡砲]型[、, ]*焼鈍(?:処理)?", "Foam-pattern casting, annealed"),
    (r"機械?加工前[、,に]* *歪み?取り?焼(?:鈍|なまし)" + "(?:する|を行う)?" + _END, "Stress-relief anneal before machining"),
    (r"([A-Z])[、,・]([A-Z])平面は同一平面" + _END, r"\1 and \2 planes must be coplanar"),
    (r"(?:全て|すべて) *([\x20-\x7e]+?) *" + "(?:の事|のこと|とする)。?", r"All \1"),
    (r"([\x21-\x7e][\x20-\x7e]*?) *参照。?", r"See \1"),
    (r"(\(?)(\d+) *面(\)?)", r"\1\2 faces\3"),
    (r"(\(?)(\d+) *(?:[ヶケカかヵ]所|箇所|個所)(\)?)", r"\1\2 places\3"),
]]
VIEW_WORDS = [(re.compile(a), b) for a, b in [
    (r"([A-Za-z]\d?) *部の? *詳細図?", r"Detail \1"), (r"([A-Za-z]\d?) *(?:矢視|視) *図?", r"View \1"),
    (r"([A-Za-z]) *座", r"Seat \1"), (r"注記? *(\d+) *([.:)]?)", r"Note \1\2"), (r"注記? *[:)]", "Note:"),
    (r"(\d{4})年 *(\d{1,2})月 *(\d{1,2})日", r"\1/\2/\3"), (r"(\d{4})年 *(\d{1,2})月", r"\1/\2"),
    (r"(\d+) *台分", r"for \1 machine(s)"),
    (r"指示[のが]?[な無]き溶接は[、,]? *全周(?:すみ|スミ|隅)肉[、,]? *脚長 *(\d+(?:\.\d+)?)(?:mm)?" + _END,
     r"Unless otherwise specified, welds are all-around fillet, leg length \1"),
]]
ERA_RE = re.compile(r"(令和|平成|昭和) *(\d{1,2}|元)年")
ERA_START = {"令和": 2018, "平成": 1988, "昭和": 1925}
AXIS_RE = re.compile(r"(?<![A-Za-z])([XYZABCUVW]) *軸( *方向)?")        # X軸 is an axis, not a shaft
UNLESS_VALUE_RE = re.compile(_UNLESS_ANY + r"(?:の)?([^\x00-\x7f]+?)は[、,]? *([\x21-\x7e±φ∅][\x20-\x7e±φ∅]*?) *" + _END)
MUST_RE = re.compile(r"(.+?)(?:のこと|の事|すること|する事)。?")
WIDE_ASCII_RE = re.compile("[\uff01-\uff04\uff06-\uff1a\uff1c-\uff3b\uff3d-\uff5a\uff5c\uff5e]")     # not \\ { } %% ;
NOTE_RE = re.compile(r"\(?注\)? *[:.]? *(?=指示)")
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")


def has_japanese(s):
    return bool(JP_RE.search(s or ""))


def normalize(s):
    """Full-width ASCII -> ASCII, half-width katakana -> normal katakana."""
    return FULLWIDTH_RE.sub(lambda m: unicodedata.normalize("NFKC", m.group()), s)


def narrow(s):
    """Full-width letters and digits -> normal ones. Spaces and characters with a meaning in MTEXT stay."""
    return WIDE_ASCII_RE.sub(lambda m: unicodedata.normalize("NFKC", m.group()), s)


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
        if out and p and re.search(r"[\w.\)]$", out) and re.match(r"[\w(]", p):
            out += " "
        out += p
    return out


WEB_PHRASE = re.compile(r"\b(contact us|about us|home|click here|read more|sign in|log ?in|privacy policy|"
                        r"all rights reserved|back to top|site ?map|shopping cart)\b", re.I)
WEB_SOURCE = re.compile("家|宅|住|ホーム|原点|問い?合|連絡|ログイン")


_KANA = dict(zip("アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲンガギグゲゴザジズゼゾダヂヅデドバビブベボパピプペポ",
                 "a i u e o ka ki ku ke ko sa shi su se so ta chi tsu te to na ni nu ne no ha hi fu he ho ma mi mu me mo "
                 "ya yu yo ra ri ru re ro wa o n ga gi gu ge go za ji zu ze zo da ji zu de do ba bi bu be bo "
                 "pa pi pu pe po".split()))


def romaji(s):
    """Plain spelling of kana, l = r, long vowels and doubled letters dropped (for comparing only)."""
    s = "".join(chr(ord(c) + 0x60) if "\u3041" <= c <= "\u3096" else c for c in s)
    return _squash("".join(_KANA.get(c, "") for c in s))


def _squash(word):
    return re.sub(r"(.)\1+", r"\1", word.lower().replace("l", "r"))


def is_spelled_japanese(source, english):
    """True when the model only spelled a Japanese word in English letters (kiri, Kili, Inuki)."""
    words = {_squash(w) for w in re.findall(r"[A-Za-z]{3,}", english)}
    runs = re.findall("[\u3041-\u3096\u30a1-\u30f6\u30fc]{2,}", source)
    return any(romaji(r) in words for r in runs)


# Words that decide how a part is made. If the Japanese has one, machine translated English must
# have its meaning too, and must not name a different hole operation.
_HOLE_WORDS = [("キリ(?!コ)|きり穴", r"drill"), ("タップ", r"\btap|thread"), ("リーマ", r"\bream"),
               ("ザグリ|座ぐり|座グリ", r"counter ?bor|spot ?fac|countersink"), ("皿", r"countersink|countersunk|flat ?head|dish|plate"),
               ("ネジ|ねじ", r"thread|screw|\btap")]
_MEANING = _HOLE_WORDS + [
    ("貫通|通し(?!番)", r"through|thru|penetrat"), ("溶接|熔接", r"weld"), ("焼入", r"quench|harden"), ("焼鈍|焼なまし", r"anneal"),
    ("以上", r"more|least|above|over|min|greater|exceed|not less"), ("以下", r"less|most|below|under|max|within|not exceed|up to|following"),
    ("未満", r"less|below|under"), ("右", r"right|clockwise"), ("左", r"left|counter"),
    ("指示[のが]?(?:無|な[いきし])", r"unless|otherwise|(?:not|no|without)\W+(?:\w+\W+){0,3}(?:specif|indicat|instruct)"),
    ("加工面", r"machin"), ("外周", r"outer|outside|periph|circumfer"), ("内周", r"inner|inside|periph|circumfer"),
    ("溶前|溶接前|溶後|溶接後", r"weld"), ("(?<!の)(?:のみ|ノミ)", r"\bonly\b"),
    ("な[いきく]|無[いきく]|ません|不可|禁止|厳禁|不要|不良|ずに", r"\b(no|not|non|never|without|don't|cannot|can't|avoid|free|unless|none|"
     r"prohibit\w*|forbid\w*|forbidden|unnecessary|except)\b|n't\b|\bun\w+|\bdefect"),
]
_OPERATIONS = [("drill", "キリ|きり|ドリル|穴あけ|穴明け|穴開け|下穴"), (r"\btap(?!er)", "タップ|ネジ|ねじ"), (r"\bream", "リーマ"),
               (r"counter ?bor", "ザグリ|座ぐり|座グリ"), (r"countersink|countersunk", "皿|サラ|ザグリ|座ぐり")]


def drops_words(source, english):
    """True when the English has no new word, so the Japanese part was silently left out (2*M8溶前 -> 2*M8)."""
    known = {w.lower() for w in re.findall(r"[A-Za-z]+", normalize(source))}
    return not any(len(w) > 1 and w.lower() not in known for w in re.findall(r"[A-Za-z]+", english))


def changes_meaning(source, english):
    """True when a decisive word is missing from the English, or another hole operation appeared."""
    en = english.lower()
    return (any(re.search(ja, source) and not re.search(word, en) for ja, word in _MEANING)
            or any(re.search(word, en) and not re.search(ja, source) for word, ja in _OPERATIONS))


class TextTranslator:
    """Glossary first, then the machine translator, with safety checks and a cache."""

    def __init__(self, machine, glossary, bilingual=False, uppercase=False):
        self.machine = machine      # callable str -> str
        self.glossary = {k: v for k, v in glossary.items() if v}
        self.bilingual, self.uppercase = bilingual, uppercase
        self.terms = sorted(self.glossary, key=len, reverse=True)
        common = {v for v in _built_in().values() if not v.startswith(PROPER)}
        self.common_start = re.compile("(?:" + "|".join(map(re.escape, common)) + r")(?!\w)")
        self.machined, self.used_machine = set(), False     # texts that went to the language model
        self.cache = {}             # Japanese phrase -> (text for the drawing, status)
        self.plain = {}             # Japanese phrase -> (English only, status), for the review window

    def from_glossary(self, s):
        """Translate s if it consists entirely of glossary terms, else None."""
        key = glossary_key(s)
        if key in self.glossary:
            return self.glossary[key]
        note = NOTE_RE.match(key)
        body = key[note.end():] if note else key
        for pattern, english in SENTENCES:
            m = pattern.match(body)
            if m:
                return ("Note: " if note else "") + m.expand(english)
        for pattern, english in VIEW_WORDS:
            m = pattern.fullmatch(body)
            if m:
                return m.expand(english)
        m = UNLESS_VALUE_RE.fullmatch(body)
        term = m and self.from_glossary(m.group(1))
        if term:
            return "Unless otherwise specified, %s is %s" % (self.lower(term), m.group(2))
        m = MUST_RE.fullmatch(body)
        term = m and self.from_glossary(m.group(1))
        if term:
            return term
        words, i = [], 0
        while i < len(key):
            if key[i] == "\u3001" and words:             # Japanese comma
                words[-1] += ","
                i += 1
                continue
            # Single kanji are only safe to combine when their meaning cannot change (not 後, 中, 上 ...).
            term = next((t for t in self.terms if key.startswith(t, i) and (len(t) > 1 or t in "穴深形型軸板")), None)
            if term is None:
                return None
            words.append(self.glossary[term])
            i += len(term)
        # 溶前タップ -> Tap before welding
        if len(words) > 1 and re.match(r"(?:before|after) [^,]*$", words[0], re.I):
            words = words[1:] + words[:1]
            words[0] = words[0][0].upper() + words[0][1:]
        return " ".join([words[0]] + [self.lower(w) for w in words[1:]]) if words else None

    def lower(self, w):
        """Small first letter for a built-in term in the middle of a text; user terms stay as typed."""
        return w[0].lower() + w[1:] if self.common_start.match(w) and not w.isupper() else w

    def _machine(self, s):
        out = " ".join((self.machine(s) or "").split())
        words = out.lower().split()
        looping = any(words[i:i + 1] * 4 == words[i:i + 4] for i in range(len(words) - 3))
        if not out or looping or has_japanese(out):
            return None
        # The model learned from web pages and sometimes answers short text with web page phrases.
        if WEB_PHRASE.search(out) and not WEB_SOURCE.search(s) or len(s) <= 5 and len(words) > 10:
            return None
        if is_spelled_japanese(s, out) or changes_meaning(s, out) or drops_words(s, out):
            return None
        return out

    def phrase(self, s):
        """Translate one run of visible text. -> (english, status)"""
        if s in self.cache:
            return self.cache[s]
        src = normalize(s)
        lead = src[:len(src) - len(src.lstrip())]
        tail = src[len(src.rstrip()):]
        original = core = src.strip()
        status = "ok"
        out = self.from_glossary(core)
        span = RANGE_RE.fullmatch(core)
        if span and glossary_key(core) not in self.glossary:
            out = ("over " if span.group(2) else "") + span.group(1) + " to " + span.group(3)
        if out is None:
            core = ERA_RE.sub(lambda m: "%d年" % (ERA_START[m.group(1)] + (1 if m.group(2) == "元" else int(m.group(2)))), core)
            core = AXIS_RE.sub(lambda m: m.group(1) + ("-axis direction" if m.group(2) else "-axis"), core)
            if core != original:
                out = self.from_glossary(core)
        if out is None:
            runs = JP_RUN_RE.findall(core)
            if all(self.from_glossary(r) for r in runs):
                out = self._by_parts(core)[0]         # e.g. 板厚 3.2 -> Plate thickness 3.2
            else:
                out = self._machine(core)
                self.machined.add(s)
                if out is None or numbers(out) != numbers(core):
                    # Never let a dimension change: keep numbers, translate around them.
                    out, complete = self._by_parts(core)
                    status = "CHECK: translated in parts" if complete else "CHECK: not fully translated"
        if self.uppercase:                      # keep words that came from the drawing, such as mm
            keep = set(re.findall(r"[A-Za-z]+", core))
            out = re.sub(r"[A-Za-z]+", lambda m: m.group() if m.group() in keep else m.group().upper(), out)
        self.plain[original] = (out, status)
        if self.bilingual and out != original:
            out = original + " / " + out
        result = (lead + out + tail, status)
        self.cache[s] = result
        return result

    def _by_parts(self, core):
        parts, pos, complete = [], 0, True
        for m in JP_RUN_RE.finditer(core):
            parts.append(core[pos:m.start()])
            en = self.from_glossary(m.group()) or (None if m.group() == core else self._machine(m.group()))
            if en and re.search(r"[\w)]", core[:m.start()]) and not re.search(r"[(>:/] *$", core[:m.start()]):
                en = self.lower(en)
            if en is None or numbers(en) != numbers(m.group()):
                en, complete = m.group(), False
            parts.append(en)
            pos = m.end()
        parts.append(core[pos:])
        return re.sub(" *\u3001 *", ", ", join_words(parts)).replace("\u3002", "."), complete

    def translate(self, raw, mtext):
        """-> (new_raw, status) or None when there is no Japanese."""
        s = decode_escapes(raw)
        self.used_machine = False
        if not has_japanese(s):
            # Full-width letters and digits need a Japanese font. The normal ones look the same everywhere.
            plain = "".join(narrow(text) if kind == "text" else text for kind, text in tokenize(s, mtext))
            return (plain, "ok") if plain != s else None
        tokens = tokenize(s, mtext)
        status, out, prev = "ok", "", None         # prev = last visible token
        for kind, text in tokens:
            translated = kind == "text" and has_japanese(text)
            if translated:
                source = text
                text, st = self.phrase(source)
                self.used_machine |= source in self.machined
                if st != "ok":
                    status = st
                if mtext:
                    text = re.sub(r"([\\{}])", r"\\\1", text)
            elif kind == "text":
                text = narrow(text)
            if kind in ("text", "visible") and prev and (translated or prev[1]):
                if re.search(r"[\w.]$|>$", prev[0]) and re.match(r"\w|<>|%%[cCpP]|\\S", text):
                    text = " " + text
            out += text
            if kind in ("text", "visible"):
                prev = (text, translated)
            elif kind == "space" or text in ("\\P", "\\X", "\\N", "\n", "^J"):
                prev = None
        return out, status


def argos_machine(log):
    """Load Argos Translate and return a str -> str function."""
    try:
        import argostranslate.translate as at
    except ImportError as exc:
        raise RuntimeError("Argos Translate is not installed. Click 'Install Python packages'.\n(%s)" % exc)
    log("Loading the offline Japanese-English model...")
    langs = {x.code: x for x in at.get_installed_languages()}
    tr = langs["ja"].get_translation(langs["en"]) if "ja" in langs and "en" in langs else None
    if tr is None:
        raise RuntimeError("The Japanese-English model is not installed. Click 'Install language model'.")
    # The model ships an old sentence splitter (Stanza) that PyTorch 2.6+ refuses to load.
    # Drawing notes do not need it, so use the simple splitter below instead.
    obj = tr
    while obj is not None:
        if hasattr(obj, "sentencizer"):
            obj.sentencizer = SentenceSplitter()
        obj = getattr(obj, "underlying", None)
    try:
        tr.translate("\u56f3\u9762\u3092\u78ba\u8a8d\u3059\u308b\u3002")       # fail here, before any drawing is opened
    except Exception as exc:
        log(traceback.format_exc())
        raise RuntimeError("The translation model does not work: %s" % exc)
    return tr.translate


class SentenceSplitter:
    """Splits after Japanese full stops, and cuts very long text at a comma or 200 characters."""

    def split_sentences(self, text):
        out = []
        for s in re.findall("[^\u3002\uff01\uff1f]*[\u3002\uff01\uff1f]+|[^\u3002\uff01\uff1f]+", text):
            while len(s) > 200:
                cut = s.rfind("\u3001", 0, 200) + 1 or 200
                out.append(s[:cut])
                s = s[cut:]
            out.append(s)
        return [s.strip() for s in out if s.strip()] or [text]


MODEL_INDEX_URL = "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"
NO_DOWNLOAD = ("The language model could not be downloaded. This network may be blocking raw.githubusercontent.com or "
               "argos-net.com.\n\nOn a PC where the app already works, click 'Save model to file'. Bring that file here "
               "and click 'Model from file'.")


def argos_packages():
    try:
        import argostranslate.package as ap
    except ImportError:
        raise RuntimeError("Install the Python packages first.")
    return ap


def install_model(log):
    ap = argos_packages()
    log("Checking the Argos model catalogue...")
    old = socket.getdefaulttimeout()
    socket.setdefaulttimeout(30)                # Argos itself would wait forever on a blocked network
    try:
        try:
            urllib.request.urlopen(MODEL_INDEX_URL, timeout=20).close()
        except OSError as exc:
            log("  %s" % exc)
            raise RuntimeError(NO_DOWNLOAD)
        ap.update_package_index()
        found = [p for p in ap.get_available_packages() if p.from_code == "ja" and p.to_code == "en"]
        if not found:
            raise RuntimeError(NO_DOWNLOAD)
        version = lambda p: [int(n) for n in re.findall(r"\d+", str(p.package_version))]
        log("Downloading the Japanese-English model (one time only)...")
        try:
            path = max(found, key=version).download()
        except Exception as exc:
            log("  %s" % exc)
            raise RuntimeError(NO_DOWNLOAD)
    finally:
        socket.setdefaulttimeout(old)
    install_model_file(path, log)


def install_model_file(path, log):
    ap = argos_packages()
    try:
        with zipfile.ZipFile(path) as z:
            info = [n for n in z.namelist() if re.fullmatch(r"[^/\\]+/metadata\.json", n)]
            data = json.loads(z.read(info[0])) if info else {}
            log("Checking the model file...")
            damaged = z.testzip()
    except (zipfile.BadZipFile, ValueError, OSError):
        raise RuntimeError("This is not a complete language model file. Copy or download it again.")
    if (data.get("from_code"), data.get("to_code")) != ("ja", "en"):
        raise RuntimeError("This is not a Japanese-English language model file.")
    if damaged:
        raise RuntimeError("The model file is damaged. Copy or download it again.")
    ap.install_from_path(Path(path))
    log("Language model installed. Translation now works offline.")


def save_model_file(path, log):
    """Pack the installed model into one file, for a PC that cannot download it."""
    found = [p for p in argos_packages().get_installed_packages()
             if getattr(p, "from_code", "") == "ja" and getattr(p, "to_code", "") == "en"]
    if not found:
        raise RuntimeError("The Japanese-English model is not installed on this PC.")
    folder = Path(found[0].package_path)
    log("Saving the language model...")
    try:
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            for f in sorted(folder.rglob("*")):
                if f.is_file():
                    z.write(f, folder.name + "/" + f.relative_to(folder).as_posix())
    except OSError as exc:
        raise RuntimeError("The model file could not be saved: %s" % exc)
    log("Saved: %s" % path)


# ---------------------------------------------------------------------------
# Shared by the DXF and the LibreDWG JSON editors
# ---------------------------------------------------------------------------
def text_size(s):
    return sum(1.0 if ord(c) > 0x2e7f and not 0xff61 <= ord(c) <= 0xff9f else 0.55
               for c in re.sub(r"%%[a-zA-Z]", "", s))


def width_scale(old, new):
    """Factor that keeps English text about as wide as the Japanese was (min 0.6)."""
    a, b = text_size(decode_escapes(old)), text_size(new)
    return max(0.6, a / b) if b > a else 1.0


class Session:
    """Collects results for one drawing."""

    def __init__(self, translator, fit_width=True, log=print, progress=None, cancel=None, convert_ra=False):
        self.convert_ra = convert_ra
        self.ra_done = self.ra_skipped = 0          # converted now / already brown
        self.ra_unknown = []                        # numbers that are not in RA_VALUES
        self.ra_final = collections.Counter()       # every value that the symbols must show afterwards
        self.ra_live = self.ra_backed = 0           # symbols that AutoCAD Mechanical draws by itself
        self.translator, self.fit_width, self.log = translator, fit_width, log
        self.progress = progress or (lambda fraction: None)
        self.cancel = cancel or threading.Event()
        self.rows, self.notes = [], []
        self.machine_rows = set()       # row numbers whose English came from the language model

    def tick(self, fraction):
        if self.cancel.is_set():
            raise Cancelled()
        self.progress(min(1.0, fraction))

    def text(self, raw, mtext, kind, where, handle, record=True):
        res = self.translator.translate(raw, mtext)
        if res is None:
            return None
        new, status = res
        if kind == "MTEXT" and self.fit_width and not re.search(r"\\W", new):
            # Compare the longest lines, so the text wraps about where it did before.
            lines = lambda t: max((re.sub(r"\\[A-Za-z][^;\\]*;|[{}]|\\[LlOoKk]", "", x)
                                   for x in decode_escapes(t).split("\\P")), key=text_size)
            old_size, new_size = text_size(lines(raw)), text_size(lines(new))
            need = min(1.0, old_size / new_size) if new_size else 1.0
            scale = max(0.7, need)
            if scale < 0.95:
                new = "\\W%.2f;" % scale + new
            # A long note would wrap into extra lines and run into the title block: make it a little smaller too.
            if need < 0.8 and len(raw.split("\\P")) >= 3:
                new = "\\H%.2fx;" % min(1.0, max(0.75, 0.85 * need / scale)) + new
        if record:
            if getattr(self.translator, "used_machine", False):
                self.machine_rows.add(len(self.rows))
            self.rows.append((where, kind, handle, decode_escapes(raw), new, status))
        return new


    def ra_notes(self):
        """Add the result of the Ra conversion to the notes."""
        if not self.convert_ra:
            return
        self.notes.append("Ra values converted: %d." % self.ra_done)
        if self.ra_skipped:
            self.notes.append("%d Ra value(s) were already converted (brown) and were not changed again." % self.ra_skipped)
        if self.ra_unknown:
            self.notes.append("WARNING: %d surface symbol value(s) need checking: %s. They are marked CHECK in the report."
                              % (len(self.ra_unknown), ", ".join(sorted(set(self.ra_unknown)))))
        if self.ra_live:
            self.notes.append("WARNING: %d surface symbol(s) could not be rewritten (live AutoCAD Mechanical objects). Their Ra values were NOT "
                              "converted. Change them by hand." % self.ra_live)
        if self.ra_backed:
            self.notes.append("WARNING: %d surface symbol(s) still hold their original data. AutoCAD Mechanical may show the "
                              "old Ra values again. Check them in the output." % self.ra_backed)


# ---------------------------------------------------------------------------
# Custom objects, such as AutoCAD Mechanical leader notes (AMDTNOTE). Their text sits
# in a binary picture ("proxy graphics") made of chunks: size, type, data.
# ---------------------------------------------------------------------------
def ra_number(text):
    """'12.5' or '12,5' -> 12.5; None when text is not just a number."""
    t = normalize(text).strip().replace(",", ".")
    return float(t) if re.fullmatch(r"\d+(?:\.\d+)?", t) else None


def ra_chunks(typ, chunk, color, several, session, where, handle):
    """Convert one text of a surface symbol. -> replacement chunks, or None to leave it."""
    wide, start = typ in (36, 38), 72 if typ in (11, 38) else 96
    d = chunk[8:]
    text, stop = _chunk_text(d, wide, start)
    value = ra_number(text) if text else None
    if value is None:
        if re.search(r"\d", normalize(text)):          # e.g. Ra 12.5 or 25S: a person must decide
            session.ra_unknown.append(text)
            session.rows.append((where, RA_KIND, handle, text, text, "CHECK: Ra value not converted"))
        return None
    brown = bytes((RA_COLOR[2], RA_COLOR[1], RA_COLOR[0], 0xC2))
    if color[8:] == brown:
        session.ra_skipped += 1
        session.ra_final[value] += 1
        return None
    new = next((b for a, b in RA_VALUES.items() if float(a) == value), None)
    if new is None:
        session.ra_unknown.append(text)
        session.ra_final[value] += 1
        session.rows.append((where, RA_KIND, handle, text, text, "CHECK: value is not in the Ra table"))
        return None
    if several:             # e.g. an upper and a lower limit, or a sampling length
        session.ra_unknown.append(text)
    session.ra_done += 1
    session.ra_final[float(new)] += 1
    session.rows.append((where, RA_KIND, handle, text, new,
                         "CHECK: symbol has more than one number" if several else "ok"))
    data = new.encode("utf-16-le") + b"\0\0" if wide else new.encode("ascii") + b"\0"
    data += b"\0" * (-len(data) % 4)
    rest = bytearray(d[start + (stop - start + 3) // 4 * 4:])
    if typ in (11, 38) and len(rest) >= 4 and struct.unpack_from("<i", rest)[0] >= 0:
        struct.pack_into("<i", rest, 0, len(new))
    body = d[:start] + data + bytes(rest)
    # Brown for the number only, then back to the colour that was in use.
    return struct.pack("<ii", 12, 22) + brown + struct.pack("<ii", len(body) + 8, typ) + body + color


def _chunk_text(d, wide, start):
    """-> (text, end offset including the terminator)"""
    end = start
    if wide:
        while end + 2 <= len(d) and d[end:end + 2] != b"\0\0":
            end += 2
        return d[start:end].decode("utf-16-le", "replace"), end + 2
    end = d.find(b"\0", start)
    return (d[start:end].decode("cp932", "replace"), end + 1) if end >= 0 else ("", len(d))


def graphics_texts(blob):
    """All texts in a picture."""
    out, pos = [], 8
    while pos + 8 <= len(blob):
        size, typ = struct.unpack_from("<ii", blob, pos)
        if size < 8 or pos + size > len(blob):
            break
        if typ in (10, 11, 36, 38):
            out.append(_chunk_text(blob[pos + 8:pos + size], typ in (36, 38), 72 if typ in (11, 38) else 96)[0])
        pos += size
    return out


def graphics_numbers(blob):
    """Numbers shown by the picture of a surface symbol."""
    return [n for n in map(ra_number, graphics_texts(blob)) if n is not None]


def patch_graphics(blob, session, kind, where, handle, record=True, surface=False):
    """-> new bytes, or None when blob is not proxy graphics or nothing in it has to change.
    surface: blob is a surface roughness symbol whose Ra values must be converted."""
    if len(blob) < 16 or struct.unpack_from("<i", blob)[0] != len(blob):
        return None
    out, pos, changed = [blob[4:8]], 8, False
    color = struct.pack("<iiI", 12, 22, 0xC0000000)         # last colour chunk; at first ByLayer
    several = surface and len(graphics_numbers(blob)) > 1
    while pos < len(blob):
        if pos + 8 > len(blob):
            return None
        size, typ = struct.unpack_from("<ii", blob, pos)
        if size < 8 or size % 4 or pos + size > len(blob):
            return None
        chunk = blob[pos:pos + size]
        if typ in (10, 11, 36, 38):             # text, text with font, and their Unicode versions
            new = ra_chunks(typ, chunk, color, several, session, where, handle) if surface else None
            if new is not None:
                chunk, changed = new, True
            else:
                new = _patch_text_chunk(chunk[8:], typ, session, kind, where, handle, record)
                if new is not None:
                    chunk, changed = struct.pack("<ii", len(new) + 8, typ) + new, True
        elif typ in (14, 22):
            color = chunk
        out.append(chunk)
        pos += size
    if not changed:
        return None
    body = b"".join(out)
    return struct.pack("<i", len(body) + 4) + body


def _patch_text_chunk(d, typ, session, kind, where, handle, record):
    wide, with_font = typ in (36, 38), typ in (11, 38)
    start = 72 if with_font else 96             # 3 points, then height/width/oblique if no font
    end = start
    if wide:
        while end + 2 <= len(d) and d[end:end + 2] != b"\0\0":
            end += 2
        text, stop = d[start:end].decode("utf-16-le", "replace"), end + 2
    else:
        end = d.find(b"\0", start)
        if end < 0:
            return None
        raw = d[start:end]
        try:
            text = raw.decode("cp932")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        stop = end + 1
    rest = d[start + (stop - start + 3) // 4 * 4:]
    new = session.text(text, False, kind, where, handle, record)
    if new is None or with_font and len(rest) < 40:
        return None
    coded = new if wide else to_ascii_escapes(new)
    data = coded.encode("utf-16-le") + b"\0\0" if wide else coded.encode("ascii") + b"\0"
    data += b"\0" * (-len(data) % 4)
    scale = width_scale(text, new) if session.fit_width else 1.0
    head = bytearray(d[:start])
    if with_font:                               # length, raw flag, height, width factor, ...
        rest = bytearray(rest)
        if struct.unpack_from("<i", rest)[0] >= 0:
            struct.pack_into("<i", rest, 0, len(coded))
        where_width, buf = 16, rest
    else:
        where_width, buf = 80, head
    struct.pack_into("<d", buf, where_width, struct.unpack_from("<d", buf, where_width)[0] * scale)
    return bytes(head) + data + bytes(rest)


# ---------------------------------------------------------------------------
# DXF editor: changes text values only, all other lines stay byte-identical
# ---------------------------------------------------------------------------
PLAIN_TYPES = {"TEXT", "ATTRIB", "ATTDEF"}
DIM_TYPES = {"DIMENSION", "ARC_DIMENSION", "LARGE_RADIAL_DIMENSION", "TOLERANCE"}
LEADER_TYPES = {"MULTILEADER", "MLEADER"}
TABLE_TYPES = {"ACAD_TABLE", "TABLECONTENT"}
DXF_TEXT_TYPES = PLAIN_TYPES | DIM_TYPES | LEADER_TYPES | TABLE_TYPES | {"MTEXT"}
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

    def entity(start, end, typ, where, section):
        handle, layout, layer, block_flags = "", where, "", 0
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
                raw = "".join(value(j) for j in group)
                new = session.text(raw, mtext, typ, layout, handle)
                pos += 1
                if new is None:
                    continue
                more = codes[group[0]] if len(group) > 1 else (chunked[last] or (last,))[-1]
                if typ in PLAIN_TYPES and not mtext or not chunked[last]:
                    replace[i] = [(last, new)]
                else:
                    emit(group, more, last, new)
                if session.fit_width and typ in PLAIN_TYPES and not mtext and last == b"1":
                    fit(region, i, width_scale(raw, new))

    def find_ra_class():
        """Class number of surface symbols, as a set. Classes are numbered from 500 in file order, but some programs
        leave classes out, so the number is accepted only if as many objects use it as the class says it has."""
        number, wanted, instances = 499, None, 0
        used, i = collections.Counter(), 0
        words = set()                               # class numbers of objects that show more than plain numbers
        while i < n:
            if codes[i] != b"0":
                i += 1
                continue
            typ, j = value(i).strip(), i + 1
            while j < n and codes[j] != b"0":
                j += 1
            if typ == "CLASS":
                number += 1
                tags = {codes[k]: value(k).strip() for k in range(i + 1, j)}
                if tags.get(b"1", "").upper() == RA_CLASS:
                    wanted, instances = number, int(tags.get(b"91") or 0)
            elif typ == "ACAD_PROXY_ENTITY":
                ids = {value(k).strip() for k in range(i + 1, j) if codes[k] in (b"90", b"91")} - {"0", "498"}
                used.update(ids)
                k = next((k for k in range(i + 1, j) if codes[k] in (b"92", b"160")), j)
                end = k + 1
                while end < j and codes[end] == b"310":
                    end += 1
                try:
                    blob = bytes.fromhex("".join(value(x).strip() for x in range(k + 1, end)))
                except ValueError:
                    blob = b""
                if any(re.search(r"[^\W\d_]", text) for text in graphics_texts(blob)):
                    words |= ids
            i = j
        if wanted is None or not used:
            return set()
        if used[str(wanted)] == instances > 0:
            return {str(wanted)}
        close = [c for c, k in used.items() if k == instances and c.isdigit() and wanted < int(c) <= wanted + 20]
        if len(close) == 1:
            return set(close)
        if not instances and used[str(wanted)] and str(wanted) not in words:     # AutoCAD 2000 DXF has no counts
            return {str(wanted)}
        if instances or used[str(wanted)]:
            session.ra_live += instances or used[str(wanted)]            # not sure which objects they are: convert none, and say so
        return set()

    def graphics(start, end, typ, where):
        """Edit binary pictures: a size tag (92 or 160) followed by 310 tags."""
        handle, layout, i = "", where, start + 1
        surface = False
        if session.convert_ra:
            if typ == RA_CLASS:                 # a live Mechanical object draws itself from its own data
                session.ra_live += 1
                return
            if typ == "ACAD_PROXY_ENTITY":
                ids = {value(j).strip() for j in range(start + 1, end) if codes[j] in (b"90", b"91")}
                surface = bool(ids & ra_ids)
        done = session.ra_done
        while i < end:
            c = codes[i]
            if c == b"5" and not handle:
                handle = value(i)
            elif c == b"410":
                layout = value(i)
            if c in (b"92", b"160") and i + 1 < end and codes[i + 1] == b"310":
                j = i + 1
                while j < end and codes[j] == b"310":
                    j += 1
                try:
                    blob = bytes.fromhex("".join(value(k).strip() for k in range(i + 1, j)))
                except ValueError:
                    blob = b""
                new = patch_graphics(blob, session, typ, layout, handle, typ not in DXF_TEXT_TYPES, surface)
                if new:
                    replace[i] = [(c, str(len(new)))]
                    for k in range(i + 1, j):
                        replace[k] = []
                    replace[i + 1] = [(b"310", new[k:k + 127].hex().upper()) for k in range(0, len(new), 127)]
                i = j
            else:
                i += 1
        if session.ra_done > done and any(codes[j] == b"93" and value(j).strip() not in ("", "0")
                                          for j in range(start + 1, end)):
            session.ra_backed += 1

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
    ra_ids = find_ra_class() if session.convert_ra else set()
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
                    name = decode_escapes(tags.get(b"2", ""))
                    where = {"*MODEL_SPACE": "Model", "*PAPER_SPACE": "Layout"}.get(name.upper(), "Block " + name)
                    try:
                        if int(tags.get(b"70", "0")) & 4:
                            xrefs.append(tags.get(b"1") or name)
                    except ValueError:
                        pass
            if typ in DXF_TEXT_TYPES and section in ("BLOCKS", "ENTITIES", "OBJECTS"):
                entity(start, i, typ, where, section)
            if section in ("BLOCKS", "ENTITIES"):
                graphics(start, i, typ, where)
        if i < n:
            start, typ = i, value(i).strip()
    if typ != "EOF":
        raise RuntimeError("The DXF file is incomplete or damaged (no EOF marker).")

    if xrefs:
        names = dict.fromkeys(re.split(r"[\\/]", x)[-1] for x in xrefs)
        session.notes.append("External references (translate these files separately): " + ", ".join(names))
    for t, label in (("OLE2FRAME", "OLE objects"), ("IMAGE", "images")):
        if counts[t]:
            session.notes.append("%d %s in the drawing; any text inside them is not translated." % (counts[t], label))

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


# ---------------------------------------------------------------------------
# DWG through LibreDWG (DWG -> JSON -> edit -> DWG). LibreDWG's own DXF -> DWG
# conversion silently loses entities on larger drawings, so it is not used.
# ---------------------------------------------------------------------------
JSON_TYPE = re.compile(rb'^\s*"(entity|object)": "([^"]*)"')
JSON_TEXT = re.compile(rb'^(\s*)"([\w.]+)": "(.*)"(,?)\s*$', re.S)
JSON_NUM = re.compile(rb'^(\s*)"(dataflags|width_factor|horiz_alignment)": ([-\d.eE+]+)(,?)\s*$')
JSON_POINT = re.compile(rb'^(\s*)"(ins_pt|alignment_pt)": (\[[^\]]*\]) ?,\s*$')
JSON_FIELDS = {
    "TEXT": {"text_value"}, "ATTRIB": {"text_value"}, "ATTDEF": {"default_value", "prompt"},
    "MTEXT": {"text"}, "TOLERANCE": {"text_value"}, "TABLE": {"text_value", "value_string", "data_string"},
    "TABLECONTENT": {"text_value", "value_string", "data_string"},
    "MULTILEADER": {"default_text", "text", "text_value", "text_string"},
}


def json_counts(path):
    c = collections.Counter()
    with open(path, "rb") as fp:
        for ln in fp:
            m = JSON_TYPE.match(ln)
            if m and m.group(1) == b"entity":
                c[m.group(2).decode("ascii", "replace")] += 1
    return c


def json_surface_symbols(lines):
    """-> (line numbers where a surface symbol starts, how many of them LibreDWG cannot rewrite)"""
    ids, number, found, unknown = set(), None, set(), 0
    start, kind = None, b""
    for i, ln in enumerate(lines):
        m = JSON_TYPE.match(ln)
        if m:
            start, kind = i, m.group(2)
        elif start is None:                     # still in the CLASSES section
            m = re.match(rb'\s*"number": (\d+)', ln)
            if m:
                number = m.group(1)
            elif number and b'"dxfname": "%s"' % RA_CLASS.encode() in ln:
                ids.add(number)
        elif ids:
            m = re.match(rb'\s*"(proxy_id|class_id|type)": (\d+)', ln)
            if m and m.group(2) in ids and start not in found:
                found.add(start)
                unknown += kind != b"PROXY_ENTITY"
    return found, unknown


def json_ra_values(path):
    """Numbers shown by all surface symbols in a LibreDWG JSON file."""
    with open(path, "rb") as fp:
        lines = fp.readlines()
    found, _ = json_surface_symbols(lines)
    shown, active = collections.Counter(), False
    for i, ln in enumerate(lines):
        m = JSON_TYPE.match(ln)
        if m:
            active = i in found and m.group(2) == b"PROXY_ENTITY"
        elif active and ln.lstrip().startswith(b'"preview": "'):
            shown.update(graphics_numbers(bytes.fromhex(ln.split(b'"')[3].decode("ascii"))))
    return shown


def translate_json(src, dst, session):
    """Edit the text fields of a LibreDWG JSON file line by line."""
    with open(src, "rb") as fp:
        lines = fp.readlines()
    symbols = set()
    if session.convert_ra:
        symbols, session.ra_live = json_surface_symbols(lines)
    surface = False
    typ, handle, info = "", "", {}
    size_line = None                            # "preview_size" line of the current object
    grown = None                                # new size, for the "proxy_data_size" line
    step = max(1, len(lines) // 200)
    place = ""                                  # where the current object is, for the report
    blocks, current = {}, None                  # handle -> block name
    for ln in lines:
        m = JSON_TYPE.match(ln)
        if m:
            current = "" if m.group(2) == b"BLOCK_HEADER" else None
        elif current == "" and b'"handle": [' in ln:
            current = int(re.findall(rb"\d+", ln)[-1])
        elif current and ln.lstrip().startswith(b'"name": "'):
            m = JSON_TEXT.match(ln)
            if m:
                blocks[current] = decode_escapes(json.loads('"' + m.group(3).decode("utf-8", "replace") + '"', strict=False))
            current = None

    def loads(raw):
        return json.loads('"' + raw.decode("utf-8", "replace") + '"', strict=False)

    def dumps(s):
        return json.dumps(to_ascii_escapes(s))[1:-1].encode("ascii")

    def finish():
        # LibreDWG leaves out default values, then writes them as 0 for R2000 input. State them.
        if "ins_pt" in info:
            i, point, indent = info["ins_pt"]
            if "aligned" not in info:
                lines[i] += indent + b'"alignment_pt": ' + point + b",\n"
            if "width" not in info and info.get("scale", 1.0) >= 0.99 or not session.fit_width and "width" not in info:
                lines[i] += indent + b'"width_factor": 1.0,\n'
        # Squeeze width: flag 0x10 in dataflags means "width factor not stored".
        scale = info.get("scale", 1.0)
        if not session.fit_width or scale >= 0.99 or "dataflags" not in info or info.get("horiz") in (3, 5):
            return
        i, flags, indent = info["dataflags"]
        factor = info.get("width", (None, 1.0))
        text = b'"width_factor": %.4f,\n' % (factor[1] * scale)
        if factor[0] is not None:
            lines[factor[0]] = indent + text
        else:
            lines[i] = indent + b'"dataflags": %d,\n' % (flags & ~0x10) + indent + text

    for i, ln in enumerate(lines):
        if i % step == 0:
            session.tick(i / len(lines))
        if b"nan" in ln and b'"linespace_factor"' in ln:        # damaged value in the source drawing
            lines[i] = ln = re.sub(rb"-?nan", b"1.0", ln)
        m = JSON_TYPE.match(ln)
        if m:
            finish()
            typ, handle, info = m.group(2).decode("ascii", "replace"), "", {}
            size_line = grown = None
            surface = i in symbols and typ == "PROXY_ENTITY"
            place = "Title block / attribute" if typ == "ATTRIB" else ""
            continue
        if typ != "ATTRIB":
            if b'"ownerhandle": [' in ln:
                name = blocks.get(int(re.findall(rb"\d+", ln)[-1]), "")
                place = {"*MODEL_SPACE": "Model", "*PAPER_SPACE": "Layout"}.get(name.upper(), "Block " + name if name else "")
            elif b'"entmode": 2' in ln:
                place = "Model"
            elif b'"entmode": 1' in ln:
                place = "Layout"
        if not handle and b'"handle": [' in ln:
            handle = "%X" % int(re.findall(rb"\d+", ln)[-1])
        if typ in PLAIN_TYPES:
            m = JSON_POINT.match(ln)
            if m and m.group(2) == b"ins_pt":
                info["ins_pt"] = (i, m.group(3), m.group(1))
            elif m:
                info["aligned"] = True
            m = JSON_NUM.match(ln)
            if m:
                name, num = m.group(2), float(m.group(3))
                if name == b"dataflags":
                    info["dataflags"] = (i, int(num), m.group(1))
                elif name == b"width_factor":
                    info["width"] = (i, num)
                else:
                    info["horiz"] = int(num)
                continue
        m = JSON_TEXT.match(ln)
        if b'"preview_size":' in ln:
            size_line = i
        elif grown and b'"proxy_data_size":' in ln:
            lines[i] = re.sub(rb"\d+", b"%d" % grown, ln)
        elif m and m.group(2) == b"preview" and size_line is not None:
            try:
                blob = bytes.fromhex(m.group(3).decode("ascii", "replace"))
            except ValueError:
                blob = b""
            new = patch_graphics(blob, session, typ, place or "Arrow note / custom object", handle,
                                 typ not in DXF_TEXT_TYPES, surface)
            if new:
                grown = len(new)
                lines[size_line] = re.sub(rb"\d+", b"%d" % grown, lines[size_line])
                lines[i] = m.group(1) + b'"preview": "' + new.hex().upper().encode() + b'"' + m.group(4) + b"\n"
            continue
        if not m or not (b"\\" in m.group(3) or not m.group(3).isascii()):
            continue
        field = m.group(2).decode().split(".")[-1]
        old = loads(m.group(3))
        new = None
        wanted = JSON_FIELDS.get(typ, ())
        if field in wanted or (field == "user_text" and "DIMENSION" in typ):
            new = session.text(old, typ not in PLAIN_TYPES, typ, place, handle)
            if new is not None and field in ("text_value", "default_value"):
                info["scale"] = width_scale(old, new)
        if new is None:
            if m.group(3).isascii():
                continue
            new = old                               # e.g. layer names: keep, but escape
        lines[i] = m.group(1) + b'"' + m.group(2) + b'": "' + dumps(new) + b'"' + m.group(4) + b"\n"
    finish()
    with open(dst, "wb") as fp:
        fp.writelines(lines)


def empty_xrecords(path, wanted):
    """Remove the data of one XRECORD (by handle), or of all when wanted is None. -> handles"""
    with open(path, "rb") as fp:
        lines = fp.readlines()
    out, done, active, handle, skipping = [], [], False, "", False
    for ln in lines:
        m = JSON_TYPE.match(ln)
        if m:
            active, handle = m.group(2) == b"XRECORD", ""
        if active and not handle and b'"handle": [' in ln:
            handle = "%X" % int(re.findall(rb"\d+", ln)[-1])
        if active and handle and (wanted is None or handle == wanted):
            if b'"xdata_size":' in ln:
                ln = re.sub(rb"\d+", b"0", ln)
            elif re.match(rb'^ {6}"xdata": \[\s*$', ln):
                skipping = True
                done.append(handle)
                out.append(b'      "xdata": [\n')
                continue
        if skipping:
            if not re.match(rb"^ {6}\]", ln):
                continue
            skipping = False
        out.append(ln)
    with open(path, "wb") as fp:
        fp.writelines(out)
    return done


USE_DXF = "Open the original in a CAD program, save it as DXF, and translate the DXF instead."


class Stuck(RuntimeError):
    pass


class UseLibreDwg(RuntimeError):
    """The CAD program could bring the old Ra values back, so LibreDWG must convert this drawing."""


class NoTranslation:
    def translate(self, raw, mtext):
        return None


class LibreDwg:
    name = "LibreDWG"

    def __init__(self, folder):
        self.folder = Path(folder)
        self.cancel = threading.Event()

    @staticmethod
    def find(extra=None):
        exe = "dwgread.exe" if os.name == "nt" else "dwgread"
        folders = [extra, APP_DIR / "libredwg", Path(__file__).resolve().parent / "libredwg"]
        folders += [Path(p) for p in os.environ.get("PATH", "").split(os.pathsep) if p]
        for f in folders:
            if f and (Path(f) / exe).is_file():
                return LibreDwg(f)
        return None

    def run(self, tool, args, cwd, output, limit=1800, quiet=0):
        """Run with plain relative names, so Japanese folder names are no problem."""
        exe = self.folder / (tool + (".exe" if os.name == "nt" else ""))
        with open(Path(cwd) / "stderr.txt", "w+b") as err:
            p = subprocess.Popen([str(exe), *args], cwd=str(cwd), stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=err, creationflags=NO_WINDOW)
            end = time.time() + limit
            size, changed = -1, time.time()
            while p.poll() is None:
                if quiet:                               # stuck = the detailed log has stopped growing
                    now = os.path.getsize(err.name)
                    if now != size:
                        size, changed = now, time.time()
                    elif time.time() - changed > quiet:
                        end = 0
                if self.cancel.is_set() or time.time() > end:
                    p.kill()
                    p.wait()
                    if self.cancel.is_set():
                        raise Cancelled()
                    raise Stuck("LibreDWG got stuck on this drawing. " + USE_DXF)
                time.sleep(0.05)
            err.seek(0)
            messages = err.read().decode("utf-8", "replace")
        out = Path(cwd) / output
        if not out.is_file() or out.stat().st_size == 0:
            raise RuntimeError("LibreDWG could not convert this drawing (%s, exit code %s).\n%s"
                               % (tool, p.returncode, messages[-600:]))
        return out

    def write_dwg(self, tmp, session):
        """out.json -> out.dwg. LibreDWG 0.14 can loop forever on some XRECORDs (hidden program data).
        Then find the record in the detailed log, empty it and try again. -> handles of emptied records"""
        args = ["-y", "--as", "r2000", "-o", "out.dwg", "out.json"]
        path = tmp / "out.json"
        try:
            self.run("dwgwrite", args, tmp, "out.dwg", limit=20 + 4 * path.stat().st_size / 1e6)
            return []
        except Stuck:
            session.log("  LibreDWG got stuck. Looking for the record that blocks it...")
        emptied = []
        for attempt in range(8):
            try:
                self.run("dwgwrite", ["-v3"] + args, tmp, "out.dwg", quiet=10)
                return emptied
            except Stuck:
                with open(tmp / "stderr.txt", "rb") as fp:
                    fp.seek(max(0, os.path.getsize(fp.name) - 500000))
                    found = re.findall(rb"Encode object (\w+).*?handle: \d+\.\d+\.([0-9A-F]+)", fp.read(), re.S)
                if not found or found[-1][0] != b"XRECORD":
                    raise
                handle = found[-1][1].decode()
                if handle in emptied:
                    raise
                # After several single records, empty all of them rather than searching for hours.
                emptied += empty_xrecords(path, None if attempt >= 5 else handle)
                session.log("  Emptied hidden record %s, trying again..." % handle)
        raise Stuck("LibreDWG got stuck on this drawing. " + USE_DXF)

    def process(self, src, out_dxf, out_dwg, session):
        """-> list of files written. Without output names it only collects the texts."""
        written = []
        self.cancel = session.cancel
        with tempfile.TemporaryDirectory(prefix="jpdwg_") as tmp:
            tmp = Path(tmp)
            (tmp / "in.dwg").write_bytes(Path(src).read_bytes())
            session.log("  Reading DWG with LibreDWG...")
            self.run("dwgread", ["-O", "JSON", "-o", "in.json", "in.dwg"], tmp, "in.json")
            before = json_counts(tmp / "in.json")
            session.log("  Read %d entities. Translating..." % sum(before.values()))
            if before["UNKNOWN_ENT"]:
                session.notes.append("WARNING: LibreDWG cannot read %d special object(s) in this drawing. They are "
                                     "missing from the output, or replaced by a point. Compare with the original."
                                     % before["UNKNOWN_ENT"])

            if before["PROXY_ENTITY"]:
                session.notes.append("WARNING: %d custom object(s), e.g. AutoCAD Mechanical notes, look the same but can "
                                     "no longer be edited as Mechanical objects. Keep the original drawing."
                                     % before["PROXY_ENTITY"])

            translate_json(tmp / "in.json", tmp / "out.json", session)
            if session.convert_ra:
                session.log("  Ra values: %d converted." % session.ra_done)
            if not out_dxf and not out_dwg:
                return written

            session.log("  Writing DWG (AutoCAD 2000 format)...")
            emptied = self.write_dwg(tmp, session)
            if emptied:
                session.notes.append("WARNING: %d hidden data record(s) that LibreDWG cannot write were emptied (handles %s). "
                                     "They hold hidden program data, not geometry or text."
                                     % (len(emptied), ", ".join(emptied[:10]) + (" ..." if len(emptied) > 10 else "")))
            session.tick(1)
            self.run("dwgread", ["-O", "JSON", "-o", "check.json", "out.dwg"], tmp, "check.json")
            after = json_counts(tmp / "check.json")
            lost = {k: v - after[k] for k, v in before.items() if after[k] < v and k != "UNKNOWN_ENT"}
            if lost:
                raise RuntimeError("Nothing saved: LibreDWG lost " + describe(lost) + " while writing. " + USE_DXF)
            if session.convert_ra and json_ra_values(tmp / "check.json") != session.ra_final:
                raise RuntimeError("Nothing saved: the Ra values in the new DWG are not the expected ones.")
            session.log("  Checked: all %d readable entities are present in the new DWG."
                        % (sum(before.values()) - before["UNKNOWN_ENT"]))
            if out_dwg:
                move(tmp / "out.dwg", out_dwg)
                written.append(out_dwg)

            # The DXF is made from the new DWG. Exporting the original directly damages Japanese
            # text and layer names in AutoCAD 2004-2006 files (LibreDWG 0.14 bug).
            self.run("dwg2dxf", ["-y", "-o", "out.dxf", "out.dwg"], tmp, "out.dxf")
            look = Session(NoTranslation(), log=session.log, cancel=session.cancel)
            found = translate_dxf(tmp / "out.dxf", tmp / "copy.dxf", look)     # only counts and finds XREFs
            session.notes += look.notes
            if out_dxf:
                lost = {k: before[k] - found[k] for k in
                        ("TEXT", "MTEXT", "ATTRIB", "ATTDEF", "LINE", "ARC", "CIRCLE", "LWPOLYLINE", "INSERT", "HATCH",
                         "SPLINE", "ELLIPSE") if before[k] > found[k]}
                if lost:
                    session.notes.append("WARNING: the DXF is missing " + describe(lost) + ". Prefer the DWG output.")
                move(tmp / "out.dxf", out_dxf)
                written.append(out_dxf)
        return written


def describe(lost):
    return ", ".join("%d %s" % (v, k) for k, v in lost.items())


def move(src, dst):
    try:
        Path(dst).write_bytes(Path(src).read_bytes())
    except PermissionError:
        raise RuntimeError("Cannot write %s. Is it open in AutoCAD? Close it and try again." % dst)


def install_libredwg(log):
    if os.name != "nt":
        raise RuntimeError("Automatic install is for Windows. Install LibreDWG with your package manager.")
    log("Downloading LibreDWG 0.14 from github.com/LibreDWG ...")
    with urllib.request.urlopen(LIBREDWG_URL, timeout=60) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != LIBREDWG_SHA256:
        raise RuntimeError("The download is damaged or was changed (checksum mismatch). Nothing was installed.")
    folder = APP_DIR / "libredwg"
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "download.zip"
    tmp.write_bytes(data)
    with zipfile.ZipFile(tmp) as z:
        for name in z.namelist():
            if "/" not in name.strip("/") and name.lower().endswith((".exe", ".dll")) or name.upper().startswith("COPYING"):
                (folder / Path(name).name).write_bytes(z.read(name))
    tmp.unlink()
    log("LibreDWG installed in %s" % folder)


# ---------------------------------------------------------------------------
# DWG through an installed CAD program (Windows COM automation)
# ---------------------------------------------------------------------------
class CadProgram:
    PROGRAMS = [("AutoCAD.Application", "AutoCAD"), ("BricscadApp.AcadApplication", "BricsCAD"),
                ("ZWCAD.Application", "ZWCAD"), ("GStarCAD.Application", "GstarCAD")]
    # (label, DWG type, DXF type) from the AcSaveAsType enumeration
    FORMATS = [("2018", 64, 65), ("2013", 60, 61), ("2010", 48, 49)]

    def __init__(self, progid, name):
        self.progid, self.name, self.app = progid, name, None
        self.fallback = None        # LibreDwg to use if automation fails
        self.libredwg = None        # LibreDwg to use for drawings with Ra values to convert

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
                time.sleep(0.5)

    def start(self, log):
        if self.app is not None:
            return
        try:
            import pythoncom
            import win32com.client
        except ImportError:
            raise RuntimeError("pywin32 is needed to use %s. Click 'Install Python packages'." % self.name)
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

    def convert(self, src, dst, to_dxf):
        doc = self.call(lambda: self.app.Documents.Open(str(src), True))
        try:
            error = None
            for label, dwg, dxf in self.FORMATS:
                try:
                    self.call(lambda: doc.SaveAs(str(dst), dxf if to_dxf else dwg))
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

    def process(self, src, out_dxf, out_dwg, session):
        self.start(session.log)
        written = []
        with tempfile.TemporaryDirectory(prefix="jpdwg_", ignore_cleanup_errors=True) as tmp:
            tmp = Path(tmp)
            dxf_in = Path(src)
            if dxf_in.suffix.lower() == ".dwg":
                (tmp / "in.dwg").write_bytes(dxf_in.read_bytes())
                session.log("  Reading DWG with %s..." % self.name)
                dxf_in = tmp / "in.dxf"
                self.convert(tmp / "in.dwg", dxf_in, True)
            translate_dxf(dxf_in, tmp / "out.dxf", session)
            if (session.convert_ra and self.libredwg and Path(src).suffix.lower() == ".dwg"
                    and (session.ra_done or session.ra_live)):
                raise UseLibreDwg()
            if out_dxf:
                move(tmp / "out.dxf", out_dxf)
                written.append(out_dxf)
            if out_dwg:
                session.log("  Writing DWG with %s..." % self.name)
                label = self.convert(tmp / "out.dxf", tmp / "out.dwg", False)
                session.log("  Saved as AutoCAD %s DWG." % label)
                move(tmp / "out.dwg", out_dwg)
                written.append(out_dwg)
        return written


# ---------------------------------------------------------------------------
# Job control, shared by the GUI and the command line
# ---------------------------------------------------------------------------
def pick_engine(choice, libredwg_folder=None):
    """choice: 'auto', 'cad' or 'libredwg'"""
    cad = CadProgram.find() if choice in ("auto", "cad") else None
    if cad and choice == "auto":
        try:
            import win32com.client  # noqa: F401
        except ImportError:
            if LibreDwg.find(libredwg_folder):
                cad = None
    if cad:
        cad.libredwg = LibreDwg.find(libredwg_folder)
        if choice == "auto":
            cad.fallback = cad.libredwg
    if cad or choice == "cad":
        return cad
    return LibreDwg.find(libredwg_folder)


def translate_files(files, out_dir, translator, engine, want_dxf=True, want_dwg=True, fit_width=True,
                    log=print, progress=None, cancel=None, preview=False, convert_ra=False, totals=None):
    """-> (successful, failed, successful with warnings) lists. preview: translate but save nothing.
    totals: optional Counter that receives the number of converted Ra values."""
    out_dir = Path(out_dir)
    if preview:
        want_dxf = want_dwg = False
    else:
        out_dir.mkdir(parents=True, exist_ok=True)
    good, bad, warned, used = [], [], [], set()
    try:
        for no, src in enumerate(files):
            src = Path(src)
            log("[%d/%d] %s" % (no + 1, len(files), src.name))
            stem, k = src.stem + "_English", 2
            while stem.lower() in used:
                stem, k = "%s_English_%d" % (src.stem, k), k + 1
            used.add(stem.lower())
            report = (lambda f, no=no: progress((no + f) / len(files))) if progress else None
            new_session = lambda ra=convert_ra, report=report: Session(translator, fit_width, log, report, cancel, ra)
            session = new_session()
            try:
                session.tick(0)
                is_dwg = src.suffix.lower() == ".dwg"
                out_dxf, out_dwg = out_dir / (stem + ".dxf"), out_dir / (stem + ".dwg")
                if is_dwg:
                    if engine is None:
                        raise RuntimeError("DWG files need AutoCAD (or similar) or LibreDWG. "
                                           "Click 'Install LibreDWG', or use a DXF file.")
                    outputs = out_dxf if want_dxf else None, out_dwg if want_dwg else None
                    try:
                        written = engine.process(src, *outputs, session)
                    except Cancelled:
                        raise
                    except UseLibreDwg:
                        session, written = with_ra(engine, src, outputs, new_session, log)
                    except Exception as exc:
                        if not getattr(engine, "fallback", None):
                            raise
                        log("  %s did not work (%s). Using LibreDWG instead." % (engine.name, exc))
                        engine.stop()
                        engine = engine.fallback
                        session = new_session()
                        written = engine.process(src, *outputs, session)
                elif want_dwg and isinstance(engine, CadProgram):
                    written = engine.process(src, out_dxf if want_dxf else None, out_dwg, session)
                else:
                    with tempfile.TemporaryDirectory(prefix="jpdwg_") as tmp:
                        translate_dxf(src, Path(tmp) / "out.dxf", session)
                        if not preview:
                            move(Path(tmp) / "out.dxf", out_dxf)
                    written = [] if preview else [out_dxf]
                    if want_dwg:
                        session.notes.append("DXF input was saved as DXF only. Open it in your CAD program and "
                                             "use Save As to get a DWG.")
                session.ra_notes()
                if totals is not None:
                    totals["ra"] += session.ra_done
                check = sum(r[5] != "ok" for r in session.rows)
                log("  Translated %d texts, %d marked CHECK." % (sum(r[1] != RA_KIND for r in session.rows), check))
                if session.machine_rows:
                    log("  %d of them came from the language model. Check these first (last column of the report)."
                        % len(session.machine_rows))
                for note in session.notes:
                    log("  " + note)
                if not preview:
                    rep = out_dir / (stem + "_report.csv")
                    if write_report(rep, src, session):
                        written = written + [rep]
                for w in written:
                    log("  Saved: %s" % w)
                good.append(src)
                if any(note.startswith("WARNING") for note in session.notes):
                    warned.append(src)
            except Cancelled:
                raise
            except Exception as exc:
                if isinstance(exc, FileNotFoundError) and not src.exists():
                    exc = RuntimeError("The file was moved, renamed or deleted.")
                log("  FAILED: %s" % exc)
                if not isinstance(exc, RuntimeError):
                    log(traceback.format_exc())
                bad.append(src)
    finally:
        if isinstance(engine, CadProgram):
            engine.stop()
    return good, bad, warned


def with_ra(cad, src, outputs, new_session, log):
    """Convert one drawing with LibreDWG because of its Ra values. -> (session, files written)"""
    log("  This drawing has Ra values to convert. Using LibreDWG for it, so that they stay converted.")
    session = new_session()
    try:
        written = cad.libredwg.process(src, *outputs, session)
        if not session.ra_live:
            return session, written
        reason = "%d surface symbol(s) cannot be rewritten" % session.ra_live
    except Cancelled:
        raise
    except Exception as exc:
        reason = str(exc)
    log("  LibreDWG did not work (%s). Using %s without Ra conversion." % (reason, cad.name))
    session = new_session(False)
    written = cad.process(src, *outputs, session)
    session.notes.append("WARNING: Ra values were NOT converted in this drawing. Change them by hand.")
    return session, written


def write_report(path, src, session):
    safe = lambda s: "'" + s if s[:1] in "=+-@" else s      # stop Excel reading text as a formula
    try:
        with open(path, "w", encoding="utf-8-sig", newline="") as fp:
            w = csv.writer(fp)
            w.writerow(["Status", "Japanese", "English", "Type", "Location", "Handle", "Translated by"])
            for note in session.notes:
                w.writerow(["NOTE", note])
            for i, (where, kind, handle, old, new, status) in enumerate(session.rows):
                by = "Ra table" if kind == RA_KIND else "Language model" if i in session.machine_rows else "Standard terms"
                w.writerow([status, safe(old), safe(new), kind, where, handle, by])
        return True
    except PermissionError:
        session.log("  Could not write the report. Is %s open in Excel?" % path)


def collect(paths):
    """Drawings in paths. Folders are searched with subfolders, leaving out our own output files."""
    files = []
    for p in map(Path, paths):
        if p.is_dir():
            found = sorted(f for f in p.rglob("*") if f.is_file() and not re.search(r"_English(_\d+)?$", f.stem))
        else:
            found = [p]
        for f in found:
            if f.suffix.lower() in (".dwg", ".dxf") and f not in files:
                files.append(f)
    return files


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
def run_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox

    class App(tk.Tk):
        ENGINES = {"Automatic (recommended)": "auto", "Installed CAD program": "cad", "LibreDWG": "libredwg"}
        STYLES = ("English", "ENGLISH IN CAPITALS", "Japanese / English")

        def __init__(self):
            super().__init__()
            self.title("%s %s" % (APP_TITLE, VERSION))
            self.geometry("860x%d" % min(820, self.winfo_screenheight() - 90))     # fits small laptop screens
            self.minsize(780, 600)
            self.files, self.busy = [], False
            self.machine, self.previewing = None, False
            self.events, self.cancel = queue.Queue(), threading.Event()
            try:
                saved = json.loads(SETTINGS_FILE.read_text("utf-8"))
            except (OSError, ValueError):
                saved = {}
            engine = saved.get("engine")
            self.out_var = tk.StringVar(value=saved.get("output", ""))
            self.engine_var = tk.StringVar(value=engine if engine in self.ENGINES else next(iter(self.ENGINES)))
            self.dwg_var = tk.BooleanVar(value=saved.get("dwg", True))
            self.dxf_var = tk.BooleanVar(value=saved.get("dxf", True))
            self.fit_var = tk.BooleanVar(value=saved.get("fit", True))
            self.ra_var = tk.BooleanVar(value=False)    # never remembered: roughness must be a decision each time
            self.totals = collections.Counter()
            self.style_var = tk.StringVar(value=saved.get("style") if saved.get("style") in self.STYLES
                                          else self.STYLES[0])
            self.phrases = {}           # Japanese -> (English, status) from the last run or preview
            self.status_var = tk.StringVar(value="Ready")
            self.engine_info = tk.StringVar()
            self.build()
            self.show_engine()
            self.protocol("WM_DELETE_WINDOW", self.on_close)
            self.after(100, self.poll)

        def build(self):
            # Packed first, so the credit stays visible however small the window is.
            tk.Label(self, text=AUTHOR, font=("Segoe UI", 11, "bold"), background="#1f3a5f", foreground="white",
                     pady=5).pack(side="bottom", fill="x")
            root = ttk.Frame(self, padding=(14, 14, 14, 6))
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
            self.listbox = tk.Listbox(f, height=5, selectmode="extended", activestyle="none")
            self.listbox.grid(row=0, column=0, rowspan=3, sticky="nsew")
            sb = ttk.Scrollbar(f, command=self.listbox.yview)
            sb.grid(row=0, column=1, rowspan=3, sticky="ns")
            self.listbox.configure(yscrollcommand=sb.set)
            button(f, "Add files...", self.add_files, row=0, column=2, sticky="ew", padx=(8, 0))
            button(f, "Add folder...", self.add_folder, row=1, column=2, sticky="ew", padx=(8, 0), pady=3)
            button(f, "Remove", self.remove, row=2, column=2, sticky="ew", padx=(8, 0))

            f = box("2. Output")
            ttk.Entry(f, textvariable=self.out_var).grid(row=0, column=0, sticky="ew")
            button(f, "Browse...", self.pick_output, row=0, column=1, padx=(8, 0))
            opts = ttk.Frame(f)
            opts.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
            for text, var in (("Save DWG", self.dwg_var), ("Save DXF", self.dxf_var),
                              ("Narrow long text to fit", self.fit_var)):
                ttk.Checkbutton(opts, text=text, variable=var).pack(side="left", padx=(0, 16))
            ttk.Label(opts, text="Text style:").pack(side="left", padx=(8, 4))
            ttk.Combobox(opts, textvariable=self.style_var, values=self.STYLES, state="readonly",
                         width=23).pack(side="left")
            ttk.Checkbutton(f, variable=self.ra_var, text="Convert Ra values  (%s, shown in brown)" % ",  ".join(
                "%s to %s" % pair for pair in RA_VALUES.items())).grid(
                row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))

            f = box("3. Setup (first time only)")
            combo = ttk.Combobox(f, textvariable=self.engine_var, values=list(self.ENGINES), state="readonly", width=28)
            combo.grid(row=0, column=0, sticky="w", padx=(110, 0))
            ttk.Label(f, text="DWG converter:").grid(row=0, column=0, sticky="w")
            combo.bind("<<ComboboxSelected>>", lambda e: self.show_engine())
            button(f, "Install LibreDWG (free)", lambda: self.run(lambda: install_libredwg(self.log)),
                   row=0, column=1, padx=(8, 0))
            ttk.Label(f, textvariable=self.engine_info, wraplength=740).grid(
                row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))

            row = ttk.Frame(f)
            row.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
            button(row, "Install Python packages", lambda: self.run(self.install_packages), row=0, column=0)
            button(row, "Install language model", lambda: self.run(lambda: install_model(self.log)),
                   row=0, column=1, padx=8)
            button(row, "Model from file...", self.model_from_file, row=0, column=2)
            button(row, "Save model to file...", self.model_to_file, row=0, column=3, padx=8)
            button(row, "Edit glossary...", self.edit_glossary, row=0, column=4)

            row = ttk.Frame(root)
            row.grid(sticky="ew", pady=8)
            row.columnconfigure(2, weight=1)
            bar = ttk.Frame(row)
            bar.grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))
            button(bar, "TRANSLATE", self.start, row=0, column=0)
            button(bar, "Preview (save nothing)", lambda: self.start(True), row=0, column=1, padx=(8, 0))
            button(bar, "Review and correct...", self.review, row=0, column=2, padx=(8, 0))
            button(bar, "Open output folder", self.open_output, row=0, column=3, padx=(8, 0))
            self.cancel_btn = ttk.Button(bar, text="Cancel", command=self.cancel.set, state="disabled")
            self.cancel_btn.grid(row=0, column=4, padx=(8, 0))
            self.bar = ttk.Progressbar(row, maximum=1.0)
            self.bar.grid(row=1, column=0, columnspan=3, sticky="ew")
            ttk.Label(row, textvariable=self.status_var, width=12).grid(row=1, column=3, padx=(8, 0))

            f = box("Activity log")
            root.rowconfigure(f.grid_info()["row"], weight=1)
            f.rowconfigure(0, weight=1)
            self.log_box = tk.Text(f, height=8, wrap="word", state="disabled", font=("Consolas", 9))
            self.log_box.grid(row=0, column=0, sticky="nsew")
            sb = ttk.Scrollbar(f, command=self.log_box.yview)
            sb.grid(row=0, column=1, sticky="ns")
            self.log_box.configure(yscrollcommand=sb.set)
            ttk.Label(root, text="Machine translation can be wrong. Review the drawing and the report before "
                                 "production use.", foreground="#8a4b08").grid(sticky="w")

        # Worker threads never touch widgets; they put events in a queue.
        def log(self, msg):
            self.events.put(("log", msg))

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
                    else:
                        self.finish(kind, value)
            except queue.Empty:
                pass
            self.after(100, self.poll)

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
                check = sum(st != "ok" for _, st in self.phrases.values())
                if self.previewing:
                    if self.phrases:
                        return self.review()
                    if self.totals["ra"]:
                        return messagebox.showinfo("Preview", "No Japanese text found.\n%d Ra value(s) would be converted."
                                                   % self.totals["ra"])
                    return messagebox.showinfo("Preview", "No Japanese text found." if not bad else
                                               "The drawing could not be read. See the activity log.")
                text = "%d drawing(s) translated, %d failed." % (len(good), len(bad))
                if self.ra_ticked:
                    text += "\n%d Ra value(s) converted." % self.totals["ra"]
                if check:
                    text += "\n%d text(s) need checking. Click 'Review and correct'." % check
                if warned:
                    text += "\n%d with warnings. Read the activity log." % len(warned)
                text += "\n\nOutput folder:\n" + self.out_var.get()
                (messagebox.showwarning if bad or warned else messagebox.showinfo)("Finished", text)

        def show_engine(self):
            choice = self.ENGINES[self.engine_var.get()]
            engine = pick_engine(choice)
            if isinstance(engine, CadProgram):
                info = "Will use %s. Output DWG: 2018, 2013 or 2010 format." % engine.name
            elif engine:
                info = "Will use LibreDWG. Output DWG: AutoCAD 2000 format (opens in every later version)."
            elif choice == "cad":
                info = "No supported CAD program found. AutoCAD LT usually cannot be automated; use LibreDWG."
            else:
                info = "Nothing found yet. Click 'Install LibreDWG' to open DWG files."
            self.engine_info.set(info)

        def add(self, paths):
            for p in collect(paths):
                if p not in self.files:
                    self.files.append(p)
                    self.listbox.insert("end", str(p))
            if self.files and not self.out_var.get():
                self.out_var.set(str(self.files[0].parent / "Translated"))

        def add_files(self):
            self.add(filedialog.askopenfilenames(filetypes=[("Drawings", "*.dwg *.dxf"), ("All files", "*.*")]))

        def add_folder(self):
            p = filedialog.askdirectory()
            if p:
                self.add([p])

        def remove(self):
            chosen = self.listbox.curselection()
            if not chosen:
                if not self.files or not messagebox.askyesno("Remove", "Nothing is selected. Remove all drawings from "
                                                             "the list?"):
                    return
                chosen = range(len(self.files))
            for i in reversed(chosen):
                self.listbox.delete(i)
                del self.files[i]

        def pick_output(self):
            p = filedialog.askdirectory()
            if p:
                self.out_var.set(p)

        def open_output(self):
            folder = Path(self.out_var.get().strip() or ".")
            if not self.out_var.get().strip() or not folder.is_dir():
                return messagebox.showinfo("Output folder", "The output folder does not exist yet.")
            if os.name == "nt":
                os.startfile(folder)
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])

        def edit_glossary(self):
            try:
                rows = [(k, v, "") for k, v in load_glossary().items()]
            except RuntimeError as exc:
                return messagebox.showerror("Glossary", str(exc))
            self.table("Glossary", "Your terms are used before machine translation. Leave the English empty to "
                                   "switch a term off.", rows, True)

        def review(self):
            if not self.phrases:
                return messagebox.showinfo("Review", "Translate or preview a drawing first.")
            rows = sorted(((k, en, st) for k, (en, st) in self.phrases.items()), key=lambda r: r[2] == "ok")
            self.table("Review translations", "Correct the English and save. Corrections go into the glossary. "
                       "Then click TRANSLATE to apply them to the drawings.", rows, False)

        def table(self, title, hint, rows, is_glossary):
            """Editable Japanese / English list. Only changed rows are saved."""
            win = tk.Toplevel(self)
            win.title(title)
            win.geometry("860x560")
            win.transient(self)
            win.grab_set()
            win.columnconfigure(0, weight=1)
            win.rowconfigure(2, weight=1)
            ttk.Label(win, text=hint, wraplength=820).grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=8)
            top = ttk.Frame(win)
            top.grid(row=1, column=0, columnspan=2, sticky="ew", padx=12)
            ttk.Label(top, text="Search:").pack(side="left")
            find, only = tk.StringVar(), tk.BooleanVar(value=False)
            ttk.Entry(top, textvariable=find, width=30).pack(side="left", padx=6)
            data = {ja: [en, st] for ja, en, st in rows}
            changed = {}
            tree = ttk.Treeview(win, columns=("ja", "en", "st"), show="headings", selectmode="browse")
            for col, text, width in (("ja", "Japanese", 330), ("en", "English", 330),
                                     ("st", "" if is_glossary else "Status", 40 if is_glossary else 160)):
                tree.heading(col, text=text)
                tree.column(col, width=width)
            tree.tag_configure("check", background="#fff1cc")
            tree.tag_configure("edited", background="#d9f2dc")
            tree.grid(row=2, column=0, sticky="nsew", padx=(12, 0), pady=8)
            sb = ttk.Scrollbar(win, command=tree.yview)
            sb.grid(row=2, column=1, sticky="ns", padx=(0, 12), pady=8)
            tree.configure(yscrollcommand=sb.set)
            form = ttk.Frame(win)
            form.grid(row=3, column=0, columnspan=2, sticky="ew", padx=12, pady=(0, 12))
            form.columnconfigure(1, weight=1)
            ja_var, en_var = tk.StringVar(), tk.StringVar()
            ttk.Label(form, text="Japanese").grid(row=0, column=0, sticky="w")
            ttk.Entry(form, textvariable=ja_var, state="normal" if is_glossary else "readonly").grid(
                row=0, column=1, sticky="ew", padx=8)
            ttk.Label(form, text="English").grid(row=1, column=0, sticky="w", pady=6)
            en_box = ttk.Entry(form, textvariable=en_var)
            en_box.grid(row=1, column=1, sticky="ew", padx=8)
            keys = {}                                   # tree row -> Japanese

            def fill(*_):
                tree.delete(*tree.get_children())
                keys.clear()
                word = find.get().strip().lower()
                for ja, (en, st) in data.items():
                    if word and word not in ja.lower() and word not in en.lower() or only.get() and st in ("", "ok"):
                        continue
                    tag = "edited" if ja in changed else "check" if st not in ("", "ok") else ""
                    keys[tree.insert("", "end", values=(ja, en, st), tags=(tag,))] = ja

            def pick(*_):
                if tree.selection():
                    ja = keys[tree.selection()[0]]
                    ja_var.set(ja)
                    en_var.set(data[ja][0])

            def apply(*_):
                ja = glossary_key(ja_var.get())
                en = en_var.get().strip()
                if not has_japanese(ja):
                    return messagebox.showinfo(title, "Select a row first." if not is_glossary else
                                               "Enter a Japanese term.", parent=win)
                if ja_var.get() in data and not is_glossary:
                    ja = ja_var.get()                   # keep the row as shown
                if not en and not is_glossary:
                    return messagebox.showinfo(title, "Enter the English text.", parent=win)
                if not is_glossary and numbers(ja) != numbers(en) and not messagebox.askyesno(
                        title, "The numbers differ from the Japanese text. Use it anyway?", parent=win):
                    return
                changed[ja] = en
                data[ja] = [en, "edited"]
                fill()
                row = next((r for r, k in keys.items() if k == ja), None)
                if row:
                    following = tree.next(row) if not is_glossary else row
                    tree.selection_set(following or row)
                    tree.see(following or row)

            def save():
                if changed:
                    try:
                        terms = load_glossary()
                        terms.update({glossary_key(k): v for k, v in changed.items()})
                        save_glossary(terms)
                    except RuntimeError as exc:
                        return messagebox.showerror(title, str(exc), parent=win)
                    if not is_glossary:
                        for k, v in changed.items():
                            self.phrases[k] = (v, "ok")
                    self.log("%d glossary term(s) saved. Click TRANSLATE to apply them." % len(changed))
                win.destroy()

            def close():
                if not changed or messagebox.askyesno(title, "Close without saving your changes?", parent=win):
                    win.destroy()

            if not is_glossary:
                ttk.Checkbutton(top, text="Only texts to check", variable=only, command=fill).pack(side="left", padx=10)
            ttk.Button(form, text="Add / update" if is_glossary else "Update", command=apply).grid(row=1, column=2)
            foot = ttk.Frame(form)
            foot.grid(row=2, column=0, columnspan=3, sticky="e", pady=(8, 0))
            ttk.Button(foot, text="Save", command=save).pack(side="left", padx=8)
            ttk.Button(foot, text="Close", command=close).pack(side="left")
            en_box.bind("<Return>", apply)
            tree.bind("<<TreeviewSelect>>", pick)
            tree.bind("<Double-1>", lambda e: en_box.focus_set())
            find.trace_add("write", fill)
            win.protocol("WM_DELETE_WINDOW", close)
            fill()
            return win

        def model_from_file(self):
            p = filedialog.askopenfilename(filetypes=[("Language model", "*.argosmodel *.zip"), ("All files", "*.*")])
            if p:
                self.machine = None
                self.run(lambda: install_model_file(p, self.log))

        def model_to_file(self):
            p = filedialog.asksaveasfilename(defaultextension=".argosmodel", initialfile="japanese-english.argosmodel",
                                             filetypes=[("Language model", "*.argosmodel")])
            if p:
                self.run(lambda: save_model_file(p, self.log))

        def install_packages(self):
            self.log("Installing Python packages. This can take several minutes...")
            pkgs = ["argostranslate"] + (["pywin32"] if os.name == "nt" else [])
            p = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", *pkgs],
                               capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW)
            if p.returncode:
                raise RuntimeError("pip failed:\n" + (p.stderr or p.stdout)[-1500:])
            self.log("Packages installed. Close and reopen the app, then install the language model.")

        def save_settings(self):
            data = {"output": self.out_var.get(), "engine": self.engine_var.get(), "dwg": self.dwg_var.get(),
                    "dxf": self.dxf_var.get(), "fit": self.fit_var.get(), "style": self.style_var.get()}
            try:
                APP_DIR.mkdir(parents=True, exist_ok=True)
                SETTINGS_FILE.write_text(json.dumps(data), "utf-8")
            except OSError:
                pass

        def on_close(self):
            if self.busy and not messagebox.askyesno("Still working", "A job is running. Close anyway?"):
                return
            self.save_settings()
            if self.busy:                       # let the worker stop its converter program first
                self.cancel.set()
                self.withdraw()
                self.after(700, self.destroy)
            else:
                self.destroy()

        def start(self, preview=False):
            files, out = list(self.files), self.out_var.get().strip()
            dwg, dxf, fit = self.dwg_var.get(), self.dxf_var.get(), self.fit_var.get()
            if not files:
                return messagebox.showwarning("No drawings", "Add at least one DWG or DXF file.")
            if not out:
                return messagebox.showwarning("No output folder", "Choose an output folder.")
            if not (dwg or dxf):
                return messagebox.showwarning("No output format", "Tick Save DWG, Save DXF, or both.")
            engine = pick_engine(self.ENGINES[self.engine_var.get()])
            if engine is None and any(f.suffix.lower() == ".dwg" for f in files):
                return messagebox.showwarning("DWG support needed", self.engine_info.get())
            self.save_settings()
            self.previewing = preview
            self.ra_ticked = ra = self.ra_var.get()
            self.totals.clear()
            style = self.STYLES.index(self.style_var.get())

            def work():
                if self.machine is None:                # load the model once per session
                    self.machine = argos_machine(self.log)
                translator = TextTranslator(self.machine, load_glossary(), style == 2, style == 1)
                try:
                    return translate_files(files, out, translator, engine, dxf, dwg, fit, self.log,
                                           lambda f: self.events.put(("progress", f)), self.cancel, preview,
                                           ra, self.totals)
                finally:
                    self.phrases = dict(translator.plain)
            self.run(work)

    App().mainloop()


def main():
    ap = argparse.ArgumentParser(description="Translate Japanese text in DWG/DXF drawings to English.")
    ap.add_argument("inputs", nargs="*", help="DWG/DXF files or folders (none: open the window)")
    ap.add_argument("-o", "--output", default="Translated", help="output folder")
    ap.add_argument("--engine", choices=("auto", "cad", "libredwg"), default="auto")
    ap.add_argument("--libredwg", help="folder that contains the LibreDWG programs")
    ap.add_argument("--no-dwg", action="store_true")
    ap.add_argument("--no-dxf", action="store_true")
    ap.add_argument("--no-fit", action="store_true", help="do not narrow long text")
    ap.add_argument("--bilingual", action="store_true", help="write 'Japanese / English'")
    ap.add_argument("--uppercase", action="store_true", help="write English in capital letters")
    ap.add_argument("--convert-ra", action="store_true", help="convert surface roughness values: "
                    + ", ".join("%s to %s" % pair for pair in RA_VALUES.items()))
    ap.add_argument("--version", action="version", version="%s %s - created by %s" % (APP_TITLE, VERSION, AUTHOR))
    args = ap.parse_args()
    if not args.inputs:
        return run_gui()
    if args.no_dwg and args.no_dxf:
        ap.error("--no-dwg and --no-dxf cannot be used together")
    files = collect(args.inputs)
    missing = [str(f) for f in files if not f.is_file()]
    if not files or missing:
        ap.error("no drawings found" if not files else "not found: " + ", ".join(missing))
    try:
        translator = TextTranslator(argos_machine(print), load_glossary(), args.bilingual, args.uppercase)
        _, bad, _ = translate_files(files, args.output, translator, pick_engine(args.engine, args.libredwg),
                                 not args.no_dxf, not args.no_dwg, not args.no_fit,
                                 convert_ra=args.convert_ra)
    except RuntimeError as exc:
        sys.exit("ERROR: %s" % exc)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
