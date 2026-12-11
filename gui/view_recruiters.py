"""Builds the Recruiters screen."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from gui.constants import AUDIENCE_OPTIONS, OPTIONAL_FILTER_PILLS, PRIMARY_FILTER_PILLS, STAGES
from gui.widgets import Card, FlatButton


class RecruitersViewMixin:
    """Builds the Recruiters screen. Mixed into OutreachApp (see app.py)."""

    # =========================================================================
    # VIEW 1: RECRUITERS
    # =========================================================================
    def _build_recruiters_view(self) -> None:
        t = self.theme
        view = tk.Frame(self.content, bg=t["bg"])
        self.views["recruiters"] = view

        top = tk.Frame(view, bg=t["bg"])
        top.pack(fill="x", pady=(0, self._s(12)))

        left = tk.Frame(top, bg=t["bg"])
        left.pack(side="left")
        tk.Label(left, text="Recruiters", bg=t["bg"], fg=t["text"], font=(self.ui_font, 16, "bold"), anchor="w").pack(anchor="w")
        tk.Label(
            left,
            text="Sent contacts appear greyed out. Double-click to edit, click LinkedIn to open, or click headers to sort.",
            bg=t["bg"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
            anchor="w",
        ).pack(anchor="w")

        right = tk.Frame(top, bg=t["bg"])
        right.pack(side="right", pady=self._s(4))
        self.btn_add_rec = FlatButton(right, "+ Add Recruiter", self.add_recruiter, t, variant="primary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(12), pady=self._s(6))
        self.btn_add_rec.pack(side="right")
        self.btn_import_rec = FlatButton(right, "Import / Paste", self.open_bulk_import, t, variant="secondary", font_spec=(self.ui_font, 9), padx=self._s(10), pady=self._s(6))
        self.btn_import_rec.pack(side="right", padx=(0, self._s(6)))
        FlatButton(right, "Open CSV…", self.switch_csv_file, t, variant="secondary", font_spec=(self.ui_font, 9), padx=self._s(10), pady=self._s(6)).pack(side="right", padx=(0, self._s(6)))
        FlatButton(right, "Reload", self._reload_csv_action, t, variant="secondary", font_spec=(self.ui_font, 9), padx=self._s(10), pady=self._s(6)).pack(side="right", padx=(0, self._s(6)))
        self.btn_check_replies = FlatButton(right, "Check Replies", self.check_replies, t, variant="replied", font_spec=(self.ui_font, 9, "bold"), padx=self._s(10), pady=self._s(6))
        self.btn_check_replies.pack(side="right", padx=(0, self._s(6)))
        self._tip(self.btn_check_replies, "Look in your inbox (read-only) for replies and mark those contacts ★ Replied")

        card = Card(view, t, padx=0, pady=0)
        card.pack(fill="both", expand=True)

        toolbar = tk.Frame(card.body, bg=t["surface"], padx=self._s(12), pady=self._s(8))
        toolbar.pack(fill="x")

        tk.Label(toolbar, text="Search:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8)).pack(side="left", padx=(0, self._s(5)))
        self.search_entry = ttk.Entry(toolbar, textvariable=self.var_search, width=26, font=(self.ui_font, 9))
        self.search_entry.pack(side="left", ipady=1)
        self._tip(self.search_entry, "Search name, email, company, title, role, or notes (Ctrl+F)")

        chk_hide = ttk.Checkbutton(toolbar, text="Hide sent", variable=self.var_hide_sent, style="Modern.TCheckbutton")
        chk_hide.pack(side="left", padx=(self._s(12), 0))
        self._tip(chk_hide, "Hide greyed-out ✓ Sent rows (keeps Follow-up & Replied visible)")

        self.btn_del_rec = FlatButton(toolbar, "Delete", self.delete_selected_recruiters, t, variant="danger", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(3))
        self.btn_del_rec.pack(side="right")
        self._tip(self.btn_del_rec, "Delete selected row(s) — supports Ctrl+Z Undo (Del)")
        self.btn_reset_rec = FlatButton(toolbar, "Reset", self.reset_selected_status, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(3))
        self.btn_reset_rec.pack(side="right", padx=(0, self._s(5)))
        self._tip(self.btn_reset_rec, "Clear CSV status & sent date on selected row(s)")
        self.btn_skip_rec = FlatButton(toolbar, "Skip", self.toggle_skip_selected, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(3))
        self.btn_skip_rec.pack(side="right", padx=(0, self._s(5)))
        self._tip(self.btn_skip_rec, "Hold back / un-skip selected row(s) during sends")
        self.btn_stage_rec = FlatButton(toolbar, "Stage ▾", self._popup_stage_menu, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(3))
        self.btn_stage_rec.pack(side="right", padx=(0, self._s(5)))
        self._tip(self.btn_stage_rec, "Mark selected row(s) as Interview, Offer, Rejected, No response or Bounced (never emailed again)")
        self.btn_replied_rec = FlatButton(toolbar, "★ Replied", self.toggle_replied_selected, t, variant="replied", font_spec=(self.ui_font, 8, "bold"), padx=self._s(8), pady=self._s(3))
        self.btn_replied_rec.pack(side="right", padx=(0, self._s(5)))
        self._tip(self.btn_replied_rec, "Toggle Replied status (always skipped during sends)")
        self.btn_edit_rec = FlatButton(toolbar, "Edit", self.edit_selected_recruiter, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(3))
        self.btn_edit_rec.pack(side="right", padx=(0, self._s(5)))
        self._tip(self.btn_edit_rec, "Edit selected recruiter (or double-click row)")

        # Live-count filter pills + audience segmented toggle
        pill_bar = tk.Frame(card.body, bg=t["surface_alt"], padx=self._s(12), pady=self._s(6))
        pill_bar.pack(fill="x")
        tk.Frame(card.body, bg=t["border"], height=1).pack(fill="x")

        self.filter_pill_left = tk.Frame(pill_bar, bg=t["surface_alt"])
        self.filter_pill_left.pack(side="left")
        for key, label in PRIMARY_FILTER_PILLS + OPTIONAL_FILTER_PILLS:
            btn = FlatButton(
                self.filter_pill_left,
                f"{label} (0)",
                lambda k=key: self.var_status_filter.set(k),
                t,
                variant="chip" if key == self.var_status_filter.get() else "secondary",
                font_spec=(self.ui_font, 7, "bold"),
                padx=self._s(6),
                pady=2,
            )
            self.filter_pills[key] = btn
            if any(key == pk for pk, _ in PRIMARY_FILTER_PILLS):
                btn.pack(side="left", padx=(0, self._s(4)))

        aud_frame = tk.Frame(pill_bar, bg=t["surface_alt"])
        aud_frame.pack(side="right")
        for aud_key, aud_label in AUDIENCE_OPTIONS:
            abtn = FlatButton(
                aud_frame,
                aud_label,
                lambda ak=aud_key: self.var_audience.set(ak),
                t,
                variant="primary" if aud_key == self.var_audience.get() else "secondary",
                font_spec=(self.ui_font, 7, "bold"),
                padx=self._s(7),
                pady=2,
            )
            abtn.pack(side="left", padx=(self._s(3), 0))
            self.audience_pills[aud_key] = abtn
        self._tip(self.audience_pills["recruiters"], "Show HR, Talent, People & Recruiting contacts")
        self._tip(self.audience_pills["founders"], "Show Founders, CTOs, CEOs, VPs & Heads of Engineering")

        table_wrap = tk.Frame(card.body, bg=t["surface"])
        table_wrap.pack(fill="both", expand=True)

        self._table_col_titles = {
            "name": "Name",
            "email": "Email",
            "company": "Company",
            "title": "Their Title",
            "role": "Target Role",
            "deadline": "Deadline",
            "status": "Status",
            "sent_at": "Sent At",
            "linkedin": "LinkedIn",
            "notes": "Notes",
        }
        cols = tuple(self._table_col_titles.keys())
        self.rec_tree = ttk.Treeview(table_wrap, columns=cols, show="headings", style="Modern.Treeview", selectmode="extended")

        col_widths = [
            ("name", self._s(92), self._s(55)),
            ("email", self._s(155), self._s(85)),
            ("company", self._s(102), self._s(60)),
            ("title", self._s(130), self._s(65)),
            ("role", self._s(96), self._s(60)),
            ("deadline", self._s(118), self._s(60)),
            ("status", self._s(102), self._s(70)),
            ("sent_at", self._s(88), self._s(64)),
            ("linkedin", self._s(62), self._s(48)),
            ("notes", self._s(92), self._s(55)),
        ]
        for col, width, minw in col_widths:
            self.rec_tree.heading(col, text=self._table_col_titles[col], anchor="w", command=lambda c=col: self.sort_by_column(c))
            self.rec_tree.column(col, width=width, minwidth=minw, anchor="w")

        # Distinct visual tags — already-sent rows are cleanly GREYED OUT
        self.rec_tree.tag_configure("ready", background=t["surface"], foreground=t["text"])
        self.rec_tree.tag_configure("sent", background=t["sent_row_bg"], foreground=t["sent_row_fg"])
        self.rec_tree.tag_configure("replied", background=t["replied_row_bg"], foreground=t["replied"])
        self.rec_tree.tag_configure("interview", background=t["interview_row_bg"], foreground=t["interview"])
        self.rec_tree.tag_configure("offer", background=t["success_bg"], foreground=t["success"])
        self.rec_tree.tag_configure("closed", background=t["skip_row_bg"], foreground=t["skip_row_fg"])
        self.rec_tree.tag_configure("followup", background=t["followup_row_bg"], foreground=t["followup"])
        self.rec_tree.tag_configure("skip", background=t["skip_row_bg"], foreground=t["skip_row_fg"])
        self.rec_tree.tag_configure("failed", background=t["failed_row_bg"], foreground=t["danger"])
        self.rec_tree.tag_configure("bounced", background=t["failed_row_bg"], foreground=t["danger"])
        self.rec_tree.tag_configure("issue", background=t["issue_row_bg"], foreground=t["warn"])

        y_scroll = ttk.Scrollbar(table_wrap, orient="vertical", command=self.rec_tree.yview)
        x_scroll = ttk.Scrollbar(table_wrap, orient="horizontal", command=self.rec_tree.xview)
        self.rec_tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)

        self.rec_tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")
        table_wrap.rowconfigure(0, weight=1)
        table_wrap.columnconfigure(0, weight=1)

        self.rec_tree.bind("<Double-1>", self._on_tree_double_click)
        self.rec_tree.bind("<Button-1>", self._on_tree_click)
        self.rec_tree.bind("<Motion>", self._on_tree_motion)
        self.rec_tree.bind("<Button-3>", self._on_tree_right_click)
        self.rec_tree.bind("<<TreeviewSelect>>", lambda _e: self._update_selection_bar())
        self.rec_tree.bind("<Delete>", lambda _e: self.delete_selected_recruiters())
        self.rec_tree.bind("<Control-a>", self._select_all_visible_rows)
        self.rec_tree.bind("<Control-A>", self._select_all_visible_rows)

        # Table right-click context menu
        self.rec_menu = tk.Menu(self.root, tearoff=0, bg=t["surface"], fg=t["text"], activebackground=t["primary"], activeforeground="#FFFFFF", font=(self.ui_font, 9))
        self.rec_menu.add_command(label="Edit Recruiter", command=self.edit_selected_recruiter)
        self.rec_menu.add_command(label="Toggle Replied (★)", command=self.toggle_replied_selected)
        self.stage_menu = tk.Menu(self.rec_menu, tearoff=0, bg=t["surface"], fg=t["text"], activebackground=t["primary"], activeforeground="#FFFFFF", font=(self.ui_font, 9))
        for stage_value, stage_label, _tag in STAGES[1:]:
            self.stage_menu.add_command(label=stage_label, command=lambda v=stage_value: self.set_stage_selected(v))
        self.stage_menu.add_separator()
        self.stage_menu.add_command(label="Clear stage", command=lambda: self.set_stage_selected(""))
        self.rec_menu.add_cascade(label="Set Stage", menu=self.stage_menu)
        self.rec_menu.add_command(label="Toggle Skip", command=self.toggle_skip_selected)
        self.rec_menu.add_command(label="Reset Status", command=self.reset_selected_status)
        self.rec_menu.add_separator()
        self.rec_menu.add_command(label="Open LinkedIn Profile ↗", command=self.open_selected_linkedin)
        self.rec_menu.add_command(label="Open Job Posting ↗", command=self.open_selected_job_posting)
        self.rec_menu.add_command(label="Send Selected →", command=self.send_selected_from_table)
        self.rec_menu.add_command(label="Clear Selection  (Esc)", command=self.clear_table_selection)
        self.rec_menu.add_separator()
        self.rec_menu.add_command(label="Delete", command=self.delete_selected_recruiters)

        # Table footer with selection action ("Clear" + "Send Selected →")
        tk.Frame(card.body, bg=t["border"], height=1).pack(fill="x")
        foot = tk.Frame(card.body, bg=t["surface_alt"], padx=self._s(12), pady=self._s(7))
        foot.pack(fill="x")
        self.btn_send_selected = FlatButton(foot, "Send Selected →", self.send_selected_from_table, t, variant="chip", font_spec=(self.ui_font, 8, "bold"), padx=self._s(10), pady=self._s(2))
        self.btn_send_selected.pack(side="right")
        self.btn_send_selected.set_enabled(False)
        btn_calendar = FlatButton(foot, "Add to Calendar", self.export_followup_calendar, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(9), pady=self._s(2))
        btn_calendar.pack(side="right", padx=(0, self._s(6)))
        self._tip(btn_calendar, "Save a reminder for each follow-up as a calendar file (Google, Outlook or Apple Calendar)")
        self.btn_queue_followups_rec = FlatButton(foot, "Queue Follow-ups →", self.queue_due_followups, t, variant="secondary", font_spec=(self.ui_font, 8, "bold"), padx=self._s(9), pady=self._s(2))
        self._tip(self.btn_queue_followups_rec, "1-click: select all due follow-ups, switch to Follow Up template, and untick PDF attachment")
        self.btn_clear_table_sel = FlatButton(foot, "Clear", self.clear_table_selection, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(2))
        self._tip(self.btn_clear_table_sel, "Unselect all highlighted rows (Esc or click empty area)")
        self.rec_sel_lbl = tk.Label(foot, text="", bg=t["surface_alt"], fg=t["text_muted"], font=(self.ui_font, 8))
        self.rec_sel_lbl.pack(side="right", padx=(0, self._s(8)))
        # Packed after the buttons so a narrow window trims this text instead of hiding buttons.
        self.rec_summary_lbl = tk.Label(foot, text="", bg=t["surface_alt"], fg=t["text_secondary"], font=(self.ui_font, 8, "bold"), anchor="w")
        self.rec_summary_lbl.pack(side="left", fill="x", expand=True)

        # Clicking neutral background outside the table clears row selection cleanly
        for bg_w in (view, top, left, foot, self.rec_summary_lbl):
            bg_w.bind("<Button-1>", lambda _e: self.clear_table_selection(), add="+")

        self._update_sort_headings()
