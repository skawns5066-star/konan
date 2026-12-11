"""날짜별 로그 파일 (logs\\YYYY-MM-DD.log). 체크/수정/과검 적용/견본 관리/업데이트를 모두 남긴다."""
import os
from datetime import datetime

from . import paths

_context = {"pc": ""}


def set_context(pc_text):
    """로그 줄마다 붙는 PC 정보 (예: '192.168.0.23 3호기 BOTTOM')."""
    _context["pc"] = pc_text


def log(action, message="", lines=(), folder=None):
    folder = folder or paths.logs_dir()
    now = datetime.now()
    try:
        os.makedirs(folder, exist_ok=True)
        p = os.path.join(folder, now.strftime("%Y-%m-%d") + ".log")
        with open(p, "a", encoding="utf-8") as f:
            f.write("[%s] %-12s | PC %s | %s\n" % (now.strftime("%Y-%m-%d %H:%M:%S"), action,
                                                   _context["pc"] or "-", message))
            for ln in lines:
                f.write("    %s\n" % ln)
        return p
    except OSError:
        return None
