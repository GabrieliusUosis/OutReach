"""Shared constants: support links, colour themes, filters and CSV header aliases."""

from __future__ import annotations


SUPPORT_AUTHOR = "Gabrielius Uosis"


SUPPORT_EMAIL = "gabrieliusuosis@gmail.com"


GITHUB_REPO_URL = "https://github.com/GabrieliusUosis/OutReach"


# --- Theme Palettes ---
THEMES: dict[str, dict[str, str | bool]] = {
    "light": {
        "is_dark": False,
        "bg": "#F4F6F9",
        "surface": "#FFFFFF",
        "surface_alt": "#F8FAFC",
        "input_bg": "#FFFFFF",
        "border": "#E2E8F0",
        "border_strong": "#CBD5E1",
        "text": "#0F172A",
        "text_secondary": "#475569",
        "text_muted": "#64748B",
        "primary": "#2563EB",
        "primary_hover": "#1D4ED8",
        "primary_soft": "#EFF6FF",
        "primary_border": "#BFDBFE",
        "primary_disabled_bg": "#93C5FD",
        "primary_disabled_fg": "#EFF6FF",
        "nav_hover": "#F1F5F9",
        "success": "#15803D",
        "success_bg": "#DCFCE7",
        "replied": "#0F766E",
        "replied_bg": "#CCFBF1",
        "replied_row_bg": "#F0FDFA",
        "followup": "#6D28D9",
        "followup_bg": "#EDE9FE",
        "followup_row_bg": "#F5F3FF",
        "interview": "#1D4ED8",
        "interview_row_bg": "#EFF6FF",
        "sent_row_bg": "#F1F5F9",
        "sent_row_fg": "#94A3B8",
        "skip_row_bg": "#F8FAFC",
        "skip_row_fg": "#94A3B8",
        "failed_row_bg": "#FEF2F2",
        "issue_row_bg": "#FFFBEB",
        "warn": "#B45309",
        "warn_bg": "#FEF3C7",
        "warn_border": "#FCD34D",
        "danger": "#DC2626",
        "danger_bg": "#FEE2E2",
        "danger_border": "#FCA5A5",
        "neutral_bg": "#F1F5F9",
        "row_select": "#DBEAFE",
        "scroll_thumb": "#CBD5E1",
        "scroll_thumb_active": "#94A3B8",
        "disabled_fg": "#94A3B8",
        "log_bg": "#0F172A",
        "log_fg": "#E2E8F0",
        "log_ok": "#4ADE80",
        "log_warn": "#FBBF24",
        "log_err": "#F87171",
        "log_info": "#93C5FD",
    },
    "dark": {
        "is_dark": True,
        "bg": "#0B1120",
        "surface": "#111827",
        "surface_alt": "#172033",
        "input_bg": "#0F172A",
        "border": "#263244",
        "border_strong": "#334155",
        "text": "#F1F5F9",
        "text_secondary": "#CBD5E1",
        "text_muted": "#94A3B8",
        "primary": "#3B82F6",
        "primary_hover": "#2563EB",
        "primary_soft": "#172554",
        "primary_border": "#1D4ED8",
        "primary_disabled_bg": "#1E3A8A",
        "primary_disabled_fg": "#93C5FD",
        "nav_hover": "#1E293B",
        "success": "#4ADE80",
        "success_bg": "#14532D",
        "replied": "#2DD4BF",
        "replied_bg": "#134E4A",
        "replied_row_bg": "#0D2B2A",
        "followup": "#C4B5FD",
        "followup_bg": "#3B0764",
        "followup_row_bg": "#231942",
        "interview": "#93C5FD",
        "interview_row_bg": "#172554",
        "sent_row_bg": "#141C2B",
        "sent_row_fg": "#64748B",
        "skip_row_bg": "#121926",
        "skip_row_fg": "#64748B",
        "failed_row_bg": "#2D1418",
        "issue_row_bg": "#2C210E",
        "warn": "#FBBF24",
        "warn_bg": "#451A03",
        "warn_border": "#92400E",
        "danger": "#F87171",
        "danger_bg": "#450A0A",
        "danger_border": "#991B1B",
        "neutral_bg": "#1E293B",
        "row_select": "#1E3A5F",
        "scroll_thumb": "#334155",
        "scroll_thumb_active": "#475569",
        "disabled_fg": "#475569",
        "log_bg": "#070B14",
        "log_fg": "#E2E8F0",
        "log_ok": "#4ADE80",
        "log_warn": "#FBBF24",
        "log_err": "#F87171",
        "log_info": "#93C5FD",
    },
}


GREETING_OPTIONS = [
    "Auto (time of day)",
    "Good morning",
    "Good afternoon",
    "Good evening",
    "Hello",
    "Hi",
]


FILTER_OPTIONS = (
    "All",
    "Ready",
    "Missing Email",
    "Follow-up",
    "Sent",
    "Replied",
    "Interview",
    "Offer",
    "Rejected",
    "No response",
    "Bounced",
    "Skipped",
    "Failed",
    "Issues",
)


PRIMARY_FILTER_PILLS = (
    ("All", "All"),
    ("Ready", "Ready"),
    ("Missing Email", "No Email"),
    ("Follow-up", "Follow-up"),
    ("Sent", "Sent"),
    ("Replied", "Replied"),
)


# Shown only once at least one contact is in that state.
OPTIONAL_FILTER_PILLS = (
    ("Interview", "Interview"),
    ("Offer", "Offer"),
    ("Rejected", "Rejected"),
    ("No response", "No response"),
    ("Bounced", "Bounced"),
    ("Skipped", "Skipped"),
    ("Failed", "Failed"),
    ("Issues", "Issues"),
)


AUDIENCE_OPTIONS = (
    ("all", "Everyone"),
    ("recruiters", "Recruiters"),
    ("founders", "Founders / Eng"),
)


STATUS_SORT_ORDER = {
    "Ready": 0,
    "Failed": 1,
    "Follow-up": 2,
    "Missing Email": 3,
    "Issues": 4,
    "Skipped": 5,
    "Sent": 6,
    "Replied": 7,
    "Interview": 8,
    "Offer": 9,
    "Rejected": 10,
    "No response": 11,
    "Bounced": 1,  # next to Failed: both need the address or account fixing
}


# Application stages: (CSV status value, filter bucket / badge, row colour tag).
# Contacts at any of these stages are never emailed again.
STAGES = (
    ("replied", "Replied", "replied"),
    ("interview", "Interview", "interview"),
    ("offer", "Offer", "offer"),
    ("rejected", "Rejected", "closed"),
    ("no response", "No response", "closed"),
    ("bounced", "Bounced", "bounced"),  # the address doesn't exist; fixing the email clears it
)


TEMPLATES_DIR_NAME = "templates"


DEFAULT_COLUMNS = ["name", "email", "company", "title", "role", "linkedin", "notes", "status", "sent_at"]


HEADER_ALIASES = {
    "name": {"name", "recruiter", "recruiter name", "full name", "contact", "contact name"},
    "first_name": {"first", "first name", "firstname", "given name"},
    "last_name": {"last", "last name", "lastname", "surname"},
    "email": {"email", "e-mail", "email address", "mail", "work email"},
    "company": {"company", "company name", "organization", "org", "employer", "firm"},
    "title": {"title", "job title", "contact title", "recruiter title", "headline"},
    "role": {"role", "target role", "position", "job", "internship", "opportunity"},
    "linkedin": {"linkedin", "linkedin url", "linkedin profile", "profile", "profile url", "url"},
    "notes": {"notes", "note", "comment", "comments", "memo", "details"},
    "job_link": {"job link", "job url", "job posting", "posting", "posting url", "job ad", "application link", "apply link", "careers link"},
    "deadline": {"deadline", "application deadline", "closing date", "closes", "apply by", "due date"},
}


MANAGED_ENV_KEYS = (
    "EMAIL_PROVIDER",
    "EMAIL_ADDRESS",
    "EMAIL_PASSWORD",
    "GMAIL_ADDRESS",
    "GMAIL_APP_PASSWORD",
    "OUTLOOK_ADDRESS",
    "PROTON_BRIDGE_ADDRESS",
    "PROTON_BRIDGE_PASSWORD",
    "PROTON_SMTP_ADDRESS",
    "PROTON_SMTP_PASSWORD",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_SECURITY",
    "SMTP_USERNAME",
    "SMTP_CA_CERT",
    "OUTLOOK_CLIENT_ID",
    "OUTLOOK_TENANT",
    "SENDER_NAME",
    "RESUME_PATH",
    "DEFAULT_ROLE",
    "DAILY_LIMIT",
    "COMPANY_DAILY_LIMIT",
    "MIN_DELAY_SECONDS",
    "MAX_DELAY_SECONDS",
    "FOLLOWUP_DAYS",
    "FINAL_NUDGE_DAYS",
    "SIGNATURE_GITHUB",
    "SIGNATURE_LINKEDIN",
    "SIGNATURE_PORTFOLIO",
    "UI_THEME",
    "USER_FIELD",
    "ONBOARDING_COMPLETED",
    "AUTO_CHECK_REPLIES",
    "WARN_OUTSIDE_WORK_HOURS",
    "CHECK_EMAIL_DOMAINS",
    "CHECK_FOR_UPDATES",
    "LAST_UPDATE_CHECK",
    "NOTIFIED_UPDATE_VERSION",
    "IMAP_HOST",
    "IMAP_PORT",
    "IMAP_SECURITY",
)
