"""프로그램 / 데이터 폴더 위치.

  ParamChecker\\ParamChecker.exe, Updater.exe, version.txt
  ParamChecker\\data\\     설정·언어·매핑·견본 (업데이트해도 건드리지 않음)
  ParamChecker\\backup\\   수정 전 원본 백업, 이전 exe
  ParamChecker\\logs\\     날짜별 로그
환경변수 PARAMCHECKER_HOME 으로 바꿀 수 있다 (개발/테스트용).
"""
import os
import sys


def app_dir():
    env = os.environ.get("PARAMCHECKER_HOME")
    if env:
        return os.path.abspath(env)
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource_dir():
    """exe 안에 묶인 기본 자료 (언어 파일, 기본 견본, 기본 매핑)."""
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "resources")


def data_dir():
    return os.path.join(app_dir(), "data")


def config_path():
    return os.path.join(data_dir(), "config.json")


def lang_dir():
    return os.path.join(data_dir(), "lang")


def mapping_dir():
    return os.path.join(data_dir(), "mapping")


def specs_dir():
    return os.path.join(data_dir(), "specs")


def logs_dir():
    return os.path.join(app_dir(), "logs")


def backup_root():
    return os.path.join(app_dir(), "backup")


def is_unc(path):
    return str(path).startswith("\\\\") or str(path).startswith("//")
