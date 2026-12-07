"""First-run Welcome, Privacy, Terms, Field Tips & Quick-Setup Wizard for OutReach.

Rendered cleanly inside the main Tkinter window (no awkward popup flicker),
adapts automatically to Light/Dark themes and HiDPI scaling, and uses only the
Python standard library.
"""

from __future__ import annotations

import sys
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk

import send_emails as core

APP_NAME = "OutReach"


def load_brand_logo(
    *,
    is_dark: bool,
    scale: float,
    base_dir: Path | None = None,
) -> tk.PhotoImage | None:
    """Load the pre-sized transparent OutReach wordmark PNG for the active theme & DPI."""
    mode = "dark" if is_dark else "light"
    if scale >= 1.8:
        tags = ("2x", "15x", "1x")
    elif scale >= 1.25:
        tags = ("15x", "1x", "2x")
    else:
        tags = ("1x", "15x", "2x")

    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass))
    roots.append(Path(__file__).resolve().parent)
    if base_dir is not None:
        roots.append(base_dir)

    for tag in tags:
        fname = f"logo_hdr_{mode}_{tag}.png"
        for root_dir in roots:
            cand = root_dir / "assets" / fname
            if cand.is_file():
                try:
                    return tk.PhotoImage(file=str(cand))
                except Exception:
                    pass
    return None

TERMS_TEXT = """\
Welcome to OutReach. Please read these plain-English terms before using the app:

1. Local-Only Software ("As-Is")
   OutReach runs entirely on your own computer. It has no cloud backend, no user
   accounts, no analytics, and no remote database. It only connects to the
   internet when you explicitly sign in, click Verify Connection, Send Test, or
   Send Live — connecting directly to your chosen provider (Gmail SMTP, Microsoft
   Graph for Outlook/365, or Proton Mail Bridge / SMTP). This software is
   provided "as is", without warranty of any kind.

2. Your Responsibility for Every Email
   OutReach sends real emails from your personal email account. You are solely
   responsible for choosing appropriate recipients, reviewing your message text
   before confirming a send, and following your email provider's Terms of Service
   (Google, Microsoft, or Proton) as well as applicable email and privacy laws
   (such as UK GDPR / PECR, EU GDPR, or CAN-SPAM). Use OutReach strictly for
   genuine, relevant career or professional networking outreach to work emails.

3. No Spam or Reckless Bulk Blasting
   Respect people's inboxes. Keep daily send counts modest (we recommend 20–30
   emails per day with random delays), verify guessed email addresses before
   sending to avoid hard bounces, and mark anyone as 'Skipped' or delete them
   immediately if they ask not to be contacted again.

4. Your Passwords, Tokens & Contact Data
   Your credentials (.env), Outlook OAuth token (.outlook_token.json), contact
   list (recruiters.csv), CV/resume, and sent history (sent_log.csv) stay inside
   this folder on your device. Never share .env or .outlook_token.json, or upload
   personal contact lists to public websites or GitHub. You can revoke App
   Passwords, Proton SMTP tokens, or Microsoft app access anytime from your
   account settings.

5. No Guarantee of Delivery or Replies
   Inbox placement, bounce handling, and sending limits are controlled by your
   email provider and the recipient's mail server. Always send a test email first
   and double-check every recipient in the Review screen before sending live.
"""

FIELD_PROFILES: list[dict[str, str | list[str]]] = [
    {
        "key": "stem",
        "label": "STEM & Tech",
        "short": "Software, Data, AI, Eng",
        "default_role": "software engineering internships or graduate roles",
        "who": "Campus / technical recruiters at mid-to-large companies, and CTOs, Co-Founders, or Heads of Engineering directly at startups (<50 people).",
        "where": [
            "LinkedIn + free-tier lookup tools (Hunter.io, Apollo, RocketReach, Lusha) using name + company domain.",
            "Company /team, /about, and /careers pages (startups often list founder emails or hello@/careers@).",
            "GitHub profiles & public engineering blogs (CTOs and senior devs often publish contact links there).",
            "University careers portals, hackathon sponsor sheets, and alumni directories.",
        ],
        "extra": "Tip: Keep emails under ~100 words, include your GitHub or portfolio link in Step 4, and use the 'Auto-match by title' toggle so CTOs/Founders automatically get the shorter Founder Eng template.",
    },
    {
        "key": "finance",
        "label": "Finance & Consulting",
        "short": "Banking, Quant, Strategy",
        "default_role": "summer internships or analyst roles",
        "who": "Early Careers / Graduate Recruitment coordinators for formal programs, or Associates/Analysts (especially alumni from your university) for quick coffee chats.",
        "where": [
            "University alumni network on LinkedIn — filter by your university + target firm.",
            "Most banks & consultancies follow strict first.last@company.com conventions (verify via Hunter.io or RocketReach).",
            "Firm campus event flyers, insight-week follow-ups, and graduate recruitment pages.",
            "Official careers portals (note: large banks require portal applications alongside networking notes).",
        ],
        "extra": "Tip: Keep the tone crisp and respectful. Mention any shared background (e.g., university or event) and avoid blindly guessing emails — bounce protection matters.",
    },
    {
        "key": "business",
        "label": "Business & Marketing",
        "short": "Ops, Sales, HR, PR, Growth",
        "default_role": "internships or entry-level roles",
        "who": "Hiring managers directly (Head of Growth, Marketing Manager, Operations Lead) as well as Talent / People Partners.",
        "where": [
            "Company press/media pages, blog author bios, and newsletter footers.",
            "LinkedIn job postings (many name the exact hiring manager or recruiter who posted the role).",
            "Hunter.io domain search (type the company website to see common patterns and public contacts).",
            "Local startup directories, accelerator portfolios (YC, Techstars, Seedcamp), and B2B databases.",
        ],
        "extra": "Tip: Lead with genuine interest in their product or campaign and keep your ask easy to answer (a quick pointer or 10-minute chat).",
    },
    {
        "key": "creative",
        "label": "Creative & Media",
        "short": "Design, UX, Film, Writing",
        "default_role": "junior roles or internships",
        "who": "Creative Directors, Studio Managers, Producers, Design Leads, and Editors — small studios rarely have dedicated HR teams.",
        "where": [
            "Studio websites ('Contact', 'About', or 'Jobs' pages almost always list direct studio or producer emails).",
            "Portfolio platforms (Behance, Dribbble, Are.na, Read.cv, personal portfolio footers).",
            "Mastheads / credits pages for magazines, agencies, and production houses.",
            "LinkedIn + Hunter.io for larger agencies and in-house brand design teams.",
        ],
        "extra": "Tip: Definitely paste your Portfolio link in Step 4! Creative directors usually click your work link before opening a PDF CV.",
    },
    {
        "key": "healthcare",
        "label": "Healthcare & Science",
        "short": "Biotech, Pharma, Research",
        "default_role": "research placements or internships",
        "who": "Principal Investigators (PIs), Lab Managers, R&D Directors, and Talent Acquisition Specialists at biotech/pharma companies.",
        "where": [
            "University department pages & hospital research group websites (faculty emails are almost always public).",
            "Recent journal papers (corresponding author emails are published right under the title on PubMed / Google Scholar).",
            "Biotech incubator directories and clinical trial contact listings.",
            "LinkedIn + Hunter.io for commercial pharma and healthtech recruiters.",
        ],
        "extra": "Tip: If emailing professors or lab heads, swap the word 'company' in a custom template for 'lab' or 'research group' so your message feels natural.",
    },
    {
        "key": "other",
        "label": "Law, Policy & Other",
        "short": "Legal, Charities, General",
        "default_role": "available roles or internships",
        "who": "Graduate Recruitment teams, Practice Managers, Programme Leads, Partners, or Department Directors.",
        "where": [
            "Law firm 'People' directories & barristers' chambers clerk emails (publicly listed on firm sites).",
            "Charity Commission / NGO annual reports and 'Meet the Team' pages.",
            "Local government, think-tank staff pages, and professional association directories.",
            "LinkedIn alumni searches combined with an email verifier before sending.",
        ],
        "extra": "Tip: Always verify guessed addresses with a free SMTP email checker first — sending to invalid emails causes bounces that can slow down your email account.",
    },
]

STEP_TITLES = [
    (0, "1. Welcome"),
    (1, "2. Terms"),
    (2, "3. Your Field"),
    (3, "4. Quick Setup"),
    (4, "5. Quick Tour"),
]


class WelcomeOverlay(tk.Frame):
    """Full-window centered 5-step onboarding wizard shown on first launch."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        theme: dict,
        ui_font: str,
        mono_font: str,
        scale: float,
        button_cls,
        card_cls,
        normalize_url_fn,
        initial_data: dict[str, str],
        base_dir: Path,
        allow_dismiss: bool = False,
        initial_step: int = 0,
        terms_accepted: bool = False,
        profile_saved: bool = False,
        on_complete,
        on_dismiss=None,
        on_toggle_theme=None,
        on_show_outlook_guide=None,
    ) -> None:
        super().__init__(parent, bg=theme["bg"])
        self.theme = theme
        self.ui_font = ui_font
        self.mono_font = mono_font
        self.scale = scale
        self.Button = button_cls
        self.Card = card_cls
        self.normalize_url = normalize_url_fn
        self.base_dir = base_dir
        self.allow_dismiss = allow_dismiss
        self.on_complete = on_complete
        self.on_dismiss = on_dismiss
        self.on_toggle_theme = on_toggle_theme
        self.on_show_outlook_guide = on_show_outlook_guide

        self.current_step = max(0, min(4, initial_step))
        self._profile_saved = profile_saved

        # Shared wizard vars (pre-filled with existing .env data so nothing is lost)
        self.var_terms = tk.BooleanVar(value=terms_accepted or allow_dismiss)
        init_field = initial_data.get("USER_FIELD", "stem").strip().lower()
        valid_keys = {fp["key"] for fp in FIELD_PROFILES}
        self.var_field = tk.StringVar(value=init_field if init_field in valid_keys else "stem")

        init_prov = core.normalize_provider(initial_data.get("EMAIL_PROVIDER", core.DEFAULT_PROVIDER))
        self.var_provider = tk.StringVar(value=init_prov)
        self._wiz_provider_creds: dict[str, tuple[str, str]] = {}
        for pkey in core.PROVIDER_KEYS:
            pe, pp = core.extract_provider_credentials(initial_data, pkey, active_provider=init_prov)
            self._wiz_provider_creds[pkey] = (pe, "" if pkey == "outlook" else pp)
        init_email, init_pw = self._wiz_provider_creds[init_prov]
        bridge_spec = core.get_provider_spec("proton_bridge")

        self.var_name = tk.StringVar(value=initial_data.get("SENDER_NAME", ""))
        self.var_gmail = tk.StringVar(value=init_email)
        self.var_app_pw = tk.StringVar(value=init_pw)
        self.var_outlook_client_id = tk.StringVar(value=initial_data.get("OUTLOOK_CLIENT_ID", ""))
        self.var_outlook_tenant = tk.StringVar(value=initial_data.get("OUTLOOK_TENANT", core.DEFAULT_OUTLOOK_TENANT) or core.DEFAULT_OUTLOOK_TENANT)
        self.var_smtp_host = tk.StringVar(value=initial_data.get("SMTP_HOST", bridge_spec.default_host) or bridge_spec.default_host)
        self.var_smtp_port = tk.StringVar(value=initial_data.get("SMTP_PORT", str(bridge_spec.default_port)) or str(bridge_spec.default_port))
        self.var_smtp_security = tk.StringVar(value=initial_data.get("SMTP_SECURITY", bridge_spec.default_security) or bridge_spec.default_security)
        self.var_show_pw = tk.BooleanVar(value=False)
        self.var_resume = tk.StringVar(value=initial_data.get("RESUME_PATH", "resume.pdf"))
        self.var_role = tk.StringVar(value=initial_data.get("DEFAULT_ROLE", core.DEFAULT_ROLE_FALLBACK))
        self.var_linkedin = tk.StringVar(value=initial_data.get("SIGNATURE_LINKEDIN", ""))
        self.var_github = tk.StringVar(value=initial_data.get("SIGNATURE_GITHUB", ""))
        self.var_portfolio = tk.StringVar(value=initial_data.get("SIGNATURE_PORTFOLIO", ""))

        self._step_labels: list[tk.Label] = []
        self._field_buttons: dict[str, object] = {}
        self._wiz_provider_buttons: dict[str, object] = {}

        self._build_shell()
        self.go_to_step(self.current_step)

    def _s(self, px: int) -> int:
        return max(1, int(round(px * self.scale)))

    def snapshot_state(self) -> dict:
        """Capture current wizard inputs so toggling Light/Dark preserves progress."""
        return {
            "step": self.current_step,
            "terms": self.var_terms.get(),
            "allow_dismiss": self.allow_dismiss,
            "profile_saved": self._profile_saved,
            "data": self.collect_data(),
        }

    def collect_data(self) -> dict[str, str]:
        prov = core.normalize_provider(self.var_provider.get())
        self._wiz_provider_creds[prov] = (
            self.var_gmail.get().strip(),
            "" if prov == "outlook" else self.var_app_pw.get(),
        )
        out: dict[str, str] = {
            "USER_FIELD": self.var_field.get().strip() or "stem",
            "EMAIL_PROVIDER": prov,
            "SMTP_HOST": self.var_smtp_host.get().strip(),
            "SMTP_PORT": self.var_smtp_port.get().strip(),
            "SMTP_SECURITY": self.var_smtp_security.get().strip(),
            "OUTLOOK_CLIENT_ID": self.var_outlook_client_id.get().strip(),
            "OUTLOOK_TENANT": self.var_outlook_tenant.get().strip() or core.DEFAULT_OUTLOOK_TENANT,
            "SENDER_NAME": self.var_name.get().strip(),
            "RESUME_PATH": self.var_resume.get().strip(),
            "DEFAULT_ROLE": self.var_role.get().strip() or core.DEFAULT_ROLE_FALLBACK,
            "SIGNATURE_LINKEDIN": self.var_linkedin.get().strip(),
            "SIGNATURE_GITHUB": self.var_github.get().strip(),
            "SIGNATURE_PORTFOLIO": self.var_portfolio.get().strip(),
        }
        for pkey in core.PROVIDER_KEYS:
            addr_key, pw_key = core.get_provider_env_keys(pkey)
            pe, pp = self._wiz_provider_creds.get(pkey, ("", ""))
            out[addr_key] = pe.strip()
            if pw_key is not None:
                out[pw_key] = core.normalize_password(pkey, pp)
        return out

    def _build_shell(self) -> None:
        t = self.theme

        # Outer centering wrapper with generous calm backdrop padding
        outer = tk.Frame(self, bg=t["bg"], padx=self._s(32), pady=self._s(20))
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(0, weight=1)

        card_outer = tk.Frame(outer, bg=t["border"], padx=1, pady=1)
        card_outer.grid(row=0, column=0, sticky="nsew", padx=self._s(48), pady=self._s(6))

        shell = tk.Frame(card_outer, bg=t["surface"])
        shell.pack(fill="both", expand=True)

        # --- Wizard Header ---
        hdr = tk.Frame(shell, bg=t["surface"], padx=self._s(28), pady=self._s(16))
        hdr.pack(fill="x")

        brand = tk.Frame(hdr, bg=t["surface"])
        brand.pack(side="left")
        self._wiz_logo_img = load_brand_logo(is_dark=bool(t["is_dark"]), scale=self.scale, base_dir=self.base_dir)
        if self._wiz_logo_img is not None:
            tk.Label(brand, image=self._wiz_logo_img, bg=t["surface"], bd=0).pack(side="left")
        else:
            tk.Label(
                brand,
                text="O",
                bg=t["primary"],
                fg="#FFFFFF",
                font=(self.ui_font, 12, "bold"),
                width=2,
                padx=3,
                pady=2,
            ).pack(side="left", padx=(0, self._s(10)))
            tk.Label(brand, text=APP_NAME, bg=t["surface"], fg=t["text"], font=(self.ui_font, 14, "bold")).pack(side="left")
        tk.Label(brand, text="  ·  Setup & Guide", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 9)).pack(side="left", pady=(self._s(4), 0))

        hdr_right = tk.Frame(hdr, bg=t["surface"])
        hdr_right.pack(side="right")
        if self.allow_dismiss and self.on_dismiss is not None:
            self.Button(
                hdr_right,
                "Close ✕",
                self.on_dismiss,
                t,
                variant="secondary",
                font_spec=(self.ui_font, 8, "bold"),
                padx=self._s(10),
                pady=self._s(3),
            ).pack(side="right", padx=(self._s(6), 0))
        if self.on_toggle_theme is not None:
            lbl = "☀ Light" if t["is_dark"] else "☾ Dark"
            self.Button(
                hdr_right,
                lbl,
                self.on_toggle_theme,
                t,
                variant="secondary",
                font_spec=(self.ui_font, 8, "bold"),
                padx=self._s(9),
                pady=self._s(3),
            ).pack(side="right")

        # --- Stepper Strip ---
        step_bar = tk.Frame(shell, bg=t["surface_alt"], padx=self._s(28), pady=self._s(9))
        step_bar.pack(fill="x")
        for idx, text in STEP_TITLES:
            step_bar.columnconfigure(idx, weight=1)
            sl = tk.Label(
                step_bar,
                text=text,
                bg=t["surface_alt"],
                fg=t["text_muted"],
                font=(self.ui_font, 8, "bold"),
                anchor="center",
            )
            sl.grid(row=0, column=idx, sticky="ew")
            self._step_labels.append(sl)

        self.step_progress = ttk.Progressbar(
            shell,
            mode="determinate",
            maximum=5,
            value=1,
            style="Modern.Horizontal.TProgressbar",
        )
        self.step_progress.pack(fill="x")

        # --- Step Body Container ---
        self.body_frame = tk.Frame(shell, bg=t["surface"], padx=self._s(32), pady=self._s(18))
        self.body_frame.pack(fill="both", expand=True)

        # --- Footer Navigation Bar ---
        tk.Frame(shell, bg=t["border"], height=1).pack(fill="x")
        self.footer = tk.Frame(shell, bg=t["surface_alt"], padx=self._s(28), pady=self._s(13))
        self.footer.pack(fill="x")

        self.btn_back = self.Button(
            self.footer,
            "← Back",
            self._prev_step,
            t,
            variant="secondary",
            font_spec=(self.ui_font, 9),
            padx=self._s(14),
            pady=self._s(6),
        )
        self.btn_back.pack(side="left")

        self.footer_hint = tk.Label(
            self.footer,
            text="",
            bg=t["surface_alt"],
            fg=t["text_muted"],
            font=(self.ui_font, 8),
        )
        self.footer_hint.pack(side="left", padx=(self._s(14), 0))

        self.btn_next = self.Button(
            self.footer,
            "Next →",
            self._next_step,
            t,
            variant="primary",
            font_spec=(self.ui_font, 9, "bold"),
            padx=self._s(18),
            pady=self._s(6),
        )
        self.btn_next.pack(side="right")

        self.btn_skip_step = self.Button(
            self.footer,
            "Skip for now",
            self._skip_setup_step,
            t,
            variant="secondary",
            font_spec=(self.ui_font, 9),
            padx=self._s(12),
            pady=self._s(6),
        )

    def _refresh_stepper(self) -> None:
        t = self.theme
        for idx, (_i, base_text) in enumerate(STEP_TITLES):
            lbl = self._step_labels[idx]
            if idx < self.current_step:
                lbl.configure(text=f"✓ {base_text.split('. ', 1)[1]}", fg=t["success"])
            elif idx == self.current_step:
                lbl.configure(text=base_text, fg=t["primary"])
            else:
                lbl.configure(text=base_text, fg=t["text_muted"])
        self.step_progress.configure(value=self.current_step + 1)

    def go_to_step(self, step: int) -> None:
        self.current_step = max(0, min(4, step))
        for child in list(self.body_frame.winfo_children()):
            child.destroy()
        self.btn_skip_step.pack_forget()
        self.footer_hint.configure(text="", fg=self.theme["text_muted"])
        self._refresh_stepper()

        self.btn_back.set_enabled(self.current_step > 0)
        self.btn_next.set_enabled(True)

        if self.current_step == 0:
            self._render_step_welcome()
        elif self.current_step == 1:
            self._render_step_terms()
        elif self.current_step == 2:
            self._render_step_field()
        elif self.current_step == 3:
            self._render_step_setup()
        else:
            self._render_step_tutorial()

    # --- STEP 1: Welcome & Local Privacy (Layman's Words) ---
    def _render_step_welcome(self) -> None:
        t = self.theme
        b = self.body_frame

        tk.Label(
            b,
            text=f"Hello — welcome to {APP_NAME}",
            bg=t["surface"],
            fg=t["text"],
            font=(self.ui_font, 20, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(self._s(4), self._s(4)))

        tk.Label(
            b,
            text="A calm, simple desktop tool for sending personal job and internship emails — no tech jargon required.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 10),
            anchor="w",
            justify="left",
            wraplength=self._s(820),
        ).pack(fill="x", pady=(0, self._s(16)))

        # Plain-English "What is this?" card
        intro = tk.Frame(b, bg=t["primary_soft"], padx=self._s(18), pady=self._s(14), highlightbackground=t["primary_border"], highlightthickness=1)
        intro.pack(fill="x", pady=(0, self._s(14)))
        tk.Label(intro, text="What does OutReach actually do?", bg=t["primary_soft"], fg=t["primary"], font=(self.ui_font, 10, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(4)))
        tk.Label(
            intro,
            text=(
                "Suppose you want to email 25 recruiters or hiring managers to ask about open jobs or internships. "
                "Doing it by hand means copying and pasting the same message 25 times — and hoping you don't accidentally "
                "call Sarah 'James' or forget to attach your CV.\n\n"
                "OutReach does the repetitive part for you. You keep a simple list of people (like an Excel sheet), write your "
                "message once, attach your PDF CV, and OutReach fills in each person's name and company automatically — "
                "sending slowly one-by-one from your own Gmail, Outlook, or Proton Mail so every email looks genuinely hand-typed."
            ),
            bg=t["primary_soft"],
            fg=t["text"],
            font=(self.ui_font, 9),
            anchor="w",
            justify="left",
            wraplength=self._s(780),
        ).pack(fill="x")

        # 3 Privacy & Safety cards
        tk.Label(b, text="HOW YOUR PRIVACY IS PROTECTED", bg=t["surface"], fg=t["text_muted"], font=(self.ui_font, 8, "bold"), anchor="w").pack(fill="x", pady=(self._s(2), self._s(8)))

        cols = tk.Frame(b, bg=t["surface"])
        cols.pack(fill="both", expand=True)
        for i in range(3):
            cols.columnconfigure(i, weight=1, uniform="priv")

        pillars = [
            (
                "100% Hosted Locally",
                "OutReach is NOT a website or cloud service. It runs straight on your own computer with zero accounts, zero subscriptions, and zero tracking or ads.",
            ),
            (
                "Your Files Stay Yours",
                "Your contacts, CV, sent history, and email credentials stay only in local files inside this folder on your PC. Nothing is ever sent to any third-party server.",
            ),
            (
                "You Stay in Control",
                "OutReach never sends emails behind your back. You can send a test email first, read every person's exact message, confirm 'Are you sure?', and pause or stop anytime.",
            ),
        ]
        for idx, (heading, desc) in enumerate(pillars):
            pad = (0, self._s(10)) if idx < 2 else (0, 0)
            c = tk.Frame(cols, bg=t["surface_alt"], padx=self._s(14), pady=self._s(13), highlightbackground=t["border"], highlightthickness=1)
            c.grid(row=0, column=idx, sticky="nsew", padx=pad)
            tk.Label(c, text=heading, bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 10, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(5)))
            tk.Label(c, text=desc, bg=t["surface_alt"], fg=t["text_secondary"], font=(self.ui_font, 8), anchor="w", justify="left", wraplength=self._s(235)).pack(fill="x")

        self.footer_hint.configure(text="Takes about 1 minute to set up.")
        self.btn_next.set_text("Next: Terms & Privacy →")

    # --- STEP 2: Terms & Conditions ---
    def _render_step_terms(self) -> None:
        t = self.theme
        b = self.body_frame

        tk.Label(b, text="Terms & Conditions", bg=t["surface"], fg=t["text"], font=(self.ui_font, 17, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            b,
            text="Please read and accept these quick responsible-use guidelines before continuing.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 9),
            anchor="w",
        ).pack(fill="x", pady=(2, self._s(10)))

        box = tk.Frame(b, bg=t["border_strong"], padx=1, pady=1)
        box.pack(fill="both", expand=True, pady=(0, self._s(12)))
        txt = tk.Text(
            box,
            width=1,
            height=10,
            bg=t["surface_alt"],
            fg=t["text"],
            font=(self.ui_font, 9),
            relief="flat",
            wrap="word",
            padx=self._s(16),
            pady=self._s(12),
            spacing1=1,
            spacing3=2,
        )
        sb = ttk.Scrollbar(box, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        txt.insert("1.0", TERMS_TEXT.strip())
        txt.configure(state="disabled")

        agree_box = tk.Frame(b, bg=t["surface_alt"], padx=self._s(14), pady=self._s(10), highlightbackground=t["border"], highlightthickness=1)
        agree_box.pack(fill="x")
        ttk.Checkbutton(
            agree_box,
            text="I have read and agree to the Terms & Conditions, and I will use OutReach responsibly for genuine outreach.",
            variable=self.var_terms,
            command=self._sync_terms_button,
            style="Modern.TCheckbutton",
        ).pack(anchor="w")

        self.btn_next.set_text("Agree & Continue →")
        self._sync_terms_button()

    def _sync_terms_button(self) -> None:
        accepted = self.var_terms.get()
        self.btn_next.set_enabled(accepted)
        if not accepted:
            self.footer_hint.configure(text="Tick the agreement box above to continue.", fg=self.theme["warn"])
        else:
            self.footer_hint.configure(text="Thanks — click Agree & Continue.", fg=self.theme["success"])

    # --- STEP 3: Industry / Field Picker + Email-Finding Tips ---
    def _render_step_field(self) -> None:
        t = self.theme
        b = self.body_frame

        tk.Label(b, text="What field are you applying to?", bg=t["surface"], fg=t["text"], font=(self.ui_font, 17, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            b,
            text="Choose the closest area — we'll show practical tips for finding real hiring emails in your industry.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 9),
            anchor="w",
        ).pack(fill="x", pady=(2, self._s(12)))

        grid = tk.Frame(b, bg=t["surface"])
        grid.pack(fill="x", pady=(0, self._s(12)))
        self._field_buttons.clear()
        for idx, fp in enumerate(FIELD_PROFILES):
            r, c = divmod(idx, 3)
            grid.columnconfigure(c, weight=1, uniform="fld")
            key = str(fp["key"])
            pad_x = (0, self._s(8)) if c < 2 else (0, 0)
            pad_y = (0, self._s(8)) if r == 0 else (0, 0)
            btn = self.Button(
                grid,
                f"{fp['label']}\n{fp['short']}",
                lambda k=key: self._select_field(k),
                t,
                variant="primary" if key == self.var_field.get() else "secondary",
                font_spec=(self.ui_font, 8, "bold"),
                padx=self._s(10),
                pady=self._s(7),
            )
            btn.grid(row=r, column=c, sticky="ew", padx=pad_x, pady=pad_y)
            self._field_buttons[key] = btn

        # Dynamic tips panel
        self.tips_card = tk.Frame(b, bg=t["surface_alt"], padx=self._s(18), pady=self._s(14), highlightbackground=t["border"], highlightthickness=1)
        self.tips_card.pack(fill="both", expand=True)

        self.tips_title = tk.Label(self.tips_card, text="", bg=t["surface_alt"], fg=t["primary"], font=(self.ui_font, 10, "bold"), anchor="w")
        self.tips_title.pack(fill="x", pady=(0, self._s(5)))
        self.tips_who = tk.Label(self.tips_card, text="", bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 9), anchor="w", justify="left", wraplength=self._s(770))
        self.tips_who.pack(fill="x", pady=(0, self._s(7)))
        tk.Label(self.tips_card, text="How to find real work emails:", bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 9, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(3)))
        self.tips_where = tk.Label(self.tips_card, text="", bg=t["surface_alt"], fg=t["text_secondary"], font=(self.ui_font, 8), anchor="w", justify="left", wraplength=self._s(770))
        self.tips_where.pack(fill="x", pady=(0, self._s(8)))
        self.tips_extra = tk.Label(self.tips_card, text="", bg=t["primary_soft"], fg=t["text"], font=(self.ui_font, 8), anchor="w", justify="left", wraplength=self._s(750), padx=self._s(10), pady=self._s(6))
        self.tips_extra.pack(fill="x")

        self._update_field_tips()
        self.footer_hint.configure(text="Always verify guessed emails before sending to avoid bounces.")
        self.btn_next.set_text("Next: Quick Setup →")

    def _select_field(self, key: str) -> None:
        self.var_field.set(key)
        for k, btn in self._field_buttons.items():
            btn.set_variant("primary" if k == key else "secondary")
        self._update_field_tips()

    def _update_field_tips(self) -> None:
        key = self.var_field.get()
        fp = next((x for x in FIELD_PROFILES if x["key"] == key), FIELD_PROFILES[0])
        self.tips_title.configure(text=f"Email-Finding Guide · {fp['label']}")
        self.tips_who.configure(text=f"Who to reach out to:  {fp['who']}")
        bullets = "\n".join(f"•  {line}" for line in fp["where"])
        self.tips_where.configure(text=bullets)
        self.tips_extra.configure(text=str(fp["extra"]))

    # --- STEP 4: Quick Profile Setup (auto-saved to Settings / .env) ---
    def _render_step_setup(self) -> None:
        t = self.theme
        b = self.body_frame

        tk.Label(b, text="Set up your profile & links", bg=t["surface"], fg=t["text"], font=(self.ui_font, 17, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            b,
            text="Anything you enter here is saved automatically into Settings on this computer (passwords go in your system keychain, where there is one). Every field can be changed later.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 9),
            anchor="w",
        ).pack(fill="x", pady=(2, self._s(12)))

        cols = tk.Frame(b, bg=t["surface"])
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(0, weight=1, uniform="su")
        cols.columnconfigure(1, weight=1, uniform="su")

        # Left column: Provider picker, Name, Email, Credentials, Resume PDF
        lc = tk.Frame(cols, bg=t["surface_alt"], padx=self._s(16), pady=self._s(11), highlightbackground=t["border"], highlightthickness=1)
        lc.grid(row=0, column=0, sticky="nsew", padx=(0, self._s(8)))
        tk.Label(lc, text="Account & Resume", bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 10, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(5)))

        tk.Label(lc, text="Email Provider", bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 2))
        prov_grid = tk.Frame(lc, bg=t["surface_alt"])
        prov_grid.pack(fill="x", pady=(0, self._s(6)))
        self._wiz_provider_buttons.clear()
        cur_prov = core.normalize_provider(self.var_provider.get())
        for idx, spec in enumerate(core.PROVIDERS):
            prov_grid.columnconfigure(idx, weight=1, uniform="wprov")
            pbtn = self.Button(
                prov_grid,
                spec.short_label,
                lambda k=spec.key: self._select_wiz_provider(k),
                t,
                variant="primary" if spec.key == cur_prov else "secondary",
                font_spec=(self.ui_font, 7, "bold"),
                padx=self._s(4),
                pady=self._s(3),
            )
            pbtn.grid(row=0, column=idx, sticky="ew", padx=(0, self._s(4) if idx < len(core.PROVIDERS) - 1 else 0))
            self._wiz_provider_buttons[spec.key] = pbtn

        self._wiz_entry(lc, "Your Full Name (shown in emails)", self.var_name)

        self.wiz_email_lbl = tk.Label(lc, text="Your Gmail Address", bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 8, "bold"), anchor="w")
        self.wiz_email_lbl.pack(fill="x", pady=(0, 2))
        email_ent = ttk.Entry(lc, textvariable=self.var_gmail, font=(self.ui_font, 9))
        email_ent.pack(fill="x", ipady=self._s(2), pady=(0, self._s(6)))
        email_ent.bind("<FocusOut>", self._auto_detect_wiz_provider, add="+")

        self.wiz_cred_slot = tk.Frame(lc, bg=t["surface_alt"])
        self.wiz_cred_slot.pack(fill="x")

        # SMTP password/token sub-frame
        self.wiz_smtp_frame = tk.Frame(self.wiz_cred_slot, bg=t["surface_alt"])
        pw_hdr = tk.Frame(self.wiz_smtp_frame, bg=t["surface_alt"])
        pw_hdr.pack(fill="x", pady=(0, 2))
        self.wiz_pw_lbl = tk.Label(pw_hdr, text="App Password (optional for now)", bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 8, "bold"))
        self.wiz_pw_lbl.pack(side="left")
        self.wiz_pw_link = tk.Label(pw_hdr, text="Get one ↗", bg=t["surface_alt"], fg=t["primary"], font=(self.ui_font, 8, "underline"), cursor="hand2")
        self.wiz_pw_link.pack(side="right")
        self.wiz_pw_link.bind("<Button-1>", lambda _e: self._open_wiz_provider_help())

        pw_row = tk.Frame(self.wiz_smtp_frame, bg=t["surface_alt"])
        pw_row.pack(fill="x", pady=(0, 2))
        self.wiz_pw_entry = ttk.Entry(pw_row, textvariable=self.var_app_pw, show="" if self.var_show_pw.get() else "•", font=(self.mono_font, 9))
        self.wiz_pw_entry.pack(side="left", fill="x", expand=True, ipady=self._s(2))
        self.wiz_pw_btn = self.Button(pw_row, "Hide" if self.var_show_pw.get() else "Show", self._toggle_wiz_pw, t, variant="secondary", font_spec=(self.ui_font, 7), padx=self._s(7), pady=2)
        self.wiz_pw_btn.pack(side="left", padx=(self._s(5), 0))
        self.wiz_pw_hint = tk.Label(self.wiz_smtp_frame, text="", bg=t["surface_alt"], fg=t["text_muted"], font=(self.ui_font, 7), anchor="w", justify="left", wraplength=self._s(350))
        self.wiz_pw_hint.pack(fill="x", pady=(0, self._s(6)))

        # Outlook OAuth2 Client ID sub-frame
        self.wiz_outlook_frame = tk.Frame(self.wiz_cred_slot, bg=t["surface_alt"])
        cid_hdr = tk.Frame(self.wiz_outlook_frame, bg=t["surface_alt"])
        cid_hdr.pack(fill="x", pady=(0, 2))
        tk.Label(cid_hdr, text="Microsoft Entra Client ID (optional now)", bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 8, "bold")).pack(side="left")
        cid_link = tk.Label(cid_hdr, text="How to get one ?", bg=t["surface_alt"], fg=t["primary"], font=(self.ui_font, 8, "underline"), cursor="hand2")
        cid_link.pack(side="right")
        cid_link.bind("<Button-1>", lambda _e: self._open_wiz_provider_help())
        ttk.Entry(self.wiz_outlook_frame, textvariable=self.var_outlook_client_id, font=(self.mono_font, 9)).pack(fill="x", ipady=self._s(2), pady=(0, 2))
        tk.Label(
            self.wiz_outlook_frame,
            text=core.get_provider_spec("outlook").wizard_hint,
            bg=t["surface_alt"],
            fg=t["text_muted"],
            font=(self.ui_font, 7),
            anchor="w",
            justify="left",
            wraplength=self._s(350),
        ).pack(fill="x", pady=(0, self._s(6)))

        self._sync_wiz_provider_ui()

        tk.Label(lc, text="CV / Resume PDF (optional)", bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 2))
        res_row = tk.Frame(lc, bg=t["surface_alt"])
        res_row.pack(fill="x")
        ttk.Entry(res_row, textvariable=self.var_resume, font=(self.ui_font, 8)).pack(side="left", fill="x", expand=True, ipady=self._s(2))
        self.Button(res_row, "Browse…", self._browse_pdf, t, variant="secondary", font_spec=(self.ui_font, 7, "bold"), padx=self._s(8), pady=2).pack(side="left", padx=(self._s(5), 0))

        # Right column: Default role + Shared Signature links + Live signature preview
        rc = tk.Frame(cols, bg=t["surface_alt"], padx=self._s(16), pady=self._s(13), highlightbackground=t["border"], highlightthickness=1)
        rc.grid(row=0, column=1, sticky="nsew", padx=(self._s(8), 0))
        tk.Label(rc, text="Target Roles & Signature Links", bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 10, "bold"), anchor="w").pack(fill="x", pady=(0, self._s(8)))

        fp = next((x for x in FIELD_PROFILES if x["key"] == self.var_field.get()), FIELD_PROFILES[0])
        self._wiz_entry(rc, f"What are you looking for? (e.g. {fp['default_role']})", self.var_role)
        self._wiz_entry(rc, "LinkedIn Profile URL (optional)", self.var_linkedin)
        self._wiz_entry(rc, "GitHub URL (optional)", self.var_github)
        self._wiz_entry(rc, "Portfolio / Website URL (optional)", self.var_portfolio)

        tk.Label(rc, text="Live email sign-off preview ({signature}):", bg=t["surface_alt"], fg=t["text_muted"], font=(self.ui_font, 7, "bold"), anchor="w").pack(fill="x", pady=(self._s(2), 2))
        self.sig_preview_lbl = tk.Label(
            rc,
            text="",
            bg=t["input_bg"],
            fg=t["text"],
            font=(self.ui_font, 8),
            anchor="nw",
            justify="left",
            padx=self._s(10),
            pady=self._s(6),
            highlightbackground=t["border"],
            highlightthickness=1,
            wraplength=self._s(350),
        )
        self.sig_preview_lbl.pack(fill="both", expand=True)

        self._update_sig_preview()
        for w in rc.winfo_children() + lc.winfo_children():
            if isinstance(w, ttk.Entry):
                w.bind("<KeyRelease>", lambda _e: self._update_sig_preview(), add="+")

        self.btn_skip_step.pack(side="right", padx=(0, self._s(8)))
        self.btn_next.set_text("Save & Next: Quick Tour →")
        self.footer_hint.configure(text="Stored only on this computer inside .env.")

    def _wiz_entry(self, parent: tk.Misc, label: str, var: tk.StringVar) -> ttk.Entry:
        t = self.theme
        tk.Label(parent, text=label, bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 8, "bold"), anchor="w").pack(fill="x", pady=(0, 2))
        entry = ttk.Entry(parent, textvariable=var, font=(self.ui_font, 9))
        entry.pack(fill="x", ipady=self._s(2), pady=(0, self._s(7)))
        return entry

    def _select_wiz_provider(self, key: str, *, carry_email: str | None = None) -> None:
        new_key = core.normalize_provider(key)
        prev = core.normalize_provider(self.var_provider.get())
        if new_key != prev:
            prev_saved_email, _ = self._wiz_provider_creds.get(prev, ("", ""))
            prev_pw = "" if prev == "outlook" else self.var_app_pw.get()
            if carry_email is not None:
                self._wiz_provider_creds[prev] = (prev_saved_email, prev_pw)
            else:
                self._wiz_provider_creds[prev] = (self.var_gmail.get().strip(), prev_pw)

            next_email, next_pw = self._wiz_provider_creds.get(new_key, ("", ""))
            if carry_email is not None:
                next_email = carry_email.strip()
            self.var_gmail.set(next_email)
            self.var_app_pw.set("" if new_key == "outlook" else next_pw)
            self._wiz_provider_creds[new_key] = (next_email, "" if new_key == "outlook" else next_pw)

            if self.var_show_pw.get():
                self.var_show_pw.set(False)
                if hasattr(self, "wiz_pw_entry"):
                    self.wiz_pw_entry.configure(show="•")
                if hasattr(self, "wiz_pw_btn"):
                    self.wiz_pw_btn.set_text("Show")

        self.var_provider.set(new_key)
        self._sync_wiz_provider_ui()

    def _auto_detect_wiz_provider(self, _event=None) -> None:
        typed = self.var_gmail.get().strip()
        detected = core.detect_provider_from_email(typed)
        if detected and detected != core.normalize_provider(self.var_provider.get()):
            self._select_wiz_provider(detected, carry_email=typed)

    def _open_wiz_provider_help(self) -> None:
        spec = core.get_provider_spec(self.var_provider.get())
        if spec.key == "outlook" and self.on_show_outlook_guide is not None:
            self.on_show_outlook_guide()
        else:
            webbrowser.open(spec.help_url)

    def _sync_wiz_provider_ui(self) -> None:
        if not hasattr(self, "wiz_cred_slot"):
            return
        key = core.normalize_provider(self.var_provider.get())
        spec = core.get_provider_spec(key)
        for k, btn in self._wiz_provider_buttons.items():
            btn.set_variant("primary" if k == key else "secondary")
        self.wiz_email_lbl.configure(text=spec.email_label)
        self.wiz_smtp_frame.pack_forget()
        self.wiz_outlook_frame.pack_forget()
        if spec.transport == "outlook_graph":
            self.wiz_outlook_frame.pack(fill="x")
        else:
            self.wiz_pw_lbl.configure(text=f"{spec.password_short_label} (optional for now)")
            self.wiz_pw_link.configure(text=spec.help_link_text)
            self.wiz_pw_hint.configure(text=spec.wizard_hint)
            self.wiz_smtp_frame.pack(fill="x")

    def _toggle_wiz_pw(self) -> None:
        show = not self.var_show_pw.get()
        self.var_show_pw.set(show)
        self.wiz_pw_entry.configure(show="" if show else "•")
        self.wiz_pw_btn.set_text("Hide" if show else "Show")

    def _browse_pdf(self) -> None:
        chosen = filedialog.askopenfilename(
            parent=self.winfo_toplevel(),
            title="Select CV / Resume PDF",
            initialdir=str(self.base_dir),
            filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")],
        )
        if not chosen:
            return
        path = Path(chosen).resolve()
        try:
            self.var_resume.set(str(path.relative_to(self.base_dir)))
        except ValueError:
            self.var_resume.set(str(path))

    def _update_sig_preview(self) -> None:
        if not hasattr(self, "sig_preview_lbl"):
            return
        try:
            if not self.sig_preview_lbl.winfo_exists():
                return
        except tk.TclError:
            return
        sig = core.format_signature(
            self.var_name.get().strip(),
            github=self.var_github.get().strip(),
            linkedin=self.var_linkedin.get().strip(),
            portfolio=self.var_portfolio.get().strip(),
        )
        self.sig_preview_lbl.configure(text=f"Best regards,\n{sig}")

    def _validate_setup_fields(self) -> bool:
        spec = core.get_provider_spec(self.var_provider.get())
        email = self.var_gmail.get().strip()
        if email and not core.is_valid_email(email):
            self.footer_hint.configure(text=f"Please enter a valid {spec.pill_prefix} email address (or leave blank for now).", fg=self.theme["danger"])
            return False
        if spec.key == "outlook":
            cid = self.var_outlook_client_id.get().strip()
            if cid and not core.is_valid_client_id(cid):
                self.footer_hint.configure(text="Outlook Client ID looks invalid (check for spaces or paste the UUID from Entra).", fg=self.theme["danger"])
                return False
        for label, var in (("LinkedIn", self.var_linkedin), ("GitHub", self.var_github), ("Portfolio", self.var_portfolio)):
            raw = var.get().strip()
            if raw:
                try:
                    var.set(self.normalize_url(raw))
                except ValueError:
                    self.footer_hint.configure(text=f"{label} URL looks invalid (e.g. linkedin.com/in/yourname).", fg=self.theme["danger"])
                    return False
        return True

    # --- STEP 5: Quick Visual Tutorial ---
    def _render_step_tutorial(self) -> None:
        t = self.theme
        b = self.body_frame

        tk.Label(b, text=f"You're ready — how to use {APP_NAME}", bg=t["surface"], fg=t["text"], font=(self.ui_font, 17, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            b,
            text="Work down the four tabs on the left sidebar in order. Every step is reversible until you confirm a live send.",
            bg=t["surface"],
            fg=t["text_muted"],
            font=(self.ui_font, 9),
            anchor="w",
        ).pack(fill="x", pady=(2, self._s(12)))

        grid = tk.Frame(b, bg=t["surface"])
        grid.pack(fill="both", expand=True)
        grid.columnconfigure(0, weight=1, uniform="tut")
        grid.columnconfigure(1, weight=1, uniform="tut")
        grid.rowconfigure(0, weight=1, uniform="tutr")
        grid.rowconfigure(1, weight=1, uniform="tutr")

        steps_info = [
            (
                "STEP 1 · RECRUITERS TAB",
                "Build your contact list",
                "Click '+ Add Recruiter' or 'Import / Paste' straight from Excel or Google Sheets (duplicates are skipped automatically). People you've emailed turn greyed out ('✓ Sent'). Mark replies with '★ Replied', press Ctrl+Z to undo edits, and click 'Clear' or press Esc to unselect rows.",
            ),
            (
                "STEP 2 · TEMPLATES TAB",
                "Write once, personalize every email",
                "Pick a starter template (Default, Internship, Full Time, Founder Eng, or Follow Up) and edit the text. Click blue tag chips like {first_name} and {company} to insert details automatically, and use [[Hi|Hello]] to vary phrasing. Click 'Shuffle' to preview random variations.",
            ),
            (
                "STEP 3 · SEND TAB (TEST FIRST)",
                "Always send a test email first",
                "Type your own email (or a friend's) into the 'Test to:' box and click 'Send Test'. Open it in your inbox to check formatting, clickable signature links, and your attached CV PDF. Test emails never mark anyone as sent.",
            ),
            (
                "STEP 4 · SEND TAB (GO LIVE)",
                "Review, confirm, and pace safely",
                "Leave 'Auto-match by title' ticked so Founders & CTOs automatically get the shorter Founder Eng template. Click 'Review & Send Live' to read each person's exact email, confirm 'Are you sure?', and let OutReach send slowly with random delays. Pause or Stop anytime.",
            ),
        ]

        for idx, (kicker, title, desc) in enumerate(steps_info):
            r, c = divmod(idx, 2)
            pad_x = (0, self._s(10)) if c == 0 else (0, 0)
            pad_y = (0, self._s(10)) if r == 0 else (0, 0)
            card = tk.Frame(grid, bg=t["surface_alt"], padx=self._s(16), pady=self._s(13), highlightbackground=t["border"], highlightthickness=1)
            card.grid(row=r, column=c, sticky="nsew", padx=pad_x, pady=pad_y)
            tk.Label(card, text=kicker, bg=t["surface_alt"], fg=t["primary"], font=(self.ui_font, 7, "bold"), anchor="w").pack(fill="x")
            tk.Label(card, text=title, bg=t["surface_alt"], fg=t["text"], font=(self.ui_font, 11, "bold"), anchor="w").pack(fill="x", pady=(2, self._s(5)))
            tk.Label(card, text=desc, bg=t["surface_alt"], fg=t["text_secondary"], font=(self.ui_font, 8), anchor="w", justify="left", wraplength=self._s(365)).pack(fill="x")

        tip_strip = tk.Frame(b, bg=t["primary_soft"], padx=self._s(14), pady=self._s(8), highlightbackground=t["primary_border"], highlightthickness=1)
        tip_strip.pack(fill="x", pady=(self._s(10), 0))
        tk.Label(
            tip_strip,
            text="Need a refresher later? Click 'Welcome Guide' in the bottom-left sidebar anytime (or press Ctrl+/ for keyboard shortcuts).",
            bg=t["primary_soft"],
            fg=t["text"],
            font=(self.ui_font, 8, "bold"),
            anchor="w",
        ).pack(fill="x")

        self.footer_hint.configure(text="Click below to open your workspace.")
        self.btn_next.set_text(f"Start Using {APP_NAME} →")

    def _prev_step(self) -> None:
        if self.current_step > 0:
            self.go_to_step(self.current_step - 1)

    def _skip_setup_step(self) -> None:
        self._profile_saved = False
        self.go_to_step(4)

    def _next_step(self) -> None:
        if self.current_step == 1 and not self.var_terms.get():
            self._sync_terms_button()
            return
        if self.current_step == 3:
            if not self._validate_setup_fields():
                return
            self._profile_saved = True
        if self.current_step < 4:
            self.go_to_step(self.current_step + 1)
        else:
            self.on_complete(self.collect_data(), apply_profile=self._profile_saved)
