"""견본 수정 화면용: 견본 XML 의 값 목록 만들기 / 값 바꿔서 저장(형식 보존)."""
import os

from .compare import LIGHTS, SPEC_FILE
from .fixer import write_bytes_safely
from .xmlspec import (MIN_MAX_OF, VALUE_ATTRS, CHANNEL_OF, SpecDoc, apply_edits, encode_text,
                      format_like, set_attr_edit, to_number)


class EditRow:
    __slots__ = ("light", "path", "key", "attr", "value", "min", "max", "name", "node_name", "param_key")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    @property
    def light_no(self):
        return LIGHTS.index(self.light) + 1

    def label(self, light_text):
        if self.attr == "NodeCheck":
            return "[%s] %s (NodeCheck)" % (light_text, self.name)
        ch = CHANNEL_OF.get(self.attr, "")
        return "[%s] %s%s" % (light_text, self.name, " (%s)" % ch if ch else "")

    def out_of_range(self, value):
        f = to_number(value)
        lo, hi = to_number(self.min), to_number(self.max)
        if f is None:
            return False
        return (lo is not None and f < lo - 1e-9) or (hi is not None and f > hi + 1e-9)


def rows_for_side(side_dir, mapper):
    rows = []
    for light in LIGHTS:
        p = os.path.join(side_dir, light, SPEC_FILE)
        if not os.path.isfile(p):
            continue
        doc = SpecDoc.from_file(p)
        for key in doc.order:
            e = doc.entries[key]
            node_name = mapper.path_name(e.path) if e.path else ""
            if e.kind == "node":
                if "NodeCheck" in e.el.attrs:
                    rows.append(EditRow(light=light, path=p, key=key, attr="NodeCheck",
                                        value=e.el.get("NodeCheck"), min="0", max="1",
                                        name=node_name, node_name=node_name))
                continue
            pname = mapper.param_name(e.param_key)
            full = (node_name + "_" + pname) if node_name else pname
            for a in VALUE_ATTRS:
                if a in e.el.attrs:
                    lo, hi = MIN_MAX_OF[a]
                    rows.append(EditRow(light=light, path=p, key=key, attr=a, value=e.el.get(a),
                                        min=e.el.get(lo), max=e.el.get(hi), name=full,
                                        node_name=node_name, param_key=e.param_key))
    return rows


def save_changes(changes):
    """changes: [(EditRow, 새 값 문자열)] -> 바뀐 파일 경로 목록. 파일별로 형식 보존 저장."""
    by_file = {}
    for row, val in changes:
        by_file.setdefault(row.path, []).append((row, val))
    saved = []
    for path, lst in by_file.items():
        doc = SpecDoc.from_file(path)
        edits = []
        for row, val in lst:
            el = doc.entries[row.key].el
            edits.append(set_attr_edit(el, row.attr, format_like(val, el.get(row.attr))))
        data = encode_text(apply_edits(doc.text, edits), doc.encinfo)
        SpecDoc(data)       # 결과가 올바른 XML 인지 확인
        write_bytes_safely(path, data)
        saved.append(path)
    return saved
