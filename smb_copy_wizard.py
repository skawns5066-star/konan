"""윈도우 11 SMB 네트워크 모델 폴더 단계별 복사(Wizard) 프로그램.

모델명 입력 -> 원본 선택 -> 1차 확인 -> 대상 선택 -> 2차 최종 확인 -> 복사 진행/결과
표준 라이브러리(tkinter, shutil, threading)만 사용한다.

- 모든 로그는 화면과 함께 파일(프로그램 폴더의 logs\\copy_log_YYYYMMDD.txt)에 저장된다.
- 복사는 덮어쓰기가 아니라 교체 방식이다. 대상 PC의 같은 모델 폴더(INSPECT_SPEC은 <모델명>-NN 전부)를
  모두 삭제한 뒤 원본을 복사한다. INSPECT_SPEC은 원본의 가장 높은 번호 폴더를 대상의 <모델명>-00 으로 만든다.
  원본 PC는 가장 높은 번호 폴더를 그대로 두고, 이전 번호 폴더만
  복사가 모두 성공한 뒤 삭제한다.
- 안전을 위해 새 복사본을 임시 이름(.tmp_copy)으로 먼저 복사하고, 성공한 뒤에만 기존 폴더를 삭제하고
  이름을 바꾼다. 복사 도중 오류가 나면 대상의 기존 폴더는 그대로 남는다.
- 복사/삭제 중 창을 닫으려 하면 경고한다.
- 화면/팝업/로그 문구는 한국어(ko)와 중국어 번체(zh)를 지원한다 (Step 1 상단에서 선택).
"""
import datetime
import os
import queue
import re
import shutil
import stat
import threading
import tkinter as tk
from tkinter import messagebox, ttk

# 장비 종류별 PC 목록. 원본과 대상은 같은 종류 안에서만 고른다.
PC_GROUPS = {
    "STRIP": [
        ("1호기 탑1", "192.168.0.11"),
        ("1호기 탑2", "192.168.0.12"),
        ("1호기 바텀", "192.168.0.13"),
        ("2호기 탑1", "192.168.0.16"),
        ("2호기 탑2", "192.168.0.17"),
        ("2호기 바텀", "192.168.0.18"),
        ("3호기 탑1", "192.168.0.21"),
        ("3호기 탑2", "192.168.0.22"),
        ("3호기 바텀", "192.168.0.23"),
    ],
    "UNIT": [
        ("1호기 탑", "192.168.0.26"),
        ("1호기 바텀", "192.168.0.27"),
        ("2호기 탑", "192.168.0.31"),
        ("2호기 바텀", "192.168.0.32"),
    ],
}

# 항목명 -> (공유명, 하위 폴더, 모델명 접미사)
ITEMS = {
    "INSPECT_SPEC": ("PxInventory", "INSPECT_SPEC", "-00"),
    "LIGHT_SPEC": ("PxInventory", "LIGHT_SPEC", ""),
    "PxRepository": ("PxRepository", "", ""),
}


# ---------------------------------------------------------------------------
# 다국어 문구 (ko: 한국어, zh: 中文 繁體). 문구 수정은 이 표에서만 한다.
# ---------------------------------------------------------------------------
LANG = "ko"

STRINGS = {
    "ko": {
        "title": "SMB 모델 폴더 복사 마법사",
        "step1_header": "[Step 1] 모델명 입력 및 원본 선택",
        "lang_label": "언어 / 語言",
        "group_label": "장비 종류",
        "src_model_label": "원본 모델명 (예: 7P05-T33, '-00'은 입력하지 않습니다)",
        "dst_model_label": "대상 모델명 (다른 모델로 복사할 때만 입력, 예: 7P05-R96 / 비우면 원본과 동일)",
        "items_label": "복사할 항목",
        "src_pc_label": "원본 PC",
        "next": "다음",
        "prev": "이전",
        "select_all": "전체 선택",
        "deselect_all": "전체 해제",
        "warn_title": "입력 확인",
        "err_model_empty": "모델명을 입력하세요.",
        "err_model_chars": "모델명에 사용할 수 없는 문자가 있습니다.",
        "err_items": "복사할 항목을 하나 이상 선택하세요.",
        "err_src_pc": "원본 PC를 선택하세요.",
        "confirm1_title": "1차 확인",
        "confirm1_msg": "[{group}] {src}의 [{items}] 항목을 복사하시겠습니까?",
        "confirm1_model": "모델명: {src} -> {dst}",
        "close_title": "진행 중",
        "close_msg": "복사/삭제 작업이 진행 중입니다.\n지금 닫으면 작업이 중간에 끊겨 "
                     "대상 폴더가 불완전한 상태로 남을 수 있습니다.\n\n정말 닫을까요?",
        "step3_header": "[Step 3] 대상 PC 선택",
        "err_targets": "대상 PC를 하나 이상 선택하세요.",
        "src_in_targets_title": "확인",
        "src_in_targets_msg": "원본 PC가 대상에 포함되어 있습니다.\n원본 PC는 복사에서 제외됩니다. 계속할까요?",
        "err_no_targets": "복사할 대상 PC가 없습니다.",
        "confirm2_title": "2차 최종 확인",
        "confirm2_msg": "[{group}] {src}의 [{items}]을 대상 PC [{targets}]로 복사하시겠습니까?",
        "step5_header": "[Step 5] 복사 진행",
        "log_file": "로그 파일: {path}",
        "log_unavailable": "저장 불가",
        "close_btn": "종료",
        "restart_btn": "처음으로",
        "err_src_none": "원본에 '{model}-NN' 폴더가 없습니다",
        "err_src_list": "원본 폴더 목록을 읽지 못했습니다: {e}",
        "err_dst_list": "대상 폴더 목록을 읽지 못했습니다: {e}",
        "copy_start": "복사 시작 | 장비: {group} | 모델명: {src} -> {dst} | 원본: {pc}",
        "items_line": "항목: {items} | 대상: {targets}",
        "plan_cannot": "{pc} {item}: 복사 불가 - {err}",
        "plan_prefix": "[계획] {text}",
        "delete_existing": "기존 삭제: {names}",
        "no_existing": "기존 폴더 없음",
        "plan_line": "{pc} {item}: 원본 {s} -> 대상 {d} ({dele})",
        "warn_src_list": "[경고] 원본 {pc} 이전 번호 폴더 목록을 읽지 못해 삭제하지 않습니다: {e}",
        "src_text": "\n\n[원본 PC] {pc}의 INSPECT_SPEC 이전 번호 폴더를 삭제합니다 "
                    "({keep}만 남김, 복사가 모두 성공한 뒤에만 삭제):\n- {names}",
        "log_src_plan": "[계획] 원본 이전 번호 삭제 예정 {pc}: {names} ({keep}만 남김)",
        "plan_title": "복사 계획 확인",
        "plan_body": "대상 PC의 기존 폴더를 모두 삭제한 뒤 원본을 복사합니다 (덮어쓰기가 아닙니다).\n"
                     "삭제한 폴더는 복구할 수 없습니다. 원본 폴더의 가장 높은 번호는 변경되지 않습니다.\n"
                     "새 복사본이 정상 복사된 뒤에만 기존 폴더를 삭제합니다.\n\n",
        "plan_tail": "\n\n이대로 진행할까요?",
        "cancelled_log": "[취소] 복사 계획 확인에서 사용자가 복사를 취소했습니다.",
        "cancelled_done": "복사가 취소되었습니다. 성공 0건, 실패 0건",
        "fail_plan": "[실패] {item}: {pc} - 원인: {err}",
        "ok_copy": "[성공] {item}: {src} -> {dst}",
        "del_existing": "[삭제] {pc}: 기존 폴더 {names}",
        "fail_copy": "[실패] {item}: {src} -> {dst} - 원인: {err}",
        "skip_src_del": "[삭제 건너뜀] INSPECT_SPEC 복사 실패가 있어 원본의 이전 번호 폴더를 삭제하지 않았습니다.",
        "del_src_ok": "[삭제] 원본 {pc}: {path}",
        "del_src_fail": "[삭제 실패] 원본 {pc}: {path} - 원인: {err}",
        "done": "완료: 성공 {ok}건, 실패 {fail}건",
        "err_src_missing": "원본 폴더가 없습니다: {src}",
        "err_replace_delete": "기존 폴더 삭제 실패 ({details}). 새 복사본은 '{tmp}'에 남아 있습니다",
        "err_partial_copy": "일부 파일 복사 실패 {n}건 ({first}{more})",
        "err_more": " 외 {n}건",
        "err_permission": "{e} (파일이 사용 중이거나 권한이 없습니다. 검사 프로그램을 종료했는지 확인하세요)",
    },
    "zh": {
        "title": "SMB 型號資料夾複製精靈",
        "step1_header": "[步驟 1] 輸入型號並選擇來源",
        "lang_label": "언어 / 語言",
        "group_label": "設備類型",
        "src_model_label": "來源型號 (例: 7P05-T33，請勿輸入 '-00')",
        "dst_model_label": "目標型號 (僅在複製到其他型號時輸入，例: 7P05-R96 / 留空則與來源相同)",
        "items_label": "要複製的項目",
        "src_pc_label": "來源 PC",
        "next": "下一步",
        "prev": "上一步",
        "select_all": "全選",
        "deselect_all": "全部取消",
        "warn_title": "輸入確認",
        "err_model_empty": "請輸入型號。",
        "err_model_chars": "型號含有不可使用的字元。",
        "err_items": "請至少選擇一個要複製的項目。",
        "err_src_pc": "請選擇來源 PC。",
        "confirm1_title": "第一次確認",
        "confirm1_msg": "是否複製 [{group}] {src} 的 [{items}] 項目?",
        "confirm1_model": "型號: {src} -> {dst}",
        "close_title": "進行中",
        "close_msg": "複製/刪除作業進行中。\n現在關閉會使作業中途中斷，"
                     "目標資料夾可能處於不完整狀態。\n\n確定要關閉嗎?",
        "step3_header": "[步驟 3] 選擇目標 PC",
        "err_targets": "請至少選擇一台目標 PC。",
        "src_in_targets_title": "確認",
        "src_in_targets_msg": "來源 PC 包含在目標中。\n來源 PC 將從複製中排除。要繼續嗎?",
        "err_no_targets": "沒有可複製的目標 PC。",
        "confirm2_title": "第二次最終確認",
        "confirm2_msg": "是否將 [{group}] {src} 的 [{items}] 複製到目標 PC [{targets}]?",
        "step5_header": "[步驟 5] 複製進行中",
        "log_file": "記錄檔: {path}",
        "log_unavailable": "無法儲存",
        "close_btn": "結束",
        "restart_btn": "回到開頭",
        "err_src_none": "來源沒有 '{model}-NN' 資料夾",
        "err_src_list": "無法讀取來源資料夾清單: {e}",
        "err_dst_list": "無法讀取目標資料夾清單: {e}",
        "copy_start": "開始複製 | 設備: {group} | 型號: {src} -> {dst} | 來源: {pc}",
        "items_line": "項目: {items} | 目標: {targets}",
        "plan_cannot": "{pc} {item}: 無法複製 - {err}",
        "plan_prefix": "[計畫] {text}",
        "delete_existing": "刪除既有: {names}",
        "no_existing": "無既有資料夾",
        "plan_line": "{pc} {item}: 來源 {s} -> 目標 {d} ({dele})",
        "warn_src_list": "[警告] 無法讀取來源 {pc} 的舊編號資料夾清單，因此不刪除: {e}",
        "src_text": "\n\n[來源 PC] 將刪除 {pc} 的 INSPECT_SPEC 舊編號資料夾 "
                    "(僅保留 {keep}，全部複製成功後才刪除):\n- {names}",
        "log_src_plan": "[計畫] 預定刪除來源舊編號資料夾 {pc}: {names} (僅保留 {keep})",
        "plan_title": "複製計畫確認",
        "plan_body": "將先刪除目標 PC 的既有資料夾，再複製來源 (不是覆蓋)。\n"
                     "刪除的資料夾無法復原。來源資料夾的最高編號不會變更。\n"
                     "僅在新複本複製成功後才會刪除既有資料夾。\n\n",
        "plan_tail": "\n\n要依此執行嗎?",
        "cancelled_log": "[取消] 使用者在複製計畫確認中取消了複製。",
        "cancelled_done": "已取消複製。成功 0 件，失敗 0 件",
        "fail_plan": "[失敗] {item}: {pc} - 原因: {err}",
        "ok_copy": "[成功] {item}: {src} -> {dst}",
        "del_existing": "[刪除] {pc}: 既有資料夾 {names}",
        "fail_copy": "[失敗] {item}: {src} -> {dst} - 原因: {err}",
        "skip_src_del": "[略過刪除] INSPECT_SPEC 複製有失敗，因此未刪除來源的舊編號資料夾。",
        "del_src_ok": "[刪除] 來源 {pc}: {path}",
        "del_src_fail": "[刪除失敗] 來源 {pc}: {path} - 原因: {err}",
        "done": "完成: 成功 {ok} 件，失敗 {fail} 件",
        "err_src_missing": "來源資料夾不存在: {src}",
        "err_replace_delete": "刪除既有資料夾失敗 ({details})。新複本保留在 '{tmp}'",
        "err_partial_copy": "部分檔案複製失敗 {n} 件 ({first}{more})",
        "err_more": " 等另外 {n} 件",
        "err_permission": "{e} (檔案使用中或沒有權限。請確認檢查程式已關閉)",
    },
}


def tr(key, **kw):
    """현재 언어(LANG)의 문구를 반환. 형식 인자가 있으면 채워 넣는다."""
    text = STRINGS[LANG][key]
    return text.format(**kw) if kw else text


def pc_label(pc):
    name = pc[0]
    if LANG == "zh":  # 호기 -> 號機, 탑 -> Top, 바텀 -> Bottom
        name = name.replace("호기", "號機").replace("탑", "Top").replace("바텀", "Bottom")
    return f"{name}({pc[1]})"


def build_path(ip, item, model):
    """항목별 UNC 경로 생성."""
    share, sub, suffix = ITEMS[item]
    parts = [rf"\\{ip}", share]
    if sub:
        parts.append(sub)
    parts.append(model + suffix)
    return "\\".join(parts)


def inspect_dir(ip):
    """INSPECT_SPEC 상위 폴더 UNC 경로."""
    share, sub, _ = ITEMS["INSPECT_SPEC"]
    return rf"\\{ip}\{share}\{sub}"


def list_revisions(parent_dir, model):
    """parent_dir 안의 <모델명>-NN 폴더 이름을 번호 오름차순으로 반환.

    목록을 읽지 못하면 OSError 발생.
    """
    pattern = re.compile(rf"^{re.escape(model)}-(\d+)$", re.IGNORECASE)
    found = []
    for name in os.listdir(parent_dir):
        m = pattern.match(name)
        if m and os.path.isdir(os.path.join(parent_dir, name)):
            found.append((int(m.group(1)), name))
    return [name for _, name in sorted(found)]


def latest_revision(parent_dir, model):
    """가장 번호가 큰 <모델명>-NN 폴더 이름 (없으면 None)."""
    revs = list_revisions(parent_dir, model)
    return revs[-1] if revs else None


def _clear_readonly(func, path, _exc):
    """읽기 전용 파일 때문에 삭제가 막히면 속성을 풀고 다시 시도."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_dir(path):
    """폴더를 통째로 영구 삭제 (휴지통 사용 안 함)."""
    shutil.rmtree(path, onerror=_clear_readonly)


def copy_item(src, dst):
    """원본 폴더를 대상 폴더로 복사. 실패 시 예외 발생."""
    if not os.path.isdir(src):
        raise FileNotFoundError(tr("err_src_missing", src=src))
    shutil.copytree(src, dst, dirs_exist_ok=True)


def replace_folder(src, dst, old_names):
    """대상 폴더를 교체: 임시 이름으로 복사 -> 기존 폴더 삭제 -> 이름 변경.

    old_names: dst와 같은 상위 폴더 안에서 삭제할 폴더 이름들. 복사가 실패하면 기존 폴더는
    그대로 남고, 삭제가 실패하면 새 복사본이 임시 이름으로 남은 채 예외가 발생한다.
    """
    parent = os.path.dirname(dst)
    tmp = dst + ".tmp_copy"
    if os.path.exists(tmp):
        remove_dir(tmp)
    try:
        copy_item(src, tmp)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    failed = []
    for name in old_names:
        try:
            remove_dir(os.path.join(parent, name))
        except Exception as e:  # noqa: BLE001
            failed.append(f"{name}: {describe_error(e)}")
    if failed:
        raise RuntimeError(tr("err_replace_delete", details="; ".join(failed), tmp=tmp))
    os.rename(tmp, dst)


def describe_error(e):
    """copytree 오류를 사람이 읽기 쉬운 한 줄로 정리."""
    if isinstance(e, shutil.Error) and e.args and isinstance(e.args[0], list):
        errs = e.args[0]
        first = "; ".join(str(x[2]) for x in errs[:3])
        more = tr("err_more", n=len(errs) - 3) if len(errs) > 3 else ""
        return tr("err_partial_copy", n=len(errs), first=first, more=more)
    if isinstance(e, PermissionError):
        return tr("err_permission", e=e)
    return str(e)


def make_log_file():
    """로그 파일 경로를 정하고 폴더를 만든다. 실패하면 사용자 홈 폴더를 쓴다."""
    name = f"copy_log_{datetime.date.today():%Y%m%d}.txt"
    for base in (os.path.dirname(os.path.abspath(__file__)), os.path.expanduser("~")):
        try:
            folder = os.path.join(base, "logs")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, name)
            with open(path, "a", encoding="utf-8-sig"):
                pass
            return path
        except OSError:
            continue
    return None


class Wizard(tk.Tk):
    def __init__(self):
        super().__init__()
        self.lang_var = tk.StringVar(value="ko")
        self.title(tr("title"))
        self.geometry("680x560")
        self.minsize(600, 500)

        self.model_var = tk.StringVar()
        self.dst_model_var = tk.StringVar()
        self.item_vars = {k: tk.BooleanVar(value=False) for k in ITEMS}
        self.src_var = tk.StringVar()
        self.group_var = tk.StringVar(value="STRIP")
        self.group = "STRIP"
        self.pcs = PC_GROUPS["STRIP"]
        self.dst_vars = []
        self.log_queue = queue.Queue()
        self.running = False
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.log_path = make_log_file()
        self.answer = threading.Event()
        self.answer_yes = False

        self.src_pc = None
        self.items = []
        self.model = ""      # 원본 모델명
        self.dst_model = ""  # 대상 모델명 (원본과 같으면 동일 모델명 복사)
        self.targets = []

        self.header = ttk.Label(self, font=("Malgun Gothic", 13, "bold"))
        self.header.pack(anchor="w", padx=14, pady=(12, 4))
        self.body = ttk.Frame(self)
        self.body.pack(fill="both", expand=True, padx=14, pady=6)
        self.footer = ttk.Frame(self)
        self.footer.pack(fill="x", padx=14, pady=(0, 12))
        self.show_step1()

    # ---------- 공통 ----------
    def reset_view(self, title):
        self.header.config(text=title,
                           font=("Microsoft JhengHei" if LANG == "zh" else "Malgun Gothic", 13, "bold"))
        for w in self.body.winfo_children():
            w.destroy()
        for w in self.footer.winfo_children():
            w.destroy()

    def add_button(self, text, cmd, side="right", state="normal"):
        b = ttk.Button(self.footer, text=text, command=cmd, state=state)
        b.pack(side=side, padx=4)
        return b

    def log(self, tag, text):
        """화면 큐와 로그 파일에 동시에 기록 (복사 스레드에서 호출)."""
        self.log_queue.put((tag, text))
        if self.log_path:
            stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            try:
                with open(self.log_path, "a", encoding="utf-8-sig") as f:
                    f.write(f"[{stamp}] {text}\n")
            except OSError:
                pass

    # ---------- Step 1 ----------
    def show_step1(self):
        self.reset_view(tr("step1_header"))
        f = self.body
        ttk.Label(f, text=tr("lang_label")).pack(anchor="w")
        lf = ttk.Frame(f)
        lf.pack(anchor="w", pady=(2, 8))
        for code, label in (("ko", "한국어"), ("zh", "中文")):
            ttk.Radiobutton(lf, text=label, value=code, variable=self.lang_var,
                            command=self.on_lang_change).pack(side="left", padx=(0, 14))

        ttk.Label(f, text=tr("group_label")).pack(anchor="w")
        gf = ttk.Frame(f)
        gf.pack(anchor="w", pady=(2, 8))
        for g in PC_GROUPS:
            ttk.Radiobutton(gf, text=g, value=g, variable=self.group_var,
                            command=self.on_group_change).pack(side="left", padx=(0, 14))

        ttk.Label(f, text=tr("src_model_label")).pack(anchor="w")
        ttk.Entry(f, textvariable=self.model_var, width=30).pack(anchor="w", pady=(2, 6))
        ttk.Label(f, text=tr("dst_model_label")).pack(anchor="w")
        ttk.Entry(f, textvariable=self.dst_model_var, width=30).pack(anchor="w", pady=(2, 10))

        ttk.Label(f, text=tr("items_label")).pack(anchor="w")
        for k in ITEMS:
            ttk.Checkbutton(f, text=k, variable=self.item_vars[k]).pack(anchor="w", padx=12)

        ttk.Label(f, text=tr("src_pc_label")).pack(anchor="w", pady=(10, 0))
        cb = ttk.Combobox(f, textvariable=self.src_var, state="readonly", width=34,
                          values=[pc_label(p) for p in PC_GROUPS[self.group_var.get()]])
        cb.pack(anchor="w", pady=2)
        self.add_button(tr("next"), self.on_step1_next)

    def on_lang_change(self):
        """언어를 바꾸면 PC 이름 표기가 달라지므로 선택한 원본 PC를 지우고 화면을 다시 그린다."""
        global LANG
        LANG = self.lang_var.get()
        self.title(tr("title"))
        self.src_var.set("")
        self.show_step1()

    def on_group_change(self):
        """장비 종류를 바꾸면 PC 목록이 달라지므로 선택한 원본 PC를 지우고 화면을 다시 그린다."""
        self.src_var.set("")
        self.show_step1()

    def on_step1_next(self):
        model = self.model_var.get().strip()
        dst_model = self.dst_model_var.get().strip() or model
        if dst_model.lower() == model.lower():
            dst_model = model  # 대문자/소문자만 다른 경우도 같은 모델로 취급 (원본 삭제 방지)
        items = [k for k, v in self.item_vars.items() if v.get()]
        group = self.group_var.get()
        pcs = PC_GROUPS[group]
        idx = next((i for i, p in enumerate(pcs) if pc_label(p) == self.src_var.get()), None)
        if not model:
            return messagebox.showwarning(tr("warn_title"), tr("err_model_empty"))
        if any(c in name for name in (model, dst_model) for c in '\\/:*?"<>|'):
            return messagebox.showwarning(tr("warn_title"), tr("err_model_chars"))
        if not items:
            return messagebox.showwarning(tr("warn_title"), tr("err_items"))
        if idx is None:
            return messagebox.showwarning(tr("warn_title"), tr("err_src_pc"))

        self.model, self.dst_model, self.items, self.src_pc = model, dst_model, items, pcs[idx]
        self.group, self.pcs = group, pcs
        # Step 2: 1차 확인
        msg = tr("confirm1_msg", group=group, src=pc_label(self.src_pc), items=", ".join(items))
        if dst_model != model:
            msg += "\n\n" + tr("confirm1_model", src=model, dst=dst_model)
        if messagebox.askyesno(tr("confirm1_title"), msg):
            self.show_step3()

    def on_close(self):
        """복사/삭제 진행 중에 창을 닫으려 하면 경고한다."""
        if self.running and not messagebox.askyesno(
                tr("close_title"), tr("close_msg"), icon="warning", default="no"):
            return
        self.destroy()

    # ---------- Step 3 ----------
    def show_step3(self):
        self.reset_view(tr("step3_header"))
        f = self.body
        self.dst_vars = [tk.BooleanVar(value=False) for _ in self.pcs]
        for i, p in enumerate(self.pcs):
            ttk.Checkbutton(f, text=pc_label(p), variable=self.dst_vars[i]).pack(anchor="w", padx=12, pady=1)
        btns = ttk.Frame(f)
        btns.pack(anchor="w", pady=8)
        ttk.Button(btns, text=tr("select_all"), command=lambda: self.set_all(True)).pack(side="left", padx=4)
        ttk.Button(btns, text=tr("deselect_all"), command=lambda: self.set_all(False)).pack(side="left", padx=4)

        self.add_button(tr("next"), self.on_step3_next)
        self.add_button(tr("prev"), self.show_step1)

    def set_all(self, value):
        for v in self.dst_vars:
            v.set(value)

    def on_step3_next(self):
        targets = [p for p, v in zip(self.pcs, self.dst_vars) if v.get()]
        if not targets:
            return messagebox.showwarning(tr("warn_title"), tr("err_targets"))
        if self.src_pc in targets and self.dst_model == self.model:
            if not messagebox.askyesno(tr("src_in_targets_title"), tr("src_in_targets_msg")):
                return
            targets.remove(self.src_pc)
            if not targets:
                return messagebox.showwarning(tr("warn_title"), tr("err_no_targets"))
        self.targets = targets
        # Step 4: 2차 최종 확인
        msg = tr("confirm2_msg", group=self.group, src=pc_label(self.src_pc), items=", ".join(self.items),
                 targets=", ".join(pc_label(t) for t in targets))
        if messagebox.askyesno(tr("confirm2_title"), msg):
            self.show_step5()

    # ---------- Step 5 ----------
    def show_step5(self):
        self.reset_view(tr("step5_header"))
        self.log_box = tk.Text(self.body, state="disabled", wrap="none", height=20)
        sb = ttk.Scrollbar(self.body, command=self.log_box.yview)
        self.log_box.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.log_box.pack(fill="both", expand=True)
        self.log_box.tag_config("ok", foreground="#0a7a0a")
        self.log_box.tag_config("fail", foreground="#c00000")
        self.log_box.tag_config("warn", foreground="#c06000")

        ttk.Label(self.footer, text=tr("log_file", path=self.log_path or tr("log_unavailable")),
                  foreground="gray").pack(side="left")
        self.close_btn = self.add_button(tr("close_btn"), self.on_close, state="disabled")
        self.restart_btn = self.add_button(tr("restart_btn"), self.restart, state="disabled")
        self.running = True
        threading.Thread(target=self.run_copy, daemon=True).start()
        self.after(100, self.poll_log)

    def restart(self):
        self.set_all(False)
        self.show_step1()

    def make_plan(self):
        """복사 계획 작성: (대상 PC, 항목, 원본, 대상, 오류, 삭제할 기존 폴더 이름) 목록.

        INSPECT_SPEC: 원본 PC의 가장 높은 번호 폴더 -> 대상 PC의 <대상모델명>-00.
                      대상 PC의 <대상모델명>-NN 폴더는 전부 삭제 대상이다.
        그 외 항목: 원본 <모델명> -> 대상 <대상모델명>. 대상에 같은 이름의 폴더가 있으면 삭제 대상이다.
        """
        plan = []
        src_name = src_err = None
        if "INSPECT_SPEC" in self.items:
            try:
                src_name = latest_revision(inspect_dir(self.src_pc[1]), self.model)
                if src_name is None:
                    src_err = tr("err_src_none", model=self.model)
            except OSError as e:
                src_err = tr("err_src_list", e=e)
        for pc in self.targets:
            for item in self.items:
                if item != "INSPECT_SPEC":
                    dst = build_path(pc[1], item, self.dst_model)
                    old = [os.path.basename(dst.replace("\\", os.sep))] if os.path.isdir(dst) else []
                    plan.append((pc, item, build_path(self.src_pc[1], item, self.model), dst, None, old))
                    continue
                if src_err:
                    plan.append((pc, item, None, None, src_err, []))
                    continue
                try:
                    old = list_revisions(inspect_dir(pc[1]), self.dst_model)
                except OSError as e:
                    plan.append((pc, item, None, None, tr("err_dst_list", e=e), []))
                    continue
                plan.append((pc, item, os.path.join(inspect_dir(self.src_pc[1]), src_name),
                             os.path.join(inspect_dir(pc[1]), f"{self.dst_model}-00"), None, old))
        return plan

    def run_copy(self):
        self.log("info", "=" * 50)
        self.log("info", tr("copy_start", group=self.group, src=self.model, dst=self.dst_model,
                            pc=pc_label(self.src_pc)))
        self.log("info", tr("items_line", items=", ".join(self.items),
                            targets=", ".join(pc_label(t) for t in self.targets)))

        plan = self.make_plan()
        lines = []
        for pc, item, src, dst, err, old in plan:
            if err:
                text = tr("plan_cannot", pc=pc_label(pc), item=item, err=err)
                self.log("warn", tr("plan_prefix", text=text))
            else:
                sname, dname = os.path.basename(src.replace("\\", os.sep)), os.path.basename(dst.replace("\\", os.sep))
                dele = tr("delete_existing", names=", ".join(old)) if old else tr("no_existing")
                text = tr("plan_line", pc=pc_label(pc), item=item, s=sname, d=dname, dele=dele)
                self.log("info", tr("plan_prefix", text=text))
            lines.append("- " + text)
        # 원본 PC의 INSPECT_SPEC: 가장 높은 번호만 남기고 이전 번호 폴더는 삭제 (복사가 모두 성공한 뒤)
        src_old, src_keep = [], None
        used = next((x for x in plan if x[1] == "INSPECT_SPEC" and not x[4]), None)
        if used:
            src_keep = os.path.basename(used[2].replace("\\", os.sep))
            try:
                src_old = [n for n in list_revisions(inspect_dir(self.src_pc[1]), self.model)
                           if n.lower() != src_keep.lower()]
            except OSError as e:
                self.log("warn", tr("warn_src_list", pc=pc_label(self.src_pc), e=e))
        src_text = ""
        if src_old:
            src_text = tr("src_text", pc=pc_label(self.src_pc), keep=src_keep, names=", ".join(src_old))
            self.log("warn", tr("log_src_plan", pc=pc_label(self.src_pc), names=", ".join(src_old), keep=src_keep))
        self.answer.clear()
        self.log_queue.put(("ask", (
            tr("plan_title"),
            tr("plan_body") + "\n".join(lines) + src_text + tr("plan_tail"))))
        self.answer.wait()
        if not self.answer_yes:
            self.log("warn", tr("cancelled_log"))
            self.log_queue.put(("done", tr("cancelled_done")))
            return

        ok = fail = 0
        insp_failed = False
        for pc, item, src, dst, err, old in plan:
            if err:
                fail += 1
                insp_failed = insp_failed or item == "INSPECT_SPEC"
                self.log("fail", tr("fail_plan", item=item, pc=pc_label(pc), err=err))
                continue
            try:
                replace_folder(src, dst, old)
                ok += 1
                self.log("ok", tr("ok_copy", item=item, src=src, dst=dst))
                if old:
                    self.log("ok", tr("del_existing", pc=pc_label(pc), names=", ".join(old)))
            except Exception as e:  # noqa: BLE001 - 원인을 그대로 로그에 남김
                fail += 1
                insp_failed = insp_failed or item == "INSPECT_SPEC"
                self.log("fail", tr("fail_copy", item=item, src=src, dst=dst, err=describe_error(e)))

        if src_old:
            if insp_failed:
                self.log("warn", tr("skip_src_del"))
            else:
                for name in src_old:
                    path = os.path.join(inspect_dir(self.src_pc[1]), name)
                    try:
                        remove_dir(path)
                        ok += 1
                        self.log("ok", tr("del_src_ok", pc=pc_label(self.src_pc), path=path))
                    except Exception as e:  # noqa: BLE001
                        fail += 1
                        self.log("fail", tr("del_src_fail", pc=pc_label(self.src_pc), path=path, err=describe_error(e)))
        self.log("info", "=" * 50)
        self.log_queue.put(("done", tr("done", ok=ok, fail=fail)))
        self.log("info", tr("done", ok=ok, fail=fail))

    def poll_log(self):
        finished = False
        while True:
            try:
                tag, payload = self.log_queue.get_nowait()
            except queue.Empty:
                break
            if tag == "ask":
                self.answer_yes = messagebox.askyesno(*payload, icon="warning")
                self.answer.set()
                continue
            self.log_box.config(state="normal")
            if tag == "done":
                finished = True
                self.log_box.insert("end", "\n" + payload + "\n")
            else:
                self.log_box.insert("end", payload + "\n", tag)
            self.log_box.see("end")
            self.log_box.config(state="disabled")
        if finished:
            self.running = False
            self.close_btn.config(state="normal")
            self.restart_btn.config(state="normal")
        else:
            self.after(100, self.poll_log)


if __name__ == "__main__":
    Wizard().mainloop()
