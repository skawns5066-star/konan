"""견본(정확한 파라미터) vs 대상 InspectionSpec.xml 비교.

매칭 키: GPNODE ID + PNODE ID + CNODE ID + 태그종류 + ParamKey.
비교 값: MASTER/SUBMASTER 의 Val, INSPECTION 의 ValR/ValG/ValB, 각 노드의 NodeCheck. 숫자는 숫자로 비교.
"""
import os

from .xmlspec import VALUE_ATTRS, CHANNEL_OF, SpecDoc, SpecFormatError, values_equal, pretty_number

LIGHTS = ("LIGHT0", "LIGHT1", "LIGHT2")
SPEC_FILE = "InspectionSpec.xml"

# 차이 종류
VALUE = "value"            # 값 다름 (Val/ValR/ValG/ValB)
NODECHECK = "nodecheck"    # NodeCheck 다름
MISSING = "missing"        # 견본에는 있는데 대상에 없음 (누락)
EXTRA = "extra"            # 대상에만 있음 (추가됨)
FILE_MISSING = "file_missing"  # 대상 파일이 없음
FILE_ERROR = "file_error"      # 파일을 읽을 수 없음 (수정 불가)


class DiffItem:
    def __init__(self, light, kind, key=None, attr=None, current=None, correct=None,
                 name="", param_keys=(), fixable=True, note=""):
        self.light = light          # "LIGHT0" ...
        self.kind = kind
        self.key = key
        self.attr = attr            # 바뀌는 속성 이름 (Val, ValR, NodeCheck ...)
        self.current = current      # 대상의 원문 값
        self.correct = correct      # 견본의 원문 값
        self.name = name            # 영어 이름 (노드경로_파라미터)
        self.param_keys = tuple(param_keys)   # 이 차이가 바꾸는 ParamKey 들 (재시작 안내 판단용)
        self.fixable = fixable
        self.note = note

    @property
    def light_no(self):
        try:
            return int(self.light.replace("LIGHT", "")) + 1
        except ValueError:
            return 0

    @property
    def channel(self):
        return CHANNEL_OF.get(self.attr, "") if self.attr else ""

    def uid(self):
        return (self.light, self.kind, self.key, self.attr)

    def __repr__(self):
        return "DiffItem(%s %s %s %s: %s -> %s)" % (self.light, self.kind, self.name, self.attr,
                                                   self.current, self.correct)


def _entry_name(doc, entry, mapper):
    if entry.kind == "node":
        return mapper.path_name(entry.path)
    base = mapper.path_name(entry.path) if entry.path else ""
    pn = mapper.param_name(entry.param_key)
    return (base + "_" + pn) if base else pn


def _param_keys_under(doc, key):
    """키(노드/파라미터) 아래에 있는 모든 ParamKey (누락/추가 블록의 재시작 판단용)."""
    e = doc.entries[key]
    if e.kind == "param":
        return [e.param_key]
    n = len(e.path)
    return [x.param_key for x in doc.entries.values()
            if x.kind == "param" and x.path[:n] == e.path]


def _ancestor_missing(key, doc, other):
    """key 의 상위 노드 중 하나가 other 에 없으면 True (가장 위의 누락/추가만 보고하기 위해)."""
    pk = doc.parent_key(key)
    while pk is not None:
        if pk not in other.entries:
            return True
        pk = doc.parent_key(pk)
    return False


def diff_docs(target, sample, mapper, light):
    """두 SpecDoc 비교 -> DiffItem 목록 (견본 문서 순서)."""
    items = []
    for key in sample.order:
        se = sample.entries[key]
        te = target.entries.get(key)
        name = _entry_name(sample, se, mapper)
        if te is None:
            if not _ancestor_missing(key, sample, target):
                items.append(DiffItem(light, MISSING, key, name=name,
                                      param_keys=_param_keys_under(sample, key)))
            continue
        if se.kind == "node":
            sv, tv = se.el.get("NodeCheck"), te.el.get("NodeCheck")
            if (sv is not None or tv is not None) and not values_equal(sv, tv):
                items.append(DiffItem(light, NODECHECK, key, "NodeCheck", tv, sv, name=name))
        else:
            for a in VALUE_ATTRS:
                sv, tv = se.el.get(a), te.el.get(a)
                if sv is None:
                    continue          # 견본에 없는 값은 비교하지 않는다
                if not values_equal(sv, tv):
                    items.append(DiffItem(light, VALUE, key, a, tv, sv, name=name,
                                          param_keys=[se.param_key]))
    for key in target.order:
        if key not in sample.entries and not _ancestor_missing(key, target, sample):
            te = target.entries[key]
            items.append(DiffItem(light, EXTRA, key, name=_entry_name(target, te, mapper),
                                  param_keys=_param_keys_under(target, key)))
    return items


class FileResult:
    """조명 하나(LIGHTn) 의 비교 결과."""

    def __init__(self, light, target_path, sample_path):
        self.light = light
        self.target_path = target_path
        self.sample_path = sample_path
        self.items = []
        self.error = None

    @property
    def same(self):
        return not self.items and not self.error


class CheckResult:
    def __init__(self, side, target_dir, sample_dir):
        self.side = side
        self.target_dir = target_dir    # 모델 폴더\TOP 또는 \BOTTOM
        self.sample_dir = sample_dir    # 견본\TOP 또는 \BOTTOM
        self.files = []

    @property
    def items(self):
        return [i for f in self.files for i in f.items]

    @property
    def ok(self):
        return all(f.same for f in self.files) and bool(self.files)

    def file_for(self, light):
        for f in self.files:
            if f.light == light:
                return f
        return None


def compare_side(target_side_dir, sample_side_dir, mapper, side=""):
    """대상 TOP|BOTTOM 폴더와 견본 TOP|BOTTOM 폴더를 LIGHT0~2 별로 비교."""
    res = CheckResult(side, target_side_dir, sample_side_dir)
    for light in LIGHTS:
        sp = os.path.join(sample_side_dir, light, SPEC_FILE)
        tp = os.path.join(target_side_dir, light, SPEC_FILE)
        if not os.path.isfile(sp):
            continue                       # 견본에 없는 조명은 검사하지 않는다
        fr = FileResult(light, tp, sp)
        res.files.append(fr)
        try:
            sample = SpecDoc.from_file(sp)
        except (OSError, SpecFormatError, UnicodeDecodeError) as e:
            fr.error = "견본 파일 오류: %s" % e
            fr.items.append(DiffItem(light, FILE_ERROR, name=SPEC_FILE, fixable=False, note=fr.error))
            continue
        if not os.path.isfile(tp):
            fr.items.append(DiffItem(light, FILE_MISSING, name=SPEC_FILE,
                                     param_keys=[e.param_key for e in sample.entries.values()
                                                 if e.kind == "param"]))
            continue
        try:
            target = SpecDoc.from_file(tp)
        except (OSError, SpecFormatError, UnicodeDecodeError) as e:
            # 대상 파일이 깨져 있으면 견본으로 통째로 덮어쓰기만 가능
            fr.error = "대상 파일 읽기 실패: %s" % e
            fr.items.append(DiffItem(light, FILE_ERROR, name=SPEC_FILE, note=fr.error,
                                     param_keys=[e.param_key for e in sample.entries.values()
                                                 if e.kind == "param"]))
            continue
        fr.items = diff_docs(target, sample, mapper, light)
    return res


def describe(item, tr):
    """결과 한 줄 문구. tr(키, **kw) 는 현재 UI 언어 번역 함수. 파라미터 이름은 항상 영어."""
    light = tr("light_n", n=item.light_no)
    if item.kind == VALUE:
        ch = " (%s)" % item.channel if item.channel else ""
        cur = pretty_number(item.current) if item.current is not None else tr("none_value")
        return "[%s] %s%s : %s %s → %s %s" % (light, item.name, ch, tr("current"), cur,
                                             tr("correct_value"), pretty_number(item.correct))
    if item.kind == NODECHECK:
        cur = pretty_number(item.current) if item.current is not None else tr("none_value")
        return "[%s] %s (NodeCheck) : %s %s → %s %s" % (light, item.name, tr("current"), cur,
                                                       tr("correct_value"), pretty_number(item.correct))
    if item.kind == MISSING:
        return "[%s] %s : %s" % (light, item.name, tr("diff_missing"))
    if item.kind == EXTRA:
        return "[%s] %s : %s" % (light, item.name, tr("diff_extra"))
    if item.kind == FILE_MISSING:
        return "[%s] %s : %s" % (light, item.name, tr("diff_file_missing"))
    return "[%s] %s : %s (%s)" % (light, item.name, tr("diff_file_error"), item.note)
