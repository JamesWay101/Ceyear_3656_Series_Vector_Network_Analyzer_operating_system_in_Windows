"""Tkinter desktop GUI for 3656 series VNA control."""

from __future__ import annotations

from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable, TypeVar

from .exporters import save_csv, save_plot_jpg, save_plot_ppm, save_touchstone
from .scpi import (
    MeasurementData,
    SDataParseError,
    SweepConfig,
    build_fdata_query_commands,
    build_setup_commands,
    build_sdata_query_commands,
    build_single_sweep_commands,
    make_mock_measurement,
    parse_fdata,
    parse_sdata,
)
from .transport import (
    InstrumentTransport,
    MockTransport,
    SocketTransport,
    TransportError,
    VisaTransport,
    build_visa_resource,
)


T = TypeVar("T")

APP_BG = "#f3f6fb"
CARD_BG = "#ffffff"
TEXT_COLOR = "#172033"
MUTED_COLOR = "#667085"
PRIMARY_COLOR = "#2563eb"
PRIMARY_HOVER = "#1d4ed8"
BORDER_COLOR = "#d9e2ef"
PLOT_LINE_COLOR = "#2563eb"
LOG_BG = "#0f172a"
LOG_FG = "#dbeafe"


class VnaControllerApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("3656 矢量网络分析仪控制软件")
        self.geometry("1240x780")
        self.minsize(1100, 700)
        self.configure(bg=APP_BG)

        self.transport: InstrumentTransport | None = None
        self.current_data: MeasurementData | None = None
        self.message_queue: queue.Queue[Callable[[], None]] = queue.Queue()

        self.backend_var = tk.StringVar(value="Socket")
        self.host_var = tk.StringVar(value="192.168.1.100")
        self.port_var = tk.StringVar(value="1024")
        self.timeout_var = tk.StringVar(value="5")

        self.start_var = tk.StringVar(value="1e6")
        self.stop_var = tk.StringVar(value="100e6")
        self.points_var = tk.StringVar(value="201")
        self.power_var = tk.StringVar(value="-10")
        self.ifbw_var = tk.StringVar(value="3000")
        self.sparam_var = tk.StringVar(value="S21")
        self.export_name_a_var = tk.StringVar(value="")
        self.export_name_b_var = tk.StringVar(value="")
        self.auto_sync_var = tk.BooleanVar(value=False)
        self.auto_sync_interval_var = tk.StringVar(value="2")
        self.auto_sync_running = False
        self.auto_sync_last_error = ""

        self.status_var = tk.StringVar(value="未连接")
        self._configure_style()
        self._build_layout()
        self.after(100, self._poll_queue)
        self.after(1000, self._auto_sync_tick)

    def _configure_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        font_normal = ("Microsoft YaHei UI", 10)
        font_title = ("Microsoft YaHei UI", 15, "bold")
        font_section = ("Microsoft YaHei UI", 11, "bold")

        style.configure(".", font=font_normal)
        style.configure("App.TFrame", background=APP_BG)
        style.configure("Card.TFrame", background=CARD_BG, relief="flat")
        style.configure("TLabel", background=CARD_BG, foreground=TEXT_COLOR, font=font_normal)
        style.configure("Muted.TLabel", background=CARD_BG, foreground=MUTED_COLOR, font=font_normal)
        style.configure("Title.TLabel", background=CARD_BG, foreground=TEXT_COLOR, font=font_title)
        style.configure("Section.TLabel", background=CARD_BG, foreground=TEXT_COLOR, font=font_section)
        style.configure("Status.TLabel", background=CARD_BG, foreground=PRIMARY_COLOR, font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("TButton", padding=(12, 8), background="#eef4ff", foreground=TEXT_COLOR, borderwidth=0)
        style.map("TButton", background=[("active", "#dbeafe")])
        style.configure("Primary.TButton", padding=(12, 8), background=PRIMARY_COLOR, foreground="#ffffff", borderwidth=0)
        style.map("Primary.TButton", background=[("active", PRIMARY_HOVER)], foreground=[("active", "#ffffff")])
        style.configure("TCheckbutton", background=CARD_BG, foreground=TEXT_COLOR, font=font_normal)
        style.configure("TEntry", fieldbackground="#f8fafc", bordercolor=BORDER_COLOR, lightcolor=BORDER_COLOR, darkcolor=BORDER_COLOR)
        style.configure("TCombobox", fieldbackground="#f8fafc", bordercolor=BORDER_COLOR, lightcolor=BORDER_COLOR, darkcolor=BORDER_COLOR)

    def _build_layout(self) -> None:
        root = ttk.Frame(self, padding=16, style="App.TFrame")
        root.pack(fill=tk.BOTH, expand=True)
        root.columnconfigure(0, weight=1)
        root.columnconfigure(1, weight=0)
        root.rowconfigure(0, weight=1)

        left = ttk.Frame(root, style="App.TFrame")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        left.rowconfigure(0, weight=1)
        left.rowconfigure(1, weight=0)
        left.columnconfigure(0, weight=1)

        right_shell = ttk.Frame(root, padding=0, style="App.TFrame", width=370)
        right_shell.grid(row=0, column=1, sticky="ns")
        right_shell.grid_propagate(False)
        right_shell.rowconfigure(0, weight=1)
        right_shell.columnconfigure(0, weight=1)

        settings_canvas = tk.Canvas(right_shell, width=360, bg=APP_BG, highlightthickness=0)
        settings_canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(right_shell, orient=tk.VERTICAL, command=settings_canvas.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        settings_canvas.configure(yscrollcommand=scrollbar.set)

        right = ttk.Frame(settings_canvas, style="App.TFrame")
        settings_window = settings_canvas.create_window((0, 0), window=right, anchor="nw")
        right.columnconfigure(0, weight=1)

        def update_scroll_region(_event: tk.Event) -> None:
            settings_canvas.configure(scrollregion=settings_canvas.bbox("all"))

        def update_settings_width(event: tk.Event) -> None:
            settings_canvas.itemconfigure(settings_window, width=event.width)

        right.bind("<Configure>", update_scroll_region)
        settings_canvas.bind("<Configure>", update_settings_width)

        plot_card = ttk.Frame(left, padding=16, style="Card.TFrame")
        plot_card.grid(row=0, column=0, sticky="nsew")
        plot_card.rowconfigure(1, weight=1)
        plot_card.columnconfigure(0, weight=1)

        plot_header = ttk.Frame(plot_card, style="Card.TFrame")
        plot_header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        plot_header.columnconfigure(0, weight=1)
        ttk.Label(plot_header, text="测量曲线", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(plot_header, textvariable=self.status_var, style="Status.TLabel").grid(row=0, column=1, sticky="e")

        self.canvas = tk.Canvas(plot_card, bg="#fbfdff", highlightthickness=1, highlightbackground=BORDER_COLOR)
        self.canvas.grid(row=1, column=0, sticky="nsew")

        log_card = ttk.Frame(left, padding=14, style="Card.TFrame")
        log_card.grid(row=1, column=0, sticky="ew", pady=(16, 0))
        log_card.columnconfigure(0, weight=1)
        log_card.rowconfigure(1, weight=1)
        ttk.Label(log_card, text="运行日志", style="Section.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 8))

        log_body = ttk.Frame(log_card, style="Card.TFrame")
        log_body.grid(row=1, column=0, sticky="ew")
        log_body.columnconfigure(0, weight=1)

        self.log_text = tk.Text(
            log_body,
            height=7,
            wrap="word",
            bg=LOG_BG,
            fg=LOG_FG,
            insertbackground=LOG_FG,
            relief=tk.FLAT,
            padx=10,
            pady=8,
            font=("Consolas", 10),
        )
        log_scrollbar = ttk.Scrollbar(log_body, orient=tk.VERTICAL, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scrollbar.set)
        self.log_text.grid(row=0, column=0, sticky="ew")
        log_scrollbar.grid(row=0, column=1, sticky="ns")
        self.log_text.bind("<Key>", self._handle_log_key)

        self._build_connection_frame(right)
        self._build_sweep_frame(right)
        self._build_action_frame(right)
        self._build_export_frame(right)

        self._draw_empty_plot()

    def _create_card(self, parent: ttk.Frame, title: str) -> ttk.Frame:
        frame = ttk.Frame(parent, padding=14, style="Card.TFrame")
        frame.pack(fill=tk.X, pady=(0, 12))
        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text=title, style="Section.TLabel").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))
        return frame

    def _build_connection_frame(self, parent: ttk.Frame) -> None:
        frame = self._create_card(parent, "连接设置")

        ttk.Label(frame, text="通信方式").grid(row=1, column=0, sticky="w")
        backend = ttk.Combobox(
            frame,
            textvariable=self.backend_var,
            values=("Socket", "VISA Socket", "VISA VXI-11", "Mock"),
            state="readonly",
            width=18,
        )
        backend.grid(row=1, column=1, sticky="ew", padx=(10, 0))

        ttk.Label(frame, text="仪器 IP / VISA 资源").grid(row=2, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(frame, textvariable=self.host_var, width=26).grid(row=2, column=1, sticky="ew", padx=(10, 0), pady=(10, 0))

        ttk.Label(frame, text="端口").grid(row=3, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(frame, textvariable=self.port_var, width=12).grid(row=3, column=1, sticky="ew", padx=(10, 0), pady=(10, 0))

        ttk.Label(frame, text="超时 秒").grid(row=4, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(frame, textvariable=self.timeout_var, width=12).grid(row=4, column=1, sticky="ew", padx=(10, 0), pady=(10, 0))

        buttons = ttk.Frame(frame, style="Card.TFrame")
        buttons.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        buttons.columnconfigure(0, weight=1)
        buttons.columnconfigure(1, weight=1)
        buttons.columnconfigure(2, weight=1)
        buttons.columnconfigure(3, weight=1)
        ttk.Button(buttons, text="连接", command=self.connect, style="Primary.TButton").grid(row=0, column=0, sticky="ew")
        ttk.Button(buttons, text="断开", command=self.disconnect).grid(row=0, column=1, sticky="ew", padx=(6, 0))
        ttk.Button(buttons, text="识别", command=self.identify).grid(row=0, column=2, sticky="ew", padx=(6, 0))
        ttk.Button(buttons, text="查错误", command=self.query_error).grid(row=0, column=3, sticky="ew", padx=(6, 0))

    def _build_sweep_frame(self, parent: ttk.Frame) -> None:
        frame = self._create_card(parent, "扫描设置")

        rows = [
            ("起始频率 Hz", self.start_var),
            ("终止频率 Hz", self.stop_var),
            ("扫描点数", self.points_var),
            ("功率 dBm", self.power_var),
            ("中频带宽 Hz", self.ifbw_var),
        ]
        for row_index, (label, variable) in enumerate(rows):
            grid_row = row_index + 1
            ttk.Label(frame, text=label).grid(row=grid_row, column=0, sticky="w", pady=(0 if row_index == 0 else 10, 0))
            ttk.Entry(frame, textvariable=variable, width=18).grid(
                row=grid_row,
                column=1,
                sticky="ew",
                padx=(10, 0),
                pady=(0 if row_index == 0 else 10, 0),
            )

        ttk.Label(frame, text="S 参数").grid(row=len(rows) + 1, column=0, sticky="w", pady=(10, 0))
        ttk.Combobox(
            frame,
            textvariable=self.sparam_var,
            values=("S11", "S21", "S12", "S22"),
            state="readonly",
            width=16,
        ).grid(row=len(rows) + 1, column=1, sticky="ew", padx=(10, 0), pady=(10, 0))

    def _build_action_frame(self, parent: ttk.Frame) -> None:
        frame = self._create_card(parent, "操作")

        ttk.Button(frame, text="复位", command=self.reset_instrument).grid(row=1, column=0, sticky="ew")
        ttk.Button(frame, text="清状态", command=self.clear_status).grid(row=1, column=1, sticky="ew", padx=(8, 0))
        ttk.Button(frame, text="应用设置", command=self.apply_setup).grid(row=2, column=0, sticky="ew", pady=(8, 0))
        ttk.Button(frame, text="单次扫描", command=self.single_sweep, style="Primary.TButton").grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=(8, 0))
        ttk.Button(frame, text="读取数据", command=self.read_data).grid(row=3, column=0, sticky="ew", pady=(8, 0))
        ttk.Button(frame, text="模拟数据", command=self.load_mock_data).grid(row=3, column=1, sticky="ew", padx=(8, 0), pady=(8, 0))
        ttk.Checkbutton(
            frame,
            text="自动同步仪器曲线",
            variable=self.auto_sync_var,
            command=self.toggle_auto_sync,
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=(12, 0))
        ttk.Label(frame, text="刷新间隔 秒").grid(row=5, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(frame, textvariable=self.auto_sync_interval_var, width=12).grid(
            row=5,
            column=1,
            sticky="ew",
            padx=(8, 0),
            pady=(10, 0),
        )

    def _build_export_frame(self, parent: ttk.Frame) -> None:
        frame = self._create_card(parent, "导出")

        ttk.Label(frame, text="名称 1").grid(row=1, column=0, sticky="w")
        ttk.Entry(frame, textvariable=self.export_name_a_var).grid(row=1, column=1, sticky="ew", padx=(10, 0))
        ttk.Label(frame, text="名称 2").grid(row=2, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(frame, textvariable=self.export_name_b_var).grid(row=2, column=1, sticky="ew", padx=(10, 0), pady=(10, 0))
        ttk.Label(frame, text="示例：A + 2 => A_2.csv", style="Muted.TLabel").grid(row=3, column=0, columnspan=2, sticky="w", pady=(0, 10))

        ttk.Button(frame, text="保存 CSV", command=self.export_csv).grid(row=4, column=0, columnspan=2, sticky="ew")
        ttk.Button(frame, text="导出 S2P", command=self.export_s2p).grid(row=5, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Button(frame, text="保存 JPG 图片", command=self.export_jpg).grid(row=6, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Button(frame, text="保存曲线图片 PPM", command=self.export_plot).grid(row=7, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Button(frame, text="Developer Info", command=self.show_developer_info).grid(row=8, column=0, columnspan=2, sticky="ew", pady=(8, 0))

    def connect(self) -> None:
        try:
            backend = self.backend_var.get()
            host = self.host_var.get().strip()
            port = int(self.port_var.get())
            timeout = float(self.timeout_var.get())
        except ValueError as exc:
            self._show_error("连接参数无效", exc)
            return

        def task() -> tuple[InstrumentTransport, str]:
            transport: InstrumentTransport
            if backend == "Mock":
                transport = MockTransport()
                description = "模拟通信已连接。"
            elif backend == "Socket":
                transport = SocketTransport(host=host, port=port, timeout_s=timeout)
                description = f"Socket 已连接到 {host}:{port}。"
            elif backend == "VISA Socket":
                resource = build_visa_resource(host, port)
                transport = VisaTransport(resource=resource, timeout_s=timeout)
                description = f"VISA Socket 已连接到 {resource}。"
            else:
                resource = build_visa_resource(host, None)
                transport = VisaTransport(resource=resource, timeout_s=timeout)
                description = f"VISA VXI-11 已连接到 {resource}。"
            transport.open()
            return transport, description

        def success(result: tuple[InstrumentTransport, str]) -> None:
            if self.transport is not None:
                self.transport.close()
            self.transport = result[0]
            self.status_var.set("已连接")
            self._log(result[1])

        self._run_background("正在连接", task, success)

    def disconnect(self) -> None:
        if self.transport is not None:
            self.transport.close()
            self.transport = None
        self.status_var.set("未连接")
        self._log("已断开连接。")

    def identify(self) -> None:
        self._query_simple("*IDN?", "仪器识别")

    def query_error(self) -> None:
        self._query_simple("SYSTem:ERRor?", "仪器错误")

    def reset_instrument(self) -> None:
        def task() -> str:
            transport = self._require_transport()
            transport.write("*RST")
            transport.write("*CLS")
            return "仪器已复位，状态已清除。"

        def success(message: str) -> None:
            self.auto_sync_var.set(False)
            self.auto_sync_running = False
            self._clear_measurement_display()
            self.status_var.set("已复位")
            self._log(f"{message} 已清空软件曲线，请重新单次扫描或读取数据。")

        self._run_background("正在复位", task, success)

    def clear_status(self) -> None:
        def task() -> str:
            self._require_transport().write("*CLS")
            return "状态已清除。"

        self._run_background("正在清除状态", task, self._log)

    def apply_setup(self) -> None:
        try:
            config = self._read_config()
        except ValueError as exc:
            self._show_error("扫描设置无效", exc)
            return

        def task() -> str:
            self._send_setup(config)
            return "扫描设置已应用。"

        self._run_background("正在应用设置", task, self._log)

    def single_sweep(self) -> None:
        try:
            config = self._read_config()
        except ValueError as exc:
            self._show_error("扫描设置无效", exc)
            return

        def task() -> MeasurementData:
            self._send_setup(config)
            setup_error = self._query_error_queue()
            self._log_from_worker(f"应用设置后错误队列：{setup_error}")
            transport = self._require_transport()
            for command in build_single_sweep_commands():
                transport.write(command)
                time.sleep(0.05)
            try:
                opc_response = transport.query("*OPC?")
                self._log_from_worker(f"*OPC? 返回：{opc_response}")
            except TransportError:
                self._log_from_worker("*OPC? 未正常完成，继续尝试读取数据。")
                time.sleep(1.0)
            return self._read_measurement_data(config)

        self._run_background("正在单次扫描", task, self._set_data)

    def read_data(self) -> None:
        try:
            config = self._read_config()
        except ValueError as exc:
            self._show_error("扫描设置无效", exc)
            return

        def task() -> MeasurementData:
            return self._read_measurement_data(config)

        self._run_background("正在读取数据", task, self._set_data)

    def load_mock_data(self) -> None:
        try:
            config = self._read_config()
        except ValueError as exc:
            self._show_error("扫描设置无效", exc)
            return
        self._set_data(make_mock_measurement(config))

    def export_csv(self) -> None:
        data = self._require_data_or_warn()
        if data is None:
            return
        path = filedialog.asksaveasfilename(
            title="保存 CSV",
            defaultextension=".csv",
            filetypes=(("CSV 文件", "*.csv"), ("所有文件", "*.*")),
            initialfile=self._default_export_name("csv"),
        )
        if path:
            save_csv(path, data)
            self._log(f"CSV 已保存：{path}")

    def export_s2p(self) -> None:
        data = self._require_data_or_warn()
        if data is None:
            return
        path = filedialog.asksaveasfilename(
            title="导出 S2P",
            defaultextension=".s2p",
            filetypes=(("S2P 文件", "*.s2p"), ("所有文件", "*.*")),
            initialfile=self._default_export_name("s2p"),
        )
        if path:
            save_touchstone(path, data)
            self._log(f"S2P 已导出：{path}")

    def export_plot(self) -> None:
        data = self._require_data_or_warn()
        if data is None:
            return
        path = filedialog.asksaveasfilename(
            title="保存曲线图片 PPM",
            defaultextension=".ppm",
            filetypes=(("PPM 图片", "*.ppm"), ("所有文件", "*.*")),
            initialfile=self._default_export_name("ppm"),
        )
        if path:
            save_plot_ppm(path, data)
            self._log(f"曲线图片已保存：{path}")

    def export_jpg(self) -> None:
        data = self._require_data_or_warn()
        if data is None:
            return
        path = filedialog.asksaveasfilename(
            title="保存 JPG 图片",
            defaultextension=".jpg",
            filetypes=(("JPG 图片", "*.jpg *.jpeg"), ("所有文件", "*.*")),
            initialfile=self._default_export_name("jpg"),
        )
        if path:
            save_plot_jpg(path, data)
            self._log(f"JPG 图片已保存：{path}")

    def show_developer_info(self) -> None:
        messagebox.showinfo(
            "Developer Info",
            "Developer: James Zhang\n"
            "Mail: ntu.way@foxmail.com\n"
            "Version: V5\n"
            "Development Date: Today (2026-05-29)\n"
            "授权给量子科技长三角产业创新中心闫工使用",
        )

    def _default_export_name(self, extension: str) -> str:
        parts = [
            _sanitize_filename_part(self.export_name_a_var.get()),
            _sanitize_filename_part(self.export_name_b_var.get()),
        ]
        clean_parts = [part for part in parts if part]
        base_name = "_".join(clean_parts) if clean_parts else "measurement"
        return f"{base_name}.{extension.lstrip('.')}"

    def _query_simple(self, command: str, label: str) -> None:
        def task() -> str | bytes:
            return self._require_transport().query(command)

        def success(response: str | bytes) -> None:
            self._log(f"{label}: {_display_response(response)}")

        self._run_background(f"正在查询{label}", task, success)

    def _send_setup(self, config: SweepConfig) -> None:
        transport = self._require_transport()
        for command in build_setup_commands(config):
            transport.write(command)
            time.sleep(0.05)

    def _read_measurement_data(self, config: SweepConfig, log_preview: bool = True) -> MeasurementData:
        transport = self._require_transport()
        failures: list[str] = []

        for command in build_sdata_query_commands():
            try:
                response = transport.query(command)
            except TransportError as exc:
                failures.append(f"{command}: {exc}")
                if log_preview:
                    self._log_from_worker(f"{command} 查询失败：{exc}")
                continue

            if log_preview:
                self._log_from_worker(f"{command} 原始返回预览：{_preview_text(response)}")
            try:
                return parse_sdata(response, config)
            except SDataParseError as exc:
                failures.append(f"{command}: {exc}")

        for command in build_fdata_query_commands():
            try:
                response = transport.query(command)
            except TransportError as exc:
                failures.append(f"{command}: {exc}")
                if log_preview:
                    self._log_from_worker(f"{command} 查询失败：{exc}")
                continue

            if log_preview:
                self._log_from_worker(f"{command} 原始返回预览：{_preview_text(response)}")
            try:
                data = parse_fdata(response, config)
            except SDataParseError as exc:
                failures.append(f"{command}: {exc}")
                continue
            if log_preview:
                self._log_from_worker("SDATA 为空，已使用 FDATA 格式化幅度数据绘制曲线；导出 S2P 时相位会按 0 处理。")
            return data

        error_queue = self._query_error_queue()
        details = "\n".join(failures[-4:]) if failures else "没有收到可解析的数据。"
        raise ValueError(
            "仪器没有返回可用于绘图的数据。\n\n"
            f"最近读取尝试：\n{details}\n\n"
            f"仪器错误队列：{error_queue}\n\n"
            "请确认仪器当前至少有一条激活轨迹，并把运行日志里的原始返回预览发给我以便继续匹配该固件命令。"
        )

    def _query_error_queue(self) -> str:
        try:
            return _display_response(self._require_transport().query("SYSTem:ERRor?"))
        except Exception as exc:
            return f"查询失败：{exc}"

    def _read_config(self) -> SweepConfig:
        config = SweepConfig(
            start_hz=_parse_number(self.start_var.get()),
            stop_hz=_parse_number(self.stop_var.get()),
            points=int(_parse_number(self.points_var.get())),
            power_dbm=_parse_number(self.power_var.get()),
            ifbw_hz=_parse_number(self.ifbw_var.get()),
            s_parameter=self.sparam_var.get(),
        )
        config.validate()
        return config

    def _require_transport(self) -> InstrumentTransport:
        if self.transport is None:
            raise TransportError("尚未连接仪器。")
        return self.transport

    def _require_data_or_warn(self) -> MeasurementData | None:
        if self.current_data is None or self.current_data.is_empty:
            messagebox.showwarning("没有数据", "请先运行扫描或加载模拟数据。")
            return None
        return self.current_data

    def _set_data(self, data: MeasurementData) -> None:
        self.current_data = data
        self._draw_plot(data)
        self.status_var.set(f"数据就绪：{len(data.frequencies_hz)} 点，{data.s_parameter}")
        self._log(f"数据已加载：{len(data.frequencies_hz)} 点，{data.s_parameter}。")

    def _set_auto_sync_data(self, data: MeasurementData) -> None:
        self.current_data = data
        self._draw_plot(data)
        self.status_var.set(f"自动同步：{len(data.frequencies_hz)} 点，{data.s_parameter}")
        self.auto_sync_last_error = ""

    def _clear_measurement_display(self) -> None:
        self.current_data = None
        self._draw_empty_plot()

    def _run_background(
        self,
        label: str,
        task: Callable[[], T],
        on_success: Callable[[T], None],
    ) -> None:
        self.status_var.set(label)

        def worker() -> None:
            try:
                result = task()
            except Exception as exc:
                self.message_queue.put(lambda exc=exc: self._show_error(label, exc))
            else:
                self.message_queue.put(lambda result=result: on_success(result))

        threading.Thread(target=worker, daemon=True).start()

    def toggle_auto_sync(self) -> None:
        if not self.auto_sync_var.get():
            self.status_var.set("自动同步已关闭")
            self._log("自动同步仪器曲线已关闭。")
            return
        try:
            interval_s = self._read_auto_sync_interval_s()
        except ValueError as exc:
            self.auto_sync_var.set(False)
            self._show_error("自动同步设置无效", exc)
            return
        self._log(f"自动同步仪器曲线已开启，刷新间隔 {interval_s:g} 秒。")

    def _auto_sync_tick(self) -> None:
        try:
            interval_s = self._read_auto_sync_interval_s()
        except ValueError:
            interval_s = 2.0

        if self.auto_sync_var.get() and self.transport is not None and not self.auto_sync_running:
            self._start_auto_sync_read()

        self.after(max(int(interval_s * 1000), 500), self._auto_sync_tick)

    def _start_auto_sync_read(self) -> None:
        try:
            config = self._read_config()
        except ValueError as exc:
            self._log_auto_sync_error(f"自动同步设置无效：{exc}")
            return

        self.auto_sync_running = True

        def worker() -> None:
            try:
                data = self._read_measurement_data(config, log_preview=False)
            except Exception as exc:
                self.message_queue.put(lambda exc=exc: self._handle_auto_sync_error(exc))
            else:
                self.message_queue.put(lambda data=data: self._handle_auto_sync_success(data))

        threading.Thread(target=worker, daemon=True).start()

    def _handle_auto_sync_success(self, data: MeasurementData) -> None:
        self.auto_sync_running = False
        self._set_auto_sync_data(data)

    def _handle_auto_sync_error(self, exc: BaseException) -> None:
        self.auto_sync_running = False
        self.status_var.set("自动同步失败")
        self._log_auto_sync_error(f"自动同步失败：{exc}")

    def _log_auto_sync_error(self, message: str) -> None:
        if message != self.auto_sync_last_error:
            self.auto_sync_last_error = message
            self._log(message)

    def _read_auto_sync_interval_s(self) -> float:
        interval_s = _parse_number(self.auto_sync_interval_var.get())
        if interval_s < 0.5 or interval_s > 60:
            raise ValueError("刷新间隔请输入 0.5 到 60 秒之间的数字。")
        return interval_s

    def _poll_queue(self) -> None:
        while True:
            try:
                callback = self.message_queue.get_nowait()
            except queue.Empty:
                break
            callback()
        self.after(100, self._poll_queue)

    def _log_from_worker(self, message: str) -> None:
        self.message_queue.put(lambda message=message: self._log(message))

    def _log(self, message: str) -> None:
        self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)

    def _handle_log_key(self, event: tk.Event) -> str | None:
        is_ctrl = bool(event.state & 0x4)
        key = event.keysym.lower()
        if is_ctrl and key == "a":
            self.log_text.tag_add(tk.SEL, "1.0", tk.END)
            self.log_text.mark_set(tk.INSERT, "1.0")
            self.log_text.see(tk.INSERT)
            return "break"
        if is_ctrl and key == "c":
            return None
        return "break"

    def _show_error(self, title: str, exc: BaseException) -> None:
        self.status_var.set("错误")
        message = str(exc)
        self._log(f"{title}: {message}")
        messagebox.showerror(title, message)

    def _draw_empty_plot(self) -> None:
        self.canvas.delete("all")
        width = max(self.canvas.winfo_width(), 900)
        height = max(self.canvas.winfo_height(), 520)
        self.canvas.create_text(width // 2, height // 2, text="暂无测量数据", fill=MUTED_COLOR, font=("Microsoft YaHei UI", 16, "bold"))

    def _draw_plot(self, data: MeasurementData) -> None:
        self.canvas.delete("all")
        width = max(self.canvas.winfo_width(), 900)
        height = max(self.canvas.winfo_height(), 520)
        left, top, right, bottom = 72, 32, 24, 64
        plot_width = width - left - right
        plot_height = height - top - bottom

        values = data.magnitude_db
        if not data.frequencies_hz or not values:
            self._draw_empty_plot()
            return

        min_frequency = min(data.frequencies_hz)
        max_frequency = max(data.frequencies_hz)
        min_value = min(values)
        max_value = max(values)
        if min_frequency == max_frequency:
            max_frequency = min_frequency + 1.0
        if min_value == max_value:
            max_value = min_value + 1.0

        self.canvas.create_rectangle(left, top, left + plot_width, top + plot_height, outline=BORDER_COLOR)
        for index in range(1, 5):
            x = left + (plot_width * index / 5)
            y = top + (plot_height * index / 5)
            self.canvas.create_line(x, top, x, top + plot_height, fill="#edf2f7")
            self.canvas.create_line(left, y, left + plot_width, y, fill="#edf2f7")

        self.canvas.create_text(left, 12, anchor="w", text=f"{data.s_parameter} 幅度 dB", fill=TEXT_COLOR, font=("Microsoft YaHei UI", 12, "bold"))
        self.canvas.create_text(left, height - 24, anchor="w", text=f"{min_frequency:.6g} Hz", fill=MUTED_COLOR)
        self.canvas.create_text(left + plot_width, height - 24, anchor="e", text=f"{max_frequency:.6g} Hz", fill=MUTED_COLOR)
        self.canvas.create_text(8, top, anchor="w", text=f"{max_value:.2f}", fill=MUTED_COLOR)
        self.canvas.create_text(8, top + plot_height, anchor="w", text=f"{min_value:.2f}", fill=MUTED_COLOR)

        points: list[tuple[float, float]] = []
        for frequency, value in zip(data.frequencies_hz, values):
            x_ratio = (frequency - min_frequency) / (max_frequency - min_frequency)
            y_ratio = (value - min_value) / (max_value - min_value)
            points.append((left + x_ratio * plot_width, top + (1.0 - y_ratio) * plot_height))

        if len(points) == 1:
            x, y = points[0]
            self.canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill=PLOT_LINE_COLOR, outline=PLOT_LINE_COLOR)
        else:
            flat_points = [coordinate for point in points for coordinate in point]
            self.canvas.create_line(*flat_points, fill=PLOT_LINE_COLOR, width=3, smooth=True)


def _parse_number(value: str) -> float:
    text = value.strip().replace("_", "").replace(" ", "")
    multipliers = {
        "khz": 1e3,
        "mhz": 1e6,
        "ghz": 1e9,
        "hz": 1.0,
        "k": 1e3,
        "m": 1e6,
        "g": 1e9,
    }
    lowered = text.lower()
    for suffix, multiplier in multipliers.items():
        if lowered.endswith(suffix):
            number_text = text[: -len(suffix)]
            return float(number_text) * multiplier
    return float(text)


def _sanitize_filename_part(value: str) -> str:
    invalid_chars = '<>:"/\\|?*'
    cleaned = "".join("_" if char in invalid_chars else char for char in value.strip())
    cleaned = "_".join(cleaned.split())
    return cleaned.strip(" ._")


def _display_response(value: str | bytes) -> str:
    if isinstance(value, bytes):
        return _decode_bytes(value)
    return value


def _preview_text(value: str | bytes, max_length: int = 500) -> str:
    if isinstance(value, bytes):
        text = _decode_bytes(value)
        hex_preview = value[:80].hex(" ")
        if _looks_like_binary_response(value):
            text = f"{text}\nHEX: {hex_preview}"
    else:
        text = value
    text = text.replace("\r", "\\r").replace("\n", "\\n").strip()
    if not text:
        return "<空响应>"
    if len(text) <= max_length:
        return text
    return text[:max_length] + "...<已截断>"


def _decode_bytes(value: bytes) -> str:
    for encoding in ("ascii", "gbk", "utf-8"):
        try:
            return value.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    return value.decode("ascii", errors="replace").strip()


def _looks_like_binary_response(value: bytes) -> bool:
    if value.lstrip().startswith(b"#"):
        return True
    if not value:
        return False
    non_text = sum(1 for byte in value[:120] if byte < 32 and byte not in (9, 10, 13))
    return non_text > 3


def main() -> None:
    app = VnaControllerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
