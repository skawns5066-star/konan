"""UI 문구 번역. 문구는 data\\lang\\{ko,zh-TW,vi}.json 에 있다 (번역 수정은 그 파일만 고치면 됨).

data 쪽 파일에 없는 키는 프로그램에 묶인 기본 언어 파일 -> 한국어 순서로 찾는다.
파라미터·노드 이름은 번역하지 않는다 (항상 영어).
"""
import json
import os

from . import paths

LANGS = {"ko": "한국어", "zh-TW": "繁體中文", "vi": "Tiếng Việt"}
_cur = {"lang": "ko"}
_cache = {}


def _load(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
        return {k: v for k, v in d.items() if isinstance(v, str)}
    except (OSError, ValueError):
        return {}


def table(lang):
    if lang not in _cache:
        d = {}
        d.update(_load(os.path.join(paths.resource_dir(), "lang", "ko.json")))
        if lang != "ko":
            d.update(_load(os.path.join(paths.resource_dir(), "lang", lang + ".json")))
        d.update(_load(os.path.join(paths.lang_dir(), "ko.json")) if lang == "ko" else {})
        if lang != "ko":
            d.update(_load(os.path.join(paths.lang_dir(), lang + ".json")))
        _cache[lang] = d
    return _cache[lang]


def reload():
    _cache.clear()


def set_lang(lang):
    _cur["lang"] = lang if lang in LANGS else "ko"


def get_lang():
    return _cur["lang"]


def t(key, **kw):
    s = table(_cur["lang"]).get(key, key)
    if kw:
        try:
            s = s.format(**kw)
        except (KeyError, IndexError, ValueError):
            pass
    return s


def install_defaults():
    """data\\lang 에 언어 파일이 없으면 기본 파일을 복사해 둔다 (현장에서 번역을 고칠 수 있게)."""
    os.makedirs(paths.lang_dir(), exist_ok=True)
    for code in LANGS:
        dst = os.path.join(paths.lang_dir(), code + ".json")
        src = os.path.join(paths.resource_dir(), "lang", code + ".json")
        if not os.path.isfile(dst) and os.path.isfile(src):
            with open(src, "rb") as f, open(dst, "wb") as g:
                g.write(f.read())
