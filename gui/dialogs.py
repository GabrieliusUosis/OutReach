"""Pop-up dialogs: template name, contact editor, bulk import, send review, history, Outlook guide."""

from __future__ import annotations

import csv
import datetime as dt
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import email_guess
import jobs
import schedule
import send_emails as core

from gui.helpers import filter_new_contacts, normalize_http_url, parse_bulk_rows, parse_merge_csv, slugify_template_name
from gui.theme import apply_windows_titlebar_style
from gui.widgets import Card, FlatButton, center_dialog


class TemplateNameDialog(tk.Toplevel):
    """Small themed prompt for naming a new or duplicated email template."""

    def __init__(
        self,
        parent: tk.Misc,
        ui_font: str,
        theme: dict,
        scale: float,
        *,
        title: str,
        subtitle: str,
        initial: str = "",
    ) -> None:
        super().__init__(parent)
        s = lambda px: max(1, int(round(px * scale)))
        self.title(title)
        self.configure(bg=theme["surface"])
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        apply_windows_titlebar_style(self, theme)

        self.result: str | None = None
        self.var_name = tk.StringVar(value=initial)

        box = tk.Frame(self, bg=theme["surface"], padx=s(22), pady=s(18))
        box.pack(fill="both", expand=True)

        tk.Label(box, text=title, bg=theme["surface"], fg=theme["text"], font=(ui_font, 12, "bold"), anchor="w").pack(fill="x")
        tk.Label(box, text=subtitle, bg=theme["surface"], fg=theme["text_muted"], font=(ui_font, 8), anchor="w").pack(fill="x", pady=(2, s(12)))

        entry = ttk.Entry(box, textvariable=self.var_name, width=36, font=(ui_font, 10))
        entry.pack(fill="x", ipady=s(3))

        self.err_lbl = tk.Label(box, text="", bg=theme["surface"], fg=theme["danger"], font=(ui_font, 8), anchor="w")
        self.err_lbl.pack(fill="x", pady=(s(5), s(10)))

        btns = tk.Frame(box, bg=theme["surface"])
        btns.pack(fill="x")
        FlatButton(btns, "Create", self._save, theme, variant="primary", font_spec=(ui_font, 9, "bold"), padx=s(14), pady=s(5)).pack(side="right")
        FlatButton(btns, "Cancel", self.destroy, theme, variant="secondary", font_spec=(ui_font, 9), padx=s(12), pady=s(5)).pack(side="right", padx=(0, s(8)))

        self.bind("<Return>", lambda _e: self._save())
        self.bind("<Escape>", lambda _e: self.destroy())
        center_dialog(self, parent)
        entry.focus_set()
        entry.select_range(0, "end")

    def _save(self) -> None:
        slug = slugify_template_name(self.var_name.get())
        if not slug:
            self.err_lbl.configure(text="Enter a template name using letters or numbers.")
            return
        self.result = slug
        self.destroy()


class RecruiterDialog(tk.Toplevel):
    """Modal dialog for adding or editing a single recruiter row."""

    MAX_EXTRA_FIELDS = 6

    def __init__(
        self,
        parent: tk.Misc,
        ui_font: str,
        theme: dict,
        scale: float,
        *,
        title: str,
        initial: dict[str, str] | None = None,
        known_contacts: list[tuple[str, str, str]] | None = None,
        extra_fields: dict[str, str] | None = None,
    ) -> None:
        """extra_fields: the CSV's own columns ({header: current value}) to edit too."""
        super().__init__(parent)
        s = lambda px: max(1, int(round(px * scale)))
        self._ui_font, self._theme, self._scale = ui_font, theme, scale
        self.known_contacts = known_contacts or []
        self.title(title)
        self.configure(bg=theme["surface"])
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        apply_windows_titlebar_style(self, theme)

        self.result: dict[str, str] | None = None
        self.extra_result: dict[str, str] = {}
        init = initial or {}

        container = tk.Frame(self, bg=theme["surface"], padx=s(24), pady=s(18))
        container.pack(fill="both", expand=True)

        tk.Label(
            container,
            text=title,
            bg=theme["surface"],
            fg=theme["text"],
            font=(ui_font, 13, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, s(12)))

        self.vars: dict[str, tk.StringVar] = {
            "name": tk.StringVar(value=init.get("name", "")),
            "email": tk.StringVar(value=init.get("email", "")),
            "company": tk.StringVar(value=init.get("company", "")),
            "title": tk.StringVar(value=init.get("title", "")),
            "role": tk.StringVar(value=init.get("role", "")),
            "linkedin": tk.StringVar(value=init.get("linkedin", "")),
            "status": tk.StringVar(value=init.get("status", "")),
            jobs.JOB_LINK: tk.StringVar(value=init.get(jobs.JOB_LINK, "")),
            jobs.DEADLINE: tk.StringVar(value=init.get(jobs.DEADLINE, "")),
        }

        fields = [
            ("Contact Name *", "name", "e.g. Amie Box ({first_name} = Amie)"),
            ("Email Address (optional)", "email", "Blank stays in 'No Email' until filled"),
            ("Company *", "company", "e.g. Jane Street"),
            ("Their Job Title (optional)", "title", "e.g. Campus Recruiter / CTO"),
            ("Target Role / Internship (optional)", "role", "Blank uses fallback role"),
            ("LinkedIn URL (optional)", "linkedin", "e.g. linkedin.com/in/amie"),
        ]

        first_entry = None
        for label_text, key, hint in fields:
            row = tk.Frame(container, bg=theme["surface"])
            row.pack(fill="x", pady=(0, s(8)))
            hdr = tk.Frame(row, bg=theme["surface"])
            hdr.pack(fill="x", pady=(0, 2))
            tk.Label(hdr, text=label_text, bg=theme["surface"], fg=theme["text"], font=(ui_font, 9, "bold")).pack(side="left")
            tk.Label(hdr, text=hint, bg=theme["surface"], fg=theme["text_muted"], font=(ui_font, 8)).pack(side="right")
            if key == "email":
                line = tk.Frame(row, bg=theme["surface"])
                line.pack(fill="x")
                entry = ttk.Entry(line, textvariable=self.vars[key], width=34, font=(ui_font, 9))
                entry.pack(side="left", fill="x", expand=True, ipady=s(3))
                self.btn_guess = FlatButton(line, "Guess…", self._open_guesser, theme, variant="secondary", font_spec=(ui_font, 8, "bold"), padx=s(9), pady=s(3))
                self.btn_guess.pack(side="right", padx=(s(6), 0))
            else:
                entry = ttk.Entry(row, textvariable=self.vars[key], width=46, font=(ui_font, 9))
                entry.pack(fill="x", ipady=s(3))
            if first_entry is None:
                first_entry = entry

        # The job they're hiring for: its posting and when applications close.
        job_row = tk.Frame(container, bg=theme["surface"])
        job_row.pack(fill="x", pady=(0, s(8)))
        job_row.columnconfigure(0, weight=3)
        job_row.columnconfigure(1, weight=2)
        for col, (label_text, key, hint) in enumerate((
            ("Job Posting Link (optional)", jobs.JOB_LINK, ""),
            ("Application Deadline", jobs.DEADLINE, "e.g. 31/01/2027"),
        )):
            cell = tk.Frame(job_row, bg=theme["surface"])
            cell.grid(row=0, column=col, sticky="ew", padx=(0, s(6)) if col == 0 else (s(6), 0))
            hdr = tk.Frame(cell, bg=theme["surface"])
            hdr.pack(fill="x", pady=(0, 2))
            tk.Label(hdr, text=label_text, bg=theme["surface"], fg=theme["text"], font=(ui_font, 9, "bold")).pack(side="left")
            if hint:
                tk.Label(hdr, text=hint, bg=theme["surface"], fg=theme["text_muted"], font=(ui_font, 8)).pack(side="right")
            ttk.Entry(cell, textvariable=self.vars[key], width=16, font=(ui_font, 9)).pack(fill="x", ipady=s(3))

        # The CSV's own columns ({event}, {referrer}...), two to a line; more than six stay in the CSV.
        extra = dict(extra_fields or {})
        self.extra_vars: dict[str, tk.StringVar] = {}
        if extra:
            shown = list(extra.items())[:self.MAX_EXTRA_FIELDS]
            hdr = tk.Frame(container, bg=theme["surface"])
            hdr.pack(fill="x", pady=(s(2), 2))
            tk.Label(hdr, text="Your CSV columns", bg=theme["surface"], fg=theme["text"], font=(ui_font, 9, "bold")).pack(side="left")
            hidden = len(extra) - len(shown)
            hint = "fill them in to use them in templates" if not hidden else f"+{hidden} more: edit those in the CSV"
            tk.Label(hdr, text=hint, bg=theme["surface"], fg=theme["text_muted"], font=(ui_font, 8)).pack(side="right")
            grid = tk.Frame(container, bg=theme["surface"])
            grid.pack(fill="x", pady=(0, s(8)))
            grid.columnconfigure(0, weight=1, uniform="extra")
            grid.columnconfigure(1, weight=1, uniform="extra")
            for i, (header, value) in enumerate(shown):
                cell = tk.Frame(grid, bg=theme["surface"])
                cell.grid(row=i // 2, column=i % 2, sticky="ew", padx=(0, s(6)) if i % 2 == 0 else (s(6), 0), pady=(0, s(6)))
                tk.Label(cell, text=header, bg=theme["surface"], fg=theme["text_secondary"], font=(ui_font, 8, "bold"), anchor="w").pack(fill="x")
                var = tk.StringVar(value=value)
                ttk.Entry(cell, textvariable=var, width=20, font=(ui_font, 9)).pack(fill="x", ipady=s(2))
                self.extra_vars[header] = var

        status_row = tk.Frame(container, bg=theme["surface"])
        status_row.pack(fill="x", pady=(0, s(8)))
        tk.Label(status_row, text="Status", bg=theme["surface"], fg=theme["text"], font=(ui_font, 9, "bold"), anchor="w").pack(fill="x", pady=(0, 2))
        ttk.Combobox(
            status_row,
            textvariable=self.vars["status"],
            values=("", "sent", "failed", "skip", *core.STAGE_STATUSES),
            state="readonly",
            font=(ui_font, 9),
        ).pack(fill="x", ipady=s(1))

        notes_row = tk.Frame(container, bg=theme["surface"])
        notes_row.pack(fill="x", pady=(0, s(6)))
        tk.Label(notes_row, text="Notes (optional)", bg=theme["surface"], fg=theme["text"], font=(ui_font, 9, "bold"), anchor="w").pack(fill="x", pady=(0, 2))
        nb = tk.Frame(notes_row, bg=theme["border_strong"], padx=1, pady=1)
        nb.pack(fill="x")
        self.notes_text = tk.Text(
            nb,
            width=44,
            height=3,
            bg=theme["input_bg"],
            fg=theme["text"],
            insertbackground=theme["text"],
            font=(ui_font, 9),
            relief="flat",
            wrap="word",
            padx=s(8),
            pady=s(6),
        )
        self.notes_text.pack(fill="x")
        self.notes_text.insert("1.0", init.get("notes", ""))

        self.error_lbl = tk.Label(container, text="", bg=theme["surface"], fg=theme["danger"], font=(ui_font, 8), anchor="w")
        self.error_lbl.pack(fill="x", pady=(s(4), s(8)))

        btn_bar = tk.Frame(container, bg=theme["surface"])
        btn_bar.pack(fill="x")
        FlatButton(btn_bar, "Save", self._on_save, theme, variant="primary", font_spec=(ui_font, 9, "bold"), padx=s(16), pady=s(5)).pack(side="right")
        FlatButton(btn_bar, "Cancel", self.destroy, theme, variant="secondary", font_spec=(ui_font, 9), padx=s(12), pady=s(5)).pack(side="right", padx=(0, s(8)))

        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Control-Return>", lambda _e: self._on_save())
        center_dialog(self, parent)
        if first_entry is not None:
            first_entry.focus_set()

    def _open_guesser(self) -> None:
        name = self.vars["name"].get().strip()
        company = self.vars["company"].get().strip()
        if not name or not company:
            self.error_lbl.configure(text="Enter the contact's name and company first, then click Guess.")
            return
        self.error_lbl.configure(text="")
        dlg = EmailGuessDialog(self, self._ui_font, self._theme, self._scale, name=name, company=company, known_contacts=self.known_contacts)
        self.wait_window(dlg)
        if dlg.result:
            self.vars["email"].set(dlg.result)

    def _on_save(self) -> None:
        name = self.vars["name"].get().strip()
        email = self.vars["email"].get().strip()
        company = self.vars["company"].get().strip()
        title = self.vars["title"].get().strip()
        role = self.vars["role"].get().strip()
        linkedin_raw = self.vars["linkedin"].get().strip()
        status = self.vars["status"].get().strip().lower()
        notes = " ".join(self.notes_text.get("1.0", "end-1c").splitlines()).strip()

        if not name:
            self.error_lbl.configure(text="Please enter the contact's name.")
            return
        if email and not core.is_valid_email(email):
            self.error_lbl.configure(text="Please enter a valid email address (or leave blank for now).")
            return
        if email:
            typo_warn = core.check_email_typo(email)
            if typo_warn:
                keep = messagebox.askyesno(
                    "Possible Email Typo",
                    f"{typo_warn}\n\nSave '{email}' anyway?",
                    parent=self,
                )
                if not keep:
                    self.error_lbl.configure(text=typo_warn)
                    return
        if not company:
            self.error_lbl.configure(text="Please enter the company name.")
            return

        linkedin = ""
        if linkedin_raw:
            try:
                linkedin = normalize_http_url(linkedin_raw)
            except ValueError as exc:
                self.error_lbl.configure(text=str(exc))
                return

        job_link = ""
        job_link_raw = self.vars[jobs.JOB_LINK].get().strip()
        if job_link_raw:
            try:
                job_link = normalize_http_url(job_link_raw)
            except ValueError as exc:
                self.error_lbl.configure(text=f"Job posting link: {exc}")
                return
        try:
            deadline = jobs.normalize_deadline(self.vars[jobs.DEADLINE].get())
        except ValueError as exc:
            self.error_lbl.configure(text=str(exc))
            return

        self.result = {
            "name": name,
            "email": email,
            "company": company,
            "title": title,
            "role": role,
            "linkedin": linkedin,
            "notes": notes,
            "status": status,
            jobs.JOB_LINK: job_link,
            jobs.DEADLINE: deadline,
        }
        self.extra_result = {header: var.get().strip() for header, var in self.extra_vars.items()}
        self.destroy()


class EmailGuessDialog(tk.Toplevel):
    """Pick a likely address for a contact from common formats (offline: nothing is checked or sent)."""

    def __init__(
        self,
        parent: tk.Misc,
        ui_font: str,
        theme: dict,
        scale: float,
        *,
        name: str,
        company: str,
        known_contacts: list[tuple[str, str, str]],
    ) -> None:
        super().__init__(parent)
        s = lambda px: max(1, int(round(px * scale)))
        self.theme = theme
        self.name = name
        self.result: str | None = None
        self.suggestions: list[email_guess.Suggestion] = []
        self.title("Suggest an Email Address")
        self.configure(bg=theme["surface"])
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        apply_windows_titlebar_style(self, theme)

        domain, self.known_pattern, self.known_example = email_guess.known_company_formats(company, known_contacts)
        if domain:
            domain_note = f"From your other contacts at {company}."
        else:
            domain = email_guess.guess_domain(company)
            domain_note = "Guessed from the company name: check it against their website."

        box = tk.Frame(self, bg=theme["surface"], padx=s(22), pady=s(16))
        box.pack(fill="both", expand=True)
        tk.Label(box, text="Suggest an email address", bg=theme["surface"], fg=theme["text"], font=(ui_font, 12, "bold"), anchor="w").pack(fill="x")
        tk.Label(box, text=f"For {name} at {company}", bg=theme["surface"], fg=theme["text_muted"], font=(ui_font, 9), anchor="w").pack(fill="x", pady=(0, s(10)))

        tk.Label(box, text="Company email domain", bg=theme["surface"], fg=theme["text"], font=(ui_font, 9, "bold"), anchor="w").pack(fill="x")
        self.var_domain = tk.StringVar(value=domain)
        domain_row = tk.Frame(box, bg=theme["surface"])
        domain_row.pack(fill="x", pady=(2, 0))
        tk.Label(domain_row, text="@", bg=theme["surface"], fg=theme["text_muted"], font=(ui_font, 10)).pack(side="left", padx=(0, s(4)))
        self.domain_entry = ttk.Entry(domain_row, textvariable=self.var_domain, width=36, font=(ui_font, 9))
        self.domain_entry.pack(side="left", fill="x", expand=True, ipady=s(3))
        tk.Label(box, text=domain_note, bg=theme["surface"], fg=theme["text_muted"], font=(ui_font, 8), anchor="w").pack(fill="x", pady=(2, s(10)))

        tk.Label(box, text="Likely addresses", bg=theme["surface"], fg=theme["text"], font=(ui_font, 9, "bold"), anchor="w").pack(fill="x")
        list_border = tk.Frame(box, bg=theme["border_strong"], padx=1, pady=1)
        list_border.pack(fill="x", pady=(2, s(8)))
        self.listbox = tk.Listbox(
            list_border,
            height=8,
            width=52,
            activestyle="none",
            exportselection=False,
            relief="flat",
            highlightthickness=0,
            bg=theme["input_bg"],
            fg=theme["text"],
            selectbackground=theme["primary"],
            selectforeground="#FFFFFF",
            font=(ui_font, 10),
        )
        self.listbox.pack(fill="x")
        self.listbox.bind("<Double-Button-1>", lambda _e: self._use())

        tk.Label(
            box,
            text="These are guesses: OutReach can't check which one exists, and a wrong one bounces. "
            "If you can, confirm the format on the company's website or a public email signature.",
            bg=theme["surface"],
            fg=theme["text_muted"],
            font=(ui_font, 8),
            anchor="w",
            justify="left",
            wraplength=s(400),
        ).pack(fill="x", pady=(0, s(12)))

        btns = tk.Frame(box, bg=theme["surface"])
        btns.pack(fill="x")
        self.btn_use = FlatButton(btns, "Use This Address", self._use, theme, variant="primary", font_spec=(ui_font, 9, "bold"), padx=s(14), pady=s(5))
        self.btn_use.pack(side="right")
        FlatButton(btns, "Cancel", self.destroy, theme, variant="secondary", font_spec=(ui_font, 9), padx=s(12), pady=s(5)).pack(side="right", padx=(0, s(8)))

        self.var_domain.trace_add("write", lambda *_: self._refresh())
        self._refresh()
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Return>", lambda _e: self._use())
        center_dialog(self, parent)
        self.listbox.focus_set()

    def _refresh(self) -> None:
        self.suggestions = email_guess.suggest(self.name, self.var_domain.get(), preferred=self.known_pattern)
        self.listbox.delete(0, "end")
        for sug in self.suggestions:
            tag = f"   ← same format as {self.known_example}" if sug.matches_known else ""
            self.listbox.insert("end", f"{sug.email}{tag}")
        if self.suggestions:
            self.listbox.selection_set(0)
        self.btn_use.set_enabled(bool(self.suggestions))

    def _use(self) -> None:
        picked = self.listbox.curselection()
        if not picked or picked[0] >= len(self.suggestions):
            return
        self.result = self.suggestions[picked[0]].email
        self.destroy()


class ChoiceDialog(tk.Toplevel):
    """A small themed question with labelled buttons. `result` is the chosen key, or None if closed."""

    def __init__(
        self,
        parent: tk.Misc,
        ui_font: str,
        theme: dict,
        scale: float,
        *,
        title: str,
        heading: str,
        message: str,
        choices: list[tuple[str, str, str]],  # (key, label, variant), the first is the default
    ) -> None:
        super().__init__(parent)
        s = lambda px: max(1, int(round(px * scale)))
        self.result: str | None = None
        self.title(title)
        self.configure(bg=theme["surface"])
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        apply_windows_titlebar_style(self, theme)

        box = tk.Frame(self, bg=theme["surface"], padx=s(22), pady=s(16))
        box.pack(fill="both", expand=True)
        tk.Label(box, text=heading, bg=theme["surface"], fg=theme["text"], font=(ui_font, 12, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            box, text=message, bg=theme["surface"], fg=theme["text_secondary"], font=(ui_font, 9), anchor="w", justify="left", wraplength=s(420)
        ).pack(fill="x", pady=(s(6), s(14)))
        btns = tk.Frame(box, bg=theme["surface"])
        btns.pack(fill="x")
        self.buttons: dict[str, FlatButton] = {}
        for key, label, variant in choices:
            btn = FlatButton(btns, label, lambda k=key: self._choose(k), theme, variant=variant, font_spec=(ui_font, 9, "bold" if variant == "primary" else "normal"), padx=s(12), pady=s(5))
            btn.pack(side="right", padx=(s(8), 0))
            self.buttons[key] = btn
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Return>", lambda _e: self._choose(choices[0][0]))
        center_dialog(self, parent)

    def _choose(self, key: str) -> None:
        self.result = key
        self.destroy()


class ScheduleDialog(tk.Toplevel):
    """Pick when a batch goes out, and optionally spread it across a time window.
    `result` is (start, spread_until or None), or None if cancelled."""

    def __init__(
        self,
        parent: tk.Misc,
        ui_font: str,
        theme: dict,
        scale: float,
        *,
        count: int,
        min_gap_seconds: float = 0.0,
        now: dt.datetime | None = None,
        initial_start: dt.datetime | None = None,
        initial_spread_until: dt.datetime | None = None,
    ) -> None:
        super().__init__(parent)
        s = lambda px: max(1, int(round(px * scale)))
        self.theme = theme
        self.count = count
        self.min_gap = min_gap_seconds
        self.now = (now or dt.datetime.now()).replace(second=0, microsecond=0)
        self.result: tuple[dt.datetime, dt.datetime | None] | None = None
        self.title("Schedule Send")
        self.configure(bg=theme["surface"])
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        apply_windows_titlebar_style(self, theme)

        box = tk.Frame(self, bg=theme["surface"], padx=s(22), pady=s(16))
        box.pack(fill="both", expand=True)
        noun = "this email" if count == 1 else f"these {count} emails"
        tk.Label(box, text=f"When should {noun} go out?", bg=theme["surface"], fg=theme["text"], font=(ui_font, 12, "bold"), anchor="w").pack(fill="x", pady=(0, s(10)))

        self.quick = schedule.quick_choices(self.now)
        self.dates = schedule.date_choices(self.now)
        self.var_choice = tk.StringVar(value="0")
        for i, (label, _when) in enumerate(self.quick):
            ttk.Radiobutton(box, text=label, value=str(i), variable=self.var_choice, style="Modern.TRadiobutton").pack(anchor="w", pady=1)

        custom = tk.Frame(box, bg=theme["surface"])
        custom.pack(fill="x", pady=(1, 0))
        ttk.Radiobutton(custom, text="On", value="custom", variable=self.var_choice, style="Modern.TRadiobutton").pack(side="left")
        self.var_date = tk.StringVar(value=self.dates[1][0])
        self.date_combo = ttk.Combobox(custom, textvariable=self.var_date, values=[d[0] for d in self.dates], state="readonly", width=13, font=(ui_font, 9))
        self.date_combo.pack(side="left", padx=(s(4), s(6)))
        tk.Label(custom, text="at", bg=theme["surface"], fg=theme["text_secondary"], font=(ui_font, 9)).pack(side="left")
        self.var_time = tk.StringVar(value=f"{schedule.GOOD_HOUR:02d}:00")
        self.time_entry = ttk.Entry(custom, textvariable=self.var_time, width=7, font=(ui_font, 9))
        self.time_entry.pack(side="left", padx=(s(6), 0), ipady=1)
        for widget in (self.date_combo, self.time_entry):
            widget.bind("<FocusIn>", lambda _e: self.var_choice.set("custom"), add="+")
        self.date_combo.bind("<<ComboboxSelected>>", lambda _e: self.var_choice.set("custom"), add="+")

        tk.Frame(box, bg=theme["border"], height=1).pack(fill="x", pady=s(10))
        spread_row = tk.Frame(box, bg=theme["surface"])
        spread_row.pack(fill="x")
        self.var_spread = tk.BooleanVar(value=initial_spread_until is not None and count > 1)
        self.chk_spread = ttk.Checkbutton(spread_row, text="Spread them out, finishing by", variable=self.var_spread, style="Modern.TCheckbutton")
        self.chk_spread.pack(side="left")
        self.var_spread_until = tk.StringVar(value=f"{schedule.SPREAD_END_HOUR:02d}:00")
        self.spread_entry = ttk.Entry(spread_row, textvariable=self.var_spread_until, width=7, font=(ui_font, 9))
        self.spread_entry.pack(side="left", padx=(s(6), 0), ipady=1)
        self.spread_entry.bind("<FocusIn>", lambda _e: self.var_spread.set(True), add="+")
        if count < 2:
            self.chk_spread.state(["disabled"])
            self.spread_entry.state(["disabled"])
        tk.Label(
            box,
            text="One at a time at uneven intervals, which looks less like a mass mailing. "
            "Each email is still checked just before it goes.",
            bg=theme["surface"],
            fg=theme["text_muted"],
            font=(ui_font, 8),
            anchor="w",
            justify="left",
            wraplength=s(400),
        ).pack(fill="x", pady=(2, 0))

        self.when_lbl = tk.Label(box, text="", bg=theme["surface"], fg=theme["text"], font=(ui_font, 9, "bold"), anchor="w", justify="left", wraplength=s(400))
        self.when_lbl.pack(fill="x", pady=(s(12), 0))
        self.note_lbl = tk.Label(box, text="", bg=theme["surface"], fg=theme["warn"], font=(ui_font, 8), anchor="w", justify="left", wraplength=s(400))
        self.note_lbl.pack(fill="x")
        tk.Label(
            box,
            text="OutReach must be open, and your computer awake, at that time. If it's closed, "
            "OutReach asks what to do the next time you open it.",
            bg=theme["surface"],
            fg=theme["text_muted"],
            font=(ui_font, 8),
            anchor="w",
            justify="left",
            wraplength=s(400),
        ).pack(fill="x", pady=(s(6), s(12)))

        btns = tk.Frame(box, bg=theme["surface"])
        btns.pack(fill="x")
        self.btn_ok = FlatButton(btns, "Continue → Review", self._ok, theme, variant="primary", font_spec=(ui_font, 9, "bold"), padx=s(14), pady=s(5))
        self.btn_ok.pack(side="right")
        FlatButton(btns, "Cancel", self.destroy, theme, variant="secondary", font_spec=(ui_font, 9), padx=s(12), pady=s(5)).pack(side="right", padx=(0, s(8)))

        if initial_start is not None:
            self._preset(initial_start, initial_spread_until)
        for var in (self.var_choice, self.var_date, self.var_time, self.var_spread, self.var_spread_until):
            var.trace_add("write", lambda *_: self._refresh())
        self._refresh()
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Return>", lambda _e: self._ok())
        center_dialog(self, parent)

    def _preset(self, start: dt.datetime, spread_until: dt.datetime | None) -> None:
        for i, (_label, when) in enumerate(self.quick):
            if when == start:
                self.var_choice.set(str(i))
                break
        else:
            day_labels = {d: label for label, d in self.dates}
            if start.date() in day_labels:
                self.var_choice.set("custom")
                self.var_date.set(day_labels[start.date()])
                self.var_time.set(start.strftime("%H:%M"))
        if spread_until is not None and self.count > 1:
            self.var_spread.set(True)
            self.var_spread_until.set(spread_until.strftime("%H:%M"))

    def _selection(self) -> tuple[dt.datetime, dt.datetime | None]:
        """The chosen (start, spread_until). ValueError with a message the user can act on."""
        choice = self.var_choice.get()
        if choice == "custom":
            day = dict((label, d) for label, d in self.dates)[self.var_date.get()]
            start = dt.datetime.combine(day, schedule.parse_clock(self.var_time.get()))
        else:
            start = self.quick[int(choice)][1]
        schedule.check_start(start, self.now)
        if not (self.var_spread.get() and self.count > 1):
            return start, None
        until = dt.datetime.combine(start.date(), schedule.parse_clock(self.var_spread_until.get()))
        if until <= start:
            raise ValueError(f"Finish time must be after the start ({start:%H:%M}).")
        schedule.spread_times(start, until, self.count, min_gap_seconds=self.min_gap)  # raises if they don't fit
        return start, until

    def _refresh(self) -> None:
        try:
            start, until = self._selection()
        except (ValueError, KeyError) as exc:
            self.when_lbl.configure(text=str(exc) if isinstance(exc, ValueError) else "Pick a date.", fg=self.theme["danger"])
            self.note_lbl.configure(text="")
            self.btn_ok.set_enabled(False)
            return
        when = schedule.describe(start, self.now)
        if until is None:
            text = f"Sends {'it' if self.count == 1 else 'all ' + str(self.count)} {when}."
        else:
            text = f"Sends {self.count} emails one by one, {when} until about {until:%H:%M}."
        self.when_lbl.configure(text=text[0].upper() + text[1:], fg=self.theme["text"])
        off = start.weekday() >= 5 or not (core.WORK_DAY_START_HOUR <= start.hour < core.WORK_DAY_END_HOUR)
        self.note_lbl.configure(text="That's outside working hours, when emails are more likely to be skimmed past." if off else "")
        self.btn_ok.set_enabled(True)

    def _ok(self) -> None:
        try:
            self.result = self._selection()
        except (ValueError, KeyError):
            self._refresh()
            return
        self.destroy()


class BulkImportDialog(tk.Toplevel):
    """Bulk-paste rows (from Sheets/Excel/CSV) or merge a CSV or Excel file, skipping duplicates."""

    def __init__(
        self,
        parent: tk.Misc,
        ui_font: str,
        mono_font: str,
        theme: dict,
        scale: float,
        existing_emails: set[str],
        initial_dir: Path,
        existing_people: set[tuple[str, str]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.theme = theme
        self.existing_emails = {e.lower() for e in existing_emails if e}
        # (name, company) pairs, used to spot repeats among contacts with no email yet.
        self.existing_people = set(existing_people or ())
        self.initial_dir = initial_dir
        self.result: list[dict[str, str]] | None = None
        self._pending_new: list[dict[str, str]] = []
        self._file_records: list[dict[str, str]] = []
        self._file_invalid = 0
        self._mode = "paste"

        s = lambda px: max(1, int(round(px * scale)))
        self.title("Import / Bulk Paste Recruiters")
        self.geometry(f"{s(720)}x{s(520)}")
        self.configure(bg=theme["surface"])
        self.transient(parent)
        self.grab_set()
        apply_windows_titlebar_style(self, theme)

        box = tk.Frame(self, bg=theme["surface"], padx=s(22), pady=s(18))
        box.pack(fill="both", expand=True)

        tk.Label(box, text="Import or Paste Recruiters", bg=theme["surface"], fg=theme["text"], font=(ui_font, 13, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            box,
            text="People already in your list (or repeated inside the import) are skipped. LinkedIn's Connections.csv export works too.",
            bg=theme["surface"],
            fg=theme["text_muted"],
            font=(ui_font, 8),
            anchor="w",
        ).pack(fill="x", pady=(2, s(12)))

        # Mode switch buttons
        tab_bar = tk.Frame(box, bg=theme["surface"])
        tab_bar.pack(fill="x", pady=(0, s(10)))
        self.btn_tab_paste = FlatButton(tab_bar, "Paste Rows (Sheets / Excel / CSV)", lambda: self._set_mode("paste"), theme, variant="primary", font_spec=(ui_font, 8, "bold"), padx=s(12), pady=s(5))
        self.btn_tab_paste.pack(side="left")
        self.btn_tab_csv = FlatButton(tab_bar, "Merge CSV / Excel File…", lambda: self._set_mode("csv"), theme, variant="secondary", font_spec=(ui_font, 8, "bold"), padx=s(12), pady=s(5))
        self.btn_tab_csv.pack(side="left", padx=(s(8), 0))

        # Paste pane
        self.paste_pane = tk.Frame(box, bg=theme["surface"])
        tk.Label(
            self.paste_pane,
            text="Order (header optional):  name, email, company, role, linkedin, notes   (tabs or commas both work)",
            bg=theme["surface"],
            fg=theme["text_secondary"],
            font=(ui_font, 8),
            anchor="w",
        ).pack(fill="x", pady=(0, s(4)))
        tb = tk.Frame(self.paste_pane, bg=theme["border_strong"], padx=1, pady=1)
        tb.pack(fill="both", expand=True)
        self.paste_text = tk.Text(
            tb,
            width=1,
            height=10,
            bg=theme["input_bg"],
            fg=theme["text"],
            insertbackground=theme["text"],
            font=(mono_font, 9),
            relief="flat",
            wrap="none",
            padx=s(10),
            pady=s(8),
        )
        sb = ttk.Scrollbar(tb, orient="vertical", command=self.paste_text.yview)
        self.paste_text.configure(yscrollcommand=sb.set)
        self.paste_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.paste_text.bind("<KeyRelease>", lambda _e: self._recompute())
        self.paste_text.bind("<<Paste>>", lambda _e: self.after(20, self._recompute))

        # CSV pane
        self.csv_pane = tk.Frame(box, bg=theme["surface"])
        pick_row = tk.Frame(self.csv_pane, bg=theme["surface_alt"], padx=s(12), pady=s(12), highlightbackground=theme["border"], highlightthickness=1)
        pick_row.pack(fill="x", pady=(0, s(8)))
        self.csv_file_lbl = tk.Label(pick_row, text="No file selected yet.", bg=theme["surface_alt"], fg=theme["text_muted"], font=(ui_font, 9), anchor="w")
        self.csv_file_lbl.pack(side="left", fill="x", expand=True)
        FlatButton(pick_row, "Browse…", self._browse_csv, theme, variant="secondary", font_spec=(ui_font, 8, "bold"), padx=s(10), pady=s(4)).pack(side="right")

        pb = tk.Frame(self.csv_pane, bg=theme["border"], padx=1, pady=1)
        pb.pack(fill="both", expand=True)
        self.csv_preview = tk.Text(pb, width=1, height=9, bg=theme["surface_alt"], fg=theme["text"], font=(mono_font, 8), relief="flat", padx=s(10), pady=s(8), state="disabled")
        csb = ttk.Scrollbar(pb, orient="vertical", command=self.csv_preview.yview)
        self.csv_preview.configure(yscrollcommand=csb.set)
        self.csv_preview.pack(side="left", fill="both", expand=True)
        csb.pack(side="right", fill="y")

        self.paste_pane.pack(fill="both", expand=True)

        # Summary + buttons
        self.summary_lbl = tk.Label(
            box,
            text="Paste rows above or choose a CSV or Excel file to preview.",
            bg=theme["surface_alt"],
            fg=theme["text_secondary"],
            font=(ui_font, 9, "bold"),
            anchor="w",
            padx=s(10),
            pady=s(7),
            highlightbackground=theme["border"],
            highlightthickness=1,
        )
        self.summary_lbl.pack(fill="x", pady=(s(10), s(12)))

        btns = tk.Frame(box, bg=theme["surface"])
        btns.pack(fill="x")
        self.btn_import = FlatButton(btns, "Add 0 Recruiters", self._confirm, theme, variant="primary", font_spec=(ui_font, 9, "bold"), padx=s(16), pady=s(6))
        self.btn_import.pack(side="right")
        self.btn_import.set_enabled(False)
        FlatButton(btns, "Cancel", self.destroy, theme, variant="secondary", font_spec=(ui_font, 9), padx=s(12), pady=s(6)).pack(side="right", padx=(0, s(8)))

        self.bind("<Escape>", lambda _e: self.destroy())
        center_dialog(self, parent)
        self.paste_text.focus_set()

    def _set_mode(self, mode: str) -> None:
        self._mode = mode
        if mode == "paste":
            self.csv_pane.pack_forget()
            self.paste_pane.pack(fill="both", expand=True, before=self.summary_lbl)
            self.btn_tab_paste._palette = FlatButton._get_palette(self.theme, "primary")
            self.btn_tab_csv._palette = FlatButton._get_palette(self.theme, "secondary")
        else:
            self.paste_pane.pack_forget()
            self.csv_pane.pack(fill="both", expand=True, before=self.summary_lbl)
            self.btn_tab_paste._palette = FlatButton._get_palette(self.theme, "secondary")
            self.btn_tab_csv._palette = FlatButton._get_palette(self.theme, "primary")
        self.btn_tab_paste.set_enabled(True)
        self.btn_tab_csv.set_enabled(True)
        if mode == "csv" and not self._file_records and self.csv_file_lbl.cget("text").startswith("No file"):
            self._browse_csv()
        self._recompute()

    def _browse_csv(self) -> None:
        chosen = filedialog.askopenfilename(
            parent=self,
            title="Select a CSV or Excel File to Merge",
            initialdir=str(self.initial_dir),
            filetypes=[("Contacts (CSV or Excel)", "*.csv *.xlsx *.xlsm"), ("CSV files", "*.csv"), ("Excel workbooks", "*.xlsx *.xlsm"), ("All files", "*.*")],
        )
        if not chosen:
            return
        p = Path(chosen)
        try:
            recs, inv = parse_merge_csv(p)
        except Exception as exc:
            messagebox.showerror("Could Not Read File", str(exc), parent=self)
            return
        self._file_records = recs
        self._file_invalid = inv
        self.csv_file_lbl.configure(text=str(p), fg=self.theme["text"])
        self._recompute()

    def _recompute(self) -> None:
        if self._mode == "paste":
            recs, invalid = parse_bulk_rows(self.paste_text.get("1.0", "end-1c"))
        else:
            recs, invalid = self._file_records, self._file_invalid

        new_items, dups, no_email = filter_new_contacts(recs, self.existing_emails, self.existing_people)

        self._pending_new = new_items
        if self._mode == "csv":
            self.csv_preview.configure(state="normal")
            self.csv_preview.delete("1.0", "end")
            for i, r in enumerate(new_items[:100], start=1):
                role_part = f" ({r['role']})" if r["role"] else ""
                email_part = f"<{r['email']}>" if r["email"] else "(no email yet)"
                self.csv_preview.insert("end", f"{i:>3}. {r['name']} {email_part} — {r['company']}{role_part}\n")
            if len(new_items) > 100:
                self.csv_preview.insert("end", f"\n... and {len(new_items) - 100} more new row(s).\n")
            elif not new_items and (dups or invalid):
                self.csv_preview.insert("end", "No new unique valid rows found in this file.\n")
            self.csv_preview.configure(state="disabled")

        if not recs and not invalid:
            self.summary_lbl.configure(text="Paste rows above or choose a CSV file to preview.", fg=self.theme["text_muted"])
        else:
            color = self.theme["success"] if new_items else self.theme["warn"]
            no_email_part = f" ({no_email} without email)" if no_email else ""
            self.summary_lbl.configure(
                text=f"{len(new_items)} new to add{no_email_part}  ·  {dups} duplicate(s) skipped  ·  {invalid} incomplete/invalid skipped",
                fg=color,
            )

        noun = "Recruiter" if len(new_items) == 1 else "Recruiters"
        self.btn_import.set_text(f"Add {len(new_items)} {noun}")
        self.btn_import.set_enabled(bool(new_items))

    def _confirm(self) -> None:
        if self._pending_new:
            self.result = list(self._pending_new)
        self.destroy()


class ConfirmSendDialog(tk.Toplevel):
    """Split confirmation dialog with per-recipient email preview & two-step 'Are you sure?'."""

    def __init__(
        self,
        parent: tk.Misc,
        ui_font: str,
        theme: dict,
        scale: float,
        *,
        sender_display: str,
        template_label: str,
        attachment_text: str,
        delay_text: str,
        sent_today: int,
        daily_limit: int,
        rendered_items: list[tuple[core.RecruiterRow, str, str]],
        reroll_fn=None,
        followup_emails: set[str] | None = None,
        item_templates: list[str] | None = None,
        item_attachments: list[str] | None = None,
        safety_warnings: list[str] | None = None,
        schedule_text: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.theme = theme
        self.schedule_text = schedule_text
        self.reroll_fn = reroll_fn
        self.rendered_items = list(rendered_items)
        self.followup_emails = followup_emails or set()
        self.item_templates = list(item_templates) if item_templates else None
        self.item_attachments = list(item_attachments) if item_attachments else None
        self.safety_warnings = list(safety_warnings) if safety_warnings else []
        self.confirmed = False
        self._armed = False
        self._selected_idx = 0

        s = lambda px: max(1, int(round(px * scale)))
        self.title("Review & Confirm Scheduled Send" if schedule_text else "Review & Confirm Live Send")
        self.geometry(f"{s(900)}x{s(590)}")
        self.minsize(s(740), s(480))
        self.configure(bg=theme["surface"])
        self.transient(parent)
        self.grab_set()
        apply_windows_titlebar_style(self, theme)

        count = len(self.rendered_items)
        box = tk.Frame(self, bg=theme["surface"], padx=s(20), pady=s(16))
        box.pack(fill="both", expand=True)

        tk.Label(box, text=f"Review {count} live email(s) before sending", bg=theme["surface"], fg=theme["text"], font=(ui_font, 14, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            box,
            text="Click any recipient on the left to inspect the exact message that will be sent. You can pause or stop anytime.",
            bg=theme["surface"],
            fg=theme["text_muted"],
            font=(ui_font, 8),
            anchor="w",
        ).pack(fill="x", pady=(2, s(10)))

        # Compact metadata strip
        meta = tk.Frame(box, bg=theme["surface_alt"], padx=s(12), pady=s(8), highlightbackground=theme["border"], highlightthickness=1)
        meta.pack(fill="x", pady=(0, s(10)))
        summary_line = (
            f"From: {sender_display}   ·   Template: {template_label}   ·   "
            f"Attach: {attachment_text}   ·   Delay: {delay_text}   ·   "
            f"Today after: {sent_today + count} / {daily_limit}"
        )
        tk.Label(meta, text=summary_line, bg=theme["surface_alt"], fg=theme["text_secondary"], font=(ui_font, 8, "bold"), anchor="w", justify="left", wraplength=s(830)).pack(fill="x")

        if self.safety_warnings:
            warn_box = tk.Frame(
                box,
                bg=theme["warn_bg"],
                padx=s(12),
                pady=s(7),
                highlightbackground=theme["warn_border"],
                highlightthickness=1,
            )
            warn_box.pack(fill="x", pady=(0, s(8)))
            shown = self.safety_warnings[:4]
            extra = len(self.safety_warnings) - len(shown)
            body_txt = "\n".join(f"• {w}" for w in shown)
            if extra > 0:
                body_txt += f"\n• …and {extra} more warning(s) — check highlighted recipients below."
            tk.Label(
                warn_box,
                text="⚠ Pre-send safety check — double-check before continuing:",
                bg=theme["warn_bg"],
                fg=theme["warn"],
                font=(ui_font, 8, "bold"),
                anchor="w",
            ).pack(fill="x")
            tk.Label(
                warn_box,
                text=body_txt,
                bg=theme["warn_bg"],
                fg=theme["text"],
                font=(ui_font, 8),
                anchor="w",
                justify="left",
                wraplength=s(825),
            ).pack(fill="x", pady=(1, 0))

        # Split pane: left = recipient list, right = exact rendered email preview
        split = tk.Frame(box, bg=theme["surface"])
        split.pack(fill="both", expand=True, pady=(0, s(12)))
        split.columnconfigure(0, weight=2, uniform="cf")
        split.columnconfigure(1, weight=3, uniform="cf")
        split.rowconfigure(0, weight=1)

        left_wrap = tk.Frame(split, bg=theme["border"], padx=1, pady=1)
        left_wrap.grid(row=0, column=0, sticky="nsew", padx=(0, s(8)))
        tk.Label(left_wrap, text=f"  Recipients ({count})", bg=theme["surface_alt"], fg=theme["text_secondary"], font=(ui_font, 8, "bold"), anchor="w", pady=s(5)).pack(fill="x")
        tk.Frame(left_wrap, bg=theme["border"], height=1).pack(fill="x")
        lb_frame = tk.Frame(left_wrap, bg=theme["input_bg"])
        lb_frame.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(
            lb_frame,
            bg=theme["input_bg"],
            fg=theme["text"],
            selectbackground=theme["primary"],
            selectforeground="#FFFFFF",
            font=(ui_font, 9),
            relief="flat",
            bd=0,
            highlightthickness=0,
            activestyle="none",
            exportselection=False,
        )
        lb_sb = ttk.Scrollbar(lb_frame, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=lb_sb.set)
        self.listbox.pack(side="left", fill="both", expand=True, padx=(s(4), 0), pady=s(2))
        lb_sb.pack(side="right", fill="y")

        for i, (rec, _subj, _body) in enumerate(self.rendered_items, start=1):
            badge = " [FUP]" if rec.email.lower() in self.followup_emails else ""
            if self.item_templates and i - 1 < len(self.item_templates):
                tname = self.item_templates[i - 1]
                lower_t = tname.lower()
                short_t = "Fdr" if "founder" in lower_t else "Nudge" if "nudge" in lower_t else tname.split(" ")[0][:8]
                badge = f" [{short_t}]{badge}"
            warn_mark = " ⚠" if (core.check_email_typo(rec.email) or core.find_unfilled_placeholders(_subj, _body)) else ""
            self.listbox.insert("end", f" {i:>2}. {rec.name} — {rec.company}{badge}{warn_mark}")
        self.listbox.bind("<<ListboxSelect>>", self._on_select)

        right_wrap = tk.Frame(split, bg=theme["border"], padx=1, pady=1)
        right_wrap.grid(row=0, column=1, sticky="nsew")
        pv_hdr = tk.Frame(right_wrap, bg=theme["surface_alt"], padx=s(10), pady=s(5))
        pv_hdr.pack(fill="x")
        tk.Label(pv_hdr, text="Exact Email Preview (locked for send)", bg=theme["surface_alt"], fg=theme["text_secondary"], font=(ui_font, 8, "bold")).pack(side="left")
        if self.reroll_fn is not None:
            FlatButton(pv_hdr, "Re-roll wording", self._reroll_current, theme, variant="secondary", font_spec=(ui_font, 7, "bold"), padx=s(6), pady=1).pack(side="right")
        tk.Frame(right_wrap, bg=theme["border"], height=1).pack(fill="x")

        pv_meta = tk.Frame(right_wrap, bg=theme["surface_alt"], padx=s(10), pady=s(7))
        pv_meta.pack(fill="x")
        self.lbl_to = tk.Label(pv_meta, text="", bg=theme["surface_alt"], fg=theme["text"], font=(ui_font, 8), anchor="w", justify="left", wraplength=s(450))
        self.lbl_to.pack(fill="x")
        self.lbl_subj = tk.Label(pv_meta, text="", bg=theme["surface_alt"], fg=theme["text"], font=(ui_font, 9, "bold"), anchor="w", justify="left", wraplength=s(450))
        self.lbl_subj.pack(fill="x", pady=(2, 0))
        self.lbl_att_item = tk.Label(pv_meta, text="", bg=theme["surface_alt"], fg=theme["text_muted"], font=(ui_font, 7), anchor="w", justify="left", wraplength=s(450))
        if self.item_attachments is not None:
            self.lbl_att_item.pack(fill="x", pady=(2, 0))
        self.lbl_item_warn = tk.Label(pv_meta, text="", bg=theme["surface_alt"], fg=theme["warn"], font=(ui_font, 7, "bold"), anchor="w", justify="left", wraplength=s(450))
        tk.Frame(right_wrap, bg=theme["border"], height=1).pack(fill="x")

        pv_body_frame = tk.Frame(right_wrap, bg=theme["input_bg"])
        pv_body_frame.pack(fill="both", expand=True)
        self.body_preview = tk.Text(
            pv_body_frame,
            width=1,
            height=8,
            bg=theme["input_bg"],
            fg=theme["text"],
            font=(ui_font, 9),
            relief="flat",
            wrap="word",
            padx=s(12),
            pady=s(10),
            state="disabled",
            spacing1=2,
            spacing3=2,
        )
        pv_sb = ttk.Scrollbar(pv_body_frame, orient="vertical", command=self.body_preview.yview)
        self.body_preview.configure(yscrollcommand=pv_sb.set)
        self.body_preview.pack(side="left", fill="both", expand=True)
        pv_sb.pack(side="right", fill="y")

        # Step 1 footer buttons
        self.stage1_bar = tk.Frame(box, bg=theme["surface"])
        self.stage1_bar.pack(fill="x")
        go_text = f"Continue → Schedule {count} Email(s)" if schedule_text else f"Continue → Send {count} Email(s)"
        FlatButton(self.stage1_bar, go_text, self._arm_confirm, theme, variant="primary", font_spec=(ui_font, 9, "bold"), padx=s(16), pady=s(6)).pack(side="right")
        FlatButton(self.stage1_bar, "Cancel", self.destroy, theme, variant="secondary", font_spec=(ui_font, 9), padx=s(12), pady=s(6)).pack(side="right", padx=(0, s(8)))

        # Step 2 explicit "Are you sure?" confirmation bar (hidden until Continue clicked)
        self.stage2_bar = tk.Frame(box, bg=theme["warn_bg"], padx=s(12), pady=s(9), highlightbackground=theme["warn_border"], highlightthickness=1)
        tk.Label(
            self.stage2_bar,
            text=(
                f"Are you sure? This will send {count} real email(s) {schedule_text}, if OutReach is open then."
                if schedule_text
                else f"Are you sure? This will permanently send {count} real email(s) and cannot be undone."
            ),
            wraplength=s(520),
            justify="left",
            bg=theme["warn_bg"],
            fg=theme["warn"],
            font=(ui_font, 9, "bold"),
            anchor="w",
        ).pack(side="left", fill="x", expand=True)
        FlatButton(self.stage2_bar, "Yes — Schedule" if schedule_text else "Yes, I'm Sure — Send Now", self._confirm, theme, variant="primary", font_spec=(ui_font, 9, "bold"), padx=s(14), pady=s(6)).pack(side="right", padx=(s(8), 0))
        FlatButton(self.stage2_bar, "← Go Back", self._disarm_confirm, theme, variant="secondary", font_spec=(ui_font, 9), padx=s(10), pady=s(6)).pack(side="right")

        if self.rendered_items:
            self.listbox.selection_set(0)
            self._show_item(0)

        self.bind("<Escape>", self._on_escape)
        center_dialog(self, parent)

    def _on_select(self, _event=None) -> None:
        sel = self.listbox.curselection()
        if sel:
            self._show_item(int(sel[0]))

    def _show_item(self, idx: int) -> None:
        if idx < 0 or idx >= len(self.rendered_items):
            return
        self._selected_idx = idx
        rec, subj, body = self.rendered_items[idx]
        fup = "   [FOLLOW-UP RESEND]" if rec.email.lower() in self.followup_emails else ""
        tpl_part = (
            f"   ·   Template: {self.item_templates[idx]}"
            if self.item_templates and idx < len(self.item_templates)
            else ""
        )
        title_part = f" ({rec.title})" if rec.title else ""
        self.lbl_to.configure(text=f"To: {rec.name}{title_part} <{rec.email}>{tpl_part}{fup}")
        self.lbl_subj.configure(text=f"Subject: {subj}")
        if self.item_attachments is not None and idx < len(self.item_attachments):
            self.lbl_att_item.configure(text=f"Attach: {self.item_attachments[idx]}")
        per_warns: list[str] = []
        tw = core.check_email_typo(rec.email)
        if tw:
            per_warns.append(tw)
        ph = core.find_unfilled_placeholders(subj, body)
        if ph:
            per_warns.append(f"Unfilled placeholder: {', '.join(ph[:3])}")
        if self.item_attachments is not None and idx < len(self.item_attachments) and self.item_attachments[idx].startswith("None") and core.mentions_attachment(subj, body):
            per_warns.append("Mentions attachment, but no PDF is attached")
        if per_warns:
            self.lbl_item_warn.configure(text="⚠ " + "  ·  ".join(per_warns))
            if not self.lbl_item_warn.winfo_manager():
                self.lbl_item_warn.pack(fill="x", pady=(2, 0))
        elif self.lbl_item_warn.winfo_manager():
            self.lbl_item_warn.pack_forget()
        self.body_preview.configure(state="normal")
        self.body_preview.delete("1.0", "end")
        self.body_preview.insert("1.0", body.rstrip("\n"))
        self.body_preview.configure(state="disabled")

    def _reroll_current(self) -> None:
        if self.reroll_fn is None or not self.rendered_items:
            return
        rec, _, _ = self.rendered_items[self._selected_idx]
        new_subj, new_body = self.reroll_fn(rec)
        self.rendered_items[self._selected_idx] = (rec, new_subj, new_body)
        self._show_item(self._selected_idx)

    def _arm_confirm(self) -> None:
        self._armed = True
        self.stage1_bar.pack_forget()
        self.stage2_bar.pack(fill="x")

    def _disarm_confirm(self) -> None:
        self._armed = False
        self.stage2_bar.pack_forget()
        self.stage1_bar.pack(fill="x")

    def _on_escape(self, _event=None) -> None:
        if self._armed:
            self._disarm_confirm()
        else:
            self.destroy()

    def _confirm(self) -> None:
        self.confirmed = True
        self.destroy()


class SentHistoryDialog(tk.Toplevel):
    """Simple viewer for append-only sent_log.csv records."""

    def __init__(self, parent: tk.Misc, ui_font: str, theme: dict, log_path: Path, scale: float = 1.0) -> None:
        super().__init__(parent)
        s = lambda px: max(1, int(round(px * scale)))
        self.title("Sent History (sent_log.csv)")
        self.geometry(f"{s(840)}x{s(460)}")
        self.configure(bg=theme["bg"])
        self.transient(parent)
        apply_windows_titlebar_style(self, theme)

        top = tk.Frame(self, bg=theme["surface"], padx=s(20), pady=s(14))
        top.pack(fill="x")
        tk.Frame(self, bg=theme["border"], height=1).pack(fill="x")
        tk.Label(top, text="Sent History", bg=theme["surface"], fg=theme["text"], font=(ui_font, 13, "bold")).pack(side="left")
        tk.Label(top, text=str(log_path), bg=theme["surface"], fg=theme["text_muted"], font=(ui_font, 8)).pack(side="left", padx=(s(12), 0))
        FlatButton(top, "Close", self.destroy, theme, variant="secondary", font_spec=(ui_font, 9), padx=s(12), pady=s(4)).pack(side="right")

        wrap = tk.Frame(self, bg=theme["bg"], padx=s(16), pady=s(14))
        wrap.pack(fill="both", expand=True)

        card = Card(wrap, theme, padx=0, pady=0)
        card.pack(fill="both", expand=True)

        cols = ("timestamp", "name", "email", "company", "status", "error")
        tree = ttk.Treeview(card.body, columns=cols, show="headings", style="Modern.Treeview")
        for col, title, width in (
            ("timestamp", "Timestamp", s(145)),
            ("name", "Name", s(105)),
            ("email", "Email", s(195)),
            ("company", "Company", s(125)),
            ("status", "Status", s(72)),
            ("error", "Details", s(150)),
        ):
            tree.heading(col, text=title, anchor="w")
            tree.column(col, width=width, anchor="w")

        tree.tag_configure("sent", foreground=theme["sent_row_fg"])
        tree.tag_configure("failed", foreground=theme["danger"])

        sb = ttk.Scrollbar(card.body, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        count = 0
        if log_path.is_file():
            with log_path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            for row in reversed(rows):
                status = (row.get("status") or "").strip().lower()
                tag = status if status in ("sent", "failed") else ""
                tree.insert(
                    "",
                    "end",
                    values=(
                        row.get("timestamp", ""),
                        row.get("name", ""),
                        row.get("email", ""),
                        row.get("company", ""),
                        "✓ SENT" if status == "sent" else status.upper(),
                        row.get("error", ""),
                    ),
                    tags=(tag,) if tag else (),
                )
                count += 1

        if count == 0:
            tk.Label(wrap, text="No emails have been logged yet.", bg=theme["bg"], fg=theme["text_muted"], font=(ui_font, 9)).pack(pady=(s(8), 0))


class OutlookSetupGuideDialog(tk.Toplevel):
    """Plain-English 4-step walkthrough for registering a free Microsoft Entra App Client ID."""

    def __init__(self, parent: tk.Misc, ui_font: str, theme: dict, scale: float = 1.0) -> None:
        super().__init__(parent)
        s = lambda px: max(1, int(round(px * scale)))
        self.title("Outlook / Microsoft 365 Setup Guide")
        self.configure(bg=theme["bg"])
        self.transient(parent)
        self.grab_set()
        self.geometry(f"{s(620)}x{s(470)}")
        self.minsize(s(500), s(380))
        apply_windows_titlebar_style(self, theme)

        wrap = tk.Frame(self, bg=theme["bg"], padx=s(20), pady=s(16))
        wrap.pack(fill="both", expand=True)

        tk.Label(
            wrap,
            text="How to Connect Outlook / Hotmail / Microsoft 365",
            bg=theme["bg"],
            fg=theme["text"],
            font=(ui_font, 13, "bold"),
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            wrap,
            text="Free one-time Microsoft Entra public-client App ID — no client secret required.",
            bg=theme["bg"],
            fg=theme["text_muted"],
            font=(ui_font, 8),
            anchor="w",
        ).pack(fill="x", pady=(2, s(10)))

        box = tk.Frame(wrap, bg=theme["border_strong"], padx=1, pady=1)
        box.pack(fill="both", expand=True, pady=(0, s(12)))
        txt = tk.Text(
            box,
            width=1,
            height=12,
            bg=theme["surface"],
            fg=theme["text"],
            font=(ui_font, 9),
            relief="flat",
            wrap="word",
            padx=s(14),
            pady=s(12),
            spacing1=1,
            spacing3=2,
        )
        sb = ttk.Scrollbar(box, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        txt.insert("1.0", core.OUTLOOK_SETUP_GUIDE_TEXT.strip())
        txt.configure(state="disabled")

        foot = tk.Frame(wrap, bg=theme["bg"])
        foot.pack(fill="x")
        entra_url = core.get_provider_spec("outlook").help_url
        FlatButton(
            foot,
            "Open Entra App Registrations ↗",
            lambda: webbrowser.open(entra_url),
            theme,
            variant="primary",
            font_spec=(ui_font, 9, "bold"),
            padx=s(12),
            pady=s(6),
        ).pack(side="left")
        FlatButton(
            foot,
            "Close",
            self.destroy,
            theme,
            variant="secondary",
            font_spec=(ui_font, 9),
            padx=s(14),
            pady=s(6),
        ).pack(side="right")
        self.bind("<Escape>", lambda _e: self.destroy())
