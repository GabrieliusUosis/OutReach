# OutReach

A zero-dependency, 100% local desktop app and Python CLI script for sending personalized job and internship emails with your PDF CV/resume attached via **Gmail**, **Outlook / Hotmail / Microsoft 365**, or **Proton Mail**.

## Quick Start (Desktop App — No Terminal Needed)

Double-click **`launch_app.bat`** (or run `python app.py` in PowerShell) to launch **OutReach**. On first launch, a friendly 5-step **Welcome & Setup Wizard** walks you through:
1. **Plain-English overview & privacy** (everything runs locally on your PC — no cloud server, no accounts, no tracking).
2. **Terms & Conditions** responsible-use check.
3. **Your Field** (STEM & Tech, Finance, Business, Creative, Healthcare, Law/Other) with tailored tips on finding real hiring emails.
4. **Quick Profile Setup** (provider picker for Gmail, Outlook/365, Proton Bridge, or Proton SMTP token, name, email, credentials, PDF resume, target role, and LinkedIn/GitHub/Portfolio signature links — auto-saved to your local `.env`).
5. **Quick 4-Step Tour** (re-openable anytime via **Welcome Guide** in the bottom-left sidebar).

If `recruiters.csv` doesn't exist yet (e.g. on a fresh clone), OutReach copies `recruiters.example.csv` automatically so you can preview right away. Both the desktop app and `send_emails.py` share the exact same `.env`, `recruiters.csv`, `email_template.txt`, `templates/`, and `sent_log.csv`.

Inside the app:
- **Header bar**: clickable status pills (active email provider → Settings, `PDF` → Open PDF / Settings, `Ready` & `Follow-up` → filtered table, `Today` → Sent History) with hover tooltips, plus a **☀ Light / ☾ Dark** mode toggle (saved to `.env`).
- **Recruiters**:
  - Live-count filter pills (`All`, `Ready`, `No Email`, `Follow-up`, `Sent`, `Replied`, plus `Skipped`/`Failed`/`Issues` when present) and an audience toggle (`Everyone` · `Recruiters` · `Founders / Eng`).
  - Already-emailed contacts appear **greyed out (`✓ Sent`)** with a **Hide sent** checkbox.
  - Mark responses with **★ Replied** (`replied` rows are skipped by both the app and CLI), keep job titles in **Their Title** separate from **Target Role** and private **Notes**, and store clickable **LinkedIn** URLs (`↗ Open`).
  - Automatic **Follow up (Nd)** badge highlights anyone emailed `FOLLOWUP_DAYS`+ days ago (default `7`) with no reply.
  - **Import / Paste** lets you paste rows from Google Sheets/Excel/CSV or merge another CSV file while auto-skipping duplicates.
  - Click any column header to sort (`↑` / `↓`), press `Ctrl+A` to select visible rows, right-click for quick actions, use **Undo ↩ (`Ctrl+Z`)** to revert deletes/status edits, or click **Send Selected →**.
- **Templates**: manage multiple templates (`email_template.txt` plus `templates/founder_eng.txt`, `templates/internship.txt`, `templates/full_time.txt`, `templates/follow_up.txt`, or create/duplicate/delete your own), click placeholder chips (`{greeting}`, `{first_name}`, `{name}`, `{company}`, `{title}`, `{role}`, `{sender_name}`, `{signature}`), use optional `[[option A|option B]]` phrasing variations (checked across every branch, with a **Shuffle** preview button), check live word count / read time / spam & UK-US hints (with a 1-click **`resume → CV`** swap button), and open your PDF directly from the preview. Emails are sent as Gmail-style `multipart/alternative` (`text/plain` + clean sans-serif `text/html`) so they render naturally in Proton Mail, Outlook, Apple Mail, and Gmail.
- **Send**: target **All ready recruiters** or **Selected rows only** (with an explicit opt-in checkbox to resend follow-ups to already-sent rows while keeping `replied` rows skipped), switch templates inline, toggle **Auto-match by title** (automatically sends `Founder Eng` to Founders/CTOs/CEOs/Engineering leaders and your chosen template to recruiters; pauses automatically on `Follow Up` templates), enter any **`Test to:`** address (e.g. yourself or a Proton inbox) and click **Send Test**, or click **Review & Send Live** to inspect each recipient's locked rendered email and assigned template (with per-person **Re-roll wording**) plus a two-step **"Are you sure?"** confirmation. Includes **Pause / Resume**, immediate **Stop**, optional sound + popup **Alert when done**, live countdown, activity log, and **View Sent History**.
- **Settings**: pick your email provider (**Gmail**, **Outlook / 365**, **Proton Bridge**, or **Proton SMTP** — with automatic domain detection), configure credentials or click **Sign in with Microsoft** (OAuth 2.0 PKCE + Microsoft Graph), edit display name, shared **`{signature}`** links (GitHub/LinkedIn/Portfolio), PDF resume picker + **Open PDF**, daily cap, delay range, and `FOLLOWUP_DAYS`, and click **Verify Connection**.
- **Keyboard shortcuts**: click **? Shortcuts** in the sidebar (or press `Ctrl+/`) — includes `Ctrl+1–4` (switch views), `Ctrl+S` (save), `Ctrl+F` (search), `Ctrl+N` (add recruiter), `Ctrl+A` (select visible rows), `Ctrl+Z` (undo table change), and `F5` (reload CSV).

## Features

- **Personalized template** (`email_template.txt`): supports `{greeting}`, `{name}`, `{company}`, `{role}`, and `{sender_name}`.
- **Auto time-of-day greeting**: switches automatically between `Good morning` (5am–12pm), `Good afternoon` (12pm–5pm), and `Good evening` (5pm–5am).
- **PDF resume attachment**: automatically validates and attaches your resume.
- **Safe workflow**:
  - `--dry-run` (default): previews every rendered email without sending or needing email credentials.
  - `--test`: emails **yourself** with `[TEST]` in the subject so you can verify formatting and the PDF attachment.
  - `--send`: asks for confirmation (`yes`) before sending live.
- **Duplicate protection**: updates `status` and `sent_at` in `recruiters.csv` **and** logs every send immediately to `sent_log.csv`. Re-running automatically skips anyone already emailed (even if Excel had `recruiters.csv` locked or you pressed `Ctrl+C` mid-run).
- **Spam-safety throttling**: waits a random delay between emails and enforces a daily send cap across multiple runs on the same day.

## 1. Connect Your Email Provider

### Option A: Gmail (SMTP SSL · `smtp.gmail.com:465`)
1. Open your Google Account security settings: <https://myaccount.google.com/security>
2. Turn on **2-Step Verification** if it isn't already enabled.
3. Go to **App passwords**: <https://myaccount.google.com/apppasswords>
4. Enter an app name (e.g., `OutReach`) and click **Create**.
5. Copy the 16-character password shown (spaces are fine — the app strips them automatically).

> **Note:** If you use a school or work Google Workspace account and don't see App Passwords, your admin may have disabled them.

### Option B: Outlook / Hotmail / Microsoft 365 (OAuth 2.0 PKCE + Microsoft Graph)
Microsoft retired standard SMTP passwords and App Passwords, so OutReach connects securely via browser OAuth 2.0 (`Mail.Send`) and saves sent messages straight to your Outlook **Sent Items** folder.
1. Open Microsoft Entra App Registrations (<https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade>) and click **+ New registration**.
2. Choose **Accounts in any organizational directory and personal Microsoft accounts**, set Redirect URI platform to **Public client/native (mobile & desktop)** with URI `http://localhost`, and click **Register** (no client secret required).
3. Copy the **Application (client) ID** into **Settings → Outlook / 365** (or `OUTLOOK_CLIENT_ID` in `.env`).
4. Click **Sign in with Microsoft** (or run `python send_emails.py --outlook-login`). Your refresh token stays strictly local in `.outlook_token.json` (gitignored).

> **Notes:** Inline PDF limit via Graph `/me/sendMail` is **3 MB**. Some university or corporate Microsoft 365 tenants restrict third-party apps unless approved by IT.

### Option C: Proton Mail *(paid plans only)*
Free Proton accounts do not support SMTP. On a paid plan, pick either:
- **Proton Mail Bridge** (`proton_bridge`, any paid plan): install and keep [Proton Mail Bridge](https://proton.me/mail/bridge) open locally (`127.0.0.1:1025`, `STARTTLS`), then copy the **Bridge-generated password** from *Mailbox details* (not your main Proton password). Local loopback self-signed TLS is handled automatically (or set `SMTP_CA_CERT` in `.env` to pin Bridge's exported `cert.pem`).
- **Proton SMTP Token** (`proton_smtp`, paid custom-domain plans): no desktop Bridge needed — connects to `smtp.protonmail.ch:587` (`STARTTLS`). Create a token under *Proton Settings → All settings → IMAP/SMTP → SMTP tokens*.

## 2. Configure `.env`

Copy `.env.example` to `.env` (in PowerShell):

```powershell
Copy-Item .env.example .env
```

Open `.env` and fill in:
- `GMAIL_ADDRESS` — your Gmail address
- `GMAIL_APP_PASSWORD` — your 16-character App Password
- `SENDER_NAME` — your full name
- `RESUME_PATH` — path to your PDF resume (e.g. `resume.pdf` placed inside this folder)

## 3. Add Your Resume, Template & Recruiters

1. Drop your PDF resume into this folder (matching `RESUME_PATH` in `.env`, default `resume.pdf`).
2. Edit `email_template.txt` with your preferred subject line and message.
   - Keep `Subject: ...` on the very first line.
   - Available placeholders: `{greeting}`, `{name}`, `{company}`, `{role}`, `{sender_name}`.
3. Edit `recruiters.csv` (in Excel, Google Sheets exported as CSV, or any text editor):
   - Required columns: `name`, `email`, `company`
   - Optional columns: `role` (falls back to `DEFAULT_ROLE` if blank), `linkedin`, `notes`, `status`, `sent_at`
   - Set `status` to `skip` to hold a row back, or `replied` to record a response (both are skipped during sends).
   - Replace the two `@example.com` sample rows with real contacts (`--send` automatically skips `@example.com`).
   - Close `recruiters.csv` in Excel before running `--send` so the script can write back `status` and `sent_at`.

## 4. Run the Script

### Preview all emails (safe dry run)
```powershell
python send_emails.py
```

### Send a test email to yourself
```powershell
python send_emails.py --test
```
Check your inbox to verify the wording, greeting, sender name, and attached PDF.

### Send live emails
Start small on your first run if you'd like (e.g., first 5 recruiters):
```powershell
python send_emails.py --send --limit 5
```

Send up to your daily cap (`DAILY_LIMIT` in `.env`, default `30`):
```powershell
python send_emails.py --send
```

## Useful Options

| Flag | Description |
| --- | --- |
| `--dry-run` | Preview emails without sending (default) |
| `--test` | Send one `[TEST]` email to yourself |
| `--test-to addr@example.com` | Send the test email to a different address |
| `--test-row 2` | Preview/test using the 2nd pending recruiter |
| `--send` | Send emails to pending recruiters |
| `--limit 10` | Cap how many emails send in this single run |
| `--daily-limit 25` | Override `DAILY_LIMIT` for today |
| `--min-delay 30 --max-delay 75` | Override random delay range (seconds) |
| `--greeting "Hello"` | Override automatic time-of-day greeting |
| `--resume path/to/cv.pdf` | Override `RESUME_PATH` |
| `--no-attachment` | Send without attaching a PDF |
| `--ignore-log` | Only skip rows marked `sent` in CSV (ignore `sent_log.csv`) |
| `--yes` | Skip the `Type 'yes'` confirmation prompt |
| `--outlook-login` | Sign in to Outlook / Microsoft 365 via browser OAuth2 (saves `.outlook_token.json`) |
| `--outlook-logout` | Remove the locally cached Outlook OAuth2 token |

## Deliverability Tips

- Keep `DAILY_LIMIT` around **20–40/day** (especially on a newer Gmail account) so Gmail doesn't flag your account for bulk cold outreach.
- Personal Gmail's hard sending limit is 500 emails/day across all sends, including replies.
- Use `--test` whenever you edit `email_template.txt` or swap your resume PDF.
