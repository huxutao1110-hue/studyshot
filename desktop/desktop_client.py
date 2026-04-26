import json
import queue
import threading
import time
import uuid
import webbrowser
from pathlib import Path
from tkinter import BooleanVar, Canvas, StringVar, Text, Tk, ttk, END

import requests
from PIL import ImageGrab, Image, ImageDraw, ImageOps, ImageTk
from pynput import mouse, keyboard

try:
    import pystray
except Exception:
    pystray = None


CONFIG_PATH = Path(__file__).with_name("desktop_config.json")
ICON_PATH = Path(__file__).with_name("studyshot.ico")
ASSET_DIR = Path(__file__).resolve().parent.parent / "web" / "static" / "assets"
DEFAULT_PROVIDER_OPTIONS = ["deepseek_text"]
DEFAULT_USER_PROMPT = "请识别图片中的题目，并给出详细讲解和答案。如果截图里有多道题，请逐题解答，并在最后用“答案汇总”单独列出所有最终答案。"


PROMPT_PRESETS = [
    {"name": "通用解题", "text": DEFAULT_USER_PROMPT},
    {"name": "数学详细步骤", "text": "请识别图片中的数学题，先整理题目，再给出解题思路、详细步骤、关键公式和最终答案。若截图里有多道题，请逐题解答，最后用“答案汇总”列出所有最终答案。公式请用 Markdown + LaTeX 格式。"},
    {"name": "选择题快答", "text": "请识别图片中的选择题，先判断每题正确选项，再用简洁步骤说明为什么选它。若有多道选择题，请最后用“答案汇总”单独列出选项字母，例如：1. C、2. D。"},
    {"name": "代码题讲解", "text": "请识别图片中的代码或编程题，说明题意、解法思路，并给出可运行代码和关键注释。"},
    {"name": "仅 OCR 整理", "text": "请只提取并整理图片中的文字、公式、题干和选项，不要解题。"},
]


class StudyShotDesktop:
    """
    Hotkey + optimized UI + fixed two-point long-press logic + tray minimize.

    FIXED long-press behavior:
    - At point A: press and hold until threshold is reached -> point A is confirmed immediately.
    - Then release, move to point B, press and hold until threshold is reached -> point B is confirmed immediately and screenshot starts.
    - No extra wait after release.
    - No need to keep the cursor still after releasing.
    """

    MAX_LOG_LINES = 260

    def __init__(self):
        self.root = Tk()
        self.root.title("StudyShot 学习辅导截图工具")
        self.root.geometry("1240x840")
        self.root.minsize(1100, 720)

        self.server_var = StringVar(value="http://127.0.0.1:18000")
        self.username_var = StringVar(value="test")
        self.password_var = StringVar(value="123456")
        self.provider_var = StringVar(value="deepseek_text")
        self.listen_var = BooleanVar(value=True)
        self.hotkey_var = BooleanVar(value=True)
        self.press_seconds_var = StringVar(value="0.8")
        self.compact_log_var = BooleanVar(value=True)
        self.prompt_preset_var = StringVar(value=PROMPT_PRESETS[0]["name"])
        self.minimize_to_tray_var = BooleanVar(value=True)
        self.close_to_tray_var = BooleanVar(value=False)
        self.use_shared_model_var = BooleanVar(value=True)
        self.shared_model_status_var = StringVar(value="统一模型：未同步")
        self.model_api_status_var = StringVar(value="模型 API：未读取")
        self.network_status_var = StringVar(value="局域网地址：未查询")
        self.recent_jobs_var = StringVar(value="暂无最近任务记录\n完成截图上传后会在这里显示")

        self.token = ""
        self.device_id = ""
        self.trusted = False
        self.api_config_vars = {}
        self.api_config_fields = []
        self.api_fields_frame = None
        self.recent_jobs_label = None
        self.last_network_urls = []
        self.network_label = None
        self._theme_images = []
        self._sidebar_frame = None
        self._sidebar_label = None
        self._sidebar_source_image = None
        self._sidebar_photo = None
        self._sidebar_resize_job = None
        self._sidebar_last_size = None
        self.provider_options = list(DEFAULT_PROVIDER_OPTIONS)
        self._apply_window_icon()

        self.status_queue = queue.Queue()
        self.mouse_listener = None
        self.keyboard_listener = None
        self.tray_icon = None
        self._tray_thread = None
        self._is_quitting = False
        self._is_hidden_to_tray = False
        self._ignore_next_unmap = False

        self._mouse_lock = threading.Lock()
        self._pressing = False
        self._press_start_time = 0.0
        self._press_start_pos = None
        self._press_button = None
        self._press_generation = 0
        self._confirmed_generation = -1
        self._first_point = None
        self._last_confirm_time = 0.0
        self._min_move_px = 3
        self._double_confirm_guard = 0.30

        self._key_lock = threading.Lock()
        self._pressed_keys = set()
        self._last_hotkey_time = {}
        self._hotkey_cooldown = 0.8

        self._last_status_text = ""
        self._last_log_trim = 0.0

        self._load_config()
        self._build_ui()
        self._start_mouse_listener()
        self._start_keyboard_listener()
        self._start_tray_icon()
        self.root.bind('<Unmap>', self._on_window_unmap)
        self.root.after(700, self.load_providers)
        self.root.after(4500, self._shared_model_sync_loop)

        self.root.after(220, self._ui_tick)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _app_icon_path(self):
        candidates = [
            ICON_PATH,
            Path.cwd() / "studyshot.ico",
            Path.cwd() / "desktop" / "studyshot.ico",
        ]
        for path in candidates:
            if path.exists():
                return path
        return candidates[0]

    def _apply_window_icon(self):
        icon_path = self._app_icon_path()
        if not icon_path.exists():
            return
        try:
            self.root.iconbitmap(default=str(icon_path))
        except Exception:
            pass

    def _apply_theme(self):
        self.root.configure(bg="#f4f8ff")
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass

        font = ("Microsoft YaHei UI", 9)
        group_font = ("Microsoft YaHei UI", 10, "bold")

        style.configure("App.TFrame", background="#f4f8ff")
        style.configure("Hero.TFrame", background="#dcecff")
        style.configure("Hero.TLabel", background="#dcecff", foreground="#1a2d5c", font=font)
        style.configure("TFrame", background="#f4f8ff")
        style.configure("Card.TFrame", background="#ffffff")
        style.configure("TLabel", background="#ffffff", foreground="#24345d", font=font)
        style.configure("Muted.TLabel", background="#ffffff", foreground="#7382a6", font=font)
        style.configure("Accent.TLabel", background="#ffffff", foreground="#1f5edb", font=("Microsoft YaHei UI", 9, "bold"))
        style.configure("Toolbar.TLabel", background="#f4f8ff", foreground="#9fb4d8", font=("Microsoft YaHei UI", 14))
        style.configure("Status.TLabel", background="#f4f8ff", foreground="#24345d", font=font)
        style.configure("Success.Status.TLabel", background="#f4f8ff", foreground="#16804a", font=font)
        style.configure(
            "TLabelframe",
            background="#ffffff",
            bordercolor="#d9e5f6",
            lightcolor="#ffffff",
            darkcolor="#d9e5f6",
            relief="solid",
            padding=(12, 8),
        )
        style.configure("TLabelframe.Label", background="#ffffff", foreground="#2456aa", font=group_font)
        style.configure("TCheckbutton", background="#ffffff", foreground="#24345d", font=font)
        style.map(
            "TCheckbutton",
            background=[("active", "#ffffff")],
            foreground=[("active", "#1f5edb")],
        )
        style.configure(
            "TButton",
            foreground="#2456aa",
            background="#ffffff",
            bordercolor="#cfdcf2",
            lightcolor="#ffffff",
            darkcolor="#cfdcf2",
            padding=(10, 5),
            font=font,
        )
        style.map(
            "TButton",
            background=[("active", "#eef5ff"), ("pressed", "#dceaff")],
            foreground=[("active", "#1f5edb"), ("pressed", "#153f8b")],
        )
        style.configure(
            "Primary.TButton",
            foreground="#ffffff",
            background="#2f6fe4",
            bordercolor="#2f6fe4",
            lightcolor="#2f6fe4",
            darkcolor="#1f5edb",
            padding=(12, 6),
            font=("Microsoft YaHei UI", 9, "bold"),
        )
        style.map(
            "Primary.TButton",
            background=[("active", "#3d7cf0"), ("pressed", "#1f5edb")],
            foreground=[("active", "#ffffff"), ("pressed", "#ffffff")],
        )
        style.configure(
            "TEntry",
            fieldbackground="#ffffff",
            foreground="#142653",
            bordercolor="#cfdcf2",
            lightcolor="#ffffff",
            darkcolor="#cfdcf2",
            insertcolor="#2456aa",
            padding=(6, 4),
        )
        style.configure(
            "TCombobox",
            fieldbackground="#ffffff",
            foreground="#142653",
            bordercolor="#cfdcf2",
            lightcolor="#ffffff",
            darkcolor="#cfdcf2",
            arrowcolor="#2456aa",
            padding=(6, 4),
        )

    def _asset_path(self, name):
        candidates = [
            ASSET_DIR / name,
            Path.cwd().parent / "web" / "static" / "assets" / name,
            Path.cwd() / "web" / "static" / "assets" / name,
        ]
        for path in candidates:
            if path.exists():
                return path
        return candidates[0]

    def _load_theme_photo(self, name, max_size):
        path = self._asset_path(name)
        if not path.exists():
            return None
        try:
            img = Image.open(path).convert("RGB")
            resampling = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
            img.thumbnail(max_size, resampling)
            photo = ImageTk.PhotoImage(img)
            self._theme_images.append(photo)
            return photo
        except Exception:
            return None

    def _load_sidebar_source_image(self):
        for name in ["studyshot-desktop-sidebar.png", "studyshot-desktop-sidebar-fit.png"]:
            path = self._asset_path(name)
            if not path.exists():
                continue
            try:
                img = Image.open(path).convert("RGB")
                # The lower part of the design contains non-clickable mock navigation buttons.
                # Keep only the real poster area so the sidebar is decorative, not misleading.
                crop_bottom = min(img.height, int(img.width * 2.56))
                if crop_bottom > 0:
                    img = img.crop((0, 0, img.width, crop_bottom))
                return img
            except Exception:
                continue
        return None

    def _build_theme_sidebar(self, parent):
        hero = ttk.Frame(parent, style="Hero.TFrame", width=300)
        hero.pack(side="left", fill="y", padx=(0, 10), pady=0)
        hero.pack_propagate(False)

        self._sidebar_frame = hero
        self._sidebar_source_image = self._load_sidebar_source_image()
        if self._sidebar_source_image is None:
            ttk.Label(hero, text="新版桌面主题资源未找到", style="Hero.TLabel").pack(fill="both", expand=True, padx=18, pady=18)
            return

        self._sidebar_label = ttk.Label(hero, style="Hero.TLabel")
        self._sidebar_label.pack(fill="both", expand=True)
        hero.bind("<Configure>", self._schedule_sidebar_render)
        self.root.after(120, self._render_sidebar_image)

    def _schedule_sidebar_render(self, _event=None):
        if self._sidebar_resize_job:
            try:
                self.root.after_cancel(self._sidebar_resize_job)
            except Exception:
                pass
        self._sidebar_resize_job = self.root.after(60, self._render_sidebar_image)

    def _render_sidebar_image(self):
        self._sidebar_resize_job = None
        if self._sidebar_frame is None or self._sidebar_label is None or self._sidebar_source_image is None:
            return

        height = max(1, self._sidebar_frame.winfo_height())
        source_w, source_h = self._sidebar_source_image.size
        aspect = source_w / max(1, source_h)
        target_width = max(240, min(330, int(height * aspect)))
        current_width = max(1, self._sidebar_frame.winfo_width())

        if abs(current_width - target_width) > 2:
            self._sidebar_frame.configure(width=target_width)
            return

        size = (current_width, height)
        if size == self._sidebar_last_size:
            return

        try:
            resampling = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
            img = ImageOps.fit(self._sidebar_source_image, size, method=resampling, centering=(0.5, 0.0))
            self._sidebar_photo = ImageTk.PhotoImage(img)
            self._sidebar_label.configure(image=self._sidebar_photo)
            self._sidebar_last_size = size
        except Exception:
            pass

    def _style_text_widget(self, widget):
        widget.configure(
            bg="#ffffff",
            fg="#142653",
            insertbackground="#2456aa",
            selectbackground="#cfe0ff",
            selectforeground="#142653",
            relief="flat",
            borderwidth=0,
            highlightthickness=1,
            highlightbackground="#d9e5f6",
            highlightcolor="#7fa7f7",
            padx=10,
            pady=8,
        )

    def _build_ui(self):
        root = self.root
        self._apply_theme()

        shell = ttk.Frame(root, style="App.TFrame")
        shell.pack(fill="both", expand=True)
        self._build_theme_sidebar(shell)

        content = ttk.Frame(shell, style="App.TFrame")
        content.pack(side="left", fill="both", expand=True, padx=(0, 12), pady=10)
        content.columnconfigure(0, weight=3, uniform="main")
        content.columnconfigure(1, weight=2, uniform="main")
        content.rowconfigure(5, weight=1)

        toolbar = ttk.Frame(content, style="App.TFrame")
        toolbar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ttk.Label(toolbar, text="✧  ✦", style="Toolbar.TLabel").pack(side="left", padx=(8, 0))
        ttk.Button(toolbar, text="检查更新", command=self.check_update).pack(side="right", padx=(8, 0))
        ttk.Button(toolbar, text="使用方法", command=self.open_help).pack(side="right", padx=(8, 0))

        top = ttk.LabelFrame(content, text="⌂ 连接与登录")
        top.grid(row=1, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))
        top.columnconfigure(1, weight=1)
        top.columnconfigure(2, minsize=136)

        ttk.Label(top, text="后端地址").grid(row=0, column=0, sticky="w", padx=8, pady=5)
        ttk.Entry(top, textvariable=self.server_var, width=44).grid(row=0, column=1, sticky="we", padx=8, pady=5)
        ttk.Button(top, text="注册主设备", command=self.register).grid(row=0, column=2, sticky="ew", padx=8, pady=5)

        ttk.Label(top, text="账号").grid(row=1, column=0, sticky="w", padx=8, pady=5)
        ttk.Entry(top, textvariable=self.username_var, width=24).grid(row=1, column=1, sticky="we", padx=8, pady=5)
        ttk.Button(top, text="登录本设备", command=self.login, style="Primary.TButton").grid(row=1, column=2, sticky="ew", padx=8, pady=5)

        ttk.Label(top, text="密码").grid(row=2, column=0, sticky="w", padx=8, pady=5)
        ttk.Entry(top, textvariable=self.password_var, show="*", width=24).grid(row=2, column=1, sticky="we", padx=8, pady=5)
        ttk.Button(top, text="保存配置", command=self.save_config).grid(row=2, column=2, sticky="ew", padx=8, pady=5)

        action_row = ttk.Frame(top, style="Card.TFrame")
        action_row.grid(row=3, column=0, columnspan=3, sticky="ew", padx=6, pady=(6, 2))
        ttk.Button(action_row, text="清除历史", command=self.clear_history).pack(side="left", padx=(0, 8))
        ttk.Button(action_row, text="查询本机 IP", command=self.query_network_info).pack(side="left", padx=(0, 8))
        ttk.Button(action_row, text="复制地址", command=self.copy_network_url).pack(side="left", padx=(0, 8))
        self.network_label = ttk.Label(action_row, textvariable=self.network_status_var, cursor="hand2", foreground="#2563eb")
        self.network_label.pack(side="left", fill="x", expand=True, padx=(10, 0))
        self.network_label.bind("<Button-1>", lambda _event: self.open_network_url())

        recent_box = ttk.LabelFrame(content, text="◷ 最近任务")
        recent_box.grid(row=1, column=1, sticky="nsew", padx=(0, 0), pady=(0, 8))
        recent_header = ttk.Frame(recent_box, style="Card.TFrame")
        recent_header.pack(fill="x")
        ttk.Button(recent_header, text="刷新", command=self.check_jobs).pack(side="left", padx=(0, 8))
        ttk.Button(recent_header, text="清除历史", command=self.clear_history).pack(side="right")
        recent_empty = self._load_theme_photo("studyshot-desktop-empty.png", (150, 92))
        if recent_empty is not None:
            ttk.Label(recent_box, image=recent_empty).pack(pady=(8, 2))
        self.recent_jobs_label = ttk.Label(
            recent_box,
            textvariable=self.recent_jobs_var,
            style="Muted.TLabel",
            justify="center",
            wraplength=320,
        )
        self.recent_jobs_label.pack(fill="x", padx=8, pady=(2, 8))

        middle_left = ttk.Frame(content, style="App.TFrame")
        middle_left.grid(row=2, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))
        middle_left.columnconfigure(0, weight=1)
        middle_left.columnconfigure(1, weight=1)

        options = ttk.LabelFrame(middle_left, text="✧ 模型与提示")
        options.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        options.columnconfigure(1, weight=1)

        ttk.Label(options, text="模型").grid(row=0, column=0, padx=8, pady=6, sticky="w")
        self.provider_combo = ttk.Combobox(
            options,
            textvariable=self.provider_var,
            values=self.provider_options,
            state="readonly",
            width=24,
        )
        self.provider_combo.grid(row=0, column=1, padx=8, pady=6, sticky="we")
        self.provider_combo.bind("<<ComboboxSelected>>", self.on_provider_changed)

        ttk.Label(options, text="提示词类型").grid(row=1, column=0, padx=8, pady=6, sticky="w")
        preset_combo = ttk.Combobox(
            options,
            textvariable=self.prompt_preset_var,
            values=[p["name"] for p in PROMPT_PRESETS],
            state="readonly",
            width=18,
        )
        preset_combo.grid(row=1, column=1, padx=8, pady=6, sticky="we")
        preset_combo.bind("<<ComboboxSelected>>", lambda e: self.apply_prompt_preset(self.prompt_preset_var.get()))

        upload_box = ttk.LabelFrame(middle_left, text="全屏截图上传")
        upload_box.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        upload_canvas = Canvas(upload_box, height=104, bg="#f8fbff", highlightthickness=0, bd=0, cursor="hand2")
        upload_canvas.pack(fill="both", expand=True, padx=4, pady=4)
        upload_canvas.create_rectangle(12, 12, 285, 92, outline="#8db0f6", width=2, dash=(5, 3))
        upload_canvas.create_text(148, 38, text="📷", fill="#2f6fe4", font=("Microsoft YaHei UI", 24))
        upload_canvas.create_text(148, 66, text="全屏截图上传", fill="#2456aa", font=("Microsoft YaHei UI", 10, "bold"))
        upload_canvas.create_text(148, 84, text="点击或使用快捷键上传截图", fill="#7382a6", font=("Microsoft YaHei UI", 8))
        upload_canvas.bind("<Button-1>", lambda _event: self.fullscreen_upload())

        shared_box = ttk.LabelFrame(content, text="☁ 全端统一模型")
        shared_box.grid(row=2, column=1, sticky="nsew", pady=(0, 8))
        shared_box.columnconfigure(1, weight=1)

        ttk.Checkbutton(
            shared_box,
            text="跟随全端统一模型",
            variable=self.use_shared_model_var,
            command=self.on_shared_model_toggle
        ).grid(row=0, column=0, columnspan=2, padx=8, pady=6, sticky="w")
        ttk.Button(shared_box, text="读取统一模型", command=self.pull_shared_model).grid(row=1, column=0, padx=8, pady=6, sticky="ew")
        ttk.Button(shared_box, text="设为统一模型", command=self.push_shared_model).grid(row=1, column=1, padx=8, pady=6, sticky="ew")
        ttk.Label(shared_box, textvariable=self.shared_model_status_var, style="Accent.TLabel").grid(row=2, column=0, columnspan=2, padx=8, pady=(4, 6), sticky="w")

        api_box = ttk.LabelFrame(content, text="⚙ 当前模型 API 配置")
        api_box.grid(row=3, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))
        api_box.columnconfigure(3, weight=1)

        ttk.Button(api_box, text="读取 API 配置", command=self.pull_model_api_config).grid(row=0, column=0, padx=6, pady=5, sticky="w")
        ttk.Button(api_box, text="保存 API 配置", command=self.save_model_api_config).grid(row=0, column=1, padx=6, pady=5, sticky="w")
        ttk.Button(api_box, text="清除 API 配置", command=self.clear_model_api_config).grid(row=0, column=2, padx=6, pady=5, sticky="w")
        ttk.Label(api_box, textvariable=self.model_api_status_var).grid(row=0, column=3, padx=8, pady=5, sticky="w")

        self.api_fields_frame = ttk.Frame(api_box, style="Card.TFrame")
        self.api_fields_frame.grid(row=1, column=0, columnspan=4, padx=6, pady=(0, 6), sticky="we")
        self.api_fields_frame.columnconfigure(1, weight=1)
        ttk.Label(self.api_fields_frame, text="登录后可读取当前模型 API 配置。", style="Muted.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")

        options2 = ttk.LabelFrame(content, text="截图与隐藏设置")
        options2.grid(row=3, column=1, sticky="nsew", pady=(0, 8))
        options2.columnconfigure(1, weight=1)

        ttk.Checkbutton(options2, text="启用长按两点截图", variable=self.listen_var, command=self.save_config).grid(row=0, column=0, columnspan=2, padx=8, pady=4, sticky="w")
        ttk.Checkbutton(options2, text="启用全局快捷键", variable=self.hotkey_var, command=self.save_config).grid(row=1, column=0, columnspan=2, padx=8, pady=4, sticky="w")
        ttk.Checkbutton(options2, text="最小化到托盘图标", variable=self.minimize_to_tray_var, command=self.save_config).grid(row=2, column=0, columnspan=2, padx=8, pady=4, sticky="w")
        ttk.Checkbutton(options2, text="关闭按钮也隐藏", variable=self.close_to_tray_var, command=self.save_config).grid(row=3, column=0, columnspan=2, padx=8, pady=4, sticky="w")
        ttk.Checkbutton(options2, text="精简日志", variable=self.compact_log_var, command=self.save_config).grid(row=4, column=0, columnspan=2, padx=8, pady=4, sticky="w")

        ttk.Label(options2, text="长按持续时间").grid(row=5, column=0, padx=8, pady=5, sticky="w")
        ttk.Combobox(
            options2,
            textvariable=self.press_seconds_var,
            values=["0.4", "0.5", "0.6", "0.8", "1.0", "1.2", "1.5", "2.0"],
            width=8,
        ).grid(row=5, column=1, padx=8, pady=5, sticky="e")

        hotkeys = ttk.LabelFrame(content, text="⌨ 快捷键 / 切换方式")
        hotkeys.grid(row=4, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))
        hotkey_text = (
            "Ctrl+Alt 或 Shift+A：全屏截图 / 发送截图\n"
            "Alt+Z 或 Shift+Z：切换到 qwen_vl 直接识图模型\n"
            "Shift+C：切换不同模型：qwen_vl → deepseek_text → custom_vision\n"
            "Alt+A：切换不同题型提示词：通用解题 → 数学详细步骤 → 选择题快答 → 代码题讲解 → OCR整理\n"
            "鼠标左键长按两点：在第一处按住到达时间即确认 → 松开 → 到第二处按住到达时间即截图上传\n全端统一模型：网页改模型后，桌面端勾选“跟随全端统一模型”会自动同步\n最小化：隐藏到系统托盘/隐藏图标；托盘右键可显示窗口、全屏截图、退出"
        )
        ttk.Label(hotkeys, text=hotkey_text, justify="left", wraplength=620).pack(anchor="w", padx=10, pady=8)
        ttk.Button(hotkeys, text="打开完整帮助文档", command=self.open_help).pack(anchor="e", padx=10, pady=(0, 8))

        prompt_frame = ttk.LabelFrame(content, text="提示词（将随截图一起发送）")
        prompt_frame.grid(row=4, column=1, sticky="nsew", pady=(0, 8))
        self.prompt_text = Text(prompt_frame, height=4, wrap="word", undo=False)
        self._style_text_widget(self.prompt_text)
        self.prompt_text.pack(fill="x", padx=8, pady=6)
        self.prompt_text.insert("1.0", self._prompt_text_for_name(self.prompt_preset_var.get()))

        status_frame = ttk.Frame(content, style="App.TFrame")
        status_frame.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        ttk.Label(status_frame, text="状态：", style="Status.TLabel").pack(side="left")
        self.status_label = ttk.Label(status_frame, text="就绪", style="Success.Status.TLabel")
        self.status_label.pack(side="left", fill="x", expand=True)
        ttk.Label(status_frame, text="版本：v1.2.0", style="Status.TLabel").pack(side="right")

        log_frame = ttk.LabelFrame(content, text="日志 / 结果")
        log_frame.grid(row=5, column=0, columnspan=2, sticky="nsew")
        log_actions = ttk.Frame(log_frame, style="Card.TFrame")
        log_actions.pack(fill="x", padx=8, pady=(0, 2))
        ttk.Button(log_actions, text="清空日志", command=self.clear_log).pack(side="right")
        self.status_text = Text(log_frame, height=7, wrap="word", undo=False)
        self._style_text_widget(self.status_text)
        self.status_text.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        yscroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.status_text.yview)
        yscroll.pack(side="right", fill="y", padx=(0, 8), pady=8)
        self.status_text.configure(yscrollcommand=yscroll.set)

        self.log("已启动：快捷键版 + 修正后的两点长按截图 + 托盘 + 全端统一模型。")
        self.log("现在的逻辑是：按住到达时间立即确认，松开后直接移动到下一点，不需要停留等待。")
        self.log("如果勾选“跟随全端统一模型”，网页端改模型后，桌面端会自动同步。")

    def _load_config(self):
        try:
            if CONFIG_PATH.exists():
                data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                self.server_var.set(data.get("server", self.server_var.get()))
                self.username_var.set(data.get("username", self.username_var.get()))
                self.password_var.set(data.get("password", self.password_var.get()))
                self.provider_var.set(data.get("provider", self.provider_var.get()))
                self.press_seconds_var.set(str(data.get("press_seconds", self.press_seconds_var.get())))
                self.listen_var.set(bool(data.get("listen_mouse", True)))
                self.hotkey_var.set(bool(data.get("enable_hotkeys", True)))
                self.compact_log_var.set(bool(data.get("compact_log", True)))
                self.prompt_preset_var.set(data.get("prompt_preset", self.prompt_preset_var.get()))
                self.minimize_to_tray_var.set(bool(data.get("minimize_to_tray", True)))
                self.close_to_tray_var.set(bool(data.get("close_to_tray", False)))
                self.use_shared_model_var.set(bool(data.get("use_shared_model", True)))
        except Exception:
            pass

    def save_config(self):
        data = {
            "server": self.server_var.get().strip(),
            "username": self.username_var.get().strip(),
            "password": self.password_var.get(),
            "provider": self.provider_var.get(),
            "press_seconds": self.press_seconds_var.get(),
            "listen_mouse": bool(self.listen_var.get()),
            "enable_hotkeys": bool(self.hotkey_var.get()),
            "compact_log": bool(self.compact_log_var.get()),
            "prompt_preset": self.prompt_preset_var.get(),
            "minimize_to_tray": bool(self.minimize_to_tray_var.get()),
            "close_to_tray": bool(self.close_to_tray_var.get()),
            "use_shared_model": bool(self.use_shared_model_var.get()),
        }
        CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        self.log("配置已保存。")

    # ---------- Shared model sync ----------

    def on_provider_changed(self, event=None):
        self.save_config()
        if self.use_shared_model_var.get() and self.token:
            self.push_shared_model(silent=True)
        if self.token:
            self.pull_model_api_config(silent=True)

    def load_providers(self):
        threading.Thread(target=self._load_providers_worker, daemon=True).start()

    def _load_providers_worker(self):
        try:
            r = requests.get(self._server() + "/settings/providers", timeout=8)
            if not r.ok:
                return
            data = r.json()
            providers = [item.get("id") for item in (data.get("providers") or []) if item.get("id")]
            if providers:
                self.status_queue.put(("providers", providers))
        except Exception:
            pass

    def on_shared_model_toggle(self):
        self.save_config()
        if self.use_shared_model_var.get():
            self.log("已开启：跟随全端统一模型。")
            if self.token:
                self.pull_shared_model(silent=True)
        else:
            self.log("已关闭：跟随全端统一模型。")

    def _shared_model_sync_loop(self):
        try:
            if self.use_shared_model_var.get() and self.token:
                threading.Thread(target=self._pull_shared_model_worker, args=(True,), daemon=True).start()
        except Exception:
            pass
        self.root.after(4500, self._shared_model_sync_loop)

    def pull_shared_model(self, silent=False):
        if not self.token:
            self.log("请先登录后再读取统一模型。")
            return
        threading.Thread(target=self._pull_shared_model_worker, args=(silent,), daemon=True).start()

    def _pull_shared_model_worker(self, silent=False):
        try:
            r = requests.get(self._server() + "/settings/shared-model", headers=self._headers(), timeout=12)
            if not r.ok:
                if not silent:
                    self.status_queue.put(("log", f"读取统一模型失败：{r.text}"))
                return
            data = r.json()
            provider = (data.get("provider") or "").strip()
            if provider:
                self.status_queue.put(("set_provider", provider))
                self.status_queue.put(("shared_model_status", f"统一模型：{provider}"))
                if not silent:
                    self.status_queue.put(("log", f"已读取统一模型：{provider}"))
        except Exception as e:
            if not silent:
                self.status_queue.put(("log", f"读取统一模型异常：{e}"))

    def push_shared_model(self, silent=False):
        if not self.token:
            self.log("请先登录后再设置统一模型。")
            return
        threading.Thread(target=self._push_shared_model_worker, args=(self.provider_var.get(), silent), daemon=True).start()

    def _push_shared_model_worker(self, provider, silent=False):
        try:
            r = requests.post(
                self._server() + "/settings/shared-model",
                headers={**self._headers(), "Content-Type": "application/json"},
                json={"provider": provider},
                timeout=12,
            )
            if not r.ok:
                if not silent:
                    self.status_queue.put(("log", f"设置统一模型失败：{r.text}"))
                return
            data = r.json()
            provider = (data.get("provider") or provider).strip()
            self.status_queue.put(("shared_model_status", f"统一模型：{provider}"))
            if not silent:
                self.status_queue.put(("log", f"已设置统一模型：{provider}"))
                self.status_queue.put(("status", f"统一模型：{provider}"))
        except Exception as e:
            if not silent:
                self.status_queue.put(("log", f"设置统一模型异常：{e}"))

    # ---------- Model API config ----------

    def pull_model_api_config(self, silent=False):
        if not self.token:
            self.log("请先登录后再读取模型 API 配置。")
            return
        threading.Thread(
            target=self._pull_model_api_config_worker,
            args=(self.provider_var.get(), silent),
            daemon=True,
        ).start()

    def _pull_model_api_config_worker(self, provider, silent=False):
        try:
            r = requests.get(
                self._server() + f"/settings/model-api/{provider}",
                headers=self._headers(),
                timeout=12,
            )
            if not r.ok:
                text = f"读取模型 API 配置失败：{r.text}"
                self.status_queue.put(("api_status", text))
                if not silent:
                    self.status_queue.put(("log", text))
                return
            data = r.json()
            self.status_queue.put(("api_config", data))
            if not silent:
                self.status_queue.put(("log", f"已读取模型 API 配置：{data.get('label') or provider}"))
        except Exception as e:
            text = f"读取模型 API 配置异常：{e}"
            self.status_queue.put(("api_status", text))
            if not silent:
                self.status_queue.put(("log", text))

    def _render_model_api_config(self, data):
        if self.api_fields_frame is None:
            return

        for child in self.api_fields_frame.winfo_children():
            child.destroy()

        fields = data.get("fields") or []
        self.api_config_fields = fields
        self.api_config_vars = {}

        if not fields:
            ttk.Label(self.api_fields_frame, text="当前模型没有可配置的 API 字段。").grid(row=0, column=0, columnspan=3, sticky="w")
            self.model_api_status_var.set("模型 API：无字段")
            return

        self.api_fields_frame.columnconfigure(1, weight=1)
        for row, field in enumerate(fields):
            name = field.get("name", "")
            secret = bool(field.get("secret"))
            label = field.get("label") or name

            ttk.Label(self.api_fields_frame, text=label, width=24).grid(row=row, column=0, padx=(0, 6), pady=2, sticky="w")
            var = StringVar(value="" if secret else field.get("value", ""))
            entry = ttk.Entry(self.api_fields_frame, textvariable=var, show="*" if secret else "", width=42)
            entry.grid(row=row, column=1, padx=(0, 6), pady=2, sticky="we")

            if secret:
                hint = "已配置，留空不改" if field.get("configured") else "未配置"
            else:
                hint = name
            ttk.Label(self.api_fields_frame, text=hint, width=18).grid(row=row, column=2, pady=2, sticky="w")
            self.api_config_vars[name] = var

        self.model_api_status_var.set(f"模型 API：{data.get('label') or data.get('provider') or '已读取'}")

    def save_model_api_config(self):
        if not self.token:
            self.log("请先登录后再保存模型 API 配置。")
            return

        values = {}
        for name, var in self.api_config_vars.items():
            value = var.get().strip()
            if value:
                values[name] = value

        if not values:
            self.model_api_status_var.set("模型 API：没有填写需要保存的值")
            return

        threading.Thread(
            target=self._save_model_api_config_worker,
            args=(self.provider_var.get(), values),
            daemon=True,
        ).start()

    def _save_model_api_config_worker(self, provider, values):
        try:
            r = requests.post(
                self._server() + f"/settings/model-api/{provider}",
                headers={**self._headers(), "Content-Type": "application/json"},
                json={"values": values},
                timeout=15,
            )
            if not r.ok:
                text = f"保存模型 API 配置失败：{r.text}"
                self.status_queue.put(("api_status", text))
                self.status_queue.put(("log", text))
                return
            data = r.json()
            updated = ", ".join(data.get("updated") or []) or "无变化"
            self.status_queue.put(("api_config", data))
            self.status_queue.put(("api_status", f"模型 API：已保存 {updated}"))
            self.status_queue.put(("log", f"模型 API 配置已保存：{updated}"))
        except Exception as e:
            text = f"保存模型 API 配置异常：{e}"
            self.status_queue.put(("api_status", text))
            self.status_queue.put(("log", text))

    def clear_model_api_config(self):
        if not self.token:
            self.log("请先登录后再清除模型 API 配置。")
            return
        threading.Thread(
            target=self._clear_model_api_config_worker,
            args=(self.provider_var.get(),),
            daemon=True,
        ).start()

    def _clear_model_api_config_worker(self, provider):
        try:
            r = requests.post(
                self._server() + f"/settings/model-api/{provider}/clear",
                headers=self._headers(),
                timeout=15,
            )
            if not r.ok:
                text = f"清除模型 API 配置失败：{r.text}"
                self.status_queue.put(("api_status", text))
                self.status_queue.put(("log", text))
                return
            data = r.json()
            cleared = ", ".join(data.get("cleared") or []) or "无"
            self.status_queue.put(("api_config", data))
            self.status_queue.put(("api_status", f"模型 API Key：已清除 {cleared}"))
            self.status_queue.put(("log", f"模型 API Key 已清除：{cleared}"))
        except Exception as e:
            text = f"清除模型 API 配置异常：{e}"
            self.status_queue.put(("api_status", text))
            self.status_queue.put(("log", text))

    def _prompt_text_for_name(self, name):
        for preset in PROMPT_PRESETS:
            if preset["name"] == name:
                return preset["text"]
        return PROMPT_PRESETS[0]["text"]

    def apply_prompt_preset(self, name):
        self.prompt_text.delete("1.0", END)
        self.prompt_text.insert("1.0", self._prompt_text_for_name(name))
        self.save_config()
        self.log(f"已切换提示词：{name}")
        self.set_status(f"提示词：{name}")

    def cycle_prompt_preset(self):
        names = [p["name"] for p in PROMPT_PRESETS]
        current = self.prompt_preset_var.get()
        try:
            idx = names.index(current)
        except ValueError:
            idx = 0
        next_name = names[(idx + 1) % len(names)]
        self.prompt_preset_var.set(next_name)
        self.root.after(0, lambda: self.apply_prompt_preset(next_name))

    def cycle_provider(self):
        providers = self.provider_options or DEFAULT_PROVIDER_OPTIONS
        current = self.provider_var.get()
        try:
            idx = providers.index(current)
        except ValueError:
            idx = 0
        next_provider = providers[(idx + 1) % len(providers)]
        self.provider_var.set(next_provider)
        self.save_config()
        self.log(f"已切换模型：{next_provider}")
        self.set_status(f"模型：{next_provider}")

    def set_vision_provider(self):
        self.provider_var.set("qwen_vl")
        self.save_config()
        self.log("已切换到 qwen_vl 直接识图模型。")
        self.set_status("模型：qwen_vl")

    def _server(self):
        return self.server_var.get().strip().rstrip("/")

    def _prompt(self):
        return self.prompt_text.get("1.0", "end").strip() or DEFAULT_USER_PROMPT

    def _headers(self):
        return {"Authorization": f"Bearer {self.token}"}

    def query_network_info(self):
        threading.Thread(target=self._query_network_info_worker, daemon=True).start()

    def _query_network_info_worker(self):
        try:
            r = requests.get(self._server() + "/network/ips", timeout=8)
            if not r.ok:
                self.status_queue.put(("network_status", "局域网地址：查询失败"))
                self.status_queue.put(("log", f"查询本机 IP 失败：{r.text}"))
                return

            data = r.json()
            urls = data.get("access_urls") or []
            local_url = data.get("local_url") or f"{self._server()}"
            self.last_network_urls = urls or [local_url]
            if urls:
                short = "；".join(urls[:2])
                self.status_queue.put(("network_status", f"局域网地址：{short}"))
            else:
                self.status_queue.put(("network_status", "局域网地址：未检测到 IPv4"))

            lines = [
                "本机/局域网访问地址：",
                f"电脑本机：{local_url}",
            ]
            if urls:
                lines += [f"手机/平板：{url}" for url in urls]
            else:
                lines.append("手机/平板：未检测到局域网 IPv4，请确认电脑已连接 Wi-Fi/网线。")
            if data.get("client_ip"):
                lines.append(f"当前连接设备 IP：{data.get('client_ip')}")
            if data.get("hostname"):
                lines.append(f"电脑名称：{data.get('hostname')}")
            self.status_queue.put(("log", "\n".join(lines)))
        except Exception as e:
            self.status_queue.put(("network_status", "局域网地址：查询异常"))
            self.status_queue.put(("log", f"查询本机 IP 异常：{e}"))

    def copy_network_url(self):
        if not self.last_network_urls:
            self.query_network_info()
            self.log("正在查询局域网地址，查询完成后再点一次复制。")
            return

        text = self.last_network_urls[0]
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update()
            self.set_status(f"已复制局域网地址：{text}")
            self.log(f"已复制局域网地址：{text}")
        except Exception as e:
            self.log(f"复制局域网地址失败：{e}")

    def open_network_url(self):
        if not self.last_network_urls:
            self.query_network_info()
            self.log("正在查询局域网地址，查询完成后点击蓝色地址即可打开。")
            return

        url = self.last_network_urls[0]
        try:
            webbrowser.open(url)
            self.set_status(f"已打开局域网地址：{url}")
            self.log(f"已打开局域网地址：{url}")
        except Exception as e:
            self.log(f"打开局域网地址失败：{e}")

    def open_help(self):
        url = self._server() + "/help"
        try:
            webbrowser.open(url)
            self.set_status("已打开使用方法")
            self.log(f"已打开使用方法：{url}")
        except Exception as e:
            self.log(f"打开使用方法失败：{e}")

    def check_update(self):
        self.set_status("当前版本：v1.2.0")
        self.log("当前版本：v1.2.0。如需发布新版，请重新运行 BUILD_EXE.bat 打包。")

    def register(self):
        self._auth("/auth/register", trusted_device=True)

    def login(self):
        self._auth("/auth/login", trusted_device=False)

    def _auth(self, path, trusted_device):
        self.save_config()
        self.set_status("登录中...")
        threading.Thread(target=self._auth_worker, args=(path, trusted_device), daemon=True).start()

    def _auth_worker(self, path, trusted_device):
        try:
            r = requests.post(
                self._server() + path,
                json={
                    "username": self.username_var.get().strip(),
                    "password": self.password_var.get(),
                    "device_name": "desktop",
                    "trusted_device": trusted_device,
                },
                timeout=15,
            )
            if not r.ok:
                self.status_queue.put(("log", f"登录失败：{r.text}"))
                self.status_queue.put(("status", "登录失败"))
                return
            data = r.json()
            self.token = data["access_token"]
            self.device_id = data["device_id"]
            self.trusted = bool(data["trusted_device"])
            self.status_queue.put(("log", f"登录成功。device_id={self.device_id} trusted={self.trusted}"))
            self.status_queue.put(("status", "登录成功"))
            if self.use_shared_model_var.get():
                self._pull_shared_model_worker(silent=True)
            self._pull_model_api_config_worker(self.provider_var.get(), silent=True)
        except Exception as e:
            self.status_queue.put(("log", f"登录异常：{e}"))
            self.status_queue.put(("status", "登录异常"))


    # ---------- Tray / hidden icon ----------

    def _start_tray_icon(self):
        if pystray is None:
            self.log("未安装 pystray，最小化到隐藏图标不可用。请运行补丁安装依赖。")
            return
        if self.tray_icon is not None:
            return

        menu = pystray.Menu(
            pystray.MenuItem("显示窗口", self._tray_show_window, default=True),
            pystray.MenuItem("全屏截图上传", self._tray_fullscreen_upload),
            pystray.MenuItem("退出 StudyShot", self._tray_quit),
        )
        self.tray_icon = pystray.Icon(
            "StudyShot",
            self._create_tray_image(),
            "StudyShot 学习辅导截图工具",
            menu,
        )
        self._tray_thread = threading.Thread(target=self.tray_icon.run, daemon=True)
        self._tray_thread.start()
        self.log("系统托盘图标已启动。最小化后会进入隐藏图标。")

    def _create_tray_image(self):
        icon_path = self._app_icon_path()
        if icon_path.exists():
            try:
                img = Image.open(icon_path).convert("RGBA")
                resampling = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
                return img.resize((64, 64), resampling)
            except Exception:
                pass

        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle((6, 6, 58, 58), radius=14, fill=(37, 99, 235, 255))
        draw.rectangle((18, 18, 46, 46), outline=(255, 255, 255, 255), width=3)
        draw.line((18, 42, 32, 30, 46, 42), fill=(255, 255, 255, 255), width=3)
        draw.ellipse((23, 22, 29, 28), fill=(255, 255, 255, 255))
        return img

    def _on_window_unmap(self, event=None):
        if event is not None and event.widget is not self.root:
            return
        if self._is_quitting or self._ignore_next_unmap:
            return
        if not self.minimize_to_tray_var.get():
            return

        # Tkinter reports minimized windows as 'iconic'. Hide it from taskbar after minimize.
        try:
            if self.root.state() == "iconic":
                self.root.after(80, self.hide_to_tray)
        except Exception:
            pass

    def hide_to_tray(self):
        if self._is_quitting:
            return
        if not self.minimize_to_tray_var.get():
            return
        try:
            self._is_hidden_to_tray = True
            self.root.withdraw()
            self.status_queue.put(("status", "已最小化到隐藏图标"))
        except Exception as e:
            self.status_queue.put(("log", f"最小化到托盘失败：{e}"))

    def show_window(self):
        def _show():
            try:
                self._ignore_next_unmap = True
                self._is_hidden_to_tray = False
                self.root.deiconify()
                self.root.state("normal")
                self.root.lift()
                self.root.focus_force()
                self.root.after(350, lambda: setattr(self, "_ignore_next_unmap", False))
                self.set_status("窗口已显示")
            except Exception as e:
                self.status_queue.put(("log", f"显示窗口失败：{e}"))
        self.root.after(0, _show)

    def _tray_show_window(self, icon=None, item=None):
        self.show_window()

    def _tray_fullscreen_upload(self, icon=None, item=None):
        self.status_queue.put(("log", "托盘菜单触发：全屏截图上传"))
        self.root.after(0, self.fullscreen_upload)

    def _tray_quit(self, icon=None, item=None):
        self._is_quitting = True
        try:
            if self.tray_icon:
                self.tray_icon.stop()
        except Exception:
            pass
        self.root.after(0, self._quit_app)

    def _quit_app(self):
        try:
            self.save_config()
        except Exception:
            pass
        try:
            if self.mouse_listener:
                self.mouse_listener.stop()
        except Exception:
            pass
        try:
            if self.keyboard_listener:
                self.keyboard_listener.stop()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def _start_mouse_listener(self):
        if self.mouse_listener:
            return
        self.mouse_listener = mouse.Listener(on_click=self._on_mouse_click)
        self.mouse_listener.daemon = True
        self.mouse_listener.start()
        self.log("鼠标监听已启动。")

    def _on_mouse_click(self, x, y, button, pressed):
        if not self.listen_var.get():
            return
        if button != mouse.Button.left:
            return

        if pressed:
            with self._mouse_lock:
                self._pressing = True
                self._press_start_time = time.time()
                self._press_start_pos = (int(x), int(y))
                self._press_button = button
                self._press_generation += 1
                generation = self._press_generation
            threading.Thread(
                target=self._confirm_long_press_worker,
                args=(generation, int(x), int(y)),
                daemon=True,
            ).start()
            return

        with self._mouse_lock:
            self._pressing = False
            self._press_button = None
            self._press_start_time = 0.0
            self._press_start_pos = None

    def _confirm_long_press_worker(self, generation, start_x, start_y):
        required = self._get_press_seconds()
        start = time.time()
        last_bucket = -1

        while True:
            time.sleep(0.03)
            now = time.time()

            with self._mouse_lock:
                if (not self._pressing) or (generation != self._press_generation):
                    return

            elapsed = now - start
            percent = int(min(100, (elapsed / required) * 100))
            bucket = percent // 25
            if bucket != last_bucket:
                last_bucket = bucket
                self.status_queue.put(("status", f"长按确认中：{percent}%  坐标=({start_x}, {start_y})"))

            if elapsed >= required:
                self._confirm_point(generation, start_x, start_y)
                return

    def _confirm_point(self, generation, x, y):
        now = time.time()
        with self._mouse_lock:
            if generation == self._confirmed_generation:
                return
            if now - self._last_confirm_time < self._double_confirm_guard:
                return
            self._confirmed_generation = generation
            self._last_confirm_time = now

        point = (int(x), int(y))

        if self._first_point is None:
            self._first_point = point
            self.status_queue.put(("log", f"第一个点已确认：{point}。现在松开鼠标，移动到第二个点，再按住到达时间即可截图。"))
            self.status_queue.put(("status", "第一个点已确认"))
            return

        first = self._first_point
        self._first_point = None

        if abs(first[0] - point[0]) < self._min_move_px or abs(first[1] - point[1]) < self._min_move_px:
            self.status_queue.put(("log", "第二个点太接近第一个点，已取消。请重新选两个角。"))
            self.status_queue.put(("status", "已取消：两点太近"))
            return

        left = min(first[0], point[0])
        top = min(first[1], point[1])
        right = max(first[0], point[0])
        bottom = max(first[1], point[1])

        self.status_queue.put(("log", f"第二个点已确认，区域=({left}, {top}, {right}, {bottom})，开始截图上传..."))
        self.status_queue.put(("status", "第二个点已确认，正在截图上传"))
        threading.Thread(target=self.capture_and_upload, args=((left, top, right, bottom),), daemon=True).start()

    def _get_press_seconds(self):
        try:
            v = float(self.press_seconds_var.get())
            return max(0.25, min(5.0, v))
        except Exception:
            return 0.8

    def _start_keyboard_listener(self):
        if self.keyboard_listener:
            return
        self.keyboard_listener = keyboard.Listener(on_press=self._on_key_press, on_release=self._on_key_release)
        self.keyboard_listener.daemon = True
        self.keyboard_listener.start()
        self.log("全局快捷键监听已启动。")

    def _key_name(self, key):
        if key in (keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r):
            return "shift"
        if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            return "ctrl"
        if key in (keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr):
            return "alt"
        if isinstance(key, keyboard.KeyCode) and key.char:
            return key.char.lower()
        return str(key)

    def _on_key_press(self, key):
        if not self.hotkey_var.get():
            return
        name = self._key_name(key)
        with self._key_lock:
            self._pressed_keys.add(name)
            keys = set(self._pressed_keys)

        if "ctrl" in keys and "alt" in keys:
            self._trigger_hotkey("ctrl_alt_fullscreen", self.fullscreen_upload_hotkey)
            return
        if "shift" in keys and "a" in keys:
            self._trigger_hotkey("shift_a_fullscreen", self.fullscreen_upload_hotkey)
            return
        if ("alt" in keys and "z" in keys) or ("shift" in keys and "z" in keys):
            self._trigger_hotkey("z_vision", lambda: self.root.after(0, self.set_vision_provider))
            return
        if "shift" in keys and "c" in keys:
            self._trigger_hotkey("shift_c_cycle_model", lambda: self.root.after(0, self.cycle_provider))
            return
        if "alt" in keys and "a" in keys:
            self._trigger_hotkey("alt_a_cycle_prompt", lambda: self.root.after(0, self.cycle_prompt_preset))
            return

    def _on_key_release(self, key):
        name = self._key_name(key)
        with self._key_lock:
            self._pressed_keys.discard(name)

    def _trigger_hotkey(self, name, callback):
        now = time.time()
        last = self._last_hotkey_time.get(name, 0)
        if now - last < self._hotkey_cooldown:
            return
        self._last_hotkey_time[name] = now
        try:
            callback()
        except Exception as e:
            self.status_queue.put(("log", f"快捷键执行失败：{e}"))

    def fullscreen_upload_hotkey(self):
        self.status_queue.put(("log", "快捷键触发：全屏截图上传"))
        self.root.after(0, self.fullscreen_upload)

    def fullscreen_upload(self):
        if not self.token:
            self.log("请先登录。")
            self.set_status("请先登录")
            return

        should_restore = False
        try:
            state = self.root.state()
            should_restore = state not in {"withdrawn", "iconic"} and bool(self.root.winfo_viewable())
        except Exception:
            should_restore = False

        if should_restore:
            try:
                self._ignore_next_unmap = True
                self.root.withdraw()
                self.root.update_idletasks()
                self.set_status("已隐藏窗口，准备全屏截图...")
                self.log("已临时隐藏桌面端窗口，准备全屏截图。")
                threading.Thread(target=self._delayed_fullscreen_capture_worker, args=(True,), daemon=True).start()
                return
            except Exception as e:
                self._ignore_next_unmap = False
                self.log(f"隐藏窗口失败，将直接截图：{e}")

        threading.Thread(target=self.capture_and_upload, args=(None, False), daemon=True).start()

    def _delayed_fullscreen_capture_worker(self, restore_window):
        time.sleep(0.42)
        self.capture_and_upload(None, restore_window=restore_window)

    def _restore_after_temporary_capture_hide(self):
        try:
            self._is_hidden_to_tray = False
            self.root.deiconify()
            self.root.state("normal")
            self.root.lift()
            self.root.after(350, lambda: setattr(self, "_ignore_next_unmap", False))
        except Exception as e:
            self._ignore_next_unmap = False
            self.status_queue.put(("log", f"恢复窗口失败：{e}"))

    def capture_and_upload(self, bbox, restore_window=False):
        if not self.token:
            self.status_queue.put(("log", "请先登录。"))
            self.status_queue.put(("status", "请先登录"))
            if restore_window:
                self.status_queue.put(("restore_window", None))
            return
        try:
            self.status_queue.put(("status", "正在截图..."))
            img = ImageGrab.grab(bbox=bbox) if bbox else ImageGrab.grab()
            tmp = Path(__file__).with_name(f"shot_{uuid.uuid4().hex}.png")
            img.save(tmp)
            if restore_window:
                self.status_queue.put(("restore_window", None))

            self.status_queue.put(("status", "正在上传..."))
            with tmp.open("rb") as f:
                files = {"file": (tmp.name, f, "image/png")}
                data = {"provider": self.provider_var.get(), "prompt": self._prompt()}
                r = requests.post(self._server() + "/jobs/upload", headers=self._headers(), files=files, data=data, timeout=60)

            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass

            if not r.ok:
                self.status_queue.put(("log", f"上传失败：{r.text}"))
                self.status_queue.put(("status", "上传失败"))
                return

            job_id = r.json().get("job_id")
            self.status_queue.put(("log", f"上传成功，任务 {job_id} 已开始分析。"))
            self.status_queue.put(("status", "上传成功，等待模型处理"))
            threading.Thread(target=self.poll_job, args=(job_id,), daemon=True).start()
        except Exception as e:
            if restore_window:
                self.status_queue.put(("restore_window", None))
            self.status_queue.put(("log", f"截图/上传异常：{e}"))
            self.status_queue.put(("status", "截图/上传异常"))

    def poll_job(self, job_id):
        last_status = None
        for _ in range(120):
            time.sleep(1.6)
            try:
                r = requests.get(self._server() + f"/jobs/{job_id}", headers=self._headers(), timeout=15)
                if not r.ok:
                    self.status_queue.put(("log", f"查询任务失败：{r.text}"))
                    self.status_queue.put(("status", "查询任务失败"))
                    return
                data = r.json()
                status = data.get("status")

                if status != last_status:
                    last_status = status
                    self.status_queue.put(("log", f"任务状态：{status}"))
                    self.status_queue.put(("status", f"任务状态：{status}"))
                else:
                    self.status_queue.put(("status", f"任务状态：{status}"))

                if status in {"done", "error"}:
                    result = data.get("result") or data.get("error") or "无结果"
                    self.status_queue.put(("log", f"任务完成：\n{result}\n"))
                    self.status_queue.put(("status", "任务完成"))
                    return
            except Exception as e:
                self.status_queue.put(("log", f"查询异常：{e}"))
                self.status_queue.put(("status", "查询异常"))
                return

    def clear_history(self):
        if not self.token:
            self.log("请先登录后再清除历史记录。")
            return
        threading.Thread(target=self._clear_history_worker, daemon=True).start()

    def _clear_history_worker(self):
        try:
            self.status_queue.put(("status", "正在清除历史记录..."))
            r = requests.post(self._server() + "/jobs/clear", headers=self._headers(), timeout=20)
            if not r.ok:
                self.status_queue.put(("log", f"清除历史失败：{r.text}"))
                self.status_queue.put(("status", "清除历史失败"))
                return
            deleted = int((r.json() or {}).get("deleted") or 0)
            self.status_queue.put(("log", f"历史记录已清除：{deleted} 条任务。"))
            self.status_queue.put(("status", f"历史记录已清除：{deleted} 条"))
            self.status_queue.put(("recent_jobs", "暂无最近任务记录\n完成截图上传后会在这里显示"))
        except Exception as e:
            self.status_queue.put(("log", f"清除历史异常：{e}"))
            self.status_queue.put(("status", "清除历史异常"))

    def check_jobs(self):
        if not self.token:
            self.log("请先登录。")
            return
        threading.Thread(target=self._check_jobs_worker, daemon=True).start()

    def _check_jobs_worker(self):
        try:
            self.status_queue.put(("status", "正在查询最近任务..."))
            r = requests.get(self._server() + "/jobs", headers=self._headers(), timeout=15)
            if not r.ok:
                self.status_queue.put(("log", f"查询失败：{r.text}"))
                self.status_queue.put(("status", "查询失败"))
                return
            jobs = r.json()
            lines = [f"最近任务数：{len(jobs)}"]
            recent_lines = []
            for j in jobs[:5]:
                line = f"{j['id'][:8]} | {j['status']} | {j['provider']} | {j.get('created_at')}"
                lines.append(line)
                recent_lines.append(line)
            self.status_queue.put(("recent_jobs", "\n".join(recent_lines) if recent_lines else "暂无最近任务记录\n完成截图上传后会在这里显示"))
            self.status_queue.put(("log", "\n".join(lines)))
            self.status_queue.put(("status", "最近任务已更新"))
        except Exception as e:
            self.status_queue.put(("log", f"查询异常：{e}"))
            self.status_queue.put(("status", "查询异常"))

    def set_status(self, text):
        self._last_status_text = text
        self.status_label.configure(text=text)

    def log(self, text):
        ts = time.strftime("%H:%M:%S")
        self.status_text.insert(END, f"[{ts}] {text}\n")
        self.status_text.see(END)
        now = time.time()
        if now - self._last_log_trim > 1.0:
            self._trim_log_lines()
            self._last_log_trim = now

    def clear_log(self):
        self.status_text.delete("1.0", END)
        self.set_status("日志已清空")

    def _trim_log_lines(self):
        try:
            line_count = int(self.status_text.index("end-1c").split(".")[0])
            if line_count > self.MAX_LOG_LINES:
                delete_to = max(1, line_count - self.MAX_LOG_LINES)
                self.status_text.delete("1.0", f"{delete_to}.0")
        except Exception:
            pass

    def _ui_tick(self):
        log_items = []
        latest_status = None
        try:
            while True:
                kind, msg = self.status_queue.get_nowait()
                if kind == "status":
                    latest_status = msg
                elif kind == "set_provider":
                    try:
                        old_provider = self.provider_var.get()
                        self.provider_var.set(msg)
                        self.save_config()
                        if msg != old_provider and self.token:
                            self.pull_model_api_config(silent=True)
                    except Exception:
                        pass
                elif kind == "shared_model_status":
                    try:
                        self.shared_model_status_var.set(msg)
                    except Exception:
                        pass
                elif kind == "providers":
                    try:
                        providers = list(msg)
                        self.provider_options = providers
                        self.provider_combo.configure(values=providers)
                        if self.provider_var.get() not in providers and providers:
                            self.provider_var.set(providers[0])
                            self.save_config()
                    except Exception:
                        pass
                elif kind == "api_config":
                    try:
                        self._render_model_api_config(msg)
                    except Exception as e:
                        log_items.append(f"渲染模型 API 配置失败：{e}")
                elif kind == "api_status":
                    try:
                        self.model_api_status_var.set(msg)
                    except Exception:
                        pass
                elif kind == "network_status":
                    try:
                        self.network_status_var.set(msg)
                    except Exception:
                        pass
                elif kind == "recent_jobs":
                    try:
                        self.recent_jobs_var.set(msg)
                    except Exception:
                        pass
                elif kind == "restore_window":
                    self._restore_after_temporary_capture_hide()
                else:
                    log_items.append(msg)
        except queue.Empty:
            pass

        if latest_status and latest_status != self._last_status_text:
            self.set_status(latest_status)

        if log_items:
            if self.compact_log_var.get():
                log_items = [item for item in log_items if "长按确认中" not in item]
            if log_items:
                ts = time.strftime("%H:%M:%S")
                text = "".join(f"[{ts}] {item}\n" for item in log_items)
                self.status_text.insert(END, text)
                self.status_text.see(END)
                self._trim_log_lines()

        self.root.after(220, self._ui_tick)

    def _on_close(self):
        if self.close_to_tray_var.get() and not self._is_quitting:
            self.hide_to_tray()
            return
        self._is_quitting = True
        try:
            if self.tray_icon:
                self.tray_icon.stop()
        except Exception:
            pass
        self._quit_app()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = StudyShotDesktop()
    app.run()
