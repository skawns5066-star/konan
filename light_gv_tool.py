"""BT(Strip) / ABF(Unit) 조명 GV 설정·보정 프로그램 (tkinter).

메인 화면(모델명, BT/ABF 탭, 프리셋 항목, + 추가) -> 항목 더블클릭 -> 파라미터/GV 표 -> 저장 -> 메인 복귀
규칙(조명 비율, 소재별 목표 GV)은 presets.json, 계산/파일 처리는 light_spec_core.py,
화면 문구(한국어/중국어 번체/베트남어)는 i18n.py 에 있다.
"""
import os
import re
import subprocess
import sys
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, font as tkfont, ttk

import light_spec_core as core
import lgv_sync as sync
import i18n
from i18n import LANGS, FONT_CANDIDATES, get_lang, set_lang, t

VERSION = "2026.12.8-13"
UPDATE_CHECK_MIN = 10      # 메인 화면에서 새 버전을 확인하는 최소 간격(분)
KIND_TITLE = {"BT": "BT (Strip)", "ABF": "ABF (Unit)"}
DEFAULT_FONT_SIZE = 18      # 기존(9pt)의 2배
MIN_FONT, MAX_FONT = 10, 36


class MsgDialog(tk.Toplevel):
    """언어에 맞는 버튼 문구를 쓰는 모달 대화상자 (OS 기본 메시지 상자는 버튼이 OS 언어로 고정되어 대체).

    buttons: [(문구 키, 반환값), ...] 마지막 버튼이 기본(Enter). entry: None | "text" | "secret"
    """

    def __init__(self, parent, title, text, buttons, icon="", entry=None):
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.result = None
        self.var = tk.StringVar()
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        wrap = int(self.winfo_screenwidth() * 0.5)
        ttk.Label(body, text=(icon + "  " if icon else "") + text, wraplength=wrap, justify="left").pack(anchor="w")
        self.ent = None
        if entry:
            self.ent = ttk.Entry(body, textvariable=self.var, show="*" if entry == "secret" else "")
            self.ent.pack(fill="x", pady=(10, 0))
        bar = ttk.Frame(body)
        bar.pack(anchor="e", pady=(14, 0))
        for key, val in buttons:
            ttk.Button(bar, text=t(key), command=lambda v=val: self.done(v)).pack(side="left", padx=6)
        self.bind("<Return>", lambda e: self.done(buttons[-1][1]))
        self.bind("<Escape>", lambda e: self.done(buttons[0][1] if len(buttons) > 1 else buttons[-1][1]))
        self.protocol("WM_DELETE_WINDOW", lambda: self.done(buttons[0][1] if len(buttons) > 1 else buttons[-1][1]))
        self.update_idletasks()
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.winfo_reqwidth()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.winfo_reqheight()) // 3)
        self.geometry(f"+{x}+{y}")
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass
        (self.ent or self).focus_set()
        self.wait_window(self)

    def done(self, val):
        self.result = self.var.get() if (self.ent is not None and val is True) else val
        self.destroy()


class ItemDialog(tk.Toplevel):
    """+ / 수정 버튼: 항목 이름, 기본 규격(양식), (선택) 파일/폴더 이름, 그리고 이 항목에서 쓸 비율·소재별 목표 GV 를 직접 설정.

    result = {"name", "preset"(기본 규격 키), "file", "custom"(바꾼 규격 전체, 기본과 같으면 생략)}
    editable=False(비밀번호 미입력)이면 규격 칸은 읽기 전용: 기본 규격 값 그대로 추가된다.
    """

    CH_BG = {"R": "#ffd6d6", "G": "#d6f5d6", "B": "#d6e4ff"}

    def __init__(self, app, kind, presets, editable, item=None):
        super().__init__(app)
        self.app, self.kind, self.presets, self.editable = app, kind, presets, editable
        self.title(t("add_title", kind=kind) if item is None else t("add_edit_title", kind=kind))
        self.transient(app)
        self.result = None
        self.keys = [k for k, v in presets.items() if v.get("kind") == kind]
        self.labels = [presets[k]["label"] for k in self.keys]
        self.name = tk.StringVar(value=item["name"] if item else "")
        self.file = tk.StringVar(value=item.get("file", "") if item else "")
        base_key = item["preset"] if item and item["preset"] in self.keys else (self.keys[0] if self.keys else "")
        self.preset = tk.StringVar(value=presets[base_key]["label"] if base_key else "")
        self.start = (item or {}).get("custom")          # 수정할 때는 저장돼 있던 규격에서 시작
        self.fields = {}                                 # (조명 번호, 그룹 순서) -> {"ratio": Var, "targets": {채널: Var}}
        w, h = app.winfo_screenwidth(), app.winfo_screenheight()
        self.geometry(f"{int(w * 0.7)}x{int(h * 0.7)}+{int(w * 0.15)}+{int(h * 0.12)}")
        top = ttk.Frame(self, padding=(12, 10, 12, 0))
        top.pack(fill="x")
        for r, (txt, wd) in enumerate(((t("add_name"), ttk.Entry(top, textvariable=self.name, width=28)),
                                       (t("add_tpl"), ttk.Combobox(top, textvariable=self.preset, values=self.labels, state="readonly", width=26)),
                                       (t("add_file"), ttk.Entry(top, textvariable=self.file, width=28)))):
            ttk.Label(top, text=txt).grid(row=r, column=0, sticky="w", pady=3)
            wd.grid(row=r, column=1, padx=6, sticky="w")
        self.combo = top.grid_slaves(row=1, column=1)[0]
        self.combo.bind("<<ComboboxSelected>>", lambda e: self.load_spec(self.presets[self.key()]))
        ttk.Label(self, text=t("add_spec_hint") if editable else t("add_spec_locked"), wraplength=int(w * 0.65),
                  justify="left", foreground="#9a5200").pack(anchor="w", padx=12, pady=(8, 2))
        ttk.Label(self, text=t("cu_ratio_ex") + "     " + t("cu_target_ex"), wraplength=int(w * 0.65), justify="left",
                  foreground="#555555").pack(anchor="w", padx=12)
        mid = ttk.Frame(self)
        mid.pack(fill="both", expand=True, padx=12)
        self.canvas = tk.Canvas(mid, highlightthickness=0)
        vsb = ttk.Scrollbar(mid, orient="vertical", command=self.canvas.yview)
        self.body = ttk.Frame(self.canvas)
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.canvas.configure(yscrollcommand=vsb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.canvas.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        bar = ttk.Frame(self, padding=12)
        bar.pack(fill="x")
        ttk.Button(bar, text=t("cancel"), command=self.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(bar, text=t("add_btn") if item is None else t("ok"), command=self.ok).pack(side="right")
        self.load_spec((self.start or presets[base_key]) if base_key else {})
        self.start = None
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass

    def key(self):
        return self.keys[self.labels.index(self.preset.get())]

    def load_spec(self, spec):
        """규격(spec)의 조명/그룹마다 비율·소재별 목표 GV 입력칸을 만든다."""
        for wdg in self.body.winfo_children():
            wdg.destroy()
        self.fields = {}
        state = "normal" if self.editable else "disabled"
        abf = self.kind == "ABF"
        r = 0
        for no, gi, g in core.editable_groups(spec):
            light = spec["lights"][no]
            name = re.sub(r"(\d+)\s*호", lambda m: t("light_n", n=m.group(1)), light["name"])
            if not abf:
                name += f" · {g.get('gv_channel', g['id'])}"
            tx = core.group_texts(g, self.kind)
            ttk.Label(self.body, text=name, font=self.app.f_bold).grid(row=r, column=0, sticky="nw", padx=6, pady=(10, 2))
            ratio = tk.StringVar(value=tx["ratio"])
            ttk.Label(self.body, text=t("cu_ratio")).grid(row=r, column=1, sticky="w", padx=6, pady=(10, 0))
            ttk.Entry(self.body, textvariable=ratio, width=34, state=state).grid(row=r + 1, column=1, sticky="w", padx=6)
            tvars = {}
            ttk.Label(self.body, text=t("cu_target")).grid(row=r, column=2, sticky="w", padx=6, pady=(10, 0))
            for j, (c, txt) in enumerate(tx["targets"].items()):
                tvars[c] = tk.StringVar(value=txt)
                cell = ttk.Frame(self.body)
                cell.grid(row=r + 1 + j, column=2, sticky="w", padx=6, pady=1)
                if abf:
                    tk.Label(cell, text=c, bg=self.CH_BG[c], width=3).pack(side="left", padx=(0, 4))
                ttk.Entry(cell, textvariable=tvars[c], width=34, state=state).pack(side="left")
            self.fields[(no, gi)] = {"ratio": ratio, "targets": tvars}
            r += 1 + max(1, len(tvars))
        self.update_idletasks()
        self.canvas.yview_moveto(0)

    def ok(self):
        name = self.name.get().strip()
        if not name or not self.keys:
            return
        key = self.key()
        base = self.presets[key]
        edits = {k: {"ratio": f["ratio"].get(), "targets": {c: v.get() for c, v in f["targets"].items()}}
                 for k, f in self.fields.items()}
        try:
            custom = core.custom_preset(base, name, edits) if self.editable else None
        except core.PresetEditError as ex:
            self.app.error(t("cu_err_title"), t(ex.key, **ex.params))
            return
        self.result = {"name": name, "preset": key, "file": self.file.get().strip()}
        if custom is not None and custom["lights"] != base["lights"]:
            self.result["custom"] = custom          # 기본 규격과 다를 때만 저장 (같으면 presets.json 의 최신 규격을 계속 따른다)
        self.destroy()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.presets = core.load_presets()
        self.cfg = core.load_config()
        self.site = sync.load_site()
        self.sync_status, self.last_update_check = "", datetime.now()
        set_lang(self.cfg.get("lang", "ko"))
        self.set_title()
        self.setup_window()
        self.setup_fonts()
        self.cfg.setdefault("targets", {})
        self.cfg.setdefault("files", {})
        self.cfg.setdefault("item_list", {k: [{"name": p["label"], "preset": key, "file": ""}
                                              for key, p in self.presets.items() if p.get("kind") == k]
                                          for k in ("BT", "ABF")})
        self.model = tk.StringVar(value=self.cfg.get("last_model", ""))
        self.base = tk.StringVar(value=self.cfg.get("base_dir", core.BASE_DIR))
        self.default_target = tk.IntVar(value=self.cfg.get("default_target", core.DEFAULT_TARGET))
        self.backup = tk.BooleanVar(value=self.cfg.get("backup", True))
        self.align = tk.BooleanVar(value=self.cfg.get("align_ratio", True))
        self.lang_var = tk.StringVar(value=get_lang())
        self.do_sync()
        self.unlocked = False      # 목표 GV 수정 잠금 해제 상태 (화면을 벗어나면 다시 잠김)
        self.fit_fn, self._fit_job = None, None
        self.container = ttk.Frame(self)
        self.container.pack(fill="both", expand=True)
        self.container.bind("<Configure>", self._on_resize)
        self.show_main()
        self.after(300, self.check_versions)

    def load_exponents(self):
        # 설정 파일 예: "exponents": {"BT|1|G": 0.7}  (종류|Page index|색)
        self.exponents = {}
        for k, v in self.cfg.get("exponents", {}).items():
            kind, page, color = k.split("|")
            self.exponents[(kind, int(page), color)] = float(v)

    # ------------------------------------------------------------ 여러 PC 동기화 / 자체 업데이트
    def do_sync(self):
        """공유 폴더(site.json 의 shared_dir)와 항목 목록·목표 GV·비밀번호 등을 합친다. 연결이 안 되면 이 PC 설정으로 계속."""
        st = sync.sync(self.cfg, self.site.get("shared_dir", ""), log_file=core.log_path())
        if st != "off":
            core.save_config(self.cfg)
        self.default_target.set(self.cfg.get("default_target", core.DEFAULT_TARGET))
        self.load_exponents()
        self.sync_state = st
        self.sync_status = {"ok": t("sync_ok", time=datetime.now().strftime("%H:%M")), "offline": t("sync_offline"),
                            "busy": t("sync_busy"), "off": ""}[st]
        return st

    def maybe_update(self):
        """메인 화면에서 (10분 간격) 배포 폴더의 새 버전을 확인하고, 사용자가 원하면 업데이트 후 다시 시작한다."""
        if (datetime.now() - self.last_update_check).total_seconds() < UPDATE_CHECK_MIN * 60:
            return
        self.last_update_check = datetime.now()
        info = sync.check_update(self.site.get("release_dir", ""), VERSION)
        if info and self.ask_yes_no(t("upd_title"), t("upd_ask", new=info["version"], cur=VERSION, notes=info.get("notes", ""))):
            try:
                sync.apply_update(self.site["release_dir"], info, old_version=VERSION)
            except (OSError, ValueError) as ex:
                self.error(t("upd_title"), t("upd_fail", err=ex))
                return
            self.cfg["just_updated"] = info["version"]
            self.persist()
            self.destroy()
            restart()

    def set_title(self):
        self.title(f"{t('app_title')}   [v{VERSION}]")

    def check_versions(self):
        """프로그램 파일 일부만 새것으로 복사된 경우를 바로 알려준다."""
        if self.cfg.pop("just_updated", None):
            core.save_config(self.cfg)
            self.info(t("upd_title"), t("upd_done", v=VERSION))
        if len({VERSION, core.VERSION, sync.VERSION, getattr(i18n, "VERSION", "?")}) > 1:
            self.error("Version", f"light_gv_tool.py: {VERSION}\nlight_spec_core.py: {core.VERSION}\n"
                       f"lgv_sync.py: {sync.VERSION}\ni18n.py: {getattr(i18n, 'VERSION', '?')}\n\n"
                       "파일 버전이 서로 다릅니다. 5개 파일을 모두 새로 복사하세요.\n"
                       "檔案版本不一致，請重新複製全部 5 個檔案。\n"
                       "Các tệp có phiên bản khác nhau. Hãy sao chép lại cả 5 tệp.")

    # ------------------------------------------------------------ 창 / 글꼴
    def setup_window(self):
        w, h = self.winfo_screenwidth(), self.winfo_screenheight()
        ww, hh = w // 2, h // 2       # 화면 면적의 1/4: 다른 작업과 나란히 쓰는 창 모드
        self.geometry(f"{ww}x{hh}+{(w - ww) // 2}+{(h - hh) // 2}")
        self.minsize(640, 420)

    def setup_fonts(self):
        self.base_fonts = [tkfont.nametofont(n) for n in (
            "TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont", "TkTooltipFont")]
        self.f_bold = tkfont.Font(weight="bold")
        self.option_add("*TCombobox*Listbox.font", self.base_fonts[0])
        self.apply_fonts()

    def apply_fonts(self, size=None):
        """언어에 맞는 글꼴(설치된 첫 후보)과 글자 크기(기본: 저장된 값)를 모든 화면에 적용."""
        have = set(tkfont.families())
        family = next((f for f in FONT_CANDIDATES[get_lang()] if f in have), self.base_fonts[0].actual("family"))
        size = size or int(self.cfg.get("font_size", DEFAULT_FONT_SIZE))
        for f in self.base_fonts:
            f.configure(family=family, size=size)
        self.f_bold.configure(family=family, size=size, weight="bold")
        ttk.Style(self).configure("Treeview", rowheight=int(size * 2.2))

    def change_font(self, delta):
        size = min(MAX_FONT, max(MIN_FONT, int(self.cfg.get("font_size", DEFAULT_FONT_SIZE)) + delta))
        self.cfg["font_size"] = size
        self.apply_fonts()
        core.save_config(self.cfg)
        if self.fit_fn:
            self.after(50, self.fit_fn)

    def autofit(self, need, avail):
        """창이 작으면(기본은 화면의 1/4) 이 화면에서만 글자를 줄여 내용이 들어가게 한다.
        저장된 글자 크기(A−/A+)에서 시작해 need() <= avail() 가 될 때까지 1pt씩 줄이며, 창을 키우면 다시 커진다."""
        size0 = int(self.cfg.get("font_size", DEFAULT_FONT_SIZE))
        for size in range(size0, MIN_FONT - 1, -1):
            self.apply_fonts(size)
            self.update_idletasks()
            if need() <= avail():
                break

    def _on_resize(self, event):
        if self.fit_fn:
            if self._fit_job:
                self.after_cancel(self._fit_job)
            self._fit_job = self.after(250, self.fit_fn)

    def change_lang(self):
        set_lang(self.lang_var.get())
        self.cfg["lang"] = get_lang()
        self.set_title()
        self.apply_fonts()
        core.save_config(self.cfg)
        self.show_main()

    # ------------------------------------------------------------ 대화상자 (언어별 버튼)
    def info(self, title, text):
        MsgDialog(self, title, text, [("ok", True)], "ℹ")

    def warn(self, title, text):
        MsgDialog(self, title, text, [("ok", True)], "⚠")

    def error(self, title, text):
        MsgDialog(self, title, text, [("ok", True)], "✖")

    def ask_yes_no(self, title, text):
        return MsgDialog(self, title, text, [("no", False), ("yes", True)], "?").result is True

    def ask_text(self, title, prompt, secret=False):
        r = MsgDialog(self, title, prompt, [("cancel", None), ("ok", True)], entry="secret" if secret else "text").result
        return r if isinstance(r, str) else None

    @staticmethod
    def err_text(ex):
        return t(ex.key, **ex.params) if isinstance(ex, core.SpecFileError) else str(ex)

    @staticmethod
    def fix_desc(e, k):
        """노란 안내의 채널 설명: 'B0° (84, 규격에 없음)' / 'R75° (꺼짐)' / 'W30° (200)'."""
        kind = core.fix_kind(e, k)
        if kind == "on":
            return f"{k[0]}{k[1:]}° ({t('rt_is_off')})"
        val = e.rows_of(k)[0].value
        return f"{k[0]}{k[1:]}° ({val}, {t('rt_not_spec')})" if kind == "off" else f"{k[0]}{k[1:]}° ({val})"

    @staticmethod
    def fix_after(e, k, v):
        kind = core.fix_kind(e, k)
        if kind == "off" and v == 0:
            return f" ({t('rt_turn_off')})"
        return f" ({t('rt_turn_on')})" if kind == "on" else ""

    @staticmethod
    def label_of(e):
        """조명/GV 기준 라벨을 현재 언어로 만든다. 예) '1호' -> '1號光源'"""
        name = (re.sub(r"(\d+)\s*호", lambda m: t("light_n", n=m.group(1)), e.preset_name)
                if e.preset_name else t("light_n", n=e.light_no))
        return f"{name} · {e.ch}" if e.kind == "BT" else name

    # ------------------------------------------------------------ 목표 GV 수정 비밀번호
    def ask_unlock(self):
        if self.unlocked:
            return True
        pw = self.ask_text(t("pw_title"), t("pw_prompt"), secret=True)
        if pw is None:
            return False
        if not core.verify_password(self.cfg, pw):
            self.error(t("pw_title"), t("pw_wrong"))
            return False
        self.unlocked = True
        return True

    def change_password(self):
        old = self.ask_text(t("pwc_title"), t("pwc_cur"), secret=True)
        if old is None:
            return
        if not core.verify_password(self.cfg, old):
            self.error(t("pwc_title"), t("pwc_cur_wrong"))
            return
        new = self.ask_text(t("pwc_title"), t("pwc_new"), secret=True)
        if not new:
            return
        if self.ask_text(t("pwc_title"), t("pwc_confirm"), secret=True) != new:
            self.error(t("pwc_title"), t("pwc_mismatch"))
            return
        core.set_password(self.cfg, new)
        self.persist()                  # 공유 폴더에도 반영 -> 13대 모두 같은 비밀번호
        self.info(t("pwc_title"), t("pwc_done"))

    def clear(self):
        self.fit_fn = None
        self.unbind_all("<MouseWheel>")
        for w in self.container.winfo_children():
            w.destroy()

    def persist(self):
        self.cfg.update(last_model=self.model.get().strip(), base_dir=self.base.get(),
                        default_target=self.default_target.get(), backup=self.backup.get(),
                        align_ratio=self.align.get())
        core.save_config(self.cfg)
        self.do_sync()

    # ------------------------------------------------------------ 1. 메인 화면
    def show_main(self):
        self.unlocked = False
        self.do_sync()                  # 다른 PC 에서 추가/수정한 항목을 받아온다
        self.maybe_update()
        self.clear()
        self.apply_fonts()
        top = ttk.Frame(self.container, padding=8)
        top.pack(fill="x")
        # 언어 선택: 지구본 아이콘 + 세 언어 이름(각자의 글자)을 맨 위 줄에 항상 보이게 나열
        lang = tk.LabelFrame(top, text=t("lang_box"), font=self.f_bold, padx=8, pady=4, bd=3, relief="groove")
        lang.grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        for code, name in LANGS.items():
            tk.Radiobutton(lang, text=name, variable=self.lang_var, value=code, indicatoron=False,
                           command=self.change_lang, padx=14, pady=4, selectcolor="#9ccbff", bd=2).pack(side="left", padx=3)
        ttk.Label(top, text=t("model_name")).grid(row=1, column=0, sticky="w")
        ent = ttk.Entry(top, textvariable=self.model, width=18)
        ent.grid(row=1, column=1, padx=6)
        ent.focus_set()
        ttk.Label(top, text=t("model_example")).grid(row=1, column=2, sticky="w")
        ttk.Label(top, text=t("base_path")).grid(row=2, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(top, textvariable=self.base, width=32, state="readonly").grid(row=2, column=1, columnspan=2, sticky="we", padx=6, pady=(6, 0))

        tools = ttk.Frame(top)
        tools.grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Label(tools, text=t("default_target")).pack(side="left")
        spin = ttk.Spinbox(tools, from_=0, to=255, textvariable=self.default_target, width=5, state="disabled")
        spin.pack(side="left", padx=6)

        def toggle_main_lock():
            if self.unlocked or self.ask_unlock():
                self.unlocked = True
                spin.config(state="normal")
                unlock_btn.config(state="disabled")

        unlock_btn = ttk.Button(tools, text=t("unlock_target"), command=toggle_main_lock)
        unlock_btn.pack(side="left", padx=6)
        tools2 = ttk.Frame(top)
        tools2.grid(row=4, column=0, columnspan=4, sticky="w", pady=(6, 0))
        ttk.Button(tools2, text=t("change_pw"), command=self.change_password).pack(side="left")
        ttk.Label(tools2, text="    " + t("font_size")).pack(side="left")
        ttk.Button(tools2, text="A−", width=3, command=lambda: self.change_font(-2)).pack(side="left", padx=(6, 2))
        ttk.Button(tools2, text="A+", width=3, command=lambda: self.change_font(2)).pack(side="left")
        if self.sync_status:
            ttk.Label(tools2, text="    " + self.sync_status,
                      foreground="#0a7a0a" if self.sync_state == "ok" else "#a05000").pack(side="left")

        nb = ttk.Notebook(self.container)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        for kind in ("BT", "ABF"):
            nb.add(self.build_kind_tab(nb, kind), text=f" {KIND_TITLE[kind]} ")

        def fit():
            try:
                self.autofit(top.winfo_reqwidth, lambda: self.container.winfo_width() - 8)
            except tk.TclError:
                pass       # 화면이 이미 바뀐 뒤 늦게 실행된 경우
        self.fit_fn = fit
        self.after(100, fit)

    def build_kind_tab(self, parent, kind):
        tab = ttk.Frame(parent, padding=8)
        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Button(bar, text="+", width=3, command=lambda: self.add_item(kind)).pack(side="left")
        ttk.Button(bar, text="−", width=3, command=lambda: self.remove_item(kind)).pack(side="left", padx=4)
        ttk.Button(bar, text="✎", width=3, command=lambda: self.edit_item(kind)).pack(side="left")
        ttk.Label(bar, text=t("hint_open")).pack(side="left", padx=10)
        lb = tk.Listbox(tab, activestyle="none", exportselection=False)
        lb.pack(fill="both", expand=True, pady=(8, 0))
        for it in self.cfg["item_list"][kind]:
            lb.insert("end", it["name"])
        lb.bind("<Double-Button-1>", lambda e: self.open_item(kind, lb))
        lb.bind("<Return>", lambda e: self.open_item(kind, lb))
        setattr(self, f"lb_{kind}", lb)
        return tab

    def forget_saved(self, kind, name):
        """항목의 규격(목표 GV)이 바뀌면 예전에 저장해 둔 목표 GV 가 새 규격을 덮어쓰지 않도록 지운다."""
        for k in [k for k in self.cfg["targets"] if f"|{kind}|{name}|" in k]:
            del self.cfg["targets"][k]

    def ask_item(self, kind, item=None):
        """항목 추가/수정 창. 규격(비율·목표 GV) 편집은 비밀번호를 입력해야 열린다 (목표 GV 수정과 같은 보호)."""
        prev = self.unlocked
        editable = self.unlocked or self.ask_unlock()
        self.unlocked = prev                     # + 창에서 입력한 비밀번호가 메인 화면의 잠금까지 풀어 두지는 않는다
        dlg = ItemDialog(self, kind, self.presets, editable, item)
        self.wait_window(dlg)
        return dlg.result

    def add_item(self, kind):
        res = self.ask_item(kind)
        if not res:
            return
        if any(i["name"] == res["name"] for i in self.cfg["item_list"][kind]):
            self.info(t("add_title", kind=kind), t("item_dup"))
            return
        self.forget_saved(kind, res["name"])
        self.cfg["item_list"][kind].append(res)
        getattr(self, f"lb_{kind}").insert("end", res["name"])
        self.persist()

    def edit_item(self, kind):
        lb = getattr(self, f"lb_{kind}")
        sel = lb.curselection()
        if not sel:
            return
        idx, old = sel[0], self.cfg["item_list"][kind][sel[0]]
        res = self.ask_item(kind, old)
        if not res:
            return
        if any(i["name"] == res["name"] for j, i in enumerate(self.cfg["item_list"][kind]) if j != idx):
            self.info(t("add_edit_title", kind=kind), t("item_dup"))
            return
        self.forget_saved(kind, old["name"])
        self.forget_saved(kind, res["name"])
        self.cfg["item_list"][kind][idx] = res
        lb.delete(idx)
        lb.insert(idx, res["name"])
        lb.selection_set(idx)
        self.persist()

    def remove_item(self, kind):
        lb = getattr(self, f"lb_{kind}")
        sel = lb.curselection()
        if sel and self.ask_yes_no(t("item_del_title"), t("item_del_ask", name=lb.get(sel[0]))):
            del self.cfg["item_list"][kind][sel[0]]
            lb.delete(sel[0])
            self.persist()

    def resolve_file(self, kind, model, item, preset):
        mdir = os.path.join(self.base.get(), model)
        mkey = f"{model}|{kind}|{item['name']}"
        saved = self.cfg["files"].get(mkey)
        if saved and os.path.isfile(saved):
            return saved
        names = [item["file"]] if item.get("file") else list(preset.get("aliases", [])) + [item["name"]]
        try:
            path = core.find_item_file(mdir, names)
        except FileNotFoundError as ex:
            if not os.path.isdir(mdir):
                raise
            try:      # 항목명 없는 구조: 모델 폴더에 있는 BT/ABF XML
                path = core.find_kind_file(mdir, kind)
                self.cfg["files"][mkey] = path
                return path
            except FileNotFoundError:
                pass
            self.info(t("pick_file_title"), t("pick_file_msg", err=self.err_text(ex)))
            path = filedialog.askopenfilename(initialdir=mdir, filetypes=[("XML", "*.xml"), (t("all_files"), "*.*")])
            if not path:
                return None
        self.cfg["files"][mkey] = path
        return path

    def open_item(self, kind, lb):
        sel = lb.curselection()
        model = self.model.get().strip()
        if not model:
            self.warn(t("model_name"), t("model_missing"))
            return
        if not sel:
            return
        item = self.cfg["item_list"][kind][sel[0]]
        preset = item.get("custom") or self.presets.get(item["preset"], {})     # '+' 창에서 직접 설정한 규격이 있으면 그것을 쓴다
        try:
            path = self.resolve_file(kind, model, item, preset)
            if not path:
                return
            parsed = core.parse_file(path)
        except (OSError, ValueError) as ex:
            self.error(t("load_fail"), self.err_text(ex))
            return
        self.ctx = {"kind": kind, "item": item, "model": model, "preset": preset}
        self.enter_table(parsed, popups=True)

    def enter_table(self, parsed, carry=None, popups=True):
        """파일 내용으로 표 화면을 만든다. 저장 후에도 같은 화면에 머물도록 다시 호출된다(popups=False, carry=OK 상태)."""
        c = self.ctx
        kind, item, model = c["kind"], c["item"], c["model"]
        prefix = f"{model}|{kind}|{item['name']}|"
        saved = {k[len(prefix):]: v for k, v in self.cfg["targets"].items() if k.startswith(prefix)}
        entries = core.build_entries(kind, parsed, c["preset"], saved, self.default_target.get())
        if not entries:
            self.info(t("no_items_title"), t("no_channels"))
            return
        for e in entries:                       # 몇 번째 시도인지: 보정이 이루어진 횟수 + 1 (OK 가 되면 1로 초기화)
            rec = core.tuning_state(self.cfg, prefix + e.key)
            if rec:
                e.attempt, e.prev_gv, e.prev_param = int(rec["n"]) + 1, rec.get("prev_gv"), rec.get("prev_param")
        self.persist()
        if popups:
            bad = [(e, k, v) for e in entries for k, v in e.mismatches().items()]
            if bad:
                lines = "\n".join(f"  · {self.label_of(e)}  {k[0]}{k[1:]}°: {' / '.join(str(x) for x in v)}" for e, k, v in bad)
                self.warn(t("mm_title"), t("mm_msg", n=len(bad), lines=lines))
            rat = [(e, k, v) for e in entries for k, v in e.ratio_suggestions().items()]
            if rat:
                lines = "\n".join(f"  · {self.label_of(e)}  {self.fix_desc(e, k)} → {v}{self.fix_after(e, k, v)}" for e, k, v in rat)
                self.warn(t("rt_title"), t("rt_msg", n=len(rat), lines=lines))
        self.show_table(kind, item["name"], parsed, entries, prefix, carry)

    # ------------------------------------------------------------ 2. 파라미터/GV 표
    def show_table(self, kind, name, parsed, entries, prefix, carry=None):
        self.clear()
        head = ttk.Frame(self.container, padding=8)
        head.pack(fill="x")
        ttk.Button(head, text=t("back_btn"), command=self.show_main).pack(side="left")
        self.unlocked = False
        lock_btn = ttk.Button(head, text=t("unlock_target"))
        lock_btn.pack(side="right")
        ttk.Label(head, text=t("table_title", model=self.model.get(), name=name, file=os.path.basename(parsed.path),
                               tol=core.TOLERANCE), font=self.f_bold).pack(side="left")

        outer = ttk.Frame(self.container)
        outer.pack(fill="both", expand=True, padx=8)
        outer.rowconfigure(0, weight=1)
        outer.columnconfigure(0, weight=1)
        canvas = tk.Canvas(outer, highlightthickness=0)
        vsb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        hsb = ttk.Scrollbar(outer, orient="horizontal", command=canvas.xview)
        grid = ttk.Frame(canvas)
        grid.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=grid, anchor="nw")
        canvas.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        self.bind_all("<MouseWheel>", lambda e: canvas.winfo_exists() and canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))

        keys = ["c_light", "c_param", "c_ratio", "c_material", "c_target", "c_cur", "c_result"]
        for c, txt in enumerate([t(k) for k in keys] + [""]):
            ttk.Label(grid, text=txt, font=self.f_bold).grid(row=0, column=c, padx=6, pady=6)
        self.update_idletasks()
        wrap = int(max(self.winfo_width(), 900) * 0.26)    # 파라미터 글이 길면 창 폭의 20%에서 줄바꿈해서 표가 창을 넘지 않게 한다
        ch_bg = {"R": "#ffd6d6", "G": "#d6f5d6", "B": "#d6e4ff"}

        st = []             # 항목별 상태: {"e", "t": {ch: StringVar}, "g": {...}, "lbl": {...}, "ent": {...}, "mat": StringVar}
        order = []          # GV 입력 순서 (idx, ch): 자동 OK 후 다음 입력칸으로 이동 (ABF 는 G 만)
        fix_vars = {}       # (행 번호, 키) -> StringVar
        lock_widgets = []   # 비밀번호 해제 전에는 수정할 수 없는 위젯 (위젯, 해제 시 상태): 목표 GV, 소재, ABF 의 R·B 입력칸
        side = []           # ABF 의 R·B 입력칸 (idx, ch): 잠그면 비우고 '입력 불필요'로 되돌린다

        def num(var):
            try:
                v = float(var.get())
                return v if v > 0 else None
            except ValueError:
                return None

        def paint(i):
            d = st[i]
            e = d["e"]
            for ch, lbl in d["lbl"].items():
                if e.channels:
                    c = e.channels[ch]
                    ref = ch != "G"                      # R·B 는 참고용 판정
                    if ref and not c["input"]:
                        lbl.config(text=t("st_noinput"), foreground="#999999")
                        continue
                    cur, tgt = c["cur_gv"], c["target"]
                else:
                    ref, cur, tgt = False, e.cur_gv, e.target
                if (not ref and e.manual_ok) or (cur is not None and core.is_ok(cur, tgt)):
                    lbl.config(text=t("st_ok_ref" if ref else "st_ok"), foreground="#0a7a0a")
                elif cur is not None:
                    lbl.config(text=t("st_fix_ref" if ref else "st_fix", d=cur - tgt), foreground="#c00000" if not ref else "#a05000")
                else:
                    lbl.config(text=t("st_blank"), foreground="#777777")

        def apply_lock():
            for w, on_state in lock_widgets:
                w.config(state=on_state if self.unlocked else "disabled")
            for i, ch in side:
                e = st[i]["e"]
                e.channels[ch]["input"] = self.unlocked
                if not self.unlocked:
                    st[i]["g"][ch].set("")
                paint(i)
            lock_btn.config(text=t("unlocked_target") if self.unlocked else t("unlock_target"))

        def toggle_lock():
            if self.unlocked:
                self.unlocked = False
            elif not self.ask_unlock():
                return
            apply_lock()

        lock_btn.config(command=toggle_lock)

        def refresh(i, ch, from_gv=False):
            d = st[i]
            e = d["e"]
            if from_gv and ch in (None, "G"):
                e.manual_ok = False
                e.ok_logged = False             # 값을 다시 입력/수정하면 새 기록 대상
            if e.channels:
                v = num(d["t"][ch])
                if v:
                    e.set_channel_target(ch, v)
                e.set_channel_gv(ch, num(d["g"][ch]))
            else:
                try:
                    e.target = float(d["t"][None].get())
                except ValueError:
                    pass
                txt = d["g"][None].get().strip()
                try:
                    e.cur_gv = float(txt) if txt else None
                except ValueError:
                    e.cur_gv = None
            paint(i)

        def on_gv(i, ch):
            refresh(i, ch, from_gv=True)
            if (i, ch) not in order:                  # R·B 참고 입력은 자동 이동하지 않음
                return
            e = st[i]["e"]
            cur, tgt = (e.channels[ch]["cur_gv"], e.channels[ch]["target"]) if e.channels else (e.cur_gv, e.target)
            if cur is not None and core.is_ok(cur, tgt):
                pos = order.index((i, ch))
                if pos + 1 < len(order):           # 자동 OK -> 다음 입력칸으로 진행
                    ni, nch = order[pos + 1]
                    nxt = st[ni]["ent"][nch]
                    nxt.focus_set()
                    nxt.select_range(0, "end")
                    canvas.yview_moveto(max(0.0, (st[ni]["row"] - 4) / max(next_row, 1)))

        def manual_ok(i):
            st[i]["e"].manual_ok = not st[i]["e"].manual_ok
            paint(i)

        def pick_material(i):
            d = st[i]
            d["e"].set_material(d["mat"].get())
            for ch, var in d["t"].items():
                var.set(str(int(d["e"].channels[ch]["target"] if d["e"].channels else d["e"].target)))

        next_row = 1
        for i, e in enumerate(entries):
            ch_list = list(e.channels) if e.channels else [None]
            d = {"e": e, "t": {}, "g": {}, "lbl": {}, "ent": {}, "mat": tk.StringVar(value=e.material), "row": next_row}
            st.append(d)
            match = e.ratio_matches()
            ratio_txt = e.ratio_text() + ("" if match is None else (" ✓" if match else " ⚠"))
            parts = [t("off_flag")] if e.disabled else []
            if e.attempt > 1:                       # 2차 이상 시도: 직전에 입력한 GV 도 함께 안내
                parts.append(t("attempt_tag", n=e.attempt) + (f" · {t('prev_gv_tag', gv=f'{e.prev_gv:g}')}" if e.prev_gv is not None else ""))
            note = "".join("\n" + x for x in parts)
            for ch in ch_list:                      # BT 처럼 한 줄에 하나: 조명/채널, 파라미터, 비율, 소재, 목표, 현재 GV, 판정
                r = next_row
                next_row += 1
                txt = self.label_of(e) + (f" · {ch}" if ch and e.kind == "ABF" else "")
                if ch is None:
                    ttk.Label(grid, text=txt + note).grid(row=r, column=0, padx=6, pady=4, sticky="w")
                else:
                    tk.Label(grid, text=txt + (note if ch == "G" else ""), bg=ch_bg[ch], padx=6, pady=2, justify="left",
                             anchor="w").grid(row=r, column=0, padx=6, pady=3, sticky="we")
                ttk.Label(grid, text=e.param_text(), wraplength=wrap, justify="left").grid(row=r, column=1, padx=6, sticky="w")
                ttk.Label(grid, text=ratio_txt, foreground="#c07000" if match is False else "#000000").grid(row=r, column=2, padx=6)
                if len(e.targets) > 1 and ch in (None, "G"):
                    cb = ttk.Combobox(grid, textvariable=d["mat"], values=list(e.targets), state="disabled", width=6)
                    lock_widgets.append((cb, "readonly"))
                    cb.bind("<<ComboboxSelected>>", lambda ev, k=i: pick_material(k))
                    cb.grid(row=r, column=3, padx=6)
                else:
                    if e.material:
                        ttk.Label(grid, textvariable=d["mat"]).grid(row=r, column=3, padx=6)
                    else:
                        ttk.Label(grid, text="-").grid(row=r, column=3, padx=6)
                tv = tk.StringVar(value=str(int(e.channels[ch]["target"] if ch else e.target)))
                gv = tk.StringVar()
                d["t"][ch], d["g"][ch] = tv, gv
                te = ttk.Entry(grid, textvariable=tv, width=6, justify="center", state="disabled")
                te.grid(row=r, column=4, padx=6, pady=2)
                lock_widgets.append((te, "normal"))
                drives = ch in (None, "G")             # GV 를 입력해 보정하는 줄 (ABF: G)
                ge = ttk.Entry(grid, textvariable=gv, width=6, justify="center", state="normal" if drives else "disabled")
                ge.grid(row=r, column=5, padx=6, pady=2)
                lbl = ttk.Label(grid, text=t("st_blank"), width=15)
                lbl.grid(row=r, column=6, padx=6)
                d["lbl"][ch], d["ent"][ch] = lbl, ge
                if drives:
                    order.append((i, ch))
                    if ch == "G":
                        ttk.Button(grid, text="OK", width=5, command=lambda k=i: manual_ok(k)).grid(row=r, column=7, padx=6)
                else:
                    lock_widgets.append((ge, "normal"))
                    side.append((i, ch))
                gv.trace_add("write", lambda *_, k=i, c=ch: on_gv(k, c))
                tv.trace_add("write", lambda *_, k=i, c=ch: refresh(k, c))
            if ch_list == [None]:
                ttk.Button(grid, text="OK", width=5, command=lambda k=i: manual_ok(k)).grid(row=d["row"], column=7, padx=6)
            paint(i)
            bad = e.mismatches()
            if bad:     # 좌/우 값이 다른 항목: 줄 바로 아래에 (화면 밖으로 밀리지 않게) 빨간 입력칸을 만든다
                warn_row = tk.Frame(grid, bg="#ffe3e3", padx=10, pady=4)
                warn_row.grid(row=next_row, column=0, columnspan=8, sticky="we", padx=4, pady=(0, 6))
                next_row += 1
                tk.Label(warn_row, text=t("mm_flag"), bg="#ffe3e3", fg="#c00000", font=self.f_bold).pack(side="left")
                for k, vals in bad.items():
                    v = tk.StringVar()
                    fix_vars[(i, k)] = v
                    tk.Label(warn_row, text=f"  {k[0]}{k[1:]}° ({'/'.join(str(x) for x in vals)}) →", bg="#ffe3e3", fg="#c00000").pack(side="left")
                    tk.Entry(warn_row, textvariable=v, width=6, justify="center", bd=2, relief="solid").pack(side="left", padx=(4, 12))
            sug = e.ratio_suggestions()
            if sug:     # 비율이 규격과 다름: 권장값을 미리 채운 노란 입력칸 (그대로 저장하면 적용)
                bg, fg = "#fff1c9", "#9a5200"
                rt_row = tk.Frame(grid, bg=bg, padx=10, pady=4)
                rt_row.grid(row=next_row, column=0, columnspan=8, sticky="we", padx=4, pady=(0, 6))
                next_row += 1
                tk.Label(rt_row, text=t("rt_flag", ratio=e.ratio_text()), bg=bg, fg=fg, font=self.f_bold).pack(side="left")
                for k, want in sug.items():
                    v = tk.StringVar(value=str(want))
                    fix_vars[(i, k)] = v
                    tk.Label(rt_row, text=f"  {self.fix_desc(e, k)} →", bg=bg, fg=fg).pack(side="left")
                    tk.Entry(rt_row, textvariable=v, width=6, justify="center", bd=2, relief="solid").pack(side="left", padx=(4, 12))
                if e.extra_keys():          # 규격에 없는 채널: 0 = 끄기
                    tk.Label(rt_row, text=t("rt_hint_off"), bg=bg, fg=fg).pack(side="left")
        def fit():
            try:
                self.autofit(grid.winfo_reqwidth, lambda: outer.winfo_width() - vsb.winfo_reqwidth() - 6)
            except tk.TclError:
                pass
        self.fit_fn = fit
        self.after(100, fit)
        apply_lock()
        for i, e in enumerate(entries):             # 저장 후 같은 화면: 이미 OK 인 조명은 입력값과 OK 를 그대로 유지
            cv = (carry or {}).get(e.key)
            if cv:
                st[i]["g"]["G" if e.channels else None].set(cv["gv"])
                e.manual_ok = cv["manual"]
                e.ok_logged = True
                paint(i)
        todo = [(i, ch) for i, ch in order if not st[i]["e"].ok]
        first = (todo or order or [None])[0]
        if first:
            st[first[0]]["ent"][first[1]].focus_set()

        foot = ttk.Frame(self.container, padding=8)
        foot.pack(fill="x")
        ttk.Checkbutton(foot, text=t("chk_backup"), variable=self.backup).pack(side="left")
        ttk.Checkbutton(foot, text=t("chk_align"), variable=self.align).pack(side="left", padx=16)
        ttk.Button(foot, text=t("btn_save"), command=lambda: self.save(parsed, entries, prefix, fix_vars)).pack(side="right")

    def save(self, parsed, entries, prefix, fix_vars):
        # 1) 좌/우 불일치 수정값 검증
        fixes = {}
        for (idx, k), var in fix_vars.items():
            txt = var.get().strip()
            if not txt:
                continue
            try:
                val = int(txt)
                if not 0 <= val <= core.MAX_VALUE:
                    raise ValueError
            except ValueError:
                self.error(t("input_err"), t("err_range", max=core.MAX_VALUE, label=self.label_of(entries[idx]), key=f"{k[0]}{k[1:]}°"))
                return
            fixes.setdefault(idx, {})[k] = val
        unresolved = [(e, k) for i, e in enumerate(entries) for k in e.mismatches() if k not in fixes.get(i, {})]
        for e in entries:
            if e.channels:
                for c, cs in e.channels.items():
                    self.cfg["targets"][f"{prefix}{e.key}|{c}"] = cs["target"]
            else:
                self.cfg["targets"][prefix + e.key] = e.target
        pending = [e for i, e in enumerate(entries) if i not in fixes and not e.ok and e.cur_gv is not None and not e.mismatches()]
        blank = [e for i, e in enumerate(entries) if i not in fixes and not e.ok and e.cur_gv is None and not e.mismatches()]
        skipped = [e for i, e in enumerate(entries) if (i in fixes or e.mismatches()) and not e.ok and e.cur_gv is not None]
        if not pending and not fixes:
            if unresolved:
                self.warn(t("save_title"), t("need_fix_values"))
                return
            self.log_round(entries, fixes, prefix, parsed)       # 목표에 도달한(OK) 조명도 기록하고 시도 횟수를 초기화
            if not self.ask_yes_no(t("save_title"), t("nothing_to_fix")):
                return
            self.persist()
            self.show_main()
            return
        msg = ""
        if fixes:
            msg += t("msg_fixes", n=sum(len(v) for v in fixes.values()))
        if pending:
            msg += t("msg_pending", n=len(pending))
        if blank:
            msg += t("msg_blank", n=len(blank))
        if unresolved:
            msg += t("msg_unresolved", n=len(unresolved))
        if skipped:
            msg += t("msg_skipped", n=len(skipped))
        # 미리 계산해 두고(확인창에서 취소하면 되돌린다) 저장 때 그대로 쓴다
        core.apply_corrections([e for i, e in enumerate(entries) if i not in fixes], self.exponents, self.align.get())
        for idx, fx in fixes.items():
            core.apply_fixes(entries[idx], fx)
        msg += t("msg_backup", yn=t("backup_yes") if self.backup.get() else t("backup_no"))
        if not self.ask_yes_no(t("confirm_title"), msg):
            for r in parsed.rows:       # 취소: 미리 계산한 값을 되돌린다
                r.new_value = None
            return
        try:
            bak = core.save_file(parsed, self.backup.get())
        except OSError as ex:
            self.error(t("save_fail"), str(ex))
            return
        log = self.log_round(entries, fixes, prefix, parsed)
        self.persist()
        self.info(t("save_title"), t("save_done") + (t("save_done_bak", bak=bak) if bak else "") + (t("save_done_log", log=log) if log else ""))
        # 메인으로 나가지 않고 같은 화면에 머문다: 파일을 다시 읽고, 이미 OK 인 조명은 그대로 두고, 보정한 조명은 다음 차수 측정을 기다린다
        carry = {e.key: {"gv": "" if e.cur_gv is None else f"{e.cur_gv:g}", "manual": e.manual_ok}
                 for i, e in enumerate(entries) if i not in fixes and e.ok}
        try:
            fresh = core.parse_file(parsed.path)
        except (OSError, ValueError) as ex:
            self.error(t("load_fail"), self.err_text(ex))
            self.show_main()
            return
        self.enter_table(fresh, carry, popups=False)

    def log_round(self, entries, fixes, prefix, parsed):
        """이번 시도를 로그(CSV)에 남기고, 조명별 시도 횟수 상태를 갱신한다. 기록한 로그 경로를 돌려준다."""
        c = self.ctx
        meta = {"model": c["model"], "item": c["item"]["name"], "file": os.path.basename(parsed.path)}
        rows, now = [], datetime.now().isoformat(timespec="seconds")
        self.cfg.setdefault("tuning", {})
        for i, e in enumerate(entries):
            moved = any(r.new_value is not None and r.new_value != r.value for r in e.rows)
            if e.ok_logged and i not in fixes:
                continue                            # 앞 시도에서 이미 OK 로 기록됨 (그대로 유지 중)
            if i in fixes:
                action = "fix"
            elif e.cur_gv is not None and core.is_ok(e.cur_gv, e.target):
                action = "ok"
            elif e.manual_ok:
                action = "ok_manual"
            elif e.cur_gv is not None:
                action = "correct" if moved else "no_change"
            else:
                continue
            rows.append(core.build_log_row(e, action, meta, self.exponents, self.align.get()))
            key = prefix + e.key
            if action in ("ok", "ok_manual"):
                self.cfg["tuning"].pop(key, None)
            elif action in ("correct", "no_change"):
                # prev_param: 이 GV 를 측정했을 때의 앵커 파라미터 (다음 시도의 실측 기울기 계산용)
                self.cfg["tuning"][key] = {"n": e.attempt, "prev_gv": e.cur_gv, "prev_param": core.anchor_row(e).value, "t": now}
        path = core.append_log(rows)
        return str(path) if path else ""


def restart():
    """업데이트 후 다시 시작: LightGV.bat 으로 실행했으면 종료 코드 3 (bat 이 다시 실행), 아니면 새 프로세스로 실행."""
    if os.environ.get("LIGHTGV_LAUNCHER"):
        sys.exit(sync.UPDATE_EXIT_CODE)
    subprocess.Popen([sys.executable, os.path.abspath(__file__)], cwd=os.path.dirname(os.path.abspath(__file__)))
    sys.exit(0)


def startup_update():
    """프로그램을 켤 때(아직 작업 전) 새 버전이 있으면 묻지 않고 업데이트하고 다시 시작한다. 실패하면 지금 버전으로 계속."""
    site = sync.load_site()
    info = sync.check_update(site.get("release_dir", ""), VERSION)
    if not info:
        return
    try:
        sync.apply_update(site["release_dir"], info, old_version=VERSION)
    except (OSError, ValueError):
        return
    cfg = core.load_config()
    cfg["just_updated"] = info["version"]
    core.save_config(cfg)
    restart()


if __name__ == "__main__":
    startup_update()
    App().mainloop()
