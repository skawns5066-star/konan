"""Updater.exe: ParamChecker.exe 가 끝나기를 기다렸다가 새 exe 로 바꾸고 다시 실행한다.

순서: 프로그램 종료 대기 -> 기존 exe 를 backup\\exe 에 보관 -> 새 exe 복사 -> 확인(--selftest) -> 재시작
실패하면 이전 exe 로 되돌리고 다시 실행하며, 모든 과정을 logs\\updater_YYYY-MM-DD.log 에 남긴다.
Qt 를 쓰지 않는 작은 프로그램이다.
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime

LOG_DIR = None


def log(msg):
    line = "[%s] %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        d = LOG_DIR or os.path.dirname(os.path.abspath(sys.argv[0]))
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "updater_%s.log" % datetime.now().strftime("%Y-%m-%d")), "a",
                  encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def wait_pid(pid, timeout=60):
    if sys.platform.startswith("win"):
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x00100000, False, int(pid))     # SYNCHRONIZE
        if h:
            k32.WaitForSingleObject(h, int(timeout * 1000))
            k32.CloseHandle(h)
        return
    end = time.time() + timeout
    while time.time() < end:
        try:
            os.kill(int(pid), 0)
        except OSError:
            return
        time.sleep(0.3)


def retry(fn, tries=40, delay=0.5):
    last = None
    for _ in range(tries):
        try:
            return fn()
        except OSError as e:          # 백신/탐색기 때문에 잠깐 잠겨 있을 수 있다
            last = e
            time.sleep(delay)
    raise last


def start(exe):
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([exe], cwd=os.path.dirname(exe), close_fds=True, creationflags=flags)


def selftest(exe):
    try:
        r = subprocess.run([exe, "--selftest"], cwd=os.path.dirname(exe), timeout=120,
                           capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0, (r.stdout or b"").decode("utf-8", "replace").strip()
    except Exception as e:      # noqa: BLE001 - 어떤 이유든 실패로 본다
        return False, str(e)


def main(argv=None):
    global LOG_DIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--target", required=True)
    ap.add_argument("--new", required=True)
    ap.add_argument("--backup", required=True)
    ap.add_argument("--logs", default=None)
    ap.add_argument("--old-version", default="old")
    ap.add_argument("--new-version", default="new")
    ap.add_argument("--no-start", action="store_true", help="테스트용: 교체 후 실행하지 않음")
    ap.add_argument("--no-selftest", action="store_true")
    a = ap.parse_args(argv)
    LOG_DIR = a.logs
    log("업데이트 시작: %s -> %s (target=%s)" % (a.old_version, a.new_version, a.target))
    if a.pid:
        wait_pid(a.pid)
    backup_file = None
    try:
        if not os.path.isfile(a.new):
            raise OSError("새 exe 가 없습니다: %s" % a.new)
        os.makedirs(a.backup, exist_ok=True)
        if os.path.isfile(a.target):
            backup_file = os.path.join(a.backup, "ParamChecker_%s_%s.exe" % (
                a.old_version, datetime.now().strftime("%Y%m%d_%H%M%S")))
            retry(lambda: shutil.copy2(a.target, backup_file))
            log("기존 exe 백업: %s" % backup_file)
        retry(lambda: shutil.copy2(a.new, a.target))
        if sha(a.new) != sha(a.target):
            raise OSError("복사한 exe 가 새 exe 와 다릅니다")
        if not a.no_selftest:
            ok, out = selftest(a.target)
            if not ok:
                raise OSError("새 exe 실행 확인 실패: %s" % out)
            log("새 exe 확인: %s" % out)
        log("업데이트 성공: %s" % a.new_version)
        try:
            shutil.rmtree(os.path.dirname(a.new), ignore_errors=True)
        except OSError:
            pass
        code = 0
    except Exception as e:   # noqa: BLE001
        log("업데이트 실패: %s" % e)
        code = 1
        if backup_file and os.path.isfile(backup_file):
            try:
                retry(lambda: shutil.copy2(backup_file, a.target))
                log("이전 exe 로 복구함: %s" % backup_file)
            except OSError as e2:
                log("복구 실패!: %s" % e2)
                code = 2
    try:   # 다음 실행 때 결과를 화면에 알려 주기 위한 표시 파일
        import json
        with open(os.path.join(os.path.dirname(a.target), "update_result.json"), "w", encoding="utf-8") as f:
            json.dump({"code": code, "old": a.old_version, "new": a.new_version,
                       "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}, f)
    except OSError:
        pass
    if not a.no_start and os.path.isfile(a.target):
        try:
            start(a.target)
        except OSError as e:
            log("재시작 실패: %s" % e)
    return code


if __name__ == "__main__":
    sys.exit(main())
