# -*- coding: utf-8 -*-
"""山财培训网(青岛) 继续教育 自动学习 —— Windows 图形界面。"""
import sys

# 无控制台（--windowed）打包时 stdout/stderr 可能为 None，ddddocr 启动会 print，
# 这里给一个安全空流，避免崩溃。
class _NullIO:
    def write(self, *a):
        pass

    def flush(self):
        pass


if sys.stdout is None:
    sys.stdout = _NullIO()
if sys.stderr is None:
    sys.stderr = _NullIO()

import queue
import threading

import customtkinter as ctk

import core

WARN_REPLAY = (
    "「快速刷课」会直接回放学习时长上报接口，跳过真实播放，"
    "把学时写入继续教育记录。该记录会自动同步到\n"
    "「全国会计人员统一服务管理平台」（财政部系统），若被抽查可能作废学时、"
    "甚至记入个人会计诚信记录。\n\n"
    "优势：几分钟即可刷完十几小时的学时，无需真实挂机。\n"
    "本程序已按前端节奏分段上报以降低异常特征，但无法完全消除被识别的风险。"
)


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("山财培训网 · 继续教育助手")
        self.geometry("720x680")
        self.minsize(680, 620)

        self.session = None
        self.stop_event = threading.Event()
        self.q = queue.Queue()
        self.selected_class_id = None

        self._build_ui()
        self.after(100, self._poll)

        # 尝试加载已有登录态
        s = core.load_session()
        if s:
            self.session = s
            self._log("已加载本地登录态。")
            self._refresh_classes()
        else:
            self._log("未检测到登录态，请先登录。")

    # ---------------------------------------------------------------- UI
    def _build_ui(self):
        pad = dict(padx=12, pady=6)

        # 登录区
        login = ctk.CTkFrame(self)
        login.pack(fill="x", **pad)
        ctk.CTkLabel(login, text="身份证号").grid(row=0, column=0, sticky="w", **pad)
        self.id_entry = ctk.CTkEntry(login, width=240)
        self.id_entry.grid(row=0, column=1, **pad)
        ctk.CTkLabel(login, text="姓名").grid(row=0, column=2, sticky="w", **pad)
        self.name_entry = ctk.CTkEntry(login, width=140)
        self.name_entry.grid(row=0, column=3, **pad)
        self.login_btn = ctk.CTkButton(login, text="登录", width=90, command=self.do_login)
        self.login_btn.grid(row=0, column=4, **pad)
        self.status_label = ctk.CTkLabel(login, text="未登录", text_color="orange")
        self.status_label.grid(row=0, column=5, **pad)

        # 班级选择
        cls = ctk.CTkFrame(self)
        cls.pack(fill="x", **pad)
        ctk.CTkLabel(cls, text="培训班").grid(row=0, column=0, sticky="w", **pad)
        self.class_menu = ctk.CTkOptionMenu(cls, values=["（请先登录）"],
                                            command=self._on_class_change, width=420)
        self.class_menu.grid(row=0, column=1, **pad)
        self.refresh_btn = ctk.CTkButton(cls, text="刷新", width=70, command=self._refresh_classes)
        self.refresh_btn.grid(row=0, column=2, **pad)

        # 方式选择
        method = ctk.CTkFrame(self)
        method.pack(fill="x", **pad)
        ctk.CTkLabel(method, text="刷课方式").grid(row=0, column=0, sticky="w", **pad)
        self.method_var = ctk.StringVar(value="play")
        ctk.CTkRadioButton(method, text="快速刷课（回放接口，快）", variable=self.method_var,
                           value="replay", command=self._on_method_change).grid(row=0, column=1, **pad)
        ctk.CTkRadioButton(method, text="真实播放（稳，慢，用系统 Edge/Chrome）", variable=self.method_var,
                           value="play", command=self._on_method_change).grid(row=0, column=2, **pad)

        # 风险提示 + 确认
        self.warn_box = ctk.CTkTextbox(self, height=120, wrap="word",
                                       text_color="#ffb3b3", fg_color="#3a1a1a")
        self.warn_box.pack(fill="x", **pad)
        self.warn_box.insert("1.0", WARN_REPLAY)
        self.warn_box.configure(state="disabled")
        self.agree_var = ctk.BooleanVar(value=False)
        self.agree_check = ctk.CTkCheckBox(self, text="我已了解上述风险并同意（快速刷课必选）",
                                           variable=self.agree_var)
        self.agree_check.pack(anchor="w", padx=24)

        # 按钮
        btns = ctk.CTkFrame(self)
        btns.pack(fill="x", **pad)
        self.start_btn = ctk.CTkButton(btns, text="开始", width=160, command=self.do_start)
        self.start_btn.grid(row=0, column=0, **pad)
        self.stop_btn = ctk.CTkButton(btns, text="停止", width=160, fg_color="#8b3a3a",
                                      hover_color="#a04040", command=self.do_stop)
        self.stop_btn.grid(row=0, column=1, **pad)
        self.stop_btn.configure(state="disabled")

        # 日志
        ctk.CTkLabel(self, text="运行日志").pack(anchor="w", padx=24)
        self.log_box = ctk.CTkTextbox(self, height=260, wrap="word")
        self.log_box.pack(fill="both", expand=True, **pad)

        self._on_method_change()

    # ---------------------------------------------------------------- 日志/线程
    def _log(self, msg):
        self.q.put(("log", str(msg)))

    def _poll(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self.log_box.configure(state="normal")
                    self.log_box.insert("end", payload + "\n")
                    self.log_box.see("end")
                    self.log_box.configure(state="disabled")
                elif kind == "login_ok":
                    self.session = payload
                    self.status_label.configure(text="已登录", text_color="green")
                    self._set_busy(False)
                    self._refresh_classes()
                elif kind == "login_err":
                    self.status_label.configure(text="登录失败", text_color="red")
                    self._log(payload)
                    self._set_busy(False)
                elif kind == "classes":
                    self._fill_classes(payload)
                elif kind == "done":
                    self._set_busy(False)
                    self._log(payload)
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _set_busy(self, busy):
        self.login_btn.configure(state="disabled" if busy else "normal")
        self.start_btn.configure(state="disabled" if busy else "normal")
        self.stop_btn.configure(state="normal" if busy else "disabled")

    # ---------------------------------------------------------------- 登录
    def do_login(self):
        idcard = self.id_entry.get().strip()
        name = self.name_entry.get().strip()
        if not idcard or not name:
            self._log("请填写身份证号和姓名。")
            return
        self._log("开始登录…")
        self._set_busy(True)
        threading.Thread(target=self._login_worker, args=(idcard, name), daemon=True).start()

    def _login_worker(self, idcard, name):
        s, err = core.login(idcard, name, log=self._log)
        if s:
            self.q.put(("login_ok", s))
        else:
            self.q.put(("login_err", err or "登录失败"))

    # ---------------------------------------------------------------- 班级
    def _refresh_classes(self):
        if not self.session:
            self._fill_classes([])
            return
        threading.Thread(target=self._classes_worker, daemon=True).start()

    def _classes_worker(self):
        try:
            classes = core.get_myclasses(self.session)
            self.q.put(("classes", classes))
        except Exception as e:
            self.q.put(("log", f"获取培训班列表失败: {e}"))

    def _fill_classes(self, classes):
        if not classes:
            self.class_menu.configure(values=["（无数据，请重新登录）"])
            self.selected_class_id = None
            return
        self.class_labels = [f"{c['name']}  (ID {c['classId']})" for c in classes]
        self.class_ids = [c["classId"] for c in classes]
        self.class_menu.configure(values=self.class_labels)
        self.class_menu.set(self.class_labels[0])
        self.selected_class_id = self.class_ids[0]
        self._log(f"已加载 {len(classes)} 个培训班。")

    def _on_class_change(self, label):
        try:
            i = self.class_labels.index(label)
            self.selected_class_id = self.class_ids[i]
        except Exception:
            pass

    # ---------------------------------------------------------------- 方式
    def _on_method_change(self):
        if self.method_var.get() == "replay":
            self.agree_check.configure(state="normal")
        else:
            self.agree_check.configure(state="disabled")

    # ---------------------------------------------------------------- 开始/停止
    def do_start(self):
        if not self.session:
            self._log("请先登录。")
            return
        if not self.selected_class_id:
            self._log("请先选择培训班。")
            return
        method = self.method_var.get()
        if method == "replay" and not self.agree_var.get():
            self._log("「快速刷课」存在风险，请先勾选上方「我已了解风险并同意」。")
            return

        self.stop_event.clear()
        self._set_busy(True)
        cid = self.selected_class_id
        threading.Thread(target=self._run_worker, args=(cid, method), daemon=True).start()

    def _run_worker(self, classid, method):
        try:
            if method == "replay":
                core.replay_class(self.session, classid, None, 300, 0.2,
                                  log=self._log, should_stop=self.stop_event.is_set)
                self.q.put(("done", "快速刷课处理结束。"))
            else:
                core.play_class(self.session, classid, None,
                                log=self._log, should_stop=self.stop_event.is_set)
                self.q.put(("done", "真实播放处理结束。"))
        except Exception as e:
            self.q.put(("done", f"运行出错: {e}"))

    def do_stop(self):
        self.stop_event.set()
        self._log("正在停止…")


if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    app = App()
    app.mainloop()
