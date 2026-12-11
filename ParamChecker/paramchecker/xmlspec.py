"""InspectionSpec.xml 읽기 / 형식을 보존하는 수정.

XML 파서로 읽고 다시 쓰면 줄바꿈(CRLF), 탭 들여쓰기, 주석, 속성 순서, 숫자 표기("40.00000")가
바뀔 수 있다. 그래서 이 모듈은 원문 텍스트를 직접 훑어서 각 요소와 속성값의 '글자 위치'를 기억하고,
수정할 때는 그 위치의 글자만 바꾼다. 나머지 글자는 한 글자도 건드리지 않는다.
"""
import codecs
import re

NODE_TAGS = ("GPNODE", "PNODE", "CNODE")
VALUE_ATTRS = ("Val", "ValR", "ValG", "ValB")
CHANNEL_OF = {"Val": "", "ValR": "R", "ValG": "G", "ValB": "B"}
MIN_MAX_OF = {"Val": ("MinVal", "MaxVal"), "ValR": ("MinValR", "MaxValR"),
              "ValG": ("MinValG", "MaxValG"), "ValB": ("MinValB", "MaxValB")}

_MARKUP = re.compile(
    r"<!--.*?-->"
    r"|<!\[CDATA\[.*?\]\]>"
    r"|<\?.*?\?>"
    r"|<!DOCTYPE[^>]*>"
    r"|</\s*(?P<etag>[^\s>]+)\s*>"
    r"|<(?P<stag>[A-Za-z_][\w:.\-]*)(?P<attrs>(?:\s+[^\s=/>]+\s*=\s*(?:\"[^\"]*\"|'[^']*'))*)\s*(?P<close>/?)>",
    re.S)
_ATTR = re.compile(r"([^\s=/>]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")


class SpecFormatError(Exception):
    pass


class Element:
    __slots__ = ("tag", "attrs", "start", "end", "stag_end", "attr_end", "self_closing",
                 "children", "parent")

    def __init__(self, tag, start):
        self.tag = tag
        self.attrs = {}          # 이름 -> (값, 값 시작 위치, 값 끝 위치)
        self.start = start       # '<' 위치
        self.end = None          # 요소 전체(자식 포함)가 끝난 다음 위치
        self.stag_end = None     # 시작 태그가 끝난 다음 위치
        self.attr_end = None     # 마지막 속성이 끝난 위치 (새 속성을 넣을 자리)
        self.self_closing = False
        self.children = []
        self.parent = None

    def get(self, name, default=None):
        v = self.attrs.get(name)
        return v[0] if v else default

    def __repr__(self):
        return "<%s %s>" % (self.tag, " ".join("%s=%s" % (k, v[0]) for k, v in self.attrs.items()))


def decode_bytes(data):
    """바이트 -> (텍스트, 인코딩 정보). 인코딩 정보로 encode_text 하면 원래 바이트 형식이 된다."""
    bom = b""
    for b in (codecs.BOM_UTF8, codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        if data.startswith(b):
            bom = b
            break
    if bom == codecs.BOM_UTF8:
        return data[len(bom):].decode("utf-8"), ("utf-8", bom)
    if bom == codecs.BOM_UTF16_LE:
        return data[len(bom):].decode("utf-16-le"), ("utf-16-le", bom)
    if bom == codecs.BOM_UTF16_BE:
        return data[len(bom):].decode("utf-16-be"), ("utf-16-be", bom)
    head = data[:200].decode("ascii", "replace")
    m = re.search(r"encoding\s*=\s*[\"']([\w.\-]+)[\"']", head)
    enc = m.group(1).lower() if m else "utf-8"
    try:
        return data.decode(enc), (enc, b"")
    except (LookupError, UnicodeDecodeError):
        try:
            return data.decode("utf-8"), ("utf-8", b"")
        except UnicodeDecodeError:
            return data.decode("cp949", "replace"), ("cp949", b"")


def encode_text(text, encinfo):
    enc, bom = encinfo
    return bom + text.encode(enc)


def newline_of(text):
    return "\r\n" if "\r\n" in text else "\n"


def parse_elements(text):
    """원문 텍스트 -> 루트 Element. 위치 정보를 모두 담는다."""
    root = None
    stack = []
    for m in _MARKUP.finditer(text):
        if m.group("stag"):
            el = Element(m.group("stag"), m.start())
            base = m.start("attrs")
            last = m.start("attrs")
            for am in _ATTR.finditer(m.group("attrs")):
                g = 2 if am.group(2) is not None else 3
                el.attrs[am.group(1)] = (am.group(g), base + am.start(g), base + am.end(g))
                last = base + am.end()
            el.attr_end = last
            el.stag_end = m.end()
            if stack:
                el.parent = stack[-1]
                stack[-1].children.append(el)
            elif root is None:
                root = el
            else:
                raise SpecFormatError("루트 요소가 두 개 이상입니다")
            if m.group("close"):
                el.self_closing = True
                el.end = m.end()
            else:
                stack.append(el)
        elif m.group("etag"):
            if not stack or stack[-1].tag != m.group("etag"):
                raise SpecFormatError("닫는 태그가 맞지 않습니다: </%s> (위치 %d)" % (m.group("etag"), m.start()))
            stack.pop().end = m.end()
    if stack:
        raise SpecFormatError("닫히지 않은 태그가 있습니다: <%s>" % stack[-1].tag)
    if root is None:
        raise SpecFormatError("XML 요소가 없습니다")
    return root


def iter_elements(el):
    yield el
    for c in el.children:
        yield from iter_elements(c)


# ---------------------------------------------------------------- 값 비교 도구
def to_number(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def values_equal(a, b):
    if a is None or b is None:
        return a is None and b is None
    fa, fb = to_number(a), to_number(b)
    if fa is not None and fb is not None:
        return abs(fa - fb) <= 1e-9 * max(1.0, abs(fa), abs(fb))
    return str(a).strip() == str(b).strip()


def pretty_number(v):
    """'12.00000' -> '12', '0.50000' -> '0.5'. 숫자가 아니면 그대로."""
    if v is None:
        return "-"
    s = str(v).strip()
    f = to_number(s)
    if f is None:
        return s
    if "e" in s.lower():
        return repr(f)
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    if s in ("-0", ""):
        s = "0"
    return s


def format_like(new_value, template):
    """사용자가 입력한 숫자를 기존 표기(소수 자릿수)에 맞춘다. 예) 10, '40.00000' -> '10.00000'."""
    f = to_number(new_value)
    if f is None:
        raise ValueError("숫자가 아닙니다: %r" % (new_value,))
    t = str(template).strip() if template is not None else ""
    if "." in t and to_number(t) is not None and "e" not in t.lower():
        decimals = len(t.split(".", 1)[1])
        return "%.*f" % (decimals, f)
    if t and to_number(t) is not None and "." not in t:
        if float(f).is_integer():
            return str(int(f))
    return "%.5f" % f


# ---------------------------------------------------------------- 스펙 모델
class SpecEntry:
    """비교 단위 하나: 노드(GPNODE/PNODE/CNODE) 또는 파라미터(MASTER/SUBMASTER/INSPECTION ...)."""
    __slots__ = ("key", "kind", "el", "path", "tag", "param_key", "order")

    def __init__(self, key, kind, el, path, tag=None, param_key=None, order=0):
        self.key = key            # 매칭 키 (튜플)
        self.kind = kind          # "node" | "param"
        self.el = el
        self.path = path          # ((태그, ID), ...) 노드 경로
        self.tag = tag
        self.param_key = param_key
        self.order = order


class SpecDoc:
    def __init__(self, data, source=""):
        self.source = source
        self.data = data
        self.text, self.encinfo = decode_bytes(data)
        self.root = parse_elements(self.text)
        self.entries = {}      # key -> SpecEntry
        self.order = []        # 문서 순서의 key
        self._index()

    @classmethod
    def from_file(cls, path):
        with open(path, "rb") as f:
            return cls(f.read(), path)

    def _index(self):
        n = [0]

        def add(entry):
            k = entry.key
            if k in self.entries:          # 같은 키가 또 있으면 순번을 붙여 구분
                i = 2
                while k + ("#%d" % i,) in self.entries:
                    i += 1
                k = k + ("#%d" % i,)
                entry.key = k
            entry.order = n[0]
            n[0] += 1
            self.entries[k] = entry
            self.order.append(k)

        def walk(el, path):
            seen = {}
            for c in el.children:
                if c.tag.upper() in NODE_TAGS:
                    # 실제 파일에는 같은 부모 아래 같은 ID 노드가 여러 번 나오기도 한다 (예: CNODE ID="50" 두 개).
                    # 두 번째부터는 순번을 붙여 (태그, ID, 2) 로 구분한다.
                    nid = c.get("ID", "?")
                    occ = seen[(c.tag.upper(), nid)] = seen.get((c.tag.upper(), nid), 0) + 1
                    p = path + (((c.tag.upper(), nid),) if occ == 1 else ((c.tag.upper(), nid, occ),))
                    add(SpecEntry(("N",) + p, "node", c, p, tag=c.tag))
                    walk(c, p)
                elif "ParamKey" in c.attrs:
                    pk = c.get("ParamKey")
                    add(SpecEntry(("P",) + path + ((c.tag, pk),), "param", c, path, tag=c.tag, param_key=pk))
                    walk(c, path)
                else:
                    walk(c, path)
        walk(self.root, ())

    def parent_key(self, key):
        """한 단계 위 노드의 키. 최상위면 None."""
        e = self.entries[key]
        path = e.path if e.kind == "param" else e.path[:-1]
        return ("N",) + path if path else None


# ---------------------------------------------------------------- 형식 보존 수정
class Edit:
    __slots__ = ("start", "end", "text", "seq")

    def __init__(self, start, end, text, seq=0):
        self.start, self.end, self.text, self.seq = start, end, text, seq


def apply_edits(text, edits):
    """겹치지 않는 편집들을 뒤에서부터 적용. 같은 위치 삽입은 seq 순서대로 앞->뒤로 놓인다."""
    edits = sorted(edits, key=lambda e: (e.start, e.end, e.seq), reverse=True)
    prev_start = None
    for e in edits:
        if prev_start is not None and e.end > prev_start:
            raise SpecFormatError("수정 위치가 겹칩니다")
        text = text[:e.start] + e.text + text[e.end:]
        prev_start = e.start
    return text


def set_attr_edit(el, name, raw_value):
    """속성값 바꾸기(없으면 추가) 편집 하나."""
    if name in el.attrs:
        _, s, e = el.attrs[name]
        return Edit(s, e, raw_value)
    return Edit(el.attr_end, el.attr_end, ' %s="%s"' % (name, raw_value))


def _line_block(text, el):
    """요소를 줄 단위 블록으로: (블록 시작, 블록 끝). 앞이 공백뿐이면 줄 처음부터, 뒤 줄바꿈 포함."""
    ls = text.rfind("\n", 0, el.start) + 1
    start = ls if text[ls:el.start].strip() == "" else el.start
    end = el.end
    j = end
    while j < len(text) and text[j] in " \t":
        j += 1
    if text.startswith("\r\n", j):
        end = j + 2
    elif text.startswith("\n", j):
        end = j + 1
    return start, end


def remove_element_edit(text, el):
    s, e = _line_block(text, el)
    return Edit(s, e, "")


def insert_element_edit(target_text, target_parent, after_el, sample_text, sample_el, seq=0):
    """견본의 요소(sample_el)를 대상 문서의 target_parent 안, after_el 뒤(없으면 맨 앞)에 넣는다."""
    if target_parent.self_closing:
        raise SpecFormatError("자식을 넣을 수 없는 요소입니다: %r" % target_parent)
    s, e = _line_block(sample_text, sample_el)
    block = sample_text[s:e]
    if not block.endswith("\n"):
        block = block + "\n"
    nl = newline_of(target_text)
    block = block.replace("\r\n", "\n").replace("\n", nl)
    if after_el is not None:
        pos = _line_block(target_text, after_el)[1]
        if target_text[pos - 1:pos] != "\n":     # 같은 줄에 다른 내용이 이어지는 특이 형식
            block = nl + block.rstrip("\r\n")
    else:
        pos = target_parent.stag_end
        j = pos
        while j < len(target_text) and target_text[j] in " \t":
            j += 1
        if target_text.startswith("\r\n", j):
            pos = j + 2
        elif target_text.startswith("\n", j):
            pos = j + 1
        else:
            block = nl + block
    return Edit(pos, pos, block, seq)
