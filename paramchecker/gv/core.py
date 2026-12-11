"""조명(GV) 파라미터 XML(LightSpec) 파싱 / 보정 계산 / 저장 (GUI 비의존 로직).

구조: <LightSet><Page Index=0..2 Enable=..><Channel Index Value Angle Color Enable/></Page></LightSet>
  - Page Index 0/1/2 = 1/2/3번 조명. Page 또는 Channel 의 Enable=0 이면 사용 안 함.
  - 같은 각도·색의 채널이 좌/우로 2개씩 있으므로(예: 30° 두 개) 한 항목으로 묶어 같이 바꾼다.
  - 저장은 Value="..." 숫자만 제자리 치환하므로 나머지 XML(주석, 탭, 줄바꿈, 인코딩)은 그대로 보존된다.
"""
import csv
import hashlib
import hmac
import json
import math
import os
import re
import shutil
import socket
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

VERSION = "2026.12.8-13"   # 프로그램 파일(5개)이 모두 같은 버전인지 확인용. 수정할 때마다 세 파일을 같이 올린다.
BASE_DIR = r"D:\PxInventory\LIGHT_SPEC"
TOLERANCE = 10          # 목표 GV ± 10 이내면 OK
DEFAULT_TARGET = 100    # 목표 GV 기본값 (프리셋/각도/행별로 수정 가능)
MAX_VALUE = 1024        # 샘플 XML에서 확인되는 Value 최대값
MIN_EXPONENT = 0.08     # 지수가 0에 가까운(포화) 조명에서 계산이 폭주하는 것을 방지하는 하한

ANGLES = {"BT": (0, 30, 60), "ABF": (0, 30, 60, 75)}
COLORS = ("W", "R", "G", "B")

# 조명 반응 모델: GV ≈ k * Value^e  (로그-로그 기울기 e).
# BT: 현장 9대 PC 의 튜닝 로그(analyze_log.py --fit, 방향이 반대인 쓰레기·포화(GV>=250)·시간 간격이 큰 쌍 제외 후
#     조명·색별 중앙값). 2호기 측정 시트(SHEET_EXPONENTS)보다 현장 보정 결과를 더 잘 맞춰서(1회 보정 적중 45%→55%) 교체했다.
#     (1번 조명은 프리셋의 GV 기준 id 가 'R' 이라 W 와 R 키를 같이 둔다)
# ABF: 탑1·바텀 1차 측정(곡선 6개, 입력 실수 1점 제외)에서 구한 값. ABF 로그는 아직 없어 그대로 둔다.
# 실측에 맞춰 설정 파일(light_gv_tool.json)의 "exponents"로 덮어쓸 수도 있다.
DEFAULT_EXPONENT = 0.5
DEFAULT_EXPONENTS = {
    ("BT", 0, "W"): 0.55, ("BT", 0, "R"): 0.55,
    ("BT", 1, "R"): 0.31, ("BT", 1, "G"): 0.45, ("BT", 1, "B"): 0.40,
    ("BT", 2, "R"): 0.91, ("BT", 2, "G"): 0.60, ("BT", 2, "B"): 0.76,
    ("ABF", 0, "G"): 0.43, ("ABF", 1, "G"): 0.84, ("ABF", 2, "G"): 0.26,
}
# 탑/바텀 장비가 서로 다르게 반응하는 조명(로그에서 각 10회 이상, 차이 0.1 이상)만 따로 둔다: (프리셋 id, Page index, 색)
GROUP_EXPONENTS = {
    ("BT_TOP", 1, "R"): 0.12, ("BT_BOTTOM", 1, "R"): 0.34,
    ("BT_TOP", 1, "B"): 0.23, ("BT_BOTTOM", 1, "B"): 0.43,
}
# 2호기 측정 시트(measure_BT_2호기.xlsx / measure_ABF_1.xlsx)에서 구한 이전 기본값 (fit_exponents.py 검증용)
SHEET_EXPONENTS = {
    ("BT", 0, "W"): 0.51, ("BT", 0, "R"): 0.51,
    ("BT", 1, "R"): 0.21, ("BT", 1, "G"): 0.37, ("BT", 1, "B"): 0.35,
    ("BT", 2, "R"): 0.94, ("BT", 2, "G"): 0.59, ("BT", 2, "B"): 0.72,
}
RATIO_TOL = 0.03        # 규격 비율 허용 오차(앵커 대비). ABF 처럼 값이 큰(수백) 조명에서 8% 는 30 가까이 어긋나도 통과해서 3% 로 좁혔다
SECANT_MIN_GV, SECANT_MAX_GV = 5, 250   # 직전 시도와의 기울기(실측 지수)를 믿을 수 있는 GV 범위 (255 포화 제외)


class SpecFileError(FileNotFoundError):
    """파일/폴더를 못 찾았을 때. 화면 언어에 맞춰 번역할 수 있도록 key/params 를 함께 가진다."""

    def __init__(self, key, ko_message, **params):
        super().__init__(ko_message)
        self.key, self.params = key, params


@dataclass
class LightRow:
    set_index: int
    page: int
    value: float
    angle: int
    color: str
    enable: bool          # Page Enable 와 Channel Enable 가 모두 1일 때 True
    line_no: int
    span: tuple           # 원본 줄에서 Value 숫자의 (시작, 끝)
    new_value: float = None
    page_on: bool = True     # Page Enable
    ch_on: bool = True       # Channel Enable
    en_span: tuple = None    # 원본 줄에서 Channel Enable 값("0"/"1")의 (시작, 끝). 속성이 없으면 None
    new_enable: bool = None  # 저장 시 Channel Enable 을 바꿀 때 True(켜기)/False(끄기)

    @property
    def light(self):
        return self.page + 1   # Page index 0 = 1번 조명


@dataclass
class ParsedFile:
    path: str
    lines: list
    rows: list
    encoding: str
    newline: str


_LIGHTSET = re.compile(r"<LightSet\b[^>]*?\bIndex\s*=\s*\"(\d+)\"")
_PAGE = re.compile(r"<Page\b([^>]*)>")
_CHANNEL = re.compile(r"<Channel\b([^>]*)>")
_ATTR = re.compile(r"(\w+)\s*=\s*\"([^\"]*)\"")


def _read_text(path):
    raw = Path(path).read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")      # BOM 유무까지 그대로 보존
    for enc in ("utf-8-sig" if bom else "utf-8", "cp949"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1"), "latin-1"


def parse_text(text, path="", encoding="utf-8"):
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    rows, set_idx, page, page_on = [], 0, 0, True
    for i, line in enumerate(lines):
        m = _LIGHTSET.search(line)
        if m:
            set_idx = int(m.group(1))
        m = _PAGE.search(line)
        if m:
            at = dict(_ATTR.findall(m.group(1)))
            page, page_on = int(at.get("Index", page)), at.get("Enable", "1") != "0"
        for m in _CHANNEL.finditer(line):
            body = m.group(1)
            at = dict(_ATTR.findall(body))
            color = at.get("Color", "")[:1].upper()
            try:
                value = float(at["Value"])
                angle = int(float(at["Angle"]))
            except (KeyError, ValueError):
                continue
            if color not in COLORS:
                continue
            vm = re.search(r"\bValue\s*=\s*\"([^\"]*)\"", body)
            start = m.start(1) + vm.start(1)
            ch_on = at.get("Enable", "1") != "0"
            em = re.search(r"\bEnable\s*=\s*\"([^\"]*)\"", body)
            en = (m.start(1) + em.start(1), m.start(1) + em.end(1)) if em else None
            rows.append(LightRow(set_idx, page, int(value) if value == int(value) else value, angle, color,
                                 page_on and ch_on, i, (start, start + len(vm.group(1))), None, page_on, ch_on, en))
    return ParsedFile(path, lines, rows, encoding, newline)


def parse_file(path):
    text, enc = _read_text(path)
    return parse_text(text, path, enc)


def find_item_file(model_dir, names):
    """모델 폴더에서 이름 후보(names)에 해당하는 XML 탐색.

    후보 순서대로 1) 같은 이름의 파일(확장자/대소문자 무시) 2) 같은 이름 하위 폴더 안의 XML(하나뿐일 때).
    찾지 못하면 FileNotFoundError (GUI가 파일 선택창을 띄운다).
    """
    d = Path(model_dir)
    if not d.is_dir():
        raise SpecFileError("err_model_dir", f"모델 폴더가 없습니다: {d}", d=d)
    entries = sorted(d.iterdir())
    for name in ([names] if isinstance(names, str) else names):
        low = name.strip().lower()
        if not low:
            continue
        for p in entries:
            if p.is_file() and not re.search(r"\.bak_\d", p.name) and low in (p.name.lower(), p.stem.lower()):
                return str(p)
        for sub in (x for x in entries if x.is_dir() and x.name.lower() == low):
            xs = [x for x in sorted(sub.iterdir()) if x.is_file() and x.suffix.lower() == ".xml"]
            if len(xs) == 1:
                return str(xs[0])
    raise SpecFileError("err_spec_none", f"규격 파일을 찾을 수 없습니다: {d}", d=d)


def find_kind_file(model_dir, kind):
    """항목명 없이 모델 폴더에 바로 있는 파일: 이름에 BT/ABF가 들어간 XML이 하나뿐이면 그 파일."""
    d = Path(model_dir)
    if not d.is_dir():
        raise SpecFileError("err_model_dir", f"모델 폴더가 없습니다: {d}", d=d)
    xs = [p for p in sorted(d.iterdir()) if p.is_file() and p.suffix.lower() == ".xml" and kind.lower() in p.name.lower()]
    if len(xs) == 1:
        return str(xs[0])
    raise SpecFileError("err_kind_ambig", f"{kind} 규격 파일을 특정할 수 없습니다 (후보 {len(xs)}개): {d}", kind=kind, n=len(xs), d=d)


def save_file(parsed, backup):
    """new_value / new_enable 이 지정된 행의 Value·Enable 숫자만 제자리 치환해 저장. 백업 파일 경로(없으면 None) 반환.
    한 줄에 채널이 여러 개 있어도 위치가 밀리지 않도록 같은 줄 안에서는 뒤쪽부터 바꾼다."""
    lines = list(parsed.lines)
    edits = []                    # (줄, 시작, 끝, 새 문자열)
    for r in parsed.rows:
        if r.new_value is not None:
            nv = int(r.new_value) if r.new_value == int(r.new_value) else r.new_value
            edits.append((r.line_no, *r.span, str(nv)))
        if r.new_enable is not None and r.en_span and r.new_enable != r.ch_on:
            edits.append((r.line_no, *r.en_span, "1" if r.new_enable else "0"))
    for ln, a, b, txt in sorted(edits, key=lambda x: (x[0], -x[1])):
        lines[ln] = lines[ln][:a] + txt + lines[ln][b:]
    bak = None
    if backup:
        bak = f"{parsed.path}.bak_{datetime.now():%Y%m%d_%H%M%S}"
        shutil.copy2(parsed.path, bak)
    text = parsed.newline.join(lines) + parsed.newline
    Path(parsed.path).write_bytes(text.encode(parsed.encoding))
    return bak


# ---------------------------------------------------------------- 보정 계산
def exponent_for(kind, page, color, overrides=None, group=""):
    key = (kind, page, color)
    if overrides and key in overrides:
        return max(overrides[key], MIN_EXPONENT)
    if group and (group, page, color) in GROUP_EXPONENTS:
        return max(GROUP_EXPONENTS[(group, page, color)], MIN_EXPONENT)
    e = DEFAULT_EXPONENTS.get(key) or DEFAULT_EXPONENTS.get((kind, page, "G"), DEFAULT_EXPONENT)
    return max(e, MIN_EXPONENT)


def is_ok(cur_gv, target, tol=TOLERANCE):
    return abs(cur_gv - target) <= tol


def calc_new_value(cur_param, cur_gv, target, exponent):
    """GV = k*P^e 모델을 로그 공간에서 풀어 새 파라미터(정수)를 구한다.

    덧셈(+N)이 아니라 비율로 계산하므로 베이스가 작은 값(예: 4)과 큰 값(예: 300)에서
    같은 보정량이 극단적으로 다른 영향을 주는 문제가 생기지 않는다. 정수 반올림 시에는
    floor/ceil 중 예측 GV가 목표에 더 가까운 쪽을 고르고, 허용 오차를 벗어났다면 최소 ±1은 움직인다.
    """
    if cur_gv <= 0 or target <= 0:
        return cur_param
    if cur_param <= 0:   # 0이면 비율 계산 불가 -> 상승 시 1부터 시작
        return 1 if target > cur_gv else 0
    ratio = (target / cur_gv) ** (1.0 / exponent)
    exact = cur_param * ratio

    def predicted(p):
        return cur_gv * (max(p, 1e-9) / cur_param) ** exponent

    # 켜져 있던 조명(cur_param>0)을 보정 때문에 0(꺼짐)으로 만들지는 않는다: 최소 1
    lo = 1 if cur_param > 0 else 0
    cands = {min(MAX_VALUE, max(lo, math.floor(exact))), min(MAX_VALUE, max(lo, math.ceil(exact)))}
    best = min(cands, key=lambda p: abs(predicted(p) - target))
    if best == cur_param and abs(cur_gv - target) > 0:
        best = cur_param + (1 if target > cur_gv else -1)
        best = min(max(best, lo), MAX_VALUE)
    return int(best)


# ---------------------------------------------------------------- 프리셋 (presets.json)
def load_presets():
    """프로그램 폴더의 presets.json 을 읽고, 사용자 폴더의 light_gv_presets.json 이 있으면 키 단위로 덮어쓴다.
    새 모델/규격은 코드 수정 없이 JSON 에 프리셋을 추가하면 된다."""
    presets = {}
    from .. import paths as _paths
    for path in (Path(_paths.resource_dir()) / "presets.json", Path(_paths.data_dir()) / "presets.json",
                 Path(os.path.expanduser("~")) / "light_gv_presets.json"):
        try:
            presets.update(json.loads(path.read_text(encoding="utf-8")).get("presets", {}))
        except (OSError, ValueError):
            pass
    for key, p in presets.items():
        p.setdefault("_id", key)       # 탑/바텀별 반응 지수(GROUP_EXPONENTS)를 찾는 데 쓰는 프리셋 id
    return presets


class PresetEditError(ValueError):
    """'+' 창에서 입력한 비율/목표 GV 문구가 잘못됐을 때. 화면 언어로 번역할 수 있게 key/params 를 가진다."""

    def __init__(self, key, **params):
        super().__init__(f"{key} {params}")
        self.key, self.params = key, params


def parse_ratio_text(text, colors=None):
    """'R0=1, R30=4' (구분자 , ; 공백, '=' 또는 ':') -> {"R0": 1, "R30": 4}. 빈 문자열이면 {} (비율 점검 안 함)."""
    out = {}
    for part in re.split(r"[,;\s]+", re.sub(r"\s*([=:])\s*", r"\1", text.strip())):
        if not part:
            continue
        m = re.fullmatch(r"([A-Za-z])(\d{1,3})[=:](\d+(?:\.\d+)?)", part)
        if not m or m.group(1).upper() not in COLORS or float(m.group(3)) <= 0:
            raise PresetEditError("cu_err_ratio", text=part)
        color = m.group(1).upper()
        if colors and color not in colors:
            raise PresetEditError("cu_err_ratio_color", text=part, colors="/".join(colors))
        v = float(m.group(3))
        out[f"{color}{int(m.group(2))}"] = int(v) if v == int(v) else v
    return out


def parse_targets_text(text):
    """'AU=195, OSP=140' -> {"AU": 195, "OSP": 140}. 목표 GV 는 1~255 정수. 빈 문자열이면 {}."""
    out = {}
    for part in re.split(r"[,;\s]+", re.sub(r"\s*[=:]\s*", "=", text.strip())):
        if not part:
            continue
        m = re.fullmatch(r"([^=\s]+)=(\d+(?:\.\d+)?)", part)
        if not m or not 1 <= float(m.group(2)) <= 255:
            raise PresetEditError("cu_err_target", text=part)
        out[m.group(1)] = int(round(float(m.group(2))))
    return out


def format_ratio(d):
    return ", ".join(f"{k}={v:g}" for k, v in d.items())


def format_targets(d):
    return ", ".join(f"{k}={v:g}" for k, v in d.items())


def editable_groups(preset):
    """'+' 창에서 고칠 수 있는 (조명 번호, 그룹 순서, 그룹 dict) 목록."""
    out = []
    for no in sorted((preset or {}).get("lights", {}), key=int):
        for gi, g in enumerate(preset["lights"][no]["groups"]):
            out.append((no, gi, g))
    return out


def group_texts(group, kind):
    """그룹 dict -> 입력창 초기 문구 {'ratio': str, 'targets': {채널: str}}  (BT 는 채널 키 하나 'G' 만 사용)."""
    if kind == "ABF":
        gv = group.get("gv") or {"G": group.get("targets", {})}
        tg = {c: format_targets(gv.get(c, {})) for c in ("R", "G", "B")}
    else:
        tg = {"G": format_targets(group.get("targets", {}))}
    return {"ratio": format_ratio(group.get("ratio", {})), "targets": tg}


def custom_preset(base, label, edits):
    """기본 규격(base)을 복사해 사용자가 입력한 비율/소재별 목표 GV 로 바꾼 새 프리셋을 만든다.

    edits = {(조명 번호 문자열, 그룹 순서): {"ratio": 문구, "targets": {채널: 문구}}}.  잘못된 문구는 PresetEditError.
    조명/그룹 구조(어느 색이 어느 GV 채널인지)와 프리셋 id(_id, 반응 지수 선택용)는 기본 규격 것을 그대로 쓴다.
    """
    import copy
    p = copy.deepcopy(base)
    p["label"] = label
    kind = p.get("kind")
    for (no, gi), ed in edits.items():
        g = p["lights"][no]["groups"][gi]
        g["ratio"] = parse_ratio_text(ed.get("ratio", ""), g.get("colors"))
        tg = {c: parse_targets_text(txt) for c, txt in ed.get("targets", {}).items()}
        if kind == "ABF":
            g["gv"] = {c: tg.get(c, {}) for c in ("R", "G", "B")}
            g["targets"] = dict(g["gv"]["G"])
        else:
            g["targets"] = tg.get("G", {})
    return p


def rkey(color, angle):
    return f"{color}{angle}"


@dataclass
class Entry:
    """화면 표의 한 줄 = 함께 보정되는 채널 묶음(한 조명의 한 GV 채널).

    BT : 한 색의 각도들(예: R0:R30 = 1:4). ABF : 한 조명의 모든 색/각도(예: W30:W60:R75 = 6:5:3).
    목표 GV 에 맞는 배율을 구해 묶음 전체에 적용하되, 프리셋 비율이 있으면 그 비율대로 값을 재구성한다.
    """
    kind: str
    set_index: int
    page: int
    gid: str                 # 묶음 id (BT: 색, ABF: 'G' = GV 기준 채널)
    label: str
    rows: list
    ratio: dict = field(default_factory=dict)     # 프리셋 비율 {"R0":1,"R30":4}
    targets: dict = field(default_factory=dict)   # 소재별 목표 GV {"AU":195}
    material: str = ""
    target: float = DEFAULT_TARGET
    cur_gv: float = None
    manual_ok: bool = False
    fixed: bool = False      # 좌/우 불일치를 사용자가 입력한 값으로 통일했는지
    channels: dict = field(default_factory=dict)   # ABF: GV 측정 채널 {"R": {targets, target, cur_gv, input}, ...}
    disabled: bool = False   # 파일에서 페이지(조명)가 꺼져 있음(Page Enable=0): 화면에 안내만 하고 보정은 그대로 가능
    attempt: int = 1         # 이 조명의 몇 번째 시도(측정→보정)인지: 보정이 한 번 이루어질 때마다 +1, OK 가 되면 1로 초기화
    prev_gv: float = None    # 직전 시도에서 입력했던 GV (화면 안내/로그용)
    ok_logged: bool = False  # 이미 OK 로 기록된 조명(저장 후 같은 화면에서 유지 중): 다시 기록하지 않는다
    light_no: int = 0        # 조명 번호 (화면에서 언어별 라벨을 만들 때 사용)
    preset_name: str = ""    # 프리셋에 정의된 조명 이름 (예: "1호"), 없으면 ""
    ch: str = ""             # GV 기준 채널 (R/G/B/W)
    off_rows: list = field(default_factory=list)   # 같은 조명·색 중 파일에서 꺼져 있는(Channel Enable=0) 채널: 규격 채널이 꺼진 경우를 찾는 데 사용
    group: str = ""          # 프리셋 id (BT_TOP 등): 탑/바텀별 반응 지수 선택용
    prev_param: float = None  # 직전 시도에서 측정했을 때의 앵커 파라미터 (직전 GV 와 짝: 실측 기울기 계산용)
    exp_mode: str = "table"  # 이번 보정에 쓴 지수의 출처: table(기본표) | secant(직전 시도 실측으로 보정)

    @property
    def key(self):
        return f"{self.set_index}|{self.page}|{self.gid}"

    def mismatches(self):
        """같은 색·각도의 좌/우 채널 값이 서로 다른 경우 {키: [값들]}. 정상 파일이면 빈 dict."""
        bad = {}
        for k in self.keys():
            vals = []
            for r in self.rows_of(k):
                if r.value not in vals:
                    vals.append(r.value)
            if len(vals) > 1:
                bad[k] = vals
        return bad

    @property
    def ok(self):
        if self.channels:     # ABF: GV 기준은 G 채널 하나 (R·B 는 입력해도 참고용)
            g = self.channels["G"]
            return self.manual_ok or (g["cur_gv"] is not None and is_ok(g["cur_gv"], g["target"]))
        return self.manual_ok or (self.cur_gv is not None and is_ok(self.cur_gv, self.target))

    def update_combined(self):
        """ABF: 보정에 쓰는 cur_gv/target 은 G 채널 값이다 (R·B 입력은 판정 표시용)."""
        g = self.channels["G"]
        self.target, self.cur_gv = g["target"], g["cur_gv"]

    def set_channel_gv(self, ch, value):
        self.channels[ch]["cur_gv"] = value if (value is not None and value > 0) else None
        self.update_combined()

    def set_channel_target(self, ch, value):
        if value > 0:
            self.channels[ch]["target"] = value
            self.update_combined()

    def keys(self):
        """사용 중인 (색+각도) 키, 각도 오름차순 (BT 는 색이 하나뿐)."""
        return sorted({rkey(r.color, r.angle) for r in self.rows}, key=lambda k: (k[0], int(k[1:])))

    def rows_of(self, key):
        return [r for r in self.rows if rkey(r.color, r.angle) == key]

    def param_text(self, after=False):
        """표시용 현재 파라미터. 좌/우 값이 다르면 '120/210'. 예: R0°=1 · R30°=4  (after=True: 보정 후 값)"""
        out = []
        for k in self.keys():
            vals = []
            for r in self.rows_of(k):
                v = r.new_value if (after and r.new_value is not None) else r.value
                if v not in vals:
                    vals.append(v)
            out.append(f"{k[0]}{k[1:]}°={'/'.join(str(v) for v in vals)}")
        return " · ".join(out)

    def ratio_text(self):
        if not self.ratio:
            return "-"
        # 규격 전체 비율(파일에서 꺼진 규격 채널 포함)을 색·각도 순으로 표시
        ks = sorted((k for k, v in self.ratio.items() if v > 0), key=lambda k: (k[0], int(k[1:])))
        return ":".join(f"{self.ratio[k]:g}" for k in ks)

    def spec_keys(self):
        """사용 중인 키 중 규격(프리셋)에 비율이 정해진 키. 비율 계산의 기준은 이 키들만 쓴다."""
        return [k for k in self.keys() if self.ratio.get(k, 0) > 0]

    def extra_keys(self):
        """켜져 있지만 규격에 없는 채널 (예: 규격 B30:B60=1:2 인데 B0° 도 켜져 있음) -> 끄기(Enable=0) 권장."""
        if not any(v > 0 for v in self.ratio.values()):
            return []
        return [k for k in self.keys() if self.ratio.get(k, 0) <= 0]

    def off_rows_of(self, key):
        return [r for r in self.off_rows if rkey(r.color, r.angle) == key]

    def missing_keys(self):
        """규격에 비율이 있는데 파일에서 꺼져 있는 채널 -> 켜기(Enable=1) + 비율대로 값 권장."""
        on = set(self.keys())
        return [k for k, v in self.ratio.items() if v > 0 and k not in on and self.off_rows_of(k)]

    def ratio_usable(self):
        """규격 비율이 정해진 키가 하나라도 있으면 그 키들로 비율을 점검/재구성할 수 있다.
        (규격에 없는 채널은 점검하지 않고, 보정 때는 같은 배율로 따라 움직인다)"""
        return bool(self.spec_keys())

    def ratio_matches(self, tol=RATIO_TOL):
        """현재 파일 값이 프리셋 비율과 맞는지 (앵커 대비 ±3%)."""
        if not self.ratio_usable():
            return None
        if self.extra_keys() or self.missing_keys():      # 규격에 없는 채널이 켜져 있거나 규격 채널이 꺼져 있음
            return False
        anchor = self.anchor_key()
        a = self.rows_of(anchor)[0].value
        if a <= 0:
            return False
        for k in self.spec_keys():
            want = a * self.ratio[k] / self.ratio[anchor]
            for r in self.rows_of(k):
                if abs(r.value - want) > max(1.0, want * tol):
                    return False
        return True

    def ratio_suggestions(self, tol=RATIO_TOL):
        """비율이 규격과 다를 때 맞추기 위한 권장값 {키: 값}. 기준(비율 1) 채널은 그대로 두고 나머지를 맞춘다.

        규격에 없는데 켜진 채널은 0(= 끄기, 값은 그대로 두고 Enable=0), 규격에 있는데 꺼진 채널은 비율대로 계산한 값(= 켜기).
        좌/우 값이 다르면(먼저 통일해야 하므로) 규격 비율이 없거나 이미 맞으면 빈 dict.
        """
        if self.mismatches() or not self.ratio_usable() or self.ratio_matches():
            return {}
        anchor = self.anchor_key()
        a = self.rows_of(anchor)[0].value
        if a <= 0:
            return {}
        out = {}
        for k in self.spec_keys():
            if k == anchor:
                continue
            want = a * self.ratio[k] / self.ratio[anchor]
            if abs(self.rows_of(k)[0].value - want) > max(1.0, want * tol):
                out[k] = min(MAX_VALUE, max(0, round(want)))
        for k in self.missing_keys():
            out[k] = min(MAX_VALUE, max(1, round(a * self.ratio[k] / self.ratio[anchor])))
        for k in self.extra_keys():
            out[k] = 0
        return out

    def anchor_key(self):
        """비율이 가장 작은 키 = 기준(1) 채널."""
        ks = self.keys()
        return min(ks, key=lambda k: (self.ratio.get(k, 1e9), ks.index(k)))

    def set_material(self, material):
        if material not in self.targets:
            return
        self.material = material
        if self.channels:
            for c in self.channels.values():
                if material in c["targets"]:
                    c["target"] = c["targets"][material]
            self.update_combined()
        else:
            self.target = self.targets[material]


def build_entries(kind, parsed, preset=None, saved_targets=None, default_target=DEFAULT_TARGET):
    """사용 중(Page·Channel Enable=1)인 채널을 프리셋 규칙에 따라 화면 항목으로 묶는다.

    프리셋에 없는 조명(페이지)은 BT: 색별, ABF: 조명별로 묶고 비율/목표는 비워 둔다(현재 비율 유지).
    ABF 는 페이지가 꺼져 있어도(Page Enable=0) 조명 1~3 이 모두 보이도록 포함한다(`disabled` 로 표시만 함).
    ABF 항목은 GV 측정 채널 R/G/B 를 가지며 보정은 G 기준, R·B 는 평소 입력 불필요(비밀번호 해제 시 참고용 입력).
    """
    lights = (preset or {}).get("lights", {})
    entries = []
    if kind == "ABF":
        pages = sorted({(r.set_index, r.page) for r in parsed.rows if r.ch_on})
    else:
        pages = sorted({(r.set_index, r.page) for r in parsed.rows if r.enable})
    for page in pages:
        set_idx, pg = page
        page_off = not any(r.page_on for r in parsed.rows if (r.set_index, r.page) == page)
        rows = [r for r in parsed.rows if (r.ch_on if page_off else r.enable) and (r.set_index, r.page) == page]
        light = lights.get(str(pg + 1))
        lname = light["name"] if light else f"{pg + 1}호"
        if light:
            groups = light["groups"]
        elif kind == "ABF":
            groups = [{"id": "G", "colors": None, "gv_channel": "G", "ratio": {}, "targets": {}}]
        else:
            groups = [{"id": c, "colors": [c], "gv_channel": c, "ratio": {}, "targets": {}}
                      for c in COLORS if any(r.color == c for r in rows)]
        for grp in groups:
            members = [r for r in rows if grp.get("colors") is None or r.color in grp["colors"]]
            if not members:
                continue
            ch = grp.get("gv_channel", grp["id"])
            label = f"{lname} · {ch}" if kind == "BT" else lname
            e = Entry(kind, set_idx, pg, grp["id"], label, members, dict(grp.get("ratio", {})), dict(grp.get("targets", {})))
            e.light_no, e.preset_name, e.ch, e.disabled = pg + 1, (light["name"] if light else ""), ch, page_off
            e.group = (preset or {}).get("_id", "")
            if not page_off:
                e.off_rows = [r for r in parsed.rows if (r.set_index, r.page) == page and r.page_on and not r.ch_on
                              and (grp.get("colors") is None or r.color in grp["colors"])]
            if kind == "ABF":
                gv = grp.get("gv") or {"G": grp.get("targets", {})}
                e.channels = {c: {"targets": dict(gv.get(c, {})), "target": default_target, "cur_gv": None, "input": c == "G"}
                              for c in ("R", "G", "B")}
                e.targets = dict(gv.get("G") or next((v for v in gv.values() if v), {}))
            if e.targets:
                e.set_material(next(iter(e.targets)))
            else:
                e.target = default_target
            if saved_targets:
                if e.channels:
                    for c, st in e.channels.items():
                        key = f"{e.key}|{c}"
                        if key in saved_targets:
                            e.set_channel_target(c, saved_targets[key])
                        elif c == "G" and e.key in saved_targets:      # 이전 버전(G 하나만 저장) 호환
                            e.set_channel_target(c, saved_targets[e.key])
                elif e.key in saved_targets:
                    e.target = saved_targets[e.key]
            if e.channels:
                e.update_combined()
            entries.append(e)
    return entries


def apply_fixes(entry, fixes):
    """값 직접 수정: 좌/우 불일치 통일 + 규격 비율 맞춤. fixes = {키(예 'R30'): 새 값}. 적용한 키 수를 반환.

    값이 바뀌는 채널만 new_value 를 채운다. 파일 값이 바뀌므로 이 항목의 GV 보정은 재측정 후로 미룬다.
    규격에 없는데 켜진 채널: 0 이면 끄기(Enable=0, 값은 그대로 둠), 0 보다 크면 그 값으로 켜 둔다.
    규격에 있는데 꺼진 채널: 0 보다 크면 그 값으로 켜기(Enable=1), 0 이면 그대로 꺼 둔다.
    """
    n = 0
    valid = set(entry.mismatches()) | set(entry.ratio_suggestions())
    extra, missing = set(entry.extra_keys()), set(entry.missing_keys())
    for k, v in fixes.items():
        if not 0 <= v <= MAX_VALUE or k not in valid:
            continue
        if k in missing:
            if v <= 0:
                continue
            for r in entry.off_rows_of(k):
                r.new_value = int(v) if r.value != v else None
                r.new_enable = True
        elif k in extra and v == 0:
            for r in entry.rows_of(k):
                r.new_enable = False
        else:
            for r in entry.rows_of(k):
                r.new_value = int(v) if r.value != v else None
        n += 1
    entry.fixed = n > 0
    return n


def fix_kind(entry, key):
    """화면 안내용: 'off'(규격에 없음 -> 끄기) | 'on'(규격 채널 꺼짐 -> 켜기) | 'value'(값만 수정)."""
    if key in entry.extra_keys():
        return "off"
    if key in entry.missing_keys():
        return "on"
    return "value"


def anchor_row(e):
    """보정 기준이 되는 앵커 채널의 첫 행."""
    anchor = e.anchor_key() if e.ratio else e.keys()[0]
    return e.rows_of(anchor)[0]


def secant_exponent(base, prev_gv, prev_param, cur_gv, cur_param):
    """직전 시도(prev)와 지금(cur)의 실측 기울기 ln(GV 비)/ln(파라미터 비) 로 기본 지수를 보정한다.

    같은 조명이라도 PC/장비마다 반응이 달라, 첫 보정이 빗나간 뒤의 두 번째 보정에는 방금 잰 기울기가 가장 정확하다
    (로그 70건 검증: 2차 보정 적중 34% → 57%). 파라미터를 올렸는데 GV 가 내려간 것 같은 쓰레기 측정,
    포화(GV>=250) 근처 값, 파라미터가 안 변한 경우는 쓰지 않고, 기본값의 0.5~2배 안으로 제한한다. 없으면 None.
    """
    try:
        if not (SECANT_MIN_GV <= prev_gv < SECANT_MAX_GV and SECANT_MIN_GV <= cur_gv < SECANT_MAX_GV):
            return None
        if prev_param <= 0 or cur_param <= 0 or prev_param == cur_param:
            return None
        d_p, d_g = math.log(cur_param / prev_param), math.log(cur_gv / prev_gv)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if d_p * d_g <= 0 or abs(d_p) < 0.08:       # 방향이 반대(쓰레기)이거나 변화가 너무 작아 노이즈뿐
        return None
    return min(2 * base, max(0.5 * base, d_g / d_p))


def exponent_info(e, exponents=None):
    """(지수, 출처) — 출처: 'table'(기본표/설정 파일) | 'secant'(직전 시도 실측 반영). 2차 이상 시도에서만 secant."""
    base = exponent_for(e.kind, e.page, next((g for g in [e.gid] if g in COLORS), "G"), exponents, e.group)
    if e.attempt > 1 and e.prev_gv is not None and e.prev_param is not None and e.cur_gv is not None and e.rows:
        sec = secant_exponent(base, e.prev_gv, e.prev_param, e.cur_gv, anchor_row(e).value)
        if sec is not None:
            return max(sec, MIN_EXPONENT), "secant"
    return base, "table"


def entry_exponent(e, exponents=None):
    """항목(조명 묶음)의 반응 지수. BT 는 색(gid), ABF 는 G 기준."""
    return exponent_info(e, exponents)[0]


def apply_corrections(entries, exponents=None, align_ratio=True):
    """OK가 아니고 현재 GV가 입력된 항목의 new_value를 채운다. 변경된 항목 수 반환.

    배율은 앵커 채널(비율 1) 기준으로 비선형 모델로 구하고, 프리셋 비율이 있으면
    다른 각도/색 채널은 `앵커 새 값 × 비율`로 계산해 비율을 정확히 유지한다(없으면 같은 배율로 비례).
    """
    changed = 0
    for e in entries:
        if e.ok or e.cur_gv is None or not e.rows or e.mismatches():
            continue    # 좌/우 값이 다른 항목은 먼저 값을 통일(apply_fixes)한 뒤 재측정해야 한다
        use_ratio = align_ratio and e.ratio_usable()
        anchor = e.anchor_key() if e.ratio else e.keys()[0]
        arow = e.rows_of(anchor)[0]
        if arow.value <= 0:
            continue
        exp, e.exp_mode = exponent_info(e, exponents)
        new_a = calc_new_value(arow.value, e.cur_gv, e.target, exp)
        # 가장 큰 채널이 MAX_VALUE 를 넘지 않도록 앵커를 제한 (넘으면 비율이 깨지므로 클램프 대신 전체를 축소)
        def factor(r):      # 앵커 대비 이 채널의 배수: 규격 비율이 있으면 그 비율, 없으면(규격에 없는 채널) 현재 비율
            k = rkey(r.color, r.angle)
            return e.ratio[k] / e.ratio[anchor] if use_ratio and e.ratio.get(k, 0) > 0 else r.value / arow.value
        top = max(factor(r) for r in e.rows)
        new_a = min(new_a, int(MAX_VALUE / top))
        if new_a == arow.value and not use_ratio:
            continue
        scale = new_a / arow.value
        any_change = False
        for r in e.rows:
            if r.value == 0:
                continue
            nv = new_a * factor(r) if use_ratio and e.ratio.get(rkey(r.color, r.angle), 0) > 0 else r.value * scale
            r.new_value = min(MAX_VALUE, max(1, round(nv)))
            any_change |= r.new_value != r.value
        if not any_change:
            for r in e.rows:
                r.new_value = None
            continue
        changed += 1
    return changed


# ---------------------------------------------------------------- 목표 GV 수정 비밀번호
DEFAULT_PASSWORD = "1234"


def _pw_hash(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, 100_000).hex()


def verify_password(cfg, pw):
    """저장된 비밀번호가 없으면 초기 비밀번호(1234)와 비교한다."""
    rec = cfg.get("password")
    if not rec:
        return hmac.compare_digest(pw.encode("utf-8"), DEFAULT_PASSWORD.encode("utf-8"))
    return hmac.compare_digest(_pw_hash(pw, bytes.fromhex(rec["salt"])), rec["hash"])


def set_password(cfg, pw):
    salt = os.urandom(16)
    cfg["password"] = {"salt": salt.hex(), "hash": _pw_hash(pw, salt)}


# ---------------------------------------------------------------- 설정 저장
def config_path():
    """GV 설정(항목 목록, 목표 GV, 시도 기록 ...): 기존 LightGV 와 같은 파일을 그대로 이어 쓴다.
    개발/테스트로 PARAMCHECKER_HOME 을 지정하면 그 data 폴더를 쓴다."""
    if os.environ.get("PARAMCHECKER_HOME"):
        from .. import paths as _paths
        return Path(_paths.data_dir()) / "gv_config.json"
    return Path(os.path.expanduser("~")) / "light_gv_tool.json"


def load_config():
    try:
        return json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    try:
        config_path().parent.mkdir(parents=True, exist_ok=True)
        config_path().write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


# ---------------------------------------------------------------- 튜닝 시도 로그 (알고리즘 개선용 학습 데이터)
VERSION_FOR_LOG = VERSION
LOG_FIELDS = ["time", "pc", "version", "model", "kind", "item", "file", "light", "ch", "key", "material", "attempt", "action",
              "target_gv", "cur_gv", "gv_ok", "prev_gv", "r_gv", "b_gv", "exponent", "exp_mode", "align_ratio", "ratio",
              "anchor", "anchor_before", "anchor_after", "scale", "params_before", "params_after"]
TUNING_TTL_H = 12      # 이 시간이 지난 미완료 시도 기록은 새 작업으로 보고 1차 시도부터 다시 센다


def log_path():
    """로그 파일: 프로그램 폴더의 logs/tuning_log.csv (쓸 수 없으면 사용자 폴더의 light_gv_logs/). Excel 에서 바로 열린다."""
    from .. import paths as _paths
    for d in (Path(_paths.logs_dir()), Path(os.path.expanduser("~")) / "light_gv_logs"):
        try:
            d.mkdir(parents=True, exist_ok=True)
            probe = d / ".w"
            probe.write_text("", encoding="utf-8")
            probe.unlink()
            return d / "tuning_log.csv"
        except OSError:
            continue
    return None


def build_log_row(e, action, meta, exponents=None, align_ratio=True):
    """한 조명(항목)의 이번 시도 기록 한 줄. 보정/수정이 적용된(new_value 가 채워진) 상태에서 호출한다.
    action: ok(목표 도달) | ok_manual(수동 OK) | correct(보정 적용) | no_change(보정했지만 값이 안 바뀜) | fix(좌우/비율 직접 수정)"""
    anchor = e.anchor_key() if e.ratio else (e.keys()[0] if e.keys() else "")
    arow = e.rows_of(anchor)[0] if anchor else None
    before = arow.value if arow else ""
    after = (arow.new_value if arow and arow.new_value is not None else before)
    ref = {c: v["cur_gv"] for c, v in e.channels.items() if c != "G"} if e.channels else {}
    return {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "pc": socket.gethostname(), "version": VERSION_FOR_LOG,
        "model": meta.get("model", ""), "kind": e.kind, "item": meta.get("item", ""), "file": meta.get("file", ""),
        "light": e.light_no, "ch": e.ch, "key": e.key, "material": e.material, "attempt": e.attempt, "action": action,
        "target_gv": round(e.target, 2), "cur_gv": "" if e.cur_gv is None else round(e.cur_gv, 2),
        "gv_ok": "" if e.cur_gv is None else int(is_ok(e.cur_gv, e.target)),
        "prev_gv": "" if e.prev_gv is None else round(e.prev_gv, 2),
        "r_gv": ref.get("R") or "", "b_gv": ref.get("B") or "",
        "exponent": round(exponent_info(e, exponents)[0], 3), "exp_mode": exponent_info(e, exponents)[1], "align_ratio": int(bool(align_ratio)), "ratio": e.ratio_text(),
        "anchor": anchor, "anchor_before": before, "anchor_after": after,
        "scale": round(after / before, 4) if before and after != "" else "",
        "params_before": e.param_text(), "params_after": e.param_text(after=True),
    }


def append_log(rows):
    """CSV 에 행을 추가한다 (파일이 없으면 헤더 포함, Excel 한글용 UTF-8 BOM). 쓴 경로 또는 None."""
    path = log_path()
    if not path or not rows:
        return None
    try:
        new = not path.exists() or path.stat().st_size == 0
        with open(path, "a", newline="", encoding="utf-8-sig" if new else "utf-8") as f:
            w = csv.DictWriter(f, fieldnames=LOG_FIELDS, extrasaction="ignore")
            if new:
                w.writeheader()
            w.writerows(rows)
        return path
    except OSError:
        return None


def tuning_state(cfg, key, now=None):
    """저장된 미완료 시도 기록(만료되면 버림). {'n': 지금까지 보정 횟수, 'prev_gv': 직전 입력 GV, 't': 시각}"""
    rec = cfg.get("tuning", {}).get(key)
    if not rec:
        return None
    now = now or datetime.now()
    try:
        if (now - datetime.fromisoformat(rec["t"])).total_seconds() > TUNING_TTL_H * 3600:
            cfg["tuning"].pop(key, None)
            return None
    except (KeyError, ValueError):
        cfg["tuning"].pop(key, None)
        return None
    return rec
