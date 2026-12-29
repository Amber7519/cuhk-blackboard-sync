"""Windows desktop interface for CUHK-Sync. Run with Python 3.13 x64."""
from __future__ import annotations

import ctypes
import os
import queue
import sys
import threading
import time
import tkinter as tk
from collections import Counter
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

HERE = Path(__file__).resolve().parent
if sys.version_info[:2] == (3, 13):
    sys.path.insert(0, str(HERE / "runtime"))

from blackboard import Reader, Session, SiteError, Stopped
from filing import CATEGORIES, Library, SaveError, local_files


def worker(jobs, events, stop):
    """Own Edge on one thread. Never pass a live browser object to Tk."""
    session = Session()
    watch_until = 0

    def report(kind, value):
        events.put((kind, value))

    def progress(label):
        report("status", label)

    try:
        while True:
            try:
                task, args = jobs.get(timeout=0.8 if watch_until else None)
            except queue.Empty:
                if time.monotonic() >= watch_until or stop.is_set() or not session.connected():
                    watch_until = 0
                elif session.at_blackboard():
                    watch_until = 0
                    report("signed_in", None)
                continue
            watch_until = 0
            if task == "quit":
                return
            try:
                if task == "login":
                    session.open()
                    watch_until = time.monotonic() + 300
                    progress("已打开专用 Edge。登录有效时自动读取课程，如有验证提示请在浏览器中完成。")
                elif task == "forget":
                    session.forget()
                    report("forgotten", None)
                    progress("已清除本机专用登录资料。点「打开 Blackboard」可重新登录。")
                elif task in ("list", "scan"):
                    if not session.context or not session.browser.is_connected() or not session.context.pages:
                        raise SiteError("先点「打开 Blackboard」，在单独的 Edge 窗口中登录。")
                    reader = Reader(session.context, progress, stop)
                    if task == "list":
                        courses = reader.courses()
                        report("courses", courses)
                        progress(f"找到 {len(courses)} 门课程。勾选需要的课程，再点「扫描附件」。")
                    else:
                        files, failures = [], 0
                        for course in args:
                            reader.checkpoint()
                            try:
                                failures += reader.scan(course, files.append)
                            except SiteError as exc:
                                failures += 1
                                progress(f"{course.title} · {exc}")
                        report("preview", files)
                        result = f"扫描了 {len(args)} 门课，找到 {len(files)} 个附件。"
                        if failures:
                            result += f" 有 {failures} 处未能读取，详见记录。"
                        if files:
                            result += " 可在保存前调整分类。"
                        else:
                            result += " 请检查登录及课程权限，也可以用「整理本地文件」。"
                        progress(result)
                elif task == "local":
                    files = []
                    for item in local_files(args):
                        if stop.is_set():
                            raise Stopped()
                        files.append(item)
                    report("preview", files)
                    progress(f"读到 {len(files)} 个本地文件。将按文件夹名「{args.name}」作为课程名归类复制，原件保留。")
                elif task == "existing":
                    if not (args/".cuhk-files.sqlite3").is_file():
                        raise SiteError("这里没有历史下载记录，请先用「更改位置」选择原下载根目录。")
                    library = Library(args)
                    try:
                        files = list(library.misplaced())
                    finally:
                        library.close()
                    report("preview", files)
                    progress(f"找到 {len(files)} 个可从 lectures 重新归类的旧文件。请核对预览，确认后才会移动。"
                             if files else "当前保存位置没有需要从 lectures 移出的已记录文件。")
                elif task == "save":
                    files, folder, recheck = args
                    if not files[0][1].local and (not session.context or not session.browser.is_connected()):
                        raise SiteError("请重新打开 Blackboard 并登录，再扫描课程。")
                    reader = Reader(session.context, progress, stop)
                    library = Library(folder)
                    stats = Counter()
                    try:
                        for idx, (row, item) in enumerate(files, 1):
                            reader.checkpoint()
                            progress(f"{idx} / {len(files)}    {item.name}")
                            try:
                                result, dest = library.save(item, reader.download, recheck)
                                report("line", f"{result}  {dest.relative_to(library.root)}")
                            except (SaveError, SiteError, OSError, ValueError) as exc:
                                result = "失败"
                                report("line", f"{item.name} · {exc}")
                            stats[result] += 1
                            report("saved", (row, result))
                    finally:
                        library.close()
                    progress("处理完成    " + "    ".join(f"{k} {v}" for k, v in stats.items()) +
                             ("    点击「查看记录」检查原因。" if stats["失败"] else ""))
            except Stopped:
                progress("本次操作已停止。已经保存的文件会保留。")
            except (SiteError, SaveError, OSError) as exc:
                report("status" if task == "list" and args == "auto" else "error", str(exc))
            except Exception as exc:
                report("error", f"操作没有完成（{type(exc).__name__}）。请检查登录、网络和保存目录。")
            finally:
                report("ready", task)
    finally:
        session.close()
        report("closed", None)


INK, MUTED, PURPLE = "#262139", "#625f71", "#532780"
BACKGROUND, LIGHT = "#f5f4f8", "#eee8f7"
FONT = "Microsoft YaHei UI"


def make_table(parent, columns, headings, widths, stretches, height):
    outer = ttk.Frame(parent)
    tree = ttk.Treeview(outer, columns=columns, show="headings", height=height)
    for key, name, width, stretch in zip(columns, headings, widths, stretches):
        tree.heading(key, text=name, anchor="w")
        tree.column(key, width=width, minwidth=32, stretch=stretch, anchor="w")
    vertical = ttk.Scrollbar(outer, orient="vertical", command=tree.yview)
    horizontal = ttk.Scrollbar(outer, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    tree.tag_configure("off", foreground="#898596")
    tree.tag_configure("failed", foreground="#ab2635")
    tree.grid(row=0, column=0, sticky="nsew")
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")
    outer.rowconfigure(0, weight=1)
    outer.columnconfigure(0, weight=1)
    outer.pack(fill="both", expand=True)
    return tree


class Window:
    def __init__(self, root):
        self.root = root
        root.title("CUHK  ·  Blackboard 资料下载")
        root.configure(background=BACKGROUND)
        self.scale = root.winfo_fpixels("1i") / 96
        px = self.px
        width = min(px(1130), root.winfo_screenwidth()-48)
        height = min(px(735), root.winfo_screenheight()-95)
        root.geometry(f"{width}x{height}")
        root.minsize(min(width, px(885)), min(height, px(575)))
        self.jobs, self.events = queue.Queue(), queue.Queue()
        self.stop = threading.Event()
        self.busy = self.closing = False
        self.courses, self.files, self.buttons, self.log = [], [], [], []
        self.checked, self.results = set(), {}
        self.root_dir = tk.StringVar(value=str(Path.home() / "Downloads" / "CUHK"))
        self.message = tk.StringVar(value="双击启动后自动恢复本机登录。如需切换账号，请先清除登录。")
        self.summary = tk.StringVar(value="等待扫描")
        self.recheck = tk.BooleanVar(value=False)
        self.kind = tk.StringVar(value="作业")
        self.number = tk.StringVar()
        self.style()

        banner = tk.Frame(root, bg=PURPLE, padx=px(22), pady=px(13))
        banner.pack(fill="x")
        tk.Label(banner, text="CUHK   /   课程资料", bg=PURPLE, fg="white", font=(FONT, 16, "bold")).pack(side="left")
        tk.Label(banner, text="BLACKBOARD     •     香港中文大学", bg=PURPLE, fg="#eee6f8", font=(FONT, 9)).pack(side="right")
        body = ttk.Frame(root, padding=(px(18), px(12)))
        body.pack(fill="both", expand=True)
        bar = ttk.Frame(body)
        bar.pack(fill="x")
        self.button(bar, "1   打开 Blackboard", lambda: self.submit("login"), primary=True)
        self.button(bar, "2   读取课程", lambda: self.submit("list"))
        self.button(bar, "3   扫描附件", self.scan)
        self.button(bar, "清除登录", self.forget, right=True)
        self.button(bar, "整理本地文件", self.load_local, right=True)
        self.button(bar, "整理已下载", lambda: self.submit("existing", Path(self.root_dir.get()).resolve()), right=True)
        self.button(bar, "查看记录", self.show_log, right=True, lock=False)
        status = ttk.Frame(body)
        status.pack(fill="x", pady=px(8))
        self.stop_button = ttk.Button(status, text="停止", command=self.cancel, state="disabled")
        self.stop_button.pack(side="right")
        self.indicator = ttk.Progressbar(status, mode="indeterminate", length=px(62))
        self.indicator.pack(side="right", padx=px(8))
        ttk.Label(status, textvariable=self.message, foreground=PURPLE, anchor="w").pack(side="left", fill="x", expand=True)

        foot = ttk.Frame(body)
        foot.pack(side="bottom", fill="x", pady=(px(11), 0))
        ttk.Label(foot, text="保存到").pack(side="left")
        ttk.Entry(foot, textvariable=self.root_dir, state="readonly", width=20).pack(side="left", fill="x", expand=True, padx=px(7))
        self.button(foot, "更改位置", self.pick)
        self.button(foot, "打开目录", self.reveal)
        self.button(foot, "下载所选文件", self.save, primary=True)
        self.save_button = self.buttons[-1]

        center = ttk.Frame(body)
        center.pack(fill="both", expand=True)
        center.rowconfigure(0, weight=1)
        center.columnconfigure(1, weight=1)
        left = ttk.Frame(center, style="White.TFrame", padding=px(11), width=px(246))
        left.grid(row=0, column=0, sticky="ns", padx=(0, px(12)))
        left.pack_propagate(False)
        right = ttk.Frame(center, style="White.TFrame", padding=px(11))
        right.grid(row=0, column=1, sticky="nsew")
        self.heading(left, "选择课程")
        row = ttk.Frame(left, style="White.TFrame")
        row.pack(fill="x", pady=px(6))
        self.button(row, "全选", lambda: self.select_courses(True))
        self.button(row, "清空", lambda: self.select_courses(False))
        self.course_tree = make_table(left, ("box", "course"), ("选", "课程编号 / 名称"), [px(38), px(400)], [False, True], 5)
        self.course_tree.bind("<Button-1>", self.course_click)
        self.course_tree.bind("<space>", lambda _: self.toggle_courses(self.course_tree.selection()))
        self.heading(right, "分类预览")
        row = ttk.Frame(right, style="White.TFrame")
        row.pack(fill="x", pady=px(6))
        self.button(row, "全选", lambda: self.select_files("*"))
        self.button(row, "清空", lambda: self.select_files(""))
        ttk.Label(row, text="  仅勾选 ", background="white").pack(side="left")
        self.filter = ttk.Combobox(row, values=list(CATEGORIES.values()), width=12, state="readonly")
        self.filter.pack(side="left", padx=(0, px(7)))
        self.filter.set("选择类别")
        self.filter.bind("<<ComboboxSelected>>", self.only_kind)
        self.button(row, "仅代码", lambda: self.select_files("code"))
        self.button(row, "仅数据", lambda: self.select_files("data"))
        detail = ttk.Frame(right, style="White.TFrame")
        detail.pack(side="bottom", fill="x", pady=(px(9), 0))
        ttk.Label(detail, textvariable=self.summary, background="white", foreground=PURPLE, wraplength=px(510)).pack(anchor="w")
        edits = ttk.Frame(detail, style="White.TFrame")
        edits.pack(fill="x", pady=(px(7), 0))
        ttk.Label(edits, text="改为 ", background="white").pack(side="left")
        self.combo = ttk.Combobox(edits, textvariable=self.kind, values=list(CATEGORIES.values()), width=11, state="readonly")
        self.combo.pack(side="left")
        ttk.Label(edits, text="  作业号 ", background="white").pack(side="left")
        ttk.Entry(edits, textvariable=self.number, width=4).pack(side="left", padx=(0, px(7)))
        self.button(edits, "应用到高亮行", self.apply)
        ttk.Checkbutton(edits, text="重新核对内容", variable=self.recheck, style="White.TCheckbutton").pack(side="right")
        self.tree = make_table(right, ("check", "name", "kind", "course", "result", "trail"),
            ("选", "文件名", "分类目录", "课程", "状态", "原始位置"),
            list(map(px, (38, 216, 147, 141, 76, 260))), (False, True, False, False, False, True), 6)
        self.tree.bind("<Button-1>", self.file_click)
        self.tree.bind("<space>", lambda _: self.toggle_files(self.tree.selection()))
        self.tree.bind("<<TreeviewSelect>>", self.show_category)
        self.tree.bind("<Double-Button-1>", self.details)
        self.thread = threading.Thread(target=worker, args=(self.jobs, self.events, self.stop), daemon=True)
        self.thread.start()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(80, self.poll)

    def px(self, n):
        return round(n * self.scale)

    def style(self):
        s = ttk.Style()
        s.theme_use("clam")
        s.configure(".", font=(FONT, 10), foreground=INK, background=BACKGROUND)
        s.configure("White.TFrame", background="white")
        s.configure("White.TCheckbutton", background="white", font=(FONT, 9))
        s.configure("TButton", background=LIGHT, foreground=PURPLE, borderwidth=0,
                    padding=(self.px(10), self.px(6)), width=-3, font=(FONT, 9, "bold"))
        s.map("TButton", background=[("active", "#dfd2f0")], foreground=[("disabled", "#908a9b")])
        s.configure("Main.TButton", background=PURPLE, foreground="white")
        s.map("Main.TButton", background=[("disabled", "#d9d2e2"), ("active", "#69379c")])
        s.configure("Treeview", rowheight=self.px(31), borderwidth=0, font=(FONT, 9),
                    background="white", fieldbackground="white")
        s.configure("Treeview.Heading", relief="flat", padding=4, background="#f3f1f6", foreground=MUTED, font=(FONT, 9))
        s.map("Treeview", background=[("selected", "#e9dffa")], foreground=[("selected", PURPLE)])
        s.configure("Horizontal.TProgressbar", background=PURPLE, troughcolor=LIGHT, borderwidth=0, thickness=5)

    def heading(self, parent, label):
        ttk.Label(parent, text=label, font=(FONT, 12, "bold"), background="white").pack(anchor="w")

    def button(self, parent, text, action, primary=False, right=False, lock=True):
        b = ttk.Button(parent, text=text, command=action, style="Main.TButton" if primary else "TButton")
        b.pack(side="right" if right else "left", padx=(0, self.px(5)))
        if lock:
            self.buttons.append(b)

    def set_busy(self, active):
        self.busy = active
        self.filter.configure(state="disabled" if active else "readonly")
        for b in self.buttons:
            b.configure(state="disabled" if active else "normal")
        self.stop_button.configure(state="normal" if active else "disabled")
        if active:
            self.indicator.start(14)
        else:
            self.indicator.stop()

    def submit(self, task, args=None):
        if not self.busy:
            if task in ("login", "forget"):
                self.courses = []
                self.select_courses(False)
            if task in ("login", "forget", "scan", "local", "existing"):
                self.preview([])
            self.stop.clear()
            self.set_busy(True)
            self.message.set(dict(login="正在恢复专用 Edge 中的学校登录…", list="正在读取课程…", forget="正在清除本机登录资料…",
                                  existing="正在核对旧课件的文件类型…", scan="正在查找附件…", local="正在整理本地目录…", save="正在保存文件…")[task])
            self.jobs.put((task, args))

    def cancel(self):
        self.stop.set()
        self.message.set("正在等当前请求结束…")
        self.stop_button.configure(state="disabled")

    def poll(self):
        for _ in range(150):
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "closed":
                self.root.destroy()
                return
            if self.closing:
                continue
            if kind in ("error", "line", "status"):
                self.log.append(value)
                if kind != "line":
                    self.message.set(value)
                if kind == "error":
                    messagebox.showwarning("课程资料", value, parent=self.root)
            elif kind == "courses":
                self.courses = value
                self.select_courses(len(value) == 1)
                self.preview([])
            elif kind == "signed_in" and not self.busy and not self.files and not self.courses:
                self.submit("list", "auto")
            elif kind == "forgotten":
                self.log.clear()
            elif kind == "preview":
                self.preview(value)
            elif kind == "ready":
                self.set_busy(False)
                if value == "save":
                    self.count()
            elif kind == "saved":
                row, result = value
                self.results[row] = result
                if result == "已归类":
                    self.files[row].checked = False
                self.draw_file(row)
        self.root.after(80, self.poll)

    def forget(self):
        if messagebox.askyesno("清除登录", "将关闭本工具的 Edge 窗口，清除专用浏览器资料，包括登录、历史记录及该窗口中的其他本地设置。\n\n已下载文件和日常 Edge 不受影响。是否继续？",
                               default="no", parent=self.root):
            self.submit("forget")

    def show_log(self):
        win = tk.Toplevel(self.root)
        win.title("本次操作记录")
        box = tk.Text(win, width=84, height=24, font=(FONT, 10), padx=14, pady=12, wrap="word")
        scroll = ttk.Scrollbar(win, orient="vertical", command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        box.pack(expand=True, fill="both")
        box.insert("end", "\n".join(self.log) or "本次还没有操作记录。")
        box.see("end")
        box.configure(state="disabled")

    def select_courses(self, all_on):
        self.checked = set(range(len(self.courses))) if all_on else set()
        self.course_tree.delete(*self.course_tree.get_children())
        for i, course in enumerate(self.courses):
            self.course_tree.insert("", "end", iid=str(i), values=("☑" if all_on else "☐", f"{course.code}  {course.title}".strip()))

    def toggle_courses(self, ids):
        if self.busy:
            return
        for row in ids:
            i = int(row)
            self.checked.symmetric_difference_update({i})
            self.course_tree.set(row, "box", "☑" if i in self.checked else "☐")

    def course_click(self, event):
        row = self.course_tree.identify_row(event.y)
        if row:
            self.toggle_courses([row])
            self.message.set(self.courses[int(row)].title)

    def scan(self):
        if not self.checked:
            self.message.set("请先读取课程，再点左侧课程名勾选一门或多门课。")
            return
        self.submit("scan", [self.courses[i] for i in sorted(self.checked)])

    def preview(self, files):
        self.files, self.results = files, {}
        self.filter.set("选择类别")
        self.tree.delete(*self.tree.get_children())
        for i in range(len(files)):
            self.draw_file(i)
        self.save_button.configure(text="移动所选文件" if files and files[0].prior_id else
                                   "复制所选文件" if files and files[0].local else "下载所选文件")
        self.count()

    def draw_file(self, row):
        f = self.files[row]
        result = self.results.get(row, "")
        values = ("☑" if f.checked else "☐", f.name, "/".join(f.directory.parts[1:]), f.course, result, " / ".join(f.trail))
        tags = ("failed",) if result == "失败" else () if f.checked else ("off",)
        if self.tree.exists(str(row)):
            self.tree.item(str(row), values=values, tags=tags)
        else:
            self.tree.insert("", "end", iid=str(row), values=values, tags=tags)

    def count(self):
        counts = Counter(f.category for f in self.files if f.checked)
        text = f"已勾选 {sum(counts.values())} / {len(self.files)}    " + "   ".join(f"{v} {counts[k]}" for k, v in CATEGORIES.items() if counts[k])
        self.summary.set(text if self.files else "扫描后可按类别勾选。双击文件名查看来源和保存位置。")

    def only_kind(self, event):
        self.select_files(next(k for k, v in CATEGORIES.items() if v == self.filter.get()))

    def select_files(self, category):
        self.filter.set(CATEGORIES.get(category, "选择类别"))
        for i, item in enumerate(self.files):
            item.checked = category in ("*", item.category)
            self.draw_file(i)
        self.count()

    def file_click(self, event):
        row = self.tree.identify_row(event.y)
        if row and self.tree.identify_column(event.x) == "#1":
            self.toggle_files([row])
            return "break"

    def toggle_files(self, rows):
        if self.busy:
            return
        self.filter.set("选择类别")
        for row in rows:
            i = int(row)
            self.files[i].checked = not self.files[i].checked
            self.draw_file(i)
        self.count()

    def show_category(self, event):
        ids = self.tree.selection()
        if len(ids) == 1:
            f = self.files[int(ids[0])]
            self.kind.set(CATEGORIES[f.category])
            self.number.set(f.hw)

    def details(self, event):
        row = self.tree.identify_row(event.y)
        if row and self.tree.identify_column(event.x) != "#1":
            f = self.files[int(row)]
            messagebox.showinfo(f.name, "原始位置\n" + " / ".join((f.course, *f.trail)) +
                                "\n\n计划保存到\n" + str(Path(self.root_dir.get()) / f.directory / f.name))

    def apply(self):
        rows = self.tree.selection()
        if not rows:
            self.message.set("先点文件名高亮要调整的行。按住 Ctrl 或 Shift 可以多选。")
            return
        key = next(k for k, v in CATEGORIES.items() if v == self.kind.get())
        number = self.number.get().strip() if key == "assignments" else ""
        if number and not (number.isascii() and number.isdigit() and len(number) <= 3):
            self.message.set("作业号请填 1 到 3 位数字，也可以留空。")
            return
        for row in rows:
            i = int(row)
            self.files[i].manual = True
            self.files[i].category = key
            self.files[i].hw = str(int(number)) if number else ""
            self.results.pop(i, None)
            self.draw_file(i)
        self.count()
        self.message.set(f"已调整 {len(rows)} 个文件的分类。更改仅用于这一次保存。")

    def load_local(self):
        path = filedialog.askdirectory(title="选择一门课程的本地文件夹（含子目录）", mustexist=True)
        if path:
            self.source = Path(path).resolve()
            self.submit("local", self.source)

    def pick(self):
        path = filedialog.askdirectory(title="选择保存课程资料的位置")
        if path:
            self.root_dir.set(path)

    def reveal(self):
        try:
            path = Path(self.root_dir.get())
            path.mkdir(parents=True, exist_ok=True)
            os.startfile(str(path.resolve()))
        except OSError as exc:
            messagebox.showwarning("目录无法打开", str(exc))

    def save(self):
        selected = [(i, f) for i, f in enumerate(self.files) if f.checked]
        if not selected:
            self.message.set("请先扫描资料，勾选需要保存的文件。")
            return
        folder = Path(self.root_dir.get()).resolve()
        if selected[0][1].prior_id:
            if any(Path(f.source).parent.parent.parent != folder for _,f in selected):
                self.message.set("保存位置已改变，请重新点「整理已下载」。")
                return
            if not messagebox.askyesno("整理已下载", f"按预览目录移动 {len(selected)} 个已选文件？\n\n只会移动旧 lectures 中勾选的文件。遇到同名文件会跳过。", default="no", parent=self.root):
                return
        elif selected[0][1].local:
            folder_course = folder / selected[0][1].course
            if folder_course.resolve().is_relative_to(self.source) or self.source.is_relative_to(folder_course.resolve()):
                self.message.set("请更改保存位置，避免把整理后的文件复制回原文件夹。")
                return
        self.submit("save", (selected, folder, self.recheck.get()))

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.stop.set()
        self.root.withdraw()
        self.jobs.put(("quit", None))


if __name__ == "__main__":
    if os.name == "nt":
        ctypes.windll.user32.SetProcessDPIAware()
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CUHKSync.CourseDownloader")
        # Only one process may own the dedicated Edge profile at a time.
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.restype = ctypes.c_void_p
        instance = kernel.CreateMutexW(None, False, r"Local\CUHKSync.CourseDownloader.ProfileV1")
        if instance and ctypes.get_last_error() == 183:
            user = ctypes.windll.user32
            user.FindWindowW.restype = ctypes.c_void_p
            hwnd = ctypes.c_void_p(user.FindWindowW(None, "CUHK  ·  Blackboard 资料下载"))
            if hwnd:
                user.ShowWindow(hwnd, 9)
                user.SetForegroundWindow(hwnd)
            sys.exit()
    root = tk.Tk()
    icon = HERE / "cuhk-sync.ico"
    if os.name == "nt" and icon.is_file():
        try:
            root.iconbitmap(default=str(icon))
        except tk.TclError:
            pass  # A missing or unsupported icon must not block the downloader.
    window = Window(root)
    window.submit("login")
    root.mainloop()
