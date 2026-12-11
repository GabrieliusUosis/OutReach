<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo_dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/logo_light.png">
    <img alt="OutReach" src="assets/logo_light.png" height="84">
  </picture>
</p>

<h1 align="center">OutReach</h1>

<p align="center">
  <a href="https://gabrieliusuosis.github.io/OutReach/"><strong>Website &amp; Friendly Download Page</strong></a>
  &nbsp;·&nbsp;
  <a href="https://github.com/GabrieliusUosis/OutReach/releases/latest">Latest Release (<code>OutReach.exe</code>)</a>
  &nbsp;·&nbsp;
  <a href="LICENSE">MIT License</a>
</p>

A **100% local, zero-dependency** desktop app and Python CLI for sending personalized job and internship emails with your PDF CV/resume attached — supporting **Gmail**, **Outlook / Hotmail / Microsoft 365**, and **Proton Mail**.

No cloud servers, no subscriptions, no accounts, and no tracking. Your contacts, CV PDFs, sent history, and login credentials stay strictly inside your local folder.

![OutReach Recruiters View](docs/screenshots/recruiters.png)

---

## Download & Quick Start (No Coding Required)

### Option 1: Standalone Windows App (`OutReach.exe` — No Python Needed)
1. Download **`OutReach.exe`** from the [**Latest GitHub Release**](https://github.com/GabrieliusUosis/OutReach/releases/latest).
2. Move `OutReach.exe` into its own folder (e.g. `Desktop\OutReach\`).
3. Double-click **`OutReach.exe`**. *(If Windows SmartScreen warns that the app is unsigned, click **More info → Run anyway**.)*
4. On first launch, OutReach creates starter templates and a sample `recruiters.csv` beside the `.exe` and walks you through a friendly **5-step Welcome & Setup Wizard**.

### Option 1b: macOS & Linux Apps
- **Mac (macOS 11+):** download **`OutReach-macOS.zip`** for Apple Silicon (M1 and later) or **`OutReach-macOS-Intel.zip`** for Intel Macs from the [Latest Release](https://github.com/GabrieliusUosis/OutReach/releases/latest) (not sure which? Apple menu → **About This Mac** shows *Chip: Apple M…* or *Processor: …Intel…*), unzip it and drag **`OutReach.app`** into Applications. On first open, if macOS says it can't verify the developer, click **Done**, then **System Settings → Privacy & Security → Open Anyway**. Your files live in `Documents/OutReach`.
- **Linux (x86_64, glibc 2.35+: Ubuntu 22.04+, Debian 12+, Fedora 36+):** from the [Latest Release](https://github.com/GabrieliusUosis/OutReach/releases/latest), pick one:
  - **Ubuntu / Debian:** download **`outreach_…_amd64.deb`** and install it with `sudo apt install ./outreach_*_amd64.deb`. Open **OutReach** from your app menu, or run `outreach`. Remove it with `sudo apt remove outreach`.
  - **Any distribution:** download **`OutReach-x86_64.AppImage`**, make it executable (`chmod +x OutReach-x86_64.AppImage`) and double-click it. If it won't start, install FUSE (`sudo apt install fuse3`).
  - Both keep your files in `Documents/OutReach` and show up with an icon. Install `libsecret-tools` so your email password goes in the [system keyring](#where-your-password-is-kept).
  - **`OutReach-linux-x86_64.tar.gz`** is the plain program: extract it into its own folder and run `./OutReach`. Its files stay beside it, so if you switch to the `.deb` or AppImage, move them into `Documents/OutReach`.

### Option 2: Run from Source (Python 3.12+)
Clone or download this repository, then double-click **`launch_app.bat`** (or run `python app.py` in PowerShell). On a fresh clone, `recruiters.csv` is auto-created from `recruiters.example.csv`.

### Build `OutReach.exe` Yourself
Double-click **`build_exe.bat`** (uses PyInstaller with `OutReach.spec` and never bundles `.env`, `.outlook_token.json`, `template_pdfs.json`, `recruiters.csv`, `sent_log.csv`, or `*.pdf`). Output: `dist\OutReach.exe`. On macOS or Linux, run `python3 -m pip install pyinstaller && python3 -m PyInstaller --noconfirm OutReach.spec` to get `dist/OutReach.app` or `dist/OutReach`.

### Updating
**Settings → Extras & Support → Check for Updates** tells you if a newer version is out and opens its download page. OutReach also checks once a week when it opens (untick *Check automatically once a week* to stop that). Updating never touches your contacts, templates or settings: just replace the app (**Back Up Data…** in the same tab first if you want to be safe). Your version is shown in the same card, or run `python send_emails.py --version`.

---

## Screenshots

| First-Run Welcome & Privacy Wizard | Templates & Live Preview (Dark Mode) |
| :---: | :---: |
| ![Welcome Wizard](docs/screenshots/welcome.png) | ![Templates Dark Mode](docs/screenshots/templates_dark.png) |

| Multi-Provider Settings & Saved Toast |
| :---: |
| ![Settings](docs/screenshots/settings.png) |

---

## What's Inside

- **5-Step Welcome & Setup Wizard**: Plain-English overview & local-privacy explanation, Terms & Conditions gate, 6 industry field profiles with tailored email-finding tips (`STEM & Tech`, `Finance & Consulting`, `Business & Marketing`, `Creative & Media`, `Healthcare & Science`, `Law, Policy & Other`), quick profile + provider setup, and a 4-step tour (reopen anytime via **Welcome Guide** in the bottom-left sidebar).
- **Header Status Bar**: Clickable status pills (active provider → Settings, `PDF` → Open PDF, `Ready` & `Follow-up` → filtered table, `Today` → Sent History) plus a **☀ Light / ☾ Dark** toggle saved to `.env`.
- **Recruiters Tab**:
  - Live-count filter pills (`All`, `Ready`, `No Email`, `Follow-up`, `Sent`, `Replied`, plus `Interview`/`Offer`/`Rejected`/`No response`/`Bounced`/`Skipped`/`Failed`/`Issues` when present) and an audience toggle (`Everyone` · `Recruiters` · `Founders / Eng`).
  - Already-emailed contacts appear **greyed out (`✓ Sent`)** with a **Hide sent** checkbox.
  - Mark responses with **★ Replied**, and track how each application went with **Stage ▾** (Interview, Offer, Rejected, No response; also in the right-click menu and the contact editor). Contacts at any of these stages are always skipped by both the app and CLI. **Their Title**, **Target Role** and private **Notes** are kept separate; click **↗ Open** for LinkedIn URLs.
  - **Check Replies**: looks in your inbox (read-only) for answers from people you've emailed and marks them **★ Replied**, so they never get a follow-up. It also spots bounce notices and marks those contacts **Bounced**, so nobody gets follow-ups at an address that doesn't exist. It runs automatically when OutReach opens and before **Queue Follow-ups**, ignores out-of-office auto-replies, and can be undone with `Ctrl+Z`. Works with Gmail, Outlook and Proton Mail Bridge ([details](#checking-for-replies)).
  - **Follow-up sequences**: each contact gets the first email, a follow-up `FOLLOWUP_DAYS` later (default `7`), then an optional **final nudge** `FINAL_NUDGE_DAYS` after the follow-up (default `7`, `0` turns it off), and then no more. A reply, or any stage such as Interview, ends the sequence early. The table shows **`Follow up (Nd)`** or **`Final nudge (Nd)`** when the next email is due, **✓ Followed up** while waiting after a follow-up, and **Sequence done** at the end.
  - **1-click `Queue Follow-ups (N) →`** checks for replies, then selects everyone due, opens the **Follow Up** template and unchecks the PDF attachment. Each contact gets the template for their step (`follow_up.txt` or `final_nudge.txt`), and you review the batch before anything is sent. Pair it with **Schedule…** to send them at a good time.
  - **Add to Calendar** saves a reminder for everyone still waiting on a reply as an `.ics` file: one all-day event per person on the day their next follow-up or final nudge is due (overdue ones on today), with a 9am alert. Open it to add it to Apple Calendar or Outlook, or import it in Google Calendar (Settings → Import & export). Exporting again updates the same events instead of duplicating them. Upcoming application deadlines go in too: one event per job on the day applications close, with an alert at 9am two days before.
  - **Job postings & deadlines**: Add/Edit Recruiter has boxes for the job posting's link and the application deadline (type it as `2027-01-31`, `31/01/2027` or `31 Jan 2027`; numeric dates are day first). The **Deadline** column shows how long is left (`31 Jan · in 5 days`, `closed`) and sorts soonest first, right-click a contact to **Open Job Posting ↗**, and Review & Send warns if you're about to email someone whose job has closed. Imports recognise columns such as *Closing Date*, *Apply By* or *Job URL*.
  - **Guess…** (next to the email field when adding or editing a contact) suggests likely addresses such as `first.last@`, `flast@` and `first@` for the company's domain. If you already have contacts at that company, it reuses their domain and puts their format first; otherwise it guesses the domain from the company name for you to check. Works offline: nothing is looked up or sent.
  - **Import / Paste** directly from Excel/Google Sheets/CSV, or LinkedIn's `Connections.csv` export (Settings → Data privacy → Get a copy of your data → Connections), with automatic duplicate skipping, column sorting, **Undo ↩ (`Ctrl+Z`)**, and easy unselection (**`Clear`**, click empty space, `Escape`, or right-click).
  - **Merge an Excel file**: **Merge CSV / Excel File…** opens `.xlsx` workbooks as well as CSVs, with no copying and pasting. OutReach uses the first sheet with a header row it recognises (so a notes tab in front doesn't get in the way), matches the columns by name as it does for CSVs, and shows numbers as typed (`2026`, not `2026.0`). It reads the values Excel last saved; formatting is ignored. Old `.xls` files aren't supported: save them as `.xlsx` or CSV first.
- **Templates Tab & Multiple CVs**:
  - Manage multiple templates (`email_template.txt`, `templates/founder_eng.txt`, `templates/internship.txt`, `templates/full_time.txt`, `templates/follow_up.txt`, `templates/final_nudge.txt`, plus your own).
  - Clickable placeholder chips (`{greeting}`, `{first_name}`, `{name}`, `{company}`, `{title}`, `{role}`, `{sender_name}`, `{signature}`) and `[[option A|option B]]` phrasing variations with a **Shuffle** preview button.
  - **Your own placeholders**: any extra column in your contacts CSV works in a template under its header name, so a column `event` fills `{event}` and `Referred By` fills `{referred_by}`. They get their own chips under **From CSV**, and **Add/Edit Recruiter** has a box for each one. A contact with that column empty is skipped when you send, so nobody gets an email with a gap in it.
  - **Per-template PDF overrides (`PDF ▾`)**: attach a different CV PDF per template (e.g. a startup CV for `Founder Eng` and a standard CV for `Default`, or `No PDF`), stored locally in `template_pdfs.json` (gitignored) — works automatically with **`Auto-match by title`** batches.
  - Live readability, word count, spam hints, UK/US spelling check with 1-click **`resume → CV`** swap, and Gmail-style `multipart/alternative` (`text/plain` + clean sans-serif `text/html`) rendering across Gmail, Outlook, Proton Mail, and Apple Mail.
- **Pre-Send Safety Checks**:
  - **Forgot-attachment guard**: warns if an email says *"attached"* / *"see my CV"* while PDF attachment is off or missing.
  - **Placeholder guard**: catches forgotten `[Company]`, `<insert name>`, `TODO`, `TBD`, `FIXME`, `XXX`, or stray `{braces}` (while ignoring valid `[[option A|option B]]` variations).
  - **Bounce-typo checker**: flags suspicious addresses like `@gamil.com`, `@gmial.com`, `@outlok.com`, `@protonmial.com`, `.con`, `.co.u`, double dots (`..`), trailing dots, or stray spaces — with suggested fixes.
  - **Email domain check**: before a live batch, OutReach looks up each recipient's domain in DNS (just the domain, such as `monzo.com`, never the full address) and offers to skip addresses that would bounce because the domain doesn't exist or can't receive email, like `@starlingbnak.com`. Skipped rows are left as they are so you can fix them. It uses your computer's DNS settings, takes a moment, and is skipped silently when you're offline; turn it off in Settings. The CLI skips those addresses with a `[SKIP]` line, and `--dry-run` warns about them.
  - **Per-company cap**: no company gets more than 2 emails from you in a day (change **Per company** in Settings, or `0` for no limit). Recruiters at the same firm compare notes, and a burst from one sender looks like spam. The first contacts at each company go first; the rest stay ready for another day, and the Send screen shows how many are held back. Company names are compared ignoring case, punctuation and endings like *Ltd* or *Inc*, and today's earlier emails count. A scheduled batch is checked again on the day it goes out.
- **Send Tab**:
  - Send to **All ready recruiters**, **Selected rows only** (with opt-in follow-up resend while keeping `replied`, other stage & `skip` rows protected), or **1-click `Queue Follow-ups`**.
  - **Auto-match by title** automatically sends `Founder Eng` to Founders/CTOs/CEOs/Engineering leaders and your chosen template to recruiters (pauses on `Follow Up` templates). Switching to a `Follow Up` template automatically unchecks `Attach PDF` and restores it when switching back.
  - Custom **`Test to:`** box for test emails (never marks anyone sent), split **Review & Confirm Live Send** dialog with per-recipient preview, attachment display, safety warning banner, **Re-roll wording**, and two-step **"Are you sure?"** confirmation.
  - **Send-time check:** start a live batch late at night (9pm–7am) or at the weekend and OutReach offers to schedule it for the next weekday at 9am instead, with an option to send anyway. It uses your computer's clock; turn it off in Settings if you email other time zones. The CLI prints the same warning before its `yes` prompt.
  - **Schedule…** reviews a batch now and sends it later: the next working morning, tomorrow at 9am, in an hour, or any date and time in the next two weeks. Tick **Spread them out** to send one at a time at uneven intervals until a finish time (e.g. 9am–5pm), which looks less like a mass mailing. Just before each email goes, OutReach checks it again: anyone who replied, was marked skip or a later stage, was already emailed, or has been removed is left out, the daily cap and email domain check still apply, and your edits in the meantime are kept. A banner on the Send screen shows what's waiting, with **Cancel Schedule**. OutReach must be open, and the computer awake, at the scheduled time; if it was closed, it asks next time it opens whether to schedule the batch again or send it now.
  - **Pause / Resume**, immediate **Stop**, randomized delays, daily cap, optional sound + popup **Alert when done**, live log, and append-only `sent_log.csv` duplicate protection (safe even if Excel locks `recruiters.csv`).
- **Stats Tab** (worked out on your computer; nothing is uploaded):
  - People emailed, **reply rate**, interviews and offers, and emails sent this week vs last.
  - A chart of **emails sent per week** over the last 12 weeks (hover a week for first emails vs follow-ups).
  - **Replies by company** and **by template** (the template of each person's first email), plus a count of contacts at each stage. *Replied* counts anyone who answered: Replied, Interview, Offer or Rejected.
- **Settings (`General` & `Extras & Support`)**:
  - Isolated per-provider email & password slots (**Gmail**, **Outlook / 365**, **Proton Bridge**, **Proton SMTP**) with domain auto-detection, automatic password re-masking on switch, **Verify Connection**, and a floating **`✓ Settings saved`** toast popup.
  - Passwords are saved in the **system keychain** (macOS Keychain, Windows Credential Manager or the Linux keyring), not in plain text in `.env` ([details](#where-your-password-is-kept)).
  - **`Extras & Support`** tab with direct contact info, quick guide shortcuts, GitHub links, and secret-free **Copy System Info**.
- **Keyboard Shortcuts (`Ctrl+/`)**: `Ctrl+1–5` (switch views; `Ctrl+5` is Stats), `Ctrl+S` (save), `Ctrl+F` (search), `Ctrl+N` (add recruiter), `Ctrl+A` (select visible rows), `Ctrl+Z` (undo), `Esc` (clear selection), `F5` (reload CSV).

---

## 1. Connect Your Email Provider

### Option A: Gmail (SMTP SSL · `smtp.gmail.com:465`)
1. Open Google Account security: <https://myaccount.google.com/security> and turn on **2-Step Verification**.
2. Open **App passwords**: <https://myaccount.google.com/apppasswords>.
3. Enter an app name (e.g. `OutReach`), click **Create**, and paste the 16-character password into **Settings → Gmail** (spaces are stripped automatically).

> **Note:** Some school/work Google Workspace admins disable App Passwords.

### Option B: Outlook / Hotmail / Microsoft 365 (OAuth 2.0 PKCE + Microsoft Graph)
Microsoft retired standard SMTP passwords and App Passwords, so OutReach connects securely via browser OAuth 2.0 (`Mail.Send`, plus `Mail.ReadBasic` for [checking replies](#checking-for-replies)) and saves sent messages straight to your Outlook **Sent Items** folder.
1. Open [Microsoft Entra App Registrations](https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade) and click **+ New registration**.
2. Choose **Accounts in any organizational directory and personal Microsoft accounts**, set Redirect URI platform to **Public client/native (mobile & desktop)** with URI `http://localhost`, and click **Register** (no client secret required).
3. Copy the **Application (client) ID** into **Settings → Outlook / 365** (or `OUTLOOK_CLIENT_ID` in `.env`).
4. Click **Sign in with Microsoft** (or run `python send_emails.py --outlook-login`). Your refresh token stays strictly local in `.outlook_token.json` (gitignored).

> **Notes:** Inline PDF limit via Graph `/me/sendMail` is **3 MB**. Some university or corporate Microsoft 365 tenants restrict third-party apps unless approved by IT.

### Option C: Proton Mail *(paid plans only)*
Free Proton accounts do not support SMTP. On a paid plan, pick either:
- **Proton Mail Bridge** (`proton_bridge`, any paid plan): install and keep [Proton Mail Bridge](https://proton.me/mail/bridge) open locally (`127.0.0.1:1025`, `STARTTLS`), then copy the **Bridge-generated password** from *Mailbox details* (not your main Proton login password). Local loopback self-signed TLS is handled automatically (or set `SMTP_CA_CERT` in `.env` to pin Bridge's exported `cert.pem`).
- **Proton SMTP Token** (`proton_smtp`, paid custom-domain plans): no desktop Bridge needed — connects to `smtp.protonmail.ch:587` (`STARTTLS`). Create a token under *Proton Settings → All settings → IMAP/SMTP → SMTP tokens*.

### Checking for replies

**Check Replies** (Recruiters tab, or `python send_emails.py --check-replies`) marks contacts **★ Replied** when they've answered, so follow-ups stop by themselves. It also marks contacts **Bounced** when a bounce notice ("address not found") came back for them.

- **What it reads:** only the sender, date and subject of messages from addresses you've emailed, received after your first email to them. Their message bodies are never downloaded, your mailbox is opened read-only, and nothing is saved except the *Replied* or *Bounced* status.
- **Bounces:** bounce notices come from your mail system (`mailer-daemon`, `postmaster`), not the contact. With Gmail and Proton Bridge, OutReach reads the first 32 KB of each one to see which address failed. Outlook's permission can't read messages at all, so OutReach matches each *Undeliverable:* notice to the email in Sent Items it came back from. Delay warnings ("still trying") are ignored. If a notice could be about more than one contact, nobody is marked and the summary tells you to check your inbox.
- **Fixing a bounced contact:** open **Edit Recruiter**, change the address (the **Guess** button suggests other spellings) and save. A new address clears *Bounced*, so the contact is ready to email again.
- **Gmail:** uses the same App Password over IMAP (`imap.gmail.com:993`).
- **Outlook / 365:** uses Microsoft's `Mail.ReadBasic` permission, which can't see message contents. If you signed in before this feature existed, click **Sign in with Microsoft** once more to grant it; sending keeps working either way.
- **Proton Mail Bridge:** uses the Bridge password over IMAP (`127.0.0.1:1143`, `STARTTLS`). Proton SMTP tokens can only send, so reply checking needs Bridge.
- **Not counted as replies:** out-of-office messages and other automatic replies, and messages from a *different* address at the same company.
- Turn the automatic checks off under **Settings → Pacing, Daily Cap & Follow-ups**. If you changed Bridge's IMAP port, set `IMAP_PORT` in `.env`.

---

## 2. CLI Usage (`send_emails.py`)

Both the desktop app and CLI share the exact same `.env`, `recruiters.csv`, `email_template.txt`, `templates/`, and `sent_log.csv`.

```powershell
# Preview rendered emails safely (default dry run — no credentials needed)
python send_emails.py

# Send 1 test email to yourself with [TEST] in the subject
python send_emails.py --test

# Send live emails (starts with interactive confirmation)
python send_emails.py --send --limit 5
```

| Flag | Description |
| --- | --- |
| `--dry-run` | Preview emails without sending (default) |
| `--test` | Send one `[TEST]` email to yourself |
| `--test-to addr@example.com` | Send the test email to a different address |
| `--test-row 2` | Preview/test using the 2nd pending recruiter |
| `--send` | Send emails to pending recruiters |
| `--auto-template` | Auto-use `templates/founder_eng.txt` for Founders/CTOs/Eng leaders |
| `--limit 10` | Cap how many emails send in this single run |
| `--daily-limit 25` | Override `DAILY_LIMIT` for today |
| `--company-limit 3` | Override `COMPANY_DAILY_LIMIT` (most emails to one company per day; `0` = no limit) |
| `--min-delay 30 --max-delay 75` | Override random delay range (seconds) |
| `--greeting "Hello"` | Override automatic time-of-day greeting |
| `--resume path/to/cv.pdf` | Override `RESUME_PATH` |
| `--no-attachment` | Send without attaching a PDF |
| `--plain-only` | Send `text/plain` only (omit clean sans-serif HTML part) |
| `--ignore-log` | Only check CSV `status`; ignore `sent_log.csv` |
| `--yes` | Skip the `Type 'yes'` confirmation prompt |
| `--check-replies` | Check your inbox (read-only) for replies and mark those contacts `replied` |
| `--outlook-login` | Sign in to Outlook / Microsoft 365 via browser OAuth2 |
| `--outlook-logout` | Delete the locally cached `.outlook_token.json` token |
| `--version` | Print the OutReach version |

---

## 3. Your Data Files & Formats

Everything OutReach knows lives in plain files in one **data folder**. The desktop app and the CLI share them, and anything that reads or writes them (including any future rewrite) must keep these formats.

| How you run OutReach | Data folder |
| --- | --- |
| From source (`python app.py` / `send_emails.py`) | The repository folder |
| `OutReach.exe` (Windows) or the `OutReach` program from the Linux `.tar.gz` | The folder the app file is in |
| `OutReach.app` (macOS), the Linux AppImage or the `.deb` | `~/Documents/OutReach` (on Linux, your Documents folder in your language) |

**Settings → Extras & Support → Open Data Folder** opens it. **Back Up Data…** saves your contacts, templates, sent log, PDFs and settings into one zip file, along with any of those you use from other folders. Passwords are never in a backup (they're in the keychain, or blanked in the backed-up `.env`) and the Outlook sign-in is left out, so a backup is safe to keep in cloud storage. To restore, unzip it into the data folder. On the same computer your saved password is still in the keychain; on a new one, enter it again in Settings.

| File | Purpose | Private? |
| --- | --- | --- |
| `.env` | Settings (and email passwords, only where there's no system keychain) | 🔒 Yes |
| `.outlook_token.json` | Outlook / Microsoft 365 sign-in token | 🔒 Yes |
| `recruiters.csv` | Your contacts and their send status | 🔒 Yes |
| `sent_log.csv` | Append-only history of every send attempt | 🔒 Yes |
| `scheduled_send.json` | A scheduled batch waiting to go out (deleted once it's done) | 🔒 Yes |
| `template_pdfs.json` | Per-template CV/PDF choices | 🔒 Yes |
| `email_template.txt`, `templates/*.txt` | Email templates | Starter copies are public |

### Where your password is kept

Your email password (Gmail App Password, Proton Bridge password or Proton SMTP token) is saved in your computer's own password store, not in `.env`:

| System | Where | To see or remove it |
| --- | --- | --- |
| macOS | Your login Keychain | **Keychain Access**, search for `OutReach` |
| Windows | Credential Manager | **Credential Manager → Windows Credentials**, entries starting `OutReach/` |
| Linux | The Secret Service (GNOME Keyring, KWallet), through `secret-tool` | **Passwords and Keys** (Seahorse), search for `OutReach` |

- Each one is saved under the service `OutReach` with its `.env` key as the name, e.g. `GMAIL_APP_PASSWORD`.
- Passwords saved in `.env` by an older version move into the keychain the first time the new version opens, and `.env` keeps a blank.
- The Settings screen says where your password is saved. If there's no keychain (e.g. Linux without `secret-tool`, install it with `sudo apt install libsecret-tools`) or it refuses, the password stays in `.env` as before, and Settings tells you why.
- The command line (`send_emails.py`) reads the keychain too when `.env` has no password.
- To always keep passwords in `.env` instead, set the environment variable `OUTREACH_KEYCHAIN=off`.
- The Outlook sign-in isn't a password: its token stays in `.outlook_token.json`.

### `.env` (settings)

One `KEY=value` per line. Blank lines and lines starting with `#` are ignored; values may be wrapped in `'single'` or `"double"` quotes. The app rewrites the whole file when you save Settings.

The desktop app leaves the `*_PASSWORD` keys blank and keeps the passwords in the [system keychain](#where-your-password-is-kept). A password typed into `.env` by hand still works, and the app moves it into the keychain the next time it opens.

| Key | Meaning | Default |
| --- | --- | --- |
| `EMAIL_PROVIDER` | `gmail`, `outlook`, `proton_bridge` or `proton_smtp` | `gmail` |
| `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` | Gmail account + 16-character App Password | — |
| `OUTLOOK_ADDRESS`, `OUTLOOK_CLIENT_ID`, `OUTLOOK_TENANT` | Outlook account, Entra app ID, tenant | tenant `common` |
| `PROTON_BRIDGE_ADDRESS`, `PROTON_BRIDGE_PASSWORD` | Proton Mail Bridge login | — |
| `PROTON_SMTP_ADDRESS`, `PROTON_SMTP_PASSWORD` | Proton SMTP token login | — |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY`, `SMTP_USERNAME`, `SMTP_CA_CERT` | Bridge/SMTP overrides (`SMTP_SECURITY` is `ssl` or `starttls`) | provider default |
| `EMAIL_ADDRESS`, `EMAIL_PASSWORD` | Legacy generic keys, read only when the provider-specific keys are empty | — |
| `SENDER_NAME` | Display name in the From header and `{sender_name}` | — |
| `RESUME_PATH` | Default PDF to attach (relative to the data folder, or absolute) | `resume.pdf` |
| `DEFAULT_ROLE` | Used for `{role}` when a contact's role is blank | `jobs or internships` |
| `DAILY_LIMIT`, `MIN_DELAY_SECONDS`, `MAX_DELAY_SECONDS` | Sending limits | `30`, `25`, `60` |
| `COMPANY_DAILY_LIMIT` | Most emails to one company per day; the rest wait for another day. `0` = no limit | `2` |
| `FOLLOWUP_DAYS` | Days after the first email before an unanswered contact is due a follow-up | `7` |
| `FINAL_NUDGE_DAYS` | Days after the follow-up before the final nudge (`0` = no final nudge) | `7` |
| `SIGNATURE_GITHUB`, `SIGNATURE_LINKEDIN`, `SIGNATURE_PORTFOLIO` | Links used in `{signature}` | — |
| `UI_THEME` | `light` or `dark` | `light` |
| `USER_FIELD` | Wizard field profile (`stem`, `finance`, `business`, `creative`, `healthcare`, `other`) | `stem` |
| `ONBOARDING_COMPLETED` | `true` once the welcome wizard is finished | `false` |
| `AUTO_CHECK_REPLIES` | Check for replies when the app opens and before queueing follow-ups (`true`/`false`) | `true` |
| `WARN_OUTSIDE_WORK_HOURS` | Warn before a live send late at night or at the weekend (`true`/`false`) | `true` |
| `CHECK_EMAIL_DOMAINS` | Look up recipients' email domains before a live send and skip ones that would bounce (`true`/`false`) | `true` |
| `IMAP_HOST`, `IMAP_PORT`, `IMAP_SECURITY` | Reply-check overrides (`IMAP_SECURITY` is `ssl` or `starttls`) | Gmail `imap.gmail.com:993` `ssl`; Bridge `127.0.0.1:1143` `starttls` |
| `CHECK_FOR_UPDATES` | Check GitHub for a newer version once a week when the app opens (`true`/`false`) | `true` |
| `LAST_UPDATE_CHECK`, `NOTIFIED_UPDATE_VERSION` | Set by the app so the weekly check runs once a week and mentions each new version once | — |

### `recruiters.csv` (contacts)

UTF-8 CSV with a header row. Header names are matched case-insensitively, and any extra columns are kept untouched and can be used in templates (see [Templates](#templates-email_templatetxt-templatestxt)).

| Column | Required? | Meaning |
| --- | --- | --- |
| `name` | ✅ | Contact's full name (first name is taken from it for `{first_name}`) |
| `email` | ✅ | Recipient address |
| `company` | ✅ | Company name |
| `title` | | The contact's own job title (used by *Auto-match by title*) |
| `role` | | The role you are asking about (falls back to `DEFAULT_ROLE`) |
| `linkedin` | | Profile URL |
| `notes` | | Private notes, never sent |
| `job_link` | | The job posting's URL (added the first time you fill it in) |
| `deadline` | | When applications close, `YYYY-MM-DD` (added the first time you fill it in) |
| `status` | added if missing | blank, `sent`, `failed`, `skip`, or an application stage: `replied`, `interview`, `offer`, `rejected`, `no response`, or `bounced` (set by **Check Replies** when the address doesn't exist). Case doesn't matter; `no_response` also works |
| `sent_at` | added if missing | When the last email was sent, `YYYY-MM-DD HH:MM:SS` |

Rows marked `sent`, `skip`, `bounced` or any application stage (`replied`, `interview`, `offer`, `rejected`, `no response`), rows with an invalid address, and duplicate addresses are never emailed. Placeholder `@example.com` addresses are allowed in previews and test sends but never in a live send.

### `sent_log.csv` (send history)

Append-only, one row per attempt, columns `timestamp,date,email,name,company,role,status,error,template`. `template` names the template used (e.g. `Default`, `Founder Eng`) for the Stats tab; a log from before it existed gets the column added once, keeping every row. Any address with a `sent` row is never emailed again (even if `recruiters.csv` is edited or locked by Excel), and the `date` column counts towards `DAILY_LIMIT`.

### Templates (`email_template.txt`, `templates/*.txt`)

- Line 1 must be `Subject: ...`; the body starts after it (one blank line after the subject is optional).
- Placeholders: `{greeting}`, `{first_name}`, `{name}`, `{company}`, `{title}`, `{role}`, `{sender_name}`, `{signature}`. Write `{{` and `}}` for literal braces.
- Your own placeholders: every other column in `recruiters.csv` can be used too. Its name is the header in lower case with spaces and punctuation turned into `_` (`Event` → `{event}`, `Referred By` → `{referred_by}`, `LinkedIn` → `{linkedin}`). `email`, `status`, `sent_at` and `notes` are left out, so private notes can't end up in an email by mistake, and a header starting with a digit is skipped. If a contact's cell is empty, the preview says so and sending skips that contact (the app asks first; the command line lists them under *Skipped*) until it's filled in.
- Variations: `[[option A|option B|option C]]` picks one option at random per email. Options can contain placeholders; blocks can't be nested.
- A file name containing `follow` (e.g. `follow_up.txt`) marks it as a follow-up template, which skips the PDF by default. One containing `nudge` (e.g. `final_nudge.txt`) is the final nudge, the last email of a sequence.

### `template_pdfs.json` (per-template PDFs)

A JSON object mapping a template path (relative to the data folder, `/` separators) to a PDF path. An empty string means *no PDF*; templates not listed use `RESUME_PATH`.

```json
{ "templates/founder_eng.txt": "startup_cv.pdf", "templates/follow_up.txt": "" }
```

---

## Deliverability Tips

- Keep `DAILY_LIMIT` around **20–40/day** (especially on a newer account) with randomized delays (`40–90s`).
- Don't email a whole company at once: `COMPANY_DAILY_LIMIT` (default 2) spreads contacts at the same firm over several days.
- Verify guessed addresses before sending to avoid hard bounces.
- Always run **Send Test** after editing a template or swapping your PDF CV.

---

## Help & Support

Found a bug, need help connecting your email, or have a suggestion? Email **gabrieliusuosis@gmail.com** or open an issue on [GitHub Issues](https://github.com/GabrieliusUosis/OutReach/issues). *(Please never attach `.env` or `.outlook_token.json` — they contain your private login credentials.)*

## Privacy & Release Signing Policy

- **Privacy:** OutReach does not collect telemetry, analytics, or personal data. It only connects to your chosen email provider (Gmail, Microsoft Graph, or Proton Mail) when you sign in, verify credentials, send emails or check for replies. Before a live send it looks up each recipient's email domain (not the address) through your computer's usual DNS server, which you can turn off in Settings. The update check asks GitHub's public API for the latest version number and sends nothing about you, your contacts or your settings; turn the weekly check off in Settings with *Check automatically once a week*.
- **Automated Releases:** Official Windows `OutReach.exe` releases are built directly from this public repository by GitHub Actions ([`.github/workflows/release.yml`](.github/workflows/release.yml)) with a matching SHA-256 checksum (`OutReach.exe.sha256.txt`). Team roles: maintained solely by the repository owner (**Gabrielius Uosis**).
- **Versioning:** the version lives in [`version.py`](version.py). Bump it before tagging a release: the release build stops if the tag (e.g. `v1.3.0`) doesn't match.
- **Code Signing:** Pending free open-source code signing (e.g. SignPath Foundation); until enabled, release builds are published unsigned with SHA-256 checksums.

## License

Released under the [MIT License](LICENSE).
