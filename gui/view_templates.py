"""Builds the Templates screen and live preview."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from gui.constants import GREETING_OPTIONS
from gui.widgets import Card, FlatButton


class TemplatesViewMixin:
    """Builds the Templates screen and live preview. Mixed into OutreachApp (see app.py)."""

    # =========================================================================
    # VIEW 2: TEMPLATES & LIVE PREVIEW
    # =========================================================================
    def _build_template_view(self) -> None:
        t = self.theme
        view = tk.Frame(self.content, bg=t["bg"])
        self.views["template"] = view

        top = tk.Frame(view, bg=t["bg"])
        top.pack(fill="x", pady=(0, self._s(10)))

        left = tk.Frame(top, bg=t["bg"])
        left.pack(side="left")
        tk.Label(left, text="Email Templates & Live Preview", bg=t["bg"], fg=t["text"], font=(self.ui_font, 16, "bold"), anchor="w").pack(anchor="w")
        tk.Label(left, text="Switch between saved templates (Internship, Full-Time, Follow-Up) and inspect live output.", bg=t["bg"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w").pack(anchor="w")

        right = tk.Frame(top, bg=t["bg"])
        right.pack(side="right", pady=self._s(4))
        self.btn_save_tpl = FlatButton(right, "Save Template", self.save_template, t, variant="primary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(14), pady=self._s(6))
        self.btn_save_tpl.pack(side="right")
        FlatButton(right, "Reload", lambda: self.load_template_into_editor(silent_missing=False), t, variant="secondary", font_spec=(self.ui_font, 9), padx=self._s(10), pady=self._s(6)).pack(side="right", padx=(0, self._s(6)))
        self.tpl_dirty_lbl = tk.Label(right, text="", bg=t["bg"], fg=t["warn"], font=(self.ui_font, 8, "bold"))
        self.tpl_dirty_lbl.pack(side="right", padx=(0, self._s(10)))

        # Template switcher bar
        bar_card = Card(view, t, padx=self._s(14), pady=self._s(8))
        bar_card.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(bar_card.body, text="Active Template:", bg=t["surface"], fg=t["text_secondary"], font=(self.ui_font, 9, "bold")).pack(side="left", padx=(0, self._s(8)))
        self.tpl_combo = ttk.Combobox(bar_card.body, textvariable=self.var_template_choice, state="readonly", width=28, font=(self.ui_font, 9))
        self.tpl_combo.pack(side="left", ipady=1)
        self.tpl_combo.bind("<<ComboboxSelected>>", self._on_template_selected)

        FlatButton(bar_card.body, "+ New", self.create_new_template, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(9), pady=self._s(3)).pack(side="left", padx=(self._s(8), 0))
        FlatButton(bar_card.body, "Save As…", self.duplicate_template, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(9), pady=self._s(3)).pack(side="left", padx=(self._s(5), 0))
        self.btn_del_tpl = FlatButton(bar_card.body, "Delete", self.delete_active_template, t, variant="danger", font_spec=(self.ui_font, 8), padx=self._s(9), pady=self._s(3))
        self.btn_del_tpl.pack(side="left", padx=(self._s(5), 0))

        self.tpl_file_hint = tk.Label(bar_card.body, text="", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8))
        self.tpl_file_hint.pack(side="right")

        split = tk.Frame(view, bg=t["bg"])
        split.pack(fill="both", expand=True)
        split.columnconfigure(0, weight=1, uniform="tpl")
        split.columnconfigure(1, weight=1, uniform="tpl")
        split.rowconfigure(0, weight=1)

        # Left Card: Editor
        ed_card = Card(split, t, padx=self._s(16), pady=self._s(14))
        ed_card.grid(row=0, column=0, sticky="nsew", padx=(0, self._s(7)))

        tk.Label(ed_card.body, text="Subject Line", bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold"), anchor="w").pack(fill="x", pady=(0, 3))
        self.subject_entry = ttk.Entry(ed_card.body, textvariable=self.var_subject, font=(self.ui_font, 10))
        self.subject_entry.pack(fill="x", ipady=self._s(3), pady=(0, self._s(10)))
        self.subject_entry.bind("<FocusIn>", lambda _e: self._remember_tpl_focus(self.subject_entry))

        chip_row1 = tk.Frame(ed_card.body, bg=t["surface"])
        chip_row1.pack(fill="x", pady=(0, self._s(4)))
        tk.Label(chip_row1, text="Insert:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(side="left", padx=(0, self._s(5)))
        for ph in ("greeting", "first_name", "name", "company", "role"):
            token = f"{{{ph}}}"
            FlatButton(chip_row1, token, lambda tok=token: self._insert_placeholder(tok), t, variant="chip", font_spec=(self.mono_font, 8), padx=self._s(6), pady=1).pack(side="left", padx=(0, self._s(4)))

        chip_row2 = tk.Frame(ed_card.body, bg=t["surface"])
        chip_row2.pack(fill="x", pady=(0, self._s(4)))
        tk.Label(chip_row2, text="More:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(side="left", padx=(0, self._s(8)))
        for label_tok, insert_tok in (
            ("{title}", "{title}"),
            ("{sender_name}", "{sender_name}"),
            ("{signature}", "{signature}"),
            ("[[A|B]]", "[[option A|option B]]"),
        ):
            cb = FlatButton(chip_row2, label_tok, lambda tok=insert_tok: self._insert_placeholder(tok), t, variant="chip", font_spec=(self.mono_font, 8), padx=self._s(5), pady=1)
            cb.pack(side="left", padx=(0, self._s(4)))
            if label_tok == "{signature}":
                self._tip(cb, "Inserts your name + GitHub/LinkedIn/Portfolio links from Settings")
            elif label_tok == "[[A|B]]":
                self._tip(cb, "Picks one wording at random per recipient so emails stay varied")

        # One chip per extra CSV column (filled in by _refresh_csv_chips whenever the CSV changes)
        self.tpl_csv_chip_row = tk.Frame(ed_card.body, bg=t["surface"])
        self.tpl_csv_chip_row.pack(fill="x", pady=(0, self._s(10)))
        self._refresh_csv_chips()

        hdr_body = tk.Frame(ed_card.body, bg=t["surface"])
        hdr_body.pack(fill="x", pady=(0, 3))
        tk.Label(hdr_body, text="Message Body (clean sans-serif + plain text)", bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold")).pack(side="left")

        greeting_box = tk.Frame(hdr_body, bg=t["surface"])
        greeting_box.pack(side="right")
        tk.Label(greeting_box, text="Greeting:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8)).pack(side="left", padx=(0, 4))
        ttk.Combobox(greeting_box, textvariable=self.var_greeting, values=GREETING_OPTIONS, state="readonly", width=18, font=(self.ui_font, 8)).pack(side="left")

        body_border = tk.Frame(ed_card.body, bg=t["border_strong"], padx=1, pady=1)
        body_border.pack(fill="both", expand=True)
        self.body_text = tk.Text(
            body_border,
            width=1,
            height=8,
            bg=t["input_bg"],
            fg=t["text"],
            insertbackground=t["text"],
            font=(self.ui_font, 10),
            relief="flat",
            wrap="word",
            padx=self._s(12),
            pady=self._s(10),
            undo=True,
            spacing1=2,
            spacing3=2,
        )
        body_sb = ttk.Scrollbar(body_border, orient="vertical", command=self.body_text.yview)
        self.body_text.configure(yscrollcommand=body_sb.set)
        self.body_text.pack(side="left", fill="both", expand=True)
        body_sb.pack(side="right", fill="y")
        self.body_text.bind("<KeyRelease>", lambda _e: self._on_template_modified())
        self.body_text.bind("<FocusIn>", lambda _e: self._remember_tpl_focus(self.body_text))
        self._last_template_widget = self.body_text

        # Right Card: Live Preview
        pv_card = Card(split, t, padx=self._s(16), pady=self._s(14))
        pv_card.grid(row=0, column=1, sticky="nsew", padx=(self._s(7), 0))

        pv_top = tk.Frame(pv_card.body, bg=t["surface"])
        pv_top.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(pv_top, text="Preview for:", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 9, "bold")).pack(side="left", padx=(0, self._s(6)))
        self.preview_combo = ttk.Combobox(pv_top, textvariable=self.var_preview_choice, state="readonly", width=18, font=(self.ui_font, 9))
        self.preview_combo.pack(side="left", fill="x", expand=True)
        self.preview_combo.bind("<<ComboboxSelected>>", lambda _e: self.update_live_preview())
        FlatButton(pv_top, "<", lambda: self._step_preview(-1), t, variant="secondary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(7), pady=2).pack(side="left", padx=(self._s(5), 2))
        FlatButton(pv_top, ">", lambda: self._step_preview(1), t, variant="secondary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(7), pady=2).pack(side="left")
        FlatButton(pv_top, "Shuffle", self._shuffle_preview_variant, t, variant="secondary", font_spec=(self.ui_font, 8, "bold"), padx=self._s(7), pady=2).pack(side="left", padx=(self._s(5), 0))

        self.preview_err_banner = tk.Label(
            pv_card.body,
            text="",
            bg=t["danger_bg"],
            fg=t["danger"],
            font=(self.ui_font, 8),
            anchor="w",
            justify="left",
            wraplength=self._s(380),
            padx=self._s(10),
            pady=self._s(6),
        )

        self.preview_meta_frame = tk.Frame(
            pv_card.body,
            bg=t["surface_alt"],
            padx=self._s(12),
            pady=self._s(9),
            highlightbackground=t["border"],
            highlightthickness=1,
        )
        self.preview_meta_frame.pack(fill="x", pady=(0, self._s(10)))

        self.pv_from_lbl = self._meta_row(self.preview_meta_frame, "From")
        self.pv_to_lbl = self._meta_row(self.preview_meta_frame, "To")
        self.pv_subj_lbl = self._meta_row(self.preview_meta_frame, "Subject", bold=True)

        att_row = tk.Frame(self.preview_meta_frame, bg=t["surface_alt"])
        att_row.pack(fill="x", pady=1)
        tk.Label(att_row, text="Attach:", width=8, anchor="w", bg=t["surface_alt"], fg=t["text_muted"], font=(self.ui_font, 9)).pack(side="left")
        self.pv_att_lbl = tk.Label(att_row, text="", anchor="w", justify="left", wraplength=self._s(280), bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 8))
        self.pv_att_lbl.pack(side="left", fill="x", expand=True)
        self.btn_pv_open_pdf = FlatButton(att_row, "Open PDF", self.open_active_template_pdf, t, variant="secondary", font_spec=(self.ui_font, 7, "bold"), padx=self._s(6), pady=1)
        self.btn_pv_open_pdf.pack(side="right", padx=(self._s(4), 0))
        self.btn_pv_change_pdf = FlatButton(att_row, "PDF ▾", self._show_template_pdf_menu, t, variant="secondary", font_spec=(self.ui_font, 7, "bold"), padx=self._s(6), pady=1)
        self.btn_pv_change_pdf.pack(side="right", padx=(self._s(4), 0))
        self._tip(self.btn_pv_change_pdf, "Assign a custom PDF resume (or none) specifically for this template")

        pv_body_border = tk.Frame(pv_card.body, bg=t["border"], padx=1, pady=1)
        pv_body_border.pack(fill="both", expand=True)
        self.preview_text = tk.Text(
            pv_body_border,
            width=1,
            height=8,
            bg=t["surface_alt"],
            fg=t["text"],
            font=(self.ui_font, 10),
            relief="flat",
            wrap="word",
            padx=self._s(12),
            pady=self._s(10),
            state="disabled",
            spacing1=2,
            spacing3=2,
        )
        pv_sb = ttk.Scrollbar(pv_body_border, orient="vertical", command=self.preview_text.yview)
        self.preview_text.configure(yscrollcommand=pv_sb.set)
        self.preview_text.pack(side="left", fill="both", expand=True)
        pv_sb.pack(side="right", fill="y")

        # Live readability, spam-signal & UK/US wording bar
        qual_bar = tk.Frame(pv_card.body, bg=t["surface_alt"], padx=self._s(10), pady=self._s(6), highlightbackground=t["border"], highlightthickness=1)
        qual_bar.pack(fill="x", pady=(self._s(8), 0))
        self.quality_lbl = tk.Label(qual_bar, text="", bg=t["surface_alt"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w", justify="left", wraplength=self._s(310))
        self.quality_lbl.pack(side="left", fill="x", expand=True)
        self._swap_to_cv = True
        self.btn_uk_swap = FlatButton(qual_bar, "resume → CV", self._toggle_resume_cv, t, variant="secondary", font_spec=(self.ui_font, 7, "bold"), padx=self._s(7), pady=1)
        self._tip(self.btn_uk_swap, "Swap between US 'resume' and UK 'CV' in this template")

    def _meta_row(self, parent: tk.Misc, key: str, *, bold: bool = False) -> tk.Label:
        t = self.theme
        row = tk.Frame(parent, bg=t["surface_alt"])
        row.pack(fill="x", pady=1)
        tk.Label(row, text=f"{key}:", width=8, anchor="w", bg=t["surface_alt"], fg=t["text_muted"], font=(self.ui_font, 9)).pack(side="left")
        val = tk.Label(
            row,
            text="",
            anchor="w",
            justify="left",
            wraplength=self._s(340),
            bg=t["surface_alt"],
            fg=t["text"],
            font=(self.ui_font, 9, "bold") if bold else (self.ui_font, 9),
        )
        val.pack(side="left", fill="x", expand=True)
        return val
