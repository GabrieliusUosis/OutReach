"""Builds the Settings screen."""

from __future__ import annotations

import sys
import webbrowser
import tkinter as tk
from tkinter import ttk

import send_emails as core
from welcome_wizard import APP_NAME

from gui.constants import GITHUB_REPO_URL, SUPPORT_AUTHOR, SUPPORT_EMAIL
from gui.dialogs import SentHistoryDialog
from gui.widgets import Card, FlatButton, ShortcutsDialog
from version import __version__


class SettingsViewMixin:
    """Builds the Settings screen. Mixed into OutreachApp (see app.py)."""

    # =========================================================================
    # VIEW 4: SETTINGS (.env editor)
    # =========================================================================
    def _build_settings_view(self) -> None:
        t = self.theme
        view = tk.Frame(self.content, bg=t["bg"])
        self.views["settings"] = view

        top = tk.Frame(view, bg=t["bg"])
        top.pack(fill="x", pady=(0, self._s(12)))
        left = tk.Frame(top, bg=t["bg"])
        left.pack(side="left")
        title_row = tk.Frame(left, bg=t["bg"])
        title_row.pack(anchor="w")
        tk.Label(title_row, text="Settings", bg=t["bg"], fg=t["text"], font=(self.ui_font, 16, "bold"), anchor="w").pack(side="left")

        tab_strip = tk.Frame(title_row, bg=t["surface_alt"], padx=2, pady=2, highlightbackground=t["border"], highlightthickness=1)
        tab_strip.pack(side="left", padx=(self._s(14), 0), pady=(self._s(2), 0))
        self._settings_tab_buttons.clear()
        for tkey, tlabel in (("general", "General"), ("extras", "Extras & Support")):
            tbtn = FlatButton(
                tab_strip,
                tlabel,
                lambda k=tkey: self._select_settings_tab(k),
                t,
                variant="primary" if self._settings_tab == tkey else "secondary",
                font_spec=(self.ui_font, 8, "bold"),
                padx=self._s(10),
                pady=self._s(2),
            )
            tbtn.pack(side="left", padx=(0, 2) if tkey == "general" else (0, 0))
            self._settings_tab_buttons[tkey] = tbtn

        self.settings_subtitle_lbl = tk.Label(
            left,
            text="Stored locally on this computer — shared directly with send_emails.py.",
            bg=t["bg"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
            anchor="w",
        )
        self.settings_subtitle_lbl.pack(anchor="w")

        self.settings_actions_box = tk.Frame(top, bg=t["bg"])
        self.settings_actions_box.pack(side="right", pady=self._s(4))
        self.btn_save_settings = FlatButton(self.settings_actions_box, "Save Settings", self.save_settings, t, variant="primary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(14), pady=self._s(6))
        self.btn_save_settings.pack(side="right")
        self.btn_verify_login = FlatButton(self.settings_actions_box, "Verify Connection", self.verify_gmail_login, t, variant="secondary", font_spec=(self.ui_font, 9, "bold"), padx=self._s(12), pady=self._s(6))
        self.btn_verify_login.pack(side="right", padx=(0, self._s(8)))

        self.settings_body = tk.Frame(view, bg=t["bg"])
        self.settings_body.pack(fill="both", expand=True)

        grid = tk.Frame(self.settings_body, bg=t["bg"])
        self.settings_general_frame = grid
        grid.columnconfigure(0, weight=1, uniform="set")
        grid.columnconfigure(1, weight=1, uniform="set")

        # Left column: Email account + Shared Signature
        left_col = tk.Frame(grid, bg=t["bg"])
        left_col.grid(row=0, column=0, sticky="new", padx=(0, self._s(8)))

        gmail_card = Card(left_col, t, padx=self._s(18), pady=self._s(12))
        gmail_card.pack(fill="x", pady=(0, self._s(10)))

        self.account_card_title = tk.Label(gmail_card.body, text="Email Account", bg=t["surface"], fg=t["text"], font=(self.ui_font, 11, "bold"), anchor="w")
        self.account_card_title.pack(fill="x", pady=(0, self._s(6)))

        # Provider selector pills (Gmail | Outlook / 365 | Proton Bridge | Proton SMTP)
        prov_row = tk.Frame(gmail_card.body, bg=t["surface"])
        prov_row.pack(fill="x", pady=(0, self._s(8)))
        self._provider_buttons.clear()
        cur_prov = core.normalize_provider(self.var_provider.get())
        for idx, spec in enumerate(core.PROVIDERS):
            prov_row.columnconfigure(idx, weight=1, uniform="prov")
            pbtn = FlatButton(
                prov_row,
                spec.short_label,
                lambda k=spec.key: self._select_provider(k),
                t,
                variant="primary" if spec.key == cur_prov else "secondary",
                font_spec=(self.ui_font, 8, "bold"),
                padx=self._s(5),
                pady=self._s(4),
            )
            pbtn.grid(row=0, column=idx, sticky="ew", padx=(0, self._s(4) if idx < len(core.PROVIDERS) - 1 else 0))
            self._provider_buttons[spec.key] = pbtn

        self.lbl_email_addr = tk.Label(gmail_card.body, text="Gmail Address", bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold"), anchor="w")
        self.lbl_email_addr.pack(fill="x", pady=(0, 2))
        self.email_entry = ttk.Entry(gmail_card.body, textvariable=self.var_gmail, font=(self.ui_font, 9))
        self.email_entry.pack(fill="x", ipady=self._s(2), pady=(0, self._s(7)))
        self.email_entry.bind("<FocusOut>", self._auto_detect_provider_from_entry, add="+")

        # Container holding whichever credential block matches the active provider
        self.creds_slot = tk.Frame(gmail_card.body, bg=t["surface"])
        self.creds_slot.pack(fill="x")

        # --- SMTP credentials block (Gmail, Proton Bridge, Proton SMTP) ---
        self.smtp_creds_frame = tk.Frame(self.creds_slot, bg=t["surface"])
        pw_hdr = tk.Frame(self.smtp_creds_frame, bg=t["surface"])
        pw_hdr.pack(fill="x", pady=(0, 2))
        self.lbl_pw = tk.Label(pw_hdr, text="16-Character App Password", bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold"))
        self.lbl_pw.pack(side="left")
        self.lbl_pw_help = tk.Label(pw_hdr, text="Get App Password ↗", bg=t["surface"], fg=t["primary"], font=(self.ui_font, 8, "underline"), cursor="hand2")
        self.lbl_pw_help.pack(side="right")
        self.lbl_pw_help.bind("<Button-1>", lambda _e: self._open_provider_help())

        pw_row = tk.Frame(self.smtp_creds_frame, bg=t["surface"])
        pw_row.pack(fill="x", pady=(0, 3))
        self.pw_entry = ttk.Entry(pw_row, textvariable=self.var_app_password, show="•", font=(self.mono_font, 10))
        self.pw_entry.pack(side="left", fill="x", expand=True, ipady=self._s(2))
        self.btn_toggle_pw = FlatButton(pw_row, "Show", self._toggle_password_visibility, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(9), pady=self._s(3))
        self.btn_toggle_pw.pack(side="left", padx=(self._s(6), 0))

        # Proton Mail Bridge inline server row (packed only for proton_bridge)
        self.bridge_server_row = tk.Frame(self.smtp_creds_frame, bg=t["surface"])
        self.bridge_server_row.columnconfigure(0, weight=2)
        self.bridge_server_row.columnconfigure(1, weight=1)
        self.bridge_server_row.columnconfigure(2, weight=1)
        h_cell = tk.Frame(self.bridge_server_row, bg=t["surface"])
        h_cell.grid(row=0, column=0, sticky="ew", padx=(0, self._s(6)))
        tk.Label(h_cell, text="Bridge Host", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 7, "bold"), anchor="w").pack(fill="x")
        ttk.Entry(h_cell, textvariable=self.var_smtp_host, font=(self.mono_font, 8)).pack(fill="x", ipady=1)
        p_cell = tk.Frame(self.bridge_server_row, bg=t["surface"])
        p_cell.grid(row=0, column=1, sticky="ew", padx=(0, self._s(6)))
        tk.Label(p_cell, text="SMTP Port", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 7, "bold"), anchor="w").pack(fill="x")
        ttk.Entry(p_cell, textvariable=self.var_smtp_port, width=6, font=(self.mono_font, 8)).pack(fill="x", ipady=1)
        s_cell = tk.Frame(self.bridge_server_row, bg=t["surface"])
        s_cell.grid(row=0, column=2, sticky="ew")
        tk.Label(s_cell, text="Security", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 7, "bold"), anchor="w").pack(fill="x")
        ttk.Combobox(s_cell, textvariable=self.var_smtp_security, values=("starttls", "ssl"), state="readonly", width=8, font=(self.ui_font, 8)).pack(fill="x")

        self.lbl_smtp_hint = tk.Label(
            self.smtp_creds_frame,
            text="Requires 2-Step Verification. Spaces are stripped automatically.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
            anchor="w",
            wraplength=self._s(380),
            justify="left",
        )
        self.lbl_smtp_hint.pack(fill="x", pady=(2, self._s(7)))

        # --- Outlook OAuth2 / Microsoft Graph block ---
        self.outlook_creds_frame = tk.Frame(self.creds_slot, bg=t["surface"])
        cid_hdr = tk.Frame(self.outlook_creds_frame, bg=t["surface"])
        cid_hdr.pack(fill="x", pady=(0, 2))
        tk.Label(cid_hdr, text="Microsoft Entra App Client ID", bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold")).pack(side="left")
        cid_help = tk.Label(cid_hdr, text="How to get one ?", bg=t["surface"], fg=t["primary"], font=(self.ui_font, 8, "underline"), cursor="hand2")
        cid_help.pack(side="right")
        cid_help.bind("<Button-1>", lambda _e: self.show_outlook_setup_guide())
        cid_entry = ttk.Entry(self.outlook_creds_frame, textvariable=self.var_outlook_client_id, font=(self.mono_font, 9))
        cid_entry.pack(fill="x", ipady=self._s(2), pady=(0, self._s(6)))
        cid_entry.bind("<KeyRelease>", lambda _e: (self._refresh_outlook_auth_badge(), self.refresh_all_indicators()), add="+")

        oa_row = tk.Frame(self.outlook_creds_frame, bg=t["surface"])
        oa_row.pack(fill="x", pady=(0, self._s(4)))
        self.btn_outlook_signin = FlatButton(oa_row, "Sign in with Microsoft", self.start_outlook_signin, t, variant="primary", font_spec=(self.ui_font, 8, "bold"), padx=self._s(10), pady=self._s(4))
        self.btn_outlook_signin.pack(side="left")
        self.btn_outlook_cancel = FlatButton(oa_row, "Cancel", self.cancel_outlook_signin, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(4))
        self.btn_outlook_signout = FlatButton(oa_row, "Sign Out", self.sign_out_outlook, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(4))
        self.btn_outlook_signout.pack(side="left", padx=(self._s(6), 0))
        self.outlook_auth_lbl = tk.Label(oa_row, text="Not signed in", bg=t["surface"], fg=t["warn"], font=(self.ui_font, 8, "bold"), anchor="w", justify="left", wraplength=self._s(165))
        self.outlook_auth_lbl.pack(side="left", padx=(self._s(8), 0), fill="x", expand=True)

        tk.Label(
            self.outlook_creds_frame,
            text="Uses OAuth 2.0 + Microsoft Graph (saves to Sent Items). Token stays locally in .outlook_token.json. PDF limit: 3 MB.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 7),
            anchor="w",
            wraplength=self._s(380),
            justify="left",
        ).pack(fill="x", pady=(0, self._s(6)))

        self._form_entry(gmail_card.body, "Your Display Name ({sender_name})", self.var_sender_name)

        self.login_status_lbl = tk.Label(
            gmail_card.body,
            text="",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
            anchor="w",
            wraplength=self._s(380),
            justify="left",
        )
        self.login_status_lbl.pack(fill="x")
        self._sync_provider_ui()

        # Shared signature card (auto-populates {signature} across all templates)
        sig_card = Card(left_col, t, padx=self._s(18), pady=self._s(12))
        sig_card.pack(fill="x")
        tk.Label(sig_card.body, text="Shared Signature Links ({signature})", bg=t["surface"], fg=t["text"], font=(self.ui_font, 10, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            sig_card.body,
            text="Optional — blank fields are omitted. Links auto-become clickable when sent.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 7),
            anchor="w",
        ).pack(fill="x", pady=(1, self._s(6)))
        self._compact_entry_row(sig_card.body, "GitHub", self.var_sig_github)
        self._compact_entry_row(sig_card.body, "LinkedIn", self.var_sig_linkedin)
        self._compact_entry_row(sig_card.body, "Portfolio", self.var_sig_portfolio)

        # Right column: Resume + Pacing/Follow-up + Files
        right_col = tk.Frame(grid, bg=t["bg"])
        right_col.grid(row=0, column=1, sticky="new", padx=(self._s(8), 0))

        res_card = Card(right_col, t, padx=self._s(18), pady=self._s(14))
        res_card.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(res_card.body, text="Resume & Personalization", bg=t["surface"], fg=t["text"], font=(self.ui_font, 11, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(8)))

        tk.Label(res_card.body, text="PDF Resume File", bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold"), anchor="w").pack(fill="x", pady=(0, 3))
        res_row = tk.Frame(res_card.body, bg=t["surface"])
        res_row.pack(fill="x")
        ttk.Entry(res_row, textvariable=self.var_resume_path, font=(self.ui_font, 9)).pack(side="left", fill="x", expand=True, ipady=self._s(3))
        FlatButton(res_row, "Browse…", self.browse_resume, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(8), pady=self._s(4)).pack(side="left", padx=(self._s(5), 0))
        self.btn_set_open_pdf = FlatButton(res_row, "Open PDF", self.open_resume_pdf, t, variant="secondary", font_spec=(self.ui_font, 8, "bold"), padx=self._s(8), pady=self._s(4))
        self.btn_set_open_pdf.pack(side="left", padx=(self._s(5), 0))

        self.settings_resume_hint = tk.Label(res_card.body, text="", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w", justify="left", wraplength=self._s(380))
        self.settings_resume_hint.pack(fill="x", pady=(4, self._s(10)))

        self._form_entry(res_card.body, "Default Fallback Role (when CSV 'role' is blank)", self.var_default_role)

        # Pacing + Follow-up card
        lim_card = Card(right_col, t, padx=self._s(18), pady=self._s(14))
        lim_card.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(lim_card.body, text="Pacing, Daily Cap & Follow-ups", bg=t["surface"], fg=t["text"], font=(self.ui_font, 11, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(8)))

        row4 = tk.Frame(lim_card.body, bg=t["surface"])
        row4.pack(fill="x")
        for idx, (label, var) in enumerate(
            (
                ("Daily cap", self.var_daily_limit),
                ("Min delay (s)", self.var_min_delay),
                ("Max delay (s)", self.var_max_delay),
                ("Follow-up (d)", self.var_followup_days),
                ("Final nudge (d)", self.var_final_nudge_days),
            )
        ):
            row4.columnconfigure(idx, weight=1)
            cell = tk.Frame(row4, bg=t["surface"])
            cell.grid(row=0, column=idx, sticky="ew", padx=(0, self._s(8) if idx < 4 else 0))
            tk.Label(cell, text=label, bg=t["surface"], fg=t["text"], font=(self.ui_font, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 3))
            entry = ttk.Entry(cell, textvariable=var, width=6, font=(self.ui_font, 9))
            entry.pack(fill="x", ipady=self._s(3))
            if var is self.var_followup_days:
                self._tip(entry, "Days after the first email before a follow-up is due.")
            elif var is self.var_final_nudge_days:
                self._tip(entry, "Days after the follow-up before a last, short nudge (the Final Nudge template). 0 = stop after one follow-up.")

        company_row = tk.Frame(lim_card.body, bg=t["surface"])
        company_row.pack(fill="x", pady=(self._s(8), 0))
        tk.Label(company_row, text="Per company / day", bg=t["surface"], fg=t["text"], font=(self.ui_font, 8, "bold")).pack(side="left")
        company_entry = ttk.Entry(company_row, textvariable=self.var_company_limit, width=4, font=(self.ui_font, 9))
        company_entry.pack(side="left", padx=(self._s(8), self._s(8)), ipady=self._s(2))
        tk.Label(
            company_row,
            text="the rest wait for another day (0 = no limit)",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
        ).pack(side="left")
        self._tip(company_entry, "Most emails to one company in a day. Recruiters at the same firm compare notes, and a burst from one sender looks like spam.")

        self.settings_limit_hint = tk.Label(
            lim_card.body,
            text="Recommended: 20–40 emails/day with 25–60s random delays. Follow-up badge highlights non-replied sends after N days.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
            anchor="w",
            justify="left",
            wraplength=self._s(380),
        )
        self.settings_limit_hint.pack(fill="x", pady=(self._s(6), 0))

        chk_replies = ttk.Checkbutton(
            lim_card.body,
            text="Check for replies automatically (when OutReach opens and before queueing follow-ups)",
            variable=self.var_auto_check_replies,
            style="Modern.TCheckbutton",
        )
        chk_replies.pack(fill="x", pady=(self._s(8), 0))
        self._tip(chk_replies, "Read-only: OutReach only looks at who wrote to you and when, never message contents. Works with Gmail, Outlook and Proton Mail Bridge.")

        chk_hours = ttk.Checkbutton(
            lim_card.body,
            text="Warn before sending late at night or at the weekend",
            variable=self.var_warn_off_hours,
            style="Modern.TCheckbutton",
        )
        chk_hours.pack(fill="x", pady=(self._s(4), 0))
        self._tip(chk_hours, "Uses your computer's clock: before 7am, after 9pm, or Saturday and Sunday. Turn it off if you email people in other time zones.")

        chk_domains = ttk.Checkbutton(
            lim_card.body,
            text="Check each recipient's email domain exists before sending",
            variable=self.var_check_domains,
            style="Modern.TCheckbutton",
        )
        chk_domains.pack(fill="x", pady=(self._s(4), 0))
        self._tip(
            chk_domains,
            "Looks up each company's mail servers in DNS (just the domain, e.g. monzo.com) and skips addresses that would bounce. "
            "Uses your computer's DNS settings and is skipped when you're offline.",
        )

        # Active workspace files card
        file_card = Card(right_col, t, padx=self._s(18), pady=self._s(12))
        file_card.pack(fill="x")
        tk.Label(file_card.body, text="Active Workspace Files", bg=t["surface"], fg=t["text"], font=(self.ui_font, 10, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(6)))
        self._file_picker_row(file_card.body, "CSV", self.var_csv_path, self.switch_csv_file)
        self._file_picker_row(file_card.body, "Template", self.var_template_path, self.switch_template_file)

        # --- Sub-tab 2: Extras & Support ---
        extras = tk.Frame(self.settings_body, bg=t["bg"])
        self.settings_extras_frame = extras
        extras.columnconfigure(0, weight=1, uniform="ext")
        extras.columnconfigure(1, weight=1, uniform="ext")

        ext_left = tk.Frame(extras, bg=t["bg"])
        ext_left.grid(row=0, column=0, sticky="new", padx=(0, self._s(8)))

        help_card = Card(ext_left, t, padx=self._s(20), pady=self._s(16))
        help_card.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(help_card.body, text="Need Help or Found an Issue?", bg=t["surface"], fg=t["text"], font=(self.ui_font, 12, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(6)))
        tk.Label(
            help_card.body,
            text=(
                f"{APP_NAME} is built and maintained by {SUPPORT_AUTHOR}. "
                "If you find any bugs, run into trouble setting up Gmail, Outlook, or Proton Mail, "
                "or just need a hand using the app, feel free to contact me personally — I'm happy to help!"
            ),
            bg=t["surface"],
            fg=t["text_secondary"],
            font=(self.ui_font, 9),
            anchor="w",
            justify="left",
            wraplength=self._s(390),
        ).pack(fill="x", pady=(0, self._s(12)))

        mail_box = tk.Frame(
            help_card.body,
            bg=t["primary_soft"],
            padx=self._s(14),
            pady=self._s(10),
            highlightbackground=t["primary_border"],
            highlightthickness=1,
        )
        mail_box.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(mail_box, text="DIRECT EMAIL", bg=t["primary_soft"], fg=t["text_muted"], font=(self.ui_font, 7, "bold"), anchor="w").pack(fill="x")
        mail_link = tk.Label(
            mail_box,
            text=SUPPORT_EMAIL,
            bg=t["primary_soft"],
            fg=t["primary"],
            font=(self.mono_font, 11, "bold"),
            anchor="w",
            cursor="hand2",
        )
        mail_link.pack(fill="x", pady=(2, 0))
        mailto_url = f"mailto:{SUPPORT_EMAIL}?subject=OutReach%20Help%20%2F%20Feedback"
        mail_link.bind("<Button-1>", lambda _e, u=mailto_url: webbrowser.open(u))

        btn_row = tk.Frame(help_card.body, bg=t["surface"])
        btn_row.pack(fill="x", pady=(0, self._s(10)))
        FlatButton(
            btn_row,
            "Email Me ↗",
            lambda u=mailto_url: webbrowser.open(u),
            t,
            variant="primary",
            font_spec=(self.ui_font, 9, "bold"),
            padx=self._s(12),
            pady=self._s(5),
        ).pack(side="left")
        FlatButton(
            btn_row,
            "Copy Email",
            self._copy_support_email,
            t,
            variant="secondary",
            font_spec=(self.ui_font, 9, "bold"),
            padx=self._s(12),
            pady=self._s(5),
        ).pack(side="left", padx=(self._s(8), 0))

        tk.Label(
            help_card.body,
            text="Tip: Never attach your .env file or .outlook_token.json when emailing for help — they contain your private login credentials.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
            anchor="w",
            justify="left",
            wraplength=self._s(390),
        ).pack(fill="x")

        ext_right = tk.Frame(extras, bg=t["bg"])
        ext_right.grid(row=0, column=1, sticky="new", padx=(self._s(8), 0))

        tools_card = Card(ext_right, t, padx=self._s(20), pady=self._s(14))
        tools_card.pack(fill="x", pady=(0, self._s(10)))
        tk.Label(tools_card.body, text="Quick Guides & Tools", bg=t["surface"], fg=t["text"], font=(self.ui_font, 11, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(8)))

        tool_grid = tk.Frame(tools_card.body, bg=t["surface"])
        tool_grid.pack(fill="x")
        tool_grid.columnconfigure(0, weight=1, uniform="et")
        tool_grid.columnconfigure(1, weight=1, uniform="et")
        quick_actions = [
            ("Welcome Guide", lambda: self.open_welcome_wizard(allow_dismiss=True, initial_step=0)),
            ("Outlook Setup Guide", self.show_outlook_setup_guide),
            ("Keyboard Shortcuts", lambda: ShortcutsDialog(self.root, self.ui_font, self.mono_font, self.theme, self.dpi_scale)),
            ("Sent History Log", lambda: SentHistoryDialog(self.root, self.ui_font, self.theme, self.log_path, scale=self.dpi_scale)),
        ]
        for idx, (lbl, cmd) in enumerate(quick_actions):
            r, c = divmod(idx, 2)
            FlatButton(
                tool_grid,
                lbl,
                cmd,
                t,
                variant="secondary",
                font_spec=(self.ui_font, 8, "bold"),
                padx=self._s(10),
                pady=self._s(6),
            ).grid(row=r, column=c, sticky="ew", padx=(0, self._s(6) if c == 0 else 0), pady=(0, self._s(6) if r == 0 else 0))

        data_row = tk.Frame(tools_card.body, bg=t["surface"])
        data_row.pack(fill="x", pady=(self._s(8), 0))
        btn_open_folder = FlatButton(
            data_row,
            "Open Data Folder",
            self.open_data_folder,
            t,
            variant="secondary",
            font_spec=(self.ui_font, 8),
            padx=self._s(10),
            pady=self._s(5),
        )
        btn_open_folder.pack(side="left")
        self._tip(btn_open_folder, f"Your contacts, templates, sent log and settings live here:\n{self.base_dir}")
        btn_backup = FlatButton(
            data_row,
            "Back Up Data…",
            self.back_up_data,
            t,
            variant="secondary",
            font_spec=(self.ui_font, 8),
            padx=self._s(10),
            pady=self._s(5),
        )
        btn_backup.pack(side="left", padx=(self._s(6), 0))
        self._tip(btn_backup, "Save contacts, templates, sent log and settings to one zip file. Passwords are left out.")

        about_card = Card(ext_right, t, padx=self._s(20), pady=self._s(14))
        about_card.pack(fill="x")
        tk.Label(about_card.body, text=f"About {APP_NAME} v{__version__}", bg=t["surface"], fg=t["text"], font=(self.ui_font, 11, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(4)))
        tk.Label(
            about_card.body,
            text="100% local desktop outreach tool · Zero external dependencies · Supports Gmail, Outlook / 365, and Proton Mail.",
            bg=t["surface"],
            fg=t["text_secondary"],
            font=(self.ui_font, 8),
            anchor="w",
            justify="left",
            wraplength=self._s(390),
        ).pack(fill="x", pady=(0, self._s(6)))
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        tk_ver = str(self.root.tk.call("info", "patchlevel"))
        tk.Label(
            about_card.body,
            text=f"Python {py_ver}  ·  Tcl/Tk {tk_ver}  ·  Platform: {sys.platform}",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.mono_font, 8),
            anchor="w",
        ).pack(fill="x", pady=(0, self._s(10)))

        update_row = tk.Frame(about_card.body, bg=t["surface"])
        update_row.pack(fill="x", pady=(0, self._s(8)))
        self.btn_check_updates = FlatButton(
            update_row,
            "Check for Updates",
            self.check_for_updates_now,
            t,
            variant="primary",
            font_spec=(self.ui_font, 8, "bold"),
            padx=self._s(10),
            pady=self._s(4),
        )
        self.btn_check_updates.pack(side="left", padx=(0, self._s(10)))
        chk_updates = ttk.Checkbutton(
            update_row,
            text="Check automatically once a week",
            variable=self.var_auto_check_updates,
            command=self._on_auto_update_toggle,
            style="Modern.TCheckbutton",
        )
        chk_updates.pack(side="left")
        self._tip(chk_updates, "Only asks GitHub for the latest version number. Nothing about you, your contacts or your settings is sent.")

        about_btns = tk.Frame(about_card.body, bg=t["surface"])
        about_btns.pack(fill="x")
        FlatButton(
            about_btns,
            "GitHub Repo ↗",
            lambda: webbrowser.open(GITHUB_REPO_URL),
            t,
            variant="secondary",
            font_spec=(self.ui_font, 8, "bold"),
            padx=self._s(10),
            pady=self._s(4),
        ).pack(side="left")
        FlatButton(
            about_btns,
            "Report Issue ↗",
            lambda: webbrowser.open(f"{GITHUB_REPO_URL}/issues"),
            t,
            variant="secondary",
            font_spec=(self.ui_font, 8),
            padx=self._s(10),
            pady=self._s(4),
        ).pack(side="left", padx=(self._s(6), 0))
        FlatButton(
            about_btns,
            "Copy System Info",
            self._copy_system_info,
            t,
            variant="secondary",
            font_spec=(self.ui_font, 8),
            padx=self._s(10),
            pady=self._s(4),
        ).pack(side="left", padx=(self._s(6), 0))

        self._select_settings_tab(self._settings_tab)

    def _select_settings_tab(self, tab: str) -> None:
        key = "extras" if tab == "extras" else "general"
        self._settings_tab = key
        for k, btn in self._settings_tab_buttons.items():
            btn.set_variant("primary" if k == key else "secondary")
        self.settings_general_frame.pack_forget()
        self.settings_extras_frame.pack_forget()
        if key == "extras":
            self.settings_extras_frame.pack(fill="both", expand=True)
            self.settings_actions_box.pack_forget()
            self.settings_subtitle_lbl.configure(text=f"Support, guides & info — questions? Email {SUPPORT_EMAIL}.")
        else:
            self.settings_general_frame.pack(fill="both", expand=True)
            if not self.settings_actions_box.winfo_manager():
                self.settings_actions_box.pack(side="right", pady=self._s(4))
            self.settings_subtitle_lbl.configure(text="Stored locally on this computer — shared directly with send_emails.py.")

    def _copy_support_email(self) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(SUPPORT_EMAIL)
            self.root.update_idletasks()
        except tk.TclError:
            return
        self._set_status(f"Copied {SUPPORT_EMAIL} to clipboard.", self.theme["success"])
        self._show_toast("✓ Email copied", subtitle=SUPPORT_EMAIL)

    def _copy_system_info(self) -> None:
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        tk_ver = str(self.root.tk.call("info", "patchlevel"))
        prov = core.normalize_provider(self.var_provider.get())
        info = f"{APP_NAME} v{__version__} | OS: {sys.platform} | Python: {py_ver} | Tcl/Tk: {tk_ver} | Provider: {prov}"
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(info)
            self.root.update_idletasks()
        except tk.TclError:
            return
        self._set_status("Copied system info (no private data included).", self.theme["success"])
        self._show_toast("✓ System info copied", subtitle="Safe to paste into a support email.")

    def _form_entry(self, parent: tk.Misc, label: str, var: tk.StringVar) -> ttk.Entry:
        t = self.theme
        tk.Label(parent, text=label, bg=t["surface"], fg=t["text"], font=(self.ui_font, 9, "bold"), anchor="w").pack(fill="x", pady=(0, 2))
        entry = ttk.Entry(parent, textvariable=var, font=(self.ui_font, 9))
        entry.pack(fill="x", ipady=self._s(2), pady=(0, self._s(8)))
        return entry

    def _compact_entry_row(self, parent: tk.Misc, label: str, var: tk.StringVar) -> ttk.Entry:
        t = self.theme
        r = tk.Frame(parent, bg=t["surface"])
        r.pack(fill="x", pady=2)
        tk.Label(r, text=label, width=9, anchor="w", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(side="left")
        entry = ttk.Entry(r, textvariable=var, font=(self.ui_font, 8))
        entry.pack(side="left", fill="x", expand=True, ipady=2)
        return entry

    def _file_picker_row(self, parent: tk.Misc, label: str, var: tk.StringVar, cmd) -> None:
        t = self.theme
        r = tk.Frame(parent, bg=t["surface"])
        r.pack(fill="x", pady=2)
        tk.Label(r, text=label, width=9, anchor="w", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold")).pack(side="left")
        ttk.Entry(r, textvariable=var, state="readonly", font=(self.ui_font, 8)).pack(side="left", fill="x", expand=True, ipady=2)
        FlatButton(r, "Change…", cmd, t, variant="secondary", font_spec=(self.ui_font, 8), padx=self._s(7), pady=2).pack(side="left", padx=(self._s(5), 0))
