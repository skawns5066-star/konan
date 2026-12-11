"""ID / ParamKey -> 영어 이름 변환 (SpecTreeNode.xml, SpecParameter.xml).

한국어 이름은 쓰지 않는다: LangCode 가 붙은 항목은 LangCode="0"(English) 만 읽는다.
매핑에 없는 ID/키는 'ID_99', 'Key_1234' 처럼 숫자로 표시하고 절대 오류로 멈추지 않는다.
"""
import os
import xml.etree.ElementTree as ET

ENGLISH_LANG = "0"
KEY_ATTRS = ("ParamKey", "Key", "KEY", "ParamID", "ID", "Id", "id")
NODE_ID_ATTRS = ("ID", "Id", "id", "NodeID", "NodeId", "Key")
NAME_ATTRS = ("Name", "NAME", "EngName", "EnglishName", "English", "ParamName", "NodeName",
              "Text", "Caption", "Desc", "Description", "Value", "Str", "String")
LANG_ATTRS = ("LangCode", "LANGCODE", "Langcode", "LanguageCode", "Lang")
LEVELS = ("GPNODE", "PNODE", "CNODE")


def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _first(el, names):
    for n in names:
        v = el.get(n)
        if v is not None and str(v).strip() != "":
            return str(v).strip()
    return None


def _level_of(el):
    """요소가 gpnode/pnode/cnode 중 무엇인지 (태그 이름 또는 Type/Level 속성으로)."""
    cands = [_local(el.tag)]
    for a in ("Type", "TYPE", "Level", "NodeType", "Kind", "Depth"):
        if el.get(a) is not None:
            cands.append(el.get(a))
    for c in cands:
        s = str(c).upper()
        if "GPNODE" in s or s in ("0", "GP", "GRANDPARENT"):
            return "GPNODE"
        if "CNODE" in s or s in ("2", "C", "CHILD"):
            return "CNODE"
        if "PNODE" in s or s in ("1", "P", "PARENT"):
            return "PNODE"
    return None


def _lang_of(el, parents):
    cur = el
    while cur is not None:
        v = _first(cur, LANG_ATTRS)
        if v is not None:
            return v
        cur = parents.get(cur)
    return None


def _name_of(el):
    """요소 자신의 이름 속성, 없으면 LangCode=0 인 자식/Name 자식의 글자."""
    n = _first(el, NAME_ATTRS)
    if n:
        return n
    for c in list(el):
        lang = _first(c, LANG_ATTRS)
        if lang is not None and lang != ENGLISH_LANG:
            continue
        if lang == ENGLISH_LANG or _local(c.tag).lower() in ("name", "engname", "english", "text"):
            n = _first(c, NAME_ATTRS) or (c.text or "").strip()
            if n:
                return n
    if len(el) == 0 and el.text and el.text.strip():
        return el.text.strip()
    return None


class NameMapper:
    def __init__(self, tree_path=None, param_path=None):
        self.node_global = {lv: {} for lv in LEVELS}   # 단계별 ID -> 이름
        self.node_scoped = {}                          # (("GPNODE",id),("PNODE",id),...) -> 이름
        self.params = {}                               # ParamKey -> 이름
        self.errors = []
        if tree_path:
            self.load_tree(tree_path)
        if param_path:
            self.load_params(param_path)

    # ---------- 읽기
    def _parse(self, path):
        if not path or not os.path.isfile(path):
            self.errors.append("매핑 파일 없음: %s" % path)
            return None
        try:
            return ET.parse(path).getroot()
        except (ET.ParseError, OSError) as e:
            self.errors.append("매핑 파일 읽기 실패: %s (%s)" % (path, e))
            return None

    def load_tree(self, path):
        root = self._parse(path)
        if root is None:
            return
        parents = {c: p for p in root.iter() for c in p}

        def walk(el, scope, inherited=None):
            # <gpnode><node ID="1" Name="Unit"/></gpnode> 처럼 단계 묶음 아래 node 들이 있는 형식도 읽는다
            lv = _level_of(el) or inherited
            new_scope = scope
            child_inherit = None
            if lv and _first(el, NODE_ID_ATTRS) is None:
                child_inherit = lv          # ID 없는 묶음 요소: 자식들이 이 단계의 노드
                lv = None
            if lv:
                nid = _first(el, NODE_ID_ATTRS)
                lang = _lang_of(el, parents)
                name = _name_of(el)
                if nid is not None:
                    new_scope = tuple(s for s in scope if LEVELS.index(s[0]) < LEVELS.index(lv)) + ((lv, nid),)
                    if name and (lang is None or lang == ENGLISH_LANG):
                        self.node_global[lv].setdefault(nid, name)
                        self.node_scoped.setdefault(new_scope, name)
            for c in list(el):
                walk(c, new_scope, child_inherit)
        walk(root, ())

    def load_params(self, path):
        root = self._parse(path)
        if root is None:
            return
        parents = {c: p for p in root.iter() for c in p}
        for el in root.iter():
            lang = _lang_of(el, parents)
            if lang is not None and lang != ENGLISH_LANG:
                continue
            key = None
            cur = el
            while cur is not None and key is None:
                key = _first(cur, KEY_ATTRS)
                cur = parents.get(cur)
            if key is None:
                continue
            name = _first(el, NAME_ATTRS)
            if not name and len(el) == 0 and el.text and el.text.strip():
                name = el.text.strip()
            if name and name != key:
                self.params.setdefault(key, name)

    # ---------- 변환
    def node_name(self, path):
        """path: (("GPNODE","1"),("PNODE","1"),("CNODE","12")) 의 마지막 노드 이름."""
        lv, nid = path[-1][0], path[-1][1]
        norm = tuple((x[0].upper(), x[1]) for x in path)
        n = self.node_scoped.get(norm) or self.node_global.get(lv.upper(), {}).get(nid) or "ID_%s" % nid
        if len(path[-1]) > 2:          # 같은 ID 노드가 또 있을 때: 'SR All(2)'
            n = "%s(%s)" % (n, path[-1][2])
        return n

    def path_name(self, path):
        return "_".join(self.node_name(path[:i + 1]) for i in range(len(path)))

    def param_name(self, key):
        return self.params.get(str(key)) or "Key_%s" % key
