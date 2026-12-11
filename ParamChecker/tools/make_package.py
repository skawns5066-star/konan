"""build.bat 이 부른다: version.txt 를 만들고 dist 아래에 설치본 / 업데이트 폴더용 패키지를 만든다.

  dist\\ParamChecker\\                     PC 에 처음 설치할 폴더 (exe 2개 + version.txt + CHANGELOG.md)
  dist\\update_package\\ParamChecker\\     공유 폴더(\\\\192.168.0.5\\Pixel\\konan\\) 에 그대로 올릴 폴더
      app\\ mapping\\ lang\\ specs\\
"""
import os
import shutil
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from paramchecker.version import __version__  # noqa: E402


def copy_tree_files(src, dst, exts):
    if not os.path.isdir(src):
        return 0
    n = 0
    for fn in os.listdir(src):
        if os.path.splitext(fn)[1].lower() in exts:
            os.makedirs(dst, exist_ok=True)
            shutil.copy2(os.path.join(src, fn), os.path.join(dst, fn))
            n += 1
    return n


def main():
    with open(os.path.join(HERE, "version.txt"), "w", encoding="utf-8") as f:
        f.write(__version__ + "\n")
    if len(sys.argv) > 1 and sys.argv[1] == "--version-only":
        print(__version__)
        return 0
    dist = os.path.join(HERE, "dist")
    exe, upd = os.path.join(dist, "ParamChecker.exe"), os.path.join(dist, "Updater.exe")
    for p in (exe, upd):
        if not os.path.isfile(p):
            print("없음: %s (PyInstaller 빌드 실패?)" % p)
            return 1
    inst = os.path.join(dist, "ParamChecker")
    pkg = os.path.join(dist, "update_package", "ParamChecker")
    for d in (inst, os.path.join(dist, "update_package")):
        shutil.rmtree(d, ignore_errors=True)
    app = os.path.join(pkg, "app")
    for d in (inst, app):
        os.makedirs(d)
        for p in (exe, upd, os.path.join(HERE, "version.txt"), os.path.join(HERE, "CHANGELOG.md")):
            shutil.copy2(p, d)
    copy_tree_files(os.path.join(HERE, "resources", "mapping"), os.path.join(pkg, "mapping"), {".xml"})
    copy_tree_files(os.path.join(HERE, "resources", "lang"), os.path.join(pkg, "lang"), {".json"})
    share_specs = os.path.join(HERE, "share_specs")      # 공유할 견본을 여기 두면 패키지에 들어간다
    if os.path.isdir(share_specs):
        shutil.copytree(share_specs, os.path.join(pkg, "specs"))
    else:
        # 기본 견본(resources\\defaults\\TOP.zip, BOTTOM.zip)을 공유용 '기본 견본' 으로 넣는다
        from paramchecker import samples
        for cat in (samples.CAT_CORRECT, samples.CAT_RELAX):
            os.makedirs(os.path.join(pkg, "specs", cat))
        samples.import_default_zips(root=os.path.join(pkg, "specs"))
    print("버전 %s" % __version__)
    print("설치본      : %s" % inst)
    print("업데이트 폴더: %s" % pkg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
