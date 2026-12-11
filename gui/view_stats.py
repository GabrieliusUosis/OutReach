"""Builds the Stats screen: emails per week, reply rate, and replies by company and template."""

from __future__ import annotations

import datetime as dt
import tkinter as tk
from tkinter import ttk

from gui.widgets import Card, FlatButton
from stats import NOT_RECORDED, STAGE_ORDER, GroupStat, OutreachStats, compute_stats, load_log_rows

_TABLE_ROWS = 50


def _pct(rate: float | None) -> str:
    return "—" if rate is None else f"{rate * 100:.0f}%"


def _day(d: dt.date) -> str:
    return f"{d.day} {d:%b}"


class StatsViewMixin:
    """Builds the Stats screen. Mixed into OutreachApp (see app.py)."""

    def _build_stats_view(self) -> None:
        t = self.theme
        view = tk.Frame(self.content, bg=t["bg"])
        self.views["stats"] = view
        self._stats: OutreachStats | None = None

        top = tk.Frame(view, bg=t["bg"])
        top.pack(fill="x", pady=(0, self._s(12)))
        left = tk.Frame(top, bg=t["bg"])
        left.pack(side="left")
        tk.Label(left, text="Stats", bg=t["bg"], fg=t["text"], font=(self.ui_font, 16, "bold"), anchor="w").pack(anchor="w")
        tk.Label(
            left,
            text="Worked out on this computer from your contacts and sent log. Nothing is uploaded.",
            bg=t["bg"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
            anchor="w",
        ).pack(anchor="w")
        FlatButton(top, "Refresh", self.refresh_stats, t, variant="secondary", font_spec=(self.ui_font, 9), padx=self._s(12), pady=self._s(6)).pack(
            side="right", pady=self._s(4)
        )

        metrics = tk.Frame(view, bg=t["bg"])
        metrics.pack(fill="x", pady=(0, self._s(12)))
        for i in range(4):
            metrics.columnconfigure(i, weight=1, uniform="stats")
        self.stat_emailed = self._make_metric_card(metrics, 0, "PEOPLE EMAILED", "0", "")
        self.stat_rate = self._make_metric_card(metrics, 1, "REPLY RATE", "—", "")
        self.stat_interviews = self._make_metric_card(metrics, 2, "INTERVIEWS", "0", "")
        self.stat_week = self._make_metric_card(metrics, 3, "SENT THIS WEEK", "0", "")

        chart_card = Card(view, t, padx=self._s(16), pady=self._s(12))
        chart_card.pack(fill="x", pady=(0, self._s(8)))
        head = tk.Frame(chart_card.body, bg=t["surface"])
        head.pack(fill="x")
        tk.Label(head, text="Emails sent per week", bg=t["surface"], fg=t["text"], font=(self.ui_font, 10, "bold"), anchor="w").pack(side="left")
        self.stats_chart_caption = tk.Label(head, text="", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="e")
        self.stats_chart_caption.pack(side="right")
        self.stats_chart = tk.Canvas(chart_card.body, height=self._s(150), bg=t["surface"], highlightthickness=0, bd=0)
        self.stats_chart.pack(fill="x", pady=(self._s(8), 0))
        self.stats_chart.bind("<Configure>", lambda _e: self._draw_stats_chart())

        self.stats_stage_line = tk.Label(view, text="", bg=t["bg"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w", justify="left")
        self.stats_stage_line.pack(fill="x", pady=(0, self._s(10)))

        tables = tk.Frame(view, bg=t["bg"])
        tables.pack(fill="both", expand=True)
        tables.columnconfigure(0, weight=3, uniform="tables")
        tables.columnconfigure(1, weight=2, uniform="tables")
        tables.rowconfigure(0, weight=1)
        self.stats_company_tree, self.stats_company_note = self._stats_table(tables, 0, "Replies by company", "Company")
        self.stats_template_tree, self.stats_template_note = self._stats_table(tables, 1, "Replies by template", "Template")


    def _stats_table(self, parent: tk.Misc, col: int, title: str, first_heading: str) -> tuple[ttk.Treeview, tk.Label]:
        t = self.theme
        card = Card(parent, t, padx=self._s(14), pady=self._s(10))
        card.grid(row=0, column=col, sticky="nsew", padx=(0, self._s(10)) if col == 0 else (0, 0))
        tk.Label(card.body, text=title, bg=t["surface"], fg=t["text"], font=(self.ui_font, 10, "bold"), anchor="w").pack(fill="x")
        note = tk.Label(card.body, text="", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8), anchor="w", justify="left")
        note.pack(fill="x")
        wrap = tk.Frame(card.body, bg=t["surface"])
        wrap.pack(fill="both", expand=True, pady=(self._s(6), 0))
        cols = ("name", "emailed", "answered", "rate")
        tree = ttk.Treeview(wrap, columns=cols, show="headings", style="Modern.Treeview", height=6, selectmode="none")
        for key, heading, width, anchor in (
            ("name", first_heading, 160, "w"),
            ("emailed", "Emailed", 70, "e"),
            ("answered", "Replied", 70, "e"),
            ("rate", "Rate", 60, "e"),
        ):
            tree.heading(key, text=heading, anchor=anchor)
            tree.column(key, width=self._s(width), minwidth=self._s(50), anchor=anchor, stretch=key == "name")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        return tree, note

    def refresh_stats(self) -> None:
        try:
            log_rows = load_log_rows(self.log_path)
        except (OSError, UnicodeDecodeError):
            log_rows = []
        stats = compute_stats(self.csv_rows, self.csv_col_map, log_rows) if self.csv_col_map else OutreachStats()
        self._stats = stats

        val, sub = self.stat_emailed
        val.configure(text=str(stats.people_emailed))
        sub.configure(text=f"{stats.emails_sent} email(s), {stats.followups_sent} follow-up(s)")
        val, sub = self.stat_rate
        val.configure(text=_pct(stats.reply_rate))
        sub.configure(text=f"{stats.answered} of {stats.people_emailed} answered" if stats.people_emailed else "Nobody emailed yet")
        val, sub = self.stat_interviews
        val.configure(text=str(stats.stage_counts.get("interview", 0)))
        offers = stats.stage_counts.get("offer", 0)
        sub.configure(text=f"{offers} offer{'s' if offers != 1 else ''}")
        val, sub = self.stat_week
        this_week = stats.weeks[-1].total if stats.weeks else 0
        last_week = stats.weeks[-2].total if len(stats.weeks) > 1 else 0
        val.configure(text=str(this_week))
        sub.configure(text=f"{last_week} last week")

        self._fill_stats_table(self.stats_company_tree, stats.by_company)
        self._fill_stats_table(self.stats_template_tree, stats.by_template)
        if not stats.people_emailed:
            self.stats_template_note.configure(text="")
        elif not stats.templates_recorded:
            self.stats_template_note.configure(text="OutReach records templates from your next send onwards.")
        elif any(g.name == NOT_RECORDED for g in stats.by_template):
            self.stats_template_note.configure(text="“Not recorded” is emails sent before templates were tracked.")
        else:
            self.stats_template_note.configure(text="By the template of each person's first email.")
        self.stats_company_note.configure(
            text="Replied counts anyone who answered: Replied, Interview, Offer or Rejected." if stats.people_emailed else ""
        )

        if stats.people_emailed:
            parts = [
                f"{stage.capitalize()} {stats.stage_counts.get(stage, 0)}"
                for stage in STAGE_ORDER
                if stage != "bounced" or stats.stage_counts.get(stage, 0)  # only once something has bounced
            ]
            waiting = stats.people_emailed - sum(stats.stage_counts.get(s, 0) for s in STAGE_ORDER)
            parts.append(f"Waiting {waiting}")
            line = "Stages:  " + "   ·   ".join(parts)
            if stats.failed:
                line += f"      Failed sends: {stats.failed}"
            self.stats_stage_line.configure(text=line)
        else:
            self.stats_stage_line.configure(text="")
        self._draw_stats_chart()

    def _fill_stats_table(self, tree: ttk.Treeview, groups: list[GroupStat]) -> None:
        tree.delete(*tree.get_children())
        for g in groups[:_TABLE_ROWS]:
            tree.insert("", "end", values=(g.name, g.emailed, g.answered, _pct(g.rate)))
        if len(groups) > _TABLE_ROWS:
            tree.insert("", "end", values=(f"… and {len(groups) - _TABLE_ROWS} more", "", "", ""))

    def _draw_stats_chart(self) -> None:
        canvas = self.stats_chart
        canvas.delete("all")
        stats = self._stats
        t = self.theme
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width <= 1:  # not laid out yet
            width, height = canvas.winfo_reqwidth(), canvas.winfo_reqheight()
        if stats is None or width < 50 or not stats.weeks:
            return

        weeks = stats.weeks
        total = sum(w.total for w in weeks)
        default_caption = f"Last {len(weeks)} weeks: {total} email(s)"
        self.stats_chart_caption.configure(text=default_caption)

        label_h, top_pad = self._s(18), self._s(16)
        base_y = height - label_h
        plot_h = base_y - top_pad
        slot = width / len(weeks)
        bar_w = max(4, min(self._s(36), slot * 0.56))
        peak = max((w.total for w in weeks), default=0)
        canvas.create_line(0, base_y, width, base_y, fill=t["border"], tags=("baseline",))

        if not total:
            canvas.create_text(width / 2, base_y / 2, text="No emails sent in the last 12 weeks.", fill=t["text_muted"], font=(self.ui_font, 9))

        for i, week in enumerate(weeks):
            col = f"col{i}"
            cx = slot * i + slot / 2
            x0, x1 = cx - bar_w / 2, cx + bar_w / 2
            is_latest = i == len(weeks) - 1
            # A full-height hit area (filled, or Tk ignores the pointer inside it) so the whole column responds.
            canvas.create_rectangle(slot * i, 0, slot * (i + 1), base_y, fill=t["surface"], outline="", tags=(col,))
            if i % 2 == len(weeks) % 2 or is_latest or len(weeks) <= 8:
                canvas.create_text(cx, base_y + label_h / 2 + 1, text=_day(week.start), fill=t["text_muted"], font=(self.ui_font, 7))
            if week.total and peak:
                bar_h = max(2.0, plot_h * week.total / peak)
                canvas.create_rectangle(x0, base_y - bar_h, x1, base_y - 1, fill=t["primary"], outline="", tags=(col,))
                if is_latest or week.total == peak:
                    canvas.create_text(cx, base_y - bar_h - self._s(7), text=str(week.total), fill=t["text"], font=(self.ui_font, 8, "bold"), tags=(col,))
            detail = f"Week of {_day(week.start)}: {week.total} email(s)"
            if week.followups:
                detail += f" ({week.first_emails} first, {week.followups} follow-up)"
            canvas.tag_bind(col, "<Enter>", lambda _e, d=detail: self.stats_chart_caption.configure(text=d, fg=t["text"]))
            canvas.tag_bind(col, "<Leave>", lambda _e, d=default_caption: self.stats_chart_caption.configure(text=d, fg=t["text_muted"]))
        canvas.tag_raise("baseline")
