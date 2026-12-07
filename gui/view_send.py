"""Builds the Send screen."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from gui.dialogs import SentHistoryDialog
from gui.widgets import Card, FlatButton


class SendViewMixin:
    """Builds the Send screen. Mixed into OutreachApp (see app.py)."""

    # =========================================================================
    # VIEW 3: SEND CENTER
    # =========================================================================
    def _build_send_view(self) -> None:
        t = self.theme
        view = tk.Frame(self.content, bg=t["bg"])
        self.views["send"] = view

        top = tk.Frame(view, bg=t["bg"])
        top.pack(fill="x", pady=(0, self._s(12)))
        left = tk.Frame(top, bg=t["bg"])
        left.pack(side="left")
        tk.Label(left, text="Send Emails", bg=t["bg"], fg=t["text"], font=(self.ui_font, 16, "bold"), anchor="w").pack(anchor="w")
        tk.Label(left, text="Test to yourself first, then send to all ready recruiters or just your selected rows.", bg=t["bg"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w").pack(anchor="w")

        FlatButton(
            top,
            "View Sent History",
            lambda: SentHistoryDialog(self.root, self.ui_font, self.theme, self.log_path, scale=self.dpi_scale),
            t,
            variant="secondary",
            font_spec=(self.ui_font, 9),
            padx=self._s(12),
            pady=self._s(6),
        ).pack(side="right", pady=self._s(4))

        # Unsaved template banner
        self.send_unsaved_banner = tk.Frame(view, bg=t["warn_bg"], padx=self._s(12), pady=self._s(7), highlightbackground=t["warn_border"], highlightthickness=1)
        tk.Label(self.send_unsaved_banner, text="You have unsaved changes in your email template.", bg=t["warn_bg"], fg=t["warn"], font=(self.ui_font, 8, "bold")).pack(side="left")
        FlatButton(self.send_unsaved_banner, "Save Template Now", self.save_template, t, variant="secondary", font_spec=(self.ui_font, 8, "bold"), padx=self._s(9), pady=2).pack(side="right")

        # Scheduled send banner (shown while a batch is waiting)
        self.send_schedule_banner = tk.Frame(view, bg=t["primary_soft"], padx=self._s(12), pady=self._s(7), highlightbackground=t["primary"], highlightthickness=1)
        sched_text = tk.Frame(self.send_schedule_banner, bg=t["primary_soft"])
        sched_text.pack(side="left", fill="x", expand=True)
        self.send_schedule_lbl = tk.Label(sched_text, text="", bg=t["primary_soft"], fg=t["text"], font=(self.ui_font, 9, "bold"), anchor="w")
        self.send_schedule_lbl.pack(fill="x")
        tk.Label(
            sched_text,
            text="Keep OutReach open and your computer awake. Each email is checked again just before it goes.",
            bg=t["primary_soft"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
            anchor="w",
        ).pack(fill="x")
        FlatButton(self.send_schedule_banner, "Cancel Schedule", self.cancel_schedule, t, variant="secondary", font_spec=(self.ui_font, 8, "bold"), padx=self._s(9), pady=2).pack(side="right")

        # 4 Summary Metric Cards
        self.send_metrics_frame = tk.Frame(view, bg=t["bg"])
        self.send_metrics_frame.pack(fill="x", pady=(0, self._s(12)))
        for i in range(4):
            self.send_metrics_frame.columnconfigure(i, weight=1, uniform="m")

        self.metric_ready = self._make_metric_card(self.send_metrics_frame, 0, "ELIGIBLE NOW", "0", "Pending contacts")
        self.metric_batch = self._make_metric_card(self.send_metrics_frame, 1, "THIS BATCH", "0", "After daily/run cap")
        self.metric_today = self._make_metric_card(self.send_metrics_frame, 2, "SENT TODAY", "0 / 30", "Across all runs")
        self.metric_eta = self._make_metric_card(self.send_metrics_frame, 3, "EST. DELAY TIME", "0s", "Random pacing")

        # Controls card
        ctrl = Card(view, t, padx=self._s(16), pady=self._s(14))
        ctrl.pack(fill="x", pady=(0, self._s(12)))

        # Row 1: Target scope + Template picker
        scope_row = tk.Frame(ctrl.body, bg=t["surface"])
        scope_row.pack(fill="x", pady=(0, self._s(10)))

        tk.Label(scope_row, text="Recipients:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(side="left", padx=(0, self._s(8)))
        ttk.Radiobutton(scope_row, text="All ready recruiters", value="all", variable=self.var_send_scope, style="Modern.TRadiobutton").pack(side="left", padx=(0, self._s(12)))
        self.rb_selected = ttk.Radiobutton(scope_row, text="Selected rows only (0)", value="selected", variable=self.var_send_scope, style="Modern.TRadiobutton")
        self.rb_selected.pack(side="left")
        self.btn_clear_sel_scope = FlatButton(scope_row, "Clear", self.clear_selected_scope, t, variant="secondary", font_spec=(self.ui_font, 7), padx=self._s(6), pady=1)
        self.btn_clear_sel_scope.pack(side="left", padx=(self._s(6), 0))
        self.btn_queue_followups_send = FlatButton(scope_row, "Follow-ups (0)", self.queue_due_followups, t, variant="chip", font_spec=(self.ui_font, 7, "bold"), padx=self._s(8), pady=1)
        self._tip(self.btn_queue_followups_send, "Select all due follow-ups, load Follow Up template, and auto-skip PDF")

        tpl_box = tk.Frame(scope_row, bg=t["surface"])
        tpl_box.pack(side="right")
        tk.Label(tpl_box, text="Template:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(side="left", padx=(0, self._s(6)))
        self.send_tpl_combo = ttk.Combobox(tpl_box, textvariable=self.var_template_choice, state="readonly", width=22, font=(self.ui_font, 8))
        self.send_tpl_combo.pack(side="left")
        self.send_tpl_combo.bind("<<ComboboxSelected>>", self._on_template_selected)
        chk_auto_tpl = ttk.Checkbutton(
            tpl_box,
            text="Auto-match by title",
            variable=self.var_auto_template,
            style="Modern.TCheckbutton",
        )
        chk_auto_tpl.pack(side="left", padx=(self._s(10), 0))
        self._tip(
            chk_auto_tpl,
            "Auto-uses 'Founder Eng' for Founders, CTOs, CEOs & Eng leaders,\n"
            "and your chosen template for recruiters (paused on Follow Up).",
        )

        # Optional follow-up resend checkbox (shown when scope == "selected")
        self.followup_resend_frame = tk.Frame(ctrl.body, bg=t["followup_row_bg"], padx=self._s(10), pady=self._s(6), highlightbackground=t["border"], highlightthickness=1)
        ttk.Checkbutton(
            self.followup_resend_frame,
            text="Include already-sent selected rows (for sending a follow-up — replied rows stay skipped)",
            variable=self.var_allow_followup_resend,
            style="Modern.TCheckbutton",
        ).pack(side="left")

        tk.Frame(ctrl.body, bg=t["border"], height=1).pack(fill="x", pady=(self._s(4), self._s(10)))

        # Row 2: Limit, Delays, Resume + Open PDF
        opt_grid = tk.Frame(ctrl.body, bg=t["surface"])
        opt_grid.pack(fill="x", pady=(0, self._s(12)))

        c1 = tk.Frame(opt_grid, bg=t["surface"])
        c1.pack(side="left", padx=(0, self._s(18)))
        tk.Label(c1, text="Run limit (optional)", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(anchor="w", pady=(0, 2))
        ttk.Entry(c1, textvariable=self.var_batch_limit, width=12, font=(self.ui_font, 9)).pack(anchor="w", ipady=2)

        c2 = tk.Frame(opt_grid, bg=t["surface"])
        c2.pack(side="left", padx=(0, self._s(10)))
        tk.Label(c2, text="Min delay (s)", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(anchor="w", pady=(0, 2))
        ttk.Entry(c2, textvariable=self.var_send_min_delay, width=9, font=(self.ui_font, 9)).pack(anchor="w", ipady=2)

        c3 = tk.Frame(opt_grid, bg=t["surface"])
        c3.pack(side="left", padx=(0, self._s(20)))
        tk.Label(c3, text="Max delay (s)", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(anchor="w", pady=(0, 2))
        ttk.Entry(c3, textvariable=self.var_send_max_delay, width=9, font=(self.ui_font, 9)).pack(anchor="w", ipady=2)

        c4 = tk.Frame(opt_grid, bg=t["surface"])
        c4.pack(side="left", fill="x", expand=True)
        att_top = tk.Frame(c4, bg=t["surface"])
        att_top.pack(fill="x")
        ttk.Checkbutton(att_top, text="Attach PDF resume", variable=self.var_attach_resume, style="Modern.TCheckbutton").pack(side="left")
        self.btn_send_open_pdf = FlatButton(att_top, "Open PDF", self.open_active_template_pdf, t, variant="secondary", font_spec=(self.ui_font, 7, "bold"), padx=self._s(7), pady=1)
        self.btn_send_open_pdf.pack(side="left", padx=(self._s(8), 0))

        self.send_resume_lbl = tk.Label(c4, text="", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w", justify="left", wraplength=self._s(420))
        self.send_resume_lbl.pack(anchor="w", padx=(self._s(20), 0))
        chk_row = tk.Frame(c4, bg=t["surface"])
        chk_row.pack(fill="x", pady=(3, 0))
        ttk.Checkbutton(
            chk_row,
            text="Ignore sent_log.csv",
            variable=self.var_ignore_log,
            style="Modern.TCheckbutton",
        ).pack(side="left", padx=(0, self._s(14)))
        ttk.Checkbutton(
            chk_row,
            text="Alert when done",
            variable=self.var_alert_on_done,
            style="Modern.TCheckbutton",
        ).pack(side="left")

        tk.Frame(ctrl.body, bg=t["border"], height=1).pack(fill="x", pady=(0, self._s(10)))

        action_row = tk.Frame(ctrl.body, bg=t["surface"])
        action_row.pack(fill="x")

        self.btn_send_live = FlatButton(action_row, "Review & Send Live", self.start_live_send, t, variant="primary", font_spec=(self.ui_font, 10, "bold"), padx=self._s(16), pady=self._s(7))
        self.btn_send_live.pack(side="left")
        self._tip(self.btn_send_live, "Inspect every recipient's email + two-step confirmation before sending")

        self.btn_schedule = FlatButton(
            action_row, "Schedule…", lambda: self.start_live_send(schedule_mode=True), t, variant="secondary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(12), pady=self._s(7)
        )
        self.btn_schedule.pack(side="left", padx=(self._s(6), 0))
        self._tip(self.btn_schedule, "Review the batch now and send it later, e.g. tomorrow at 9am, or spread across the day. OutReach must be open then.")

        # Inline test-email recipient box
        test_box = tk.Frame(action_row, bg=t["surface"])
        test_box.pack(side="left", padx=(self._s(14), 0))
        tk.Label(test_box, text="Test to:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(side="left", padx=(0, self._s(5)))
        self.test_to_entry = ttk.Entry(test_box, textvariable=self.var_test_to, width=22, font=(self.ui_font, 9))
        self.test_to_entry.pack(side="left", ipady=self._s(2), padx=(0, self._s(6)))
        self._tip(self.test_to_entry, "Send a [TEST] email to yourself or e.g. a friend's Proton Mail address")
        self.btn_send_test = FlatButton(test_box, "Send Test", self.start_test_send, t, variant="secondary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(12), pady=self._s(6))
        self.btn_send_test.pack(side="left")

        self.btn_stop_send = FlatButton(action_row, "Stop", self.request_stop, t, variant="danger", font_spec=(self.ui_font, 9, "bold"), padx=self._s(12), pady=self._s(7))
        self.btn_stop_send.pack(side="right")
        self.btn_stop_send.set_enabled(False)
        self._tip(self.btn_stop_send, "Stop sending after any in-flight email completes")

        self.btn_pause_send = FlatButton(action_row, "Pause", self.toggle_pause, t, variant="secondary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(12), pady=self._s(7))
        self.btn_pause_send.pack(side="right", padx=(0, self._s(6)))
        self.btn_pause_send.set_enabled(False)
        self._tip(self.btn_pause_send, "Pause or resume the active sending batch")

        self.send_readiness_lbl = tk.Label(ctrl.body, text="", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w", justify="left", wraplength=self._s(780))
        self.send_readiness_lbl.pack(fill="x", pady=(self._s(8), 0))

        # Progress + Activity Log
        log_card = Card(view, t, padx=self._s(14), pady=self._s(12))
        log_card.pack(fill="both", expand=True)

        prog_top = tk.Frame(log_card.body, bg=t["surface"])
        prog_top.pack(fill="x", pady=(0, self._s(5)))
        self.progress_lbl = tk.Label(prog_top, text=self._last_progress_text, bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold"))
        self.progress_lbl.pack(side="left")
        FlatButton(prog_top, "Clear Log", self.clear_activity_log, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=2).pack(side="right")

        self.progress_bar = ttk.Progressbar(log_card.body, mode="determinate", style="Modern.Horizontal.TProgressbar")
        self.progress_bar.pack(fill="x", pady=(0, self._s(10)))

        log_wrap = tk.Frame(log_card.body, bg=t["log_bg"])
        log_wrap.pack(fill="both", expand=True)
        self.log_text = tk.Text(
            log_wrap,
            width=1,
            height=3,
            bg=t["log_bg"],
            fg=t["log_fg"],
            font=(self.mono_font, 9),
            relief="flat",
            padx=self._s(12),
            pady=self._s(8),
            state="disabled",
            wrap="word",
        )
        log_sb = ttk.Scrollbar(log_wrap, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_sb.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        log_sb.pack(side="right", fill="y")

        self.log_text.tag_configure("ok", foreground=t["log_ok"])
        self.log_text.tag_configure("warn", foreground=t["log_warn"])
        self.log_text.tag_configure("err", foreground=t["log_err"])
        self.log_text.tag_configure("info", foreground=t["log_info"])

    def _make_metric_card(self, parent: tk.Misc, col: int, title: str, value: str, subtitle: str) -> tuple[tk.Label, tk.Label]:
        t = self.theme
        pad = (0, self._s(10)) if col < 3 else (0, 0)
        card = Card(parent, t, padx=self._s(14), pady=self._s(10))
        card.grid(row=0, column=col, sticky="nsew", padx=pad)
        tk.Label(card.body, text=title, bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold"), anchor="w").pack(fill="x")
        val_lbl = tk.Label(card.body, text=value, bg=t["surface"], fg=t["text"], font=(self.ui_font, 17, "bold"), anchor="w")
        val_lbl.pack(fill="x", pady=(1, 0))
        sub_lbl = tk.Label(card.body, text=subtitle, bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w")
        sub_lbl.pack(fill="x")
        return val_lbl, sub_lbl
