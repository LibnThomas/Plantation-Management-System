# Plantation Management System (PMS)

*Owned and maintained by **Mentors Soft Tech**.*

A mobile-friendly web application (Python · Django · PostgreSQL · HTML · CSS) to record **everything that happens on a cardamom estate** (with pepper / coffee inter-crops) – workers, attendance, daily work, wages, fertilizer & spraying, harvest, processing, sales and expenses – and turn it into analysis: which work costs the most, where money goes, production per day / month / quarter / financial year / crop season, recovery after drying, yield and cost per block, when each block was last manured or sprayed, and more.

* **4 languages** – English (default), മലയാളം, हिन्दी, தமிழ். Every user picks their own language (top bar or login page).
* **Rename anything** – every field name, button, menu item and message can be renamed / re-translated by the customer (*Labels & translations*).
* **No hard-coded data** – every drop-down (attendance statuses, operations, units, payment modes, crop roles …) is a table with IDs and foreign keys. The starting values are inserted **once, by a migration** (`estate/migrations/0002_initial_data.py`); after that they are ordinary data you can rename, translate, re-order, add or switch off (*Drop-down lists*).
* **PDF download** of every list, the Analysis page, Report Builder results and payslips (Malayalam / Hindi / Tamil included).
* **App Settings** (administrators only) – estate profile and logo, colour theme (any colour, full colour picker) / font / text size, subscription (renewal codes), automatic logout, database switch, backup & restore (master login) and an activity log.
* **Eye button** in every password box to see what was typed.
* **Demo mode** – fills a separate demo database with 18 months of realistic sample data to showcase the app; switch back to your own data at any time. Your real data is never touched.

---

## Modules

| # | Module (menu name) | What you record | Calculated automatically |
|---|---|---|---|
| 1 | **Registration (Employees)** | Name, gender, phone, address, job type, employment type, joining & leaving date | Employee code (EMP0001…). Wage and OT rate come from the job type (its wage history for the date) |
| 2 | **Attendance** + **Mark Daily Attendance** | Employee, date, attendance status, OT hours, work done, block, remarks | One-screen marking for all workers per day. Each status has its own *pay fraction* (Full day = 1, Half day = 0.5 …) |
| 3a | **Work Details – Individual** | Date, employee, work type, block, wage, OT hours, OT rate, output, comments | Wage / OT rate filled from the work type for that date **and employee type** (editable); OT amount, total |
| 3b | **Daily Labour Count** | Day labourers who are **not registered** (e.g. today 10 cardamom pickers), entered only as a count: date, **gang leader / paid to**, work type, block, male / female workers, wage per worker, OT workers & hours morning / evening, OT rate, area covered | Total workers, total wages, OT amount, total cost. Generate Payroll pays them per gang leader |
| ⚙ | **Job Types → Wage history** | Daily wage + OT rate valid **from date – to date**, for all employee types or one type | Every entry takes the rate in force **on its own date**. A rate without "Date to" closes automatically when a newer one is added and re-opens if that newer one is deleted; overlaps are rejected |
| 4 | **Salary Details (Wage Rates)** + **Salary Payments (Payroll)** + **Generate Payroll** | Period, bonus, advance & other deductions, payment mode, status | **Registered employees:** each working day is paid at **1.** the employee's *Individual work details* for that day, else **2.** the *Job type* wage for that date and employee type. **Day labourers (Daily Labour Count):** one payment per **gang leader** for the period – man-days × wage per worker plus their overtime, exactly as entered each day; these payments show *Paid to: <gang leader>* and lines marked *Daily labour count · <work type>*. Registered employees are never part of a count, so nobody is paid twice. Re-generating keeps bonus, deductions and payment details you typed |
| 6 | **Fertilizer & Field Work** | Date, operation, block, fertilizer / chemical (list narrowed to the operation's input type), quantity, cost per unit (**filled from the Fertilizer / Chemical list, editable**), dosage, method, target pest, workers, wage, area, weather, **next due date** | Input cost, labour cost, total cost (live while typing); dashboard reminder for due rounds |
| 7 | **Product Details (Harvest)** | Date, product, block, harvest round, quantity, quality | – |
| 8 | **Processed Product Details** | Date, product, process, raw quantity, processed quantity, grade, processing cost | Ratio, recovery %, batch number |
| + | **Sales** / **Other Expenses** | Product, quantity, rate (from the product's usual rate), buyer, payment status / category, amount, bill no. | Total amount |
| 5 | **Reports & Analysis** | see below | |
| ⚙ | **Masters** | Job types, Blocks / plots, Products / crops, Fertilizers / chemicals, **Gang leaders / contractors** | |
| ⚙ | **Drop-down lists** | 14 lists: genders, employment types, job categories, crop roles, units, input types, attendance statuses, payment modes / statuses, operations, application methods, process types, expense categories, receipt statuses – each with Malayalam / Hindi / Tamil names | |

Every drop-down in a form ends with **＋ Add new…**: it opens that list's form in a pop-up (e.g. a new fertilizer, gang leader, job type, block or drop-down value) and, once saved, the new item is added and selected – nothing typed on the page is lost, and its cost / wage fill in as usual. (Lists that only staff may change show this entry only to staff.)

Every list screen has search, date range, drop-down filters, totals, pagination, **Excel (CSV)** and **PDF** export, edit and delete.
Every table (lists, Analysis, Report Builder, dashboard, payroll preview …) also has an **in-browser search**: a box that
filters the rows already on the screen across all columns, optional **per-column filters** (text, or `>100`, `<50`, `=0`
for numbers), **click-to-sort** headings and a **"Shown rows" total** of the visible rows – all without asking the server.
Lists let you load 25 – 500 rows per page for it; the server search / filters above still cover all records. Drop-down lists, job types and wage rates can be changed only by *staff* users; everyone can view and export them.

## Reports & Analysis

1. **Dashboard** – workers present today, cost this month, harvest this season, sales vs cost this FY, charts, field work due soon.
2. **Analysis** – any date range, grouped by day, week, month, quarter, calendar year, **financial year** or **crop season**: harvest and processed output per product, processing recovery, total cost / revenue / profit, cost per unit of the main product, cost breakdown, **labour cost by work type**, fertilizer / chemical usage, **last date of every operation per block**, block yield and cost per acre, man-days and attendance summary. Download as **PDF**.
3. **Report Builder** – any module, any column (also of related records), filters on any field, group by any field / period, Sum / Average / Min / Max / Count, cross-tab, chart, CSV / PDF export, saved reports and 16 ready-made reports.

---

## Installation

### Quick install / update (macOS, Linux): `./deploy.sh`
```bash
git clone <repository> plantation_ms && cd plantation_ms
./deploy.sh                      # first time: asks a few questions and writes .env, then installs everything
./deploy.sh --prod               # the live server (DEBUG off, your web address, gunicorn)
./deploy.sh --venv ~/envs/pms    # keep the virtual environment outside the project (remembered)
./deploy.sh --run                # ... and start PMS at the end
git pull && ./deploy.sh          # update: new packages, migrations and static files
```
It finds Python 3.11+, makes the virtual environment (`.venv` by default), installs `requirements.txt`,
writes `.env` from `.env.example` if there is none (an existing `.env` is never changed), creates the
PostgreSQL database if it is missing (the user needs `CREATEDB`), runs `migrate` and `collectstatic`, offers to
make an administrator login and runs the checks. The steps below do the same by hand.

### 1. Requirements
- Python 3.11+
- PostgreSQL 13+

### 2. Create the database
```sql
-- in psql
CREATE USER pms_user WITH PASSWORD 'strong-password' CREATEDB;   -- CREATEDB: needed for demo mode
CREATE DATABASE plantation_db OWNER pms_user;
```
Demo mode creates a second database `plantation_db_demo` automatically the first time it is switched on
(that is why the user needs `CREATEDB`). You can also create it yourself and set `DEMO_DB_NAME`.

### 3. Install & run
```bash
cd plantation_ms
pip install pipenv                   # once
pipenv sync                          # install dependencies from Pipfile.lock
pipenv shell                         # activate environment
# (or: python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt)

cp .env.example .env                 # then edit DB_USER / DB_PASSWORD / ESTATE_NAME ...
python manage.py migrate             # creates tables + the starting drop-down values + labels
python manage.py createsuperuser     # your login
python manage.py runserver 0.0.0.0:8000
```
Open http://localhost:8000 – on your phone use `http://<your-computer-IP>:8000` on the same Wi-Fi
(add the IP to `DJANGO_ALLOWED_HOSTS`). No internet needed at the estate: Bootstrap, icons, Chart.js and
the fonts are bundled in `static/`.

> **Upgrading:** from the previous version (with languages / demo mode) just run `python manage.py migrate`.
> This version adds database indexes for faster lists, reports and payroll: `migrate` creates them (a few seconds, no data is changed). Installed phone/desktop apps pick up the new scripts automatically.
> **This update:** dates are DD/MM/YY everywhere (screens, date boxes with a calendar pop-up, PDF and CSV); Daily Labour Count takes half workers (13.5); processing cost is now per KG and each batch shows its total (input KG x cost per KG). Existing batches get their total calculated by `migrate`.
> **Harvest per person:** enter only the total quantity. For the harvest's picking job the app fetches, for the same date, the people and OT hours from Work Details - Individual (present employees; half day = 0.5; no attendance = full day) and from the Daily Labour Count, and works out in hours (App Settings → hours in a full day, default 8): harvest per hour, per person for a full day and for a full day + OT. `migrate` works this out for your existing harvests. While adding a harvest the same figures are shown live under the form as you type the quantity; the list and Report Builder (preset 'Harvest per person by day') also show the job type, 1 person's OT harvest and the average per person.
> From older versions (before languages) start with an empty database, because the migrations were rebuilt then.

### 4. Languages, renaming and translations
* Users switch language from the drop-down in the top bar (remembered per user).
* **Labels & translations** (staff only, user menu) lists every text in the app – field names, buttons,
  menu items, help texts, messages – with English, Malayalam, Hindi and Tamil columns. Edit any of them;
  the change shows immediately for everybody. *Reset* goes back to the original wording.
  Export to CSV, translate / review in Excel, and import it back.
* The starting Malayalam, Hindi and Tamil texts come from `core/translations.json`. They were machine
  produced – **please have a native speaker review them** (export → correct → import).
* Names of drop-down values (e.g. attendance statuses, operations) are translated in *Drop-down lists*.
* After adding new screens / fields: `python manage.py sync_labels` (also runs automatically after `migrate`).

### 5. Demo mode
User menu → **Demo mode** → *Switch to demo*. The first time, the demo database is created and filled with
18 months of sample data (24 workers, attendance, harvest, drying batches, fertilizer & spray rounds, sales,
expenses, payroll). A yellow banner shows while you are in demo mode; anything added there stays in the demo
data. *Back to my data* returns to your real data, which is never read or changed by demo mode.
Staff can *regenerate* fresh sample data. From the command line: `python manage.py demo_data --reset`.

### 6. App Settings (administrators only)
User menu → **App Settings** (only *superusers* see it):

| Tab | What you can do |
|---|---|
| **Estate profile** | Estate name, address, phone, email, **logo** (top bar, login page, PDFs), currency symbol, first month of the financial year / crop season, prefixes of automatic numbers (EMP0001, PB2610-0001) |
| **Theme** | Pick a ready-made theme (Estate green, Cardamom, Monsoon blue, Coffee brown, Pepper red, Slate) or **your own colours** for the main colour, top bar and page background with the full colour picker (shade square, rainbow strip, ready colours, colour code, the computer's own picker with its colour dropper). Any main / top-bar colour works: text on it turns dark or light by itself. While you pick, the **whole page** is shown in the new colours before you save. Also the font and text size. Each user can still choose a bigger **Text size** for themselves in the user menu |
| **Subscription** | Status, expiry date, **Installation ID**, *Renew with a renewal code*; for the master login also *Make a renewal code*, *Set this system's date by hand* and the history of every change |
| **Security** | Automatic logout after N minutes of inactivity (for shared phones); link to user management (the phone app also has **Download backup** here) |
| **Database** | Use another PostgreSQL database (see below) |
| **Backup & restore** | *Master login only*: backup folder, automatic monthly / yearly backups, **Back up now**, download, **restore** any backup |
| **Activity log** | Who added, changed or deleted which record, and when (filters by user / action / text) |

**Master login.** `python manage.py migrate` creates a *master login* – the supplier's own login – on every installation.
Its user name and password come from `MASTER_USERNAME` / `MASTER_PASSWORD` in `.env`; without `MASTER_PASSWORD` a random
password is printed once in the terminal. Change it later with `python manage.py master_password`. The estate's
administrators can't see or change it (Admin / Users doesn't list it), and the subscription never locks it.

**Subscription – renewal codes.** Each installation has an expiry date (none = never expires; the first one can come
from `SUBSCRIPTION_EXPIRES=YYYY-MM-DD` in `.env`, read once by the first `migrate`).

* After the date there are **15 days of daily warnings** (`SUBSCRIPTION_GRACE_DAYS`): a banner on every page and a
  pop-up once a day; everything still works.
* After that the app is **locked**: pages, reports, CSV / PDF exports and printing still open, but nothing can be saved
  until it is renewed. **No data is ever deleted.** The master login is never locked.
* **Renewing:** the estate sends its *Installation ID* (App Settings → Subscription). The master login (on any system
  with the same `RENEWAL_SECRET`) makes a **renewal code** for that ID and the new date – App Settings → Subscription →
  *Make a renewal code*, or `python manage.py make_renewal_code K7QMA-2XF4R 31/12/2027`. The estate's administrator
  pastes the code (Subscription tab, or **Renew now** in the banner) and the new date is read from it. A code works
  once, only on the installation it was made for, and can't be changed by hand.
* The master login can also set the date by hand (or "no expiry"). Every change is kept in the history.
* `RENEWAL_SECRET` must be the same on your own system and on every client's system (at least 16 characters, keep it
  secret). Without it codes can't be made or used.

**Backup & restore (master login).** The whole database is backed up automatically at the start of every month and
every year (checked every 15 minutes while the app runs; `python manage.py run_backups` does the same from cron /
launchd). Files go to the backup folder (`BACKUP_DIR`, default `backups/` in the project – a folder outside the project
or an external drive is safer):

```
monthly/pms_backup_2026-12.dump   yearly/pms_backup_2026.dump   manual/…   before-restore/…
```

They are PostgreSQL dumps (`pg_dump`, restored with `pg_restore`); if `pg_dump` can't be found (set `PG_BIN_DIR`), the
app's own JSON format is used instead. **Restore** replaces all records, users, labels and estate settings with the
backup's; a safety backup is made first. The master login, the subscription, the theme and the backup settings stay as
they are. The demo data is never in a backup.

**Database.** App Settings → Database can point the app at another PostgreSQL database (name, password; empty boxes use
the `.env` values). The choice is kept in `database.local.json` (never committed); if that database can't be reached
when the app starts, the `.env` database is used and the tab says why.

### 7. Server settings (`.env`)
| Setting | Default | Meaning |
|---|---|---|
| `TIME_ZONE` | Asia/Kolkata | |
| `SESSION_COOKIE_NAME`, `CSRF_COOKIE_NAME` | pms_sessionid, pms_csrftoken | login / form cookie names, so they don't clash with other sites on the same domain (e.g. several subdomains behind one tunnel) |
| `ESTATE_NAME`, `CURRENCY_SYMBOL`, `FINANCIAL_YEAR_START_MONTH`, `CROP_SEASON_START_MONTH`, `EMPLOYEE_CODE_PREFIX`, `BATCH_NO_PREFIX` | My Cardamom Estate, ₹, 4, 8, EMP, PB | **starting values only** – copied into App Settings by the first `migrate`; change them in App Settings afterwards |
| `MASTER_USERNAME`, `MASTER_PASSWORD` | master, random | the master login made by the first `migrate` |
| `RENEWAL_SECRET` | – | secret for renewal codes: the **same** value on your system and every client's |
| `SUBSCRIPTION_EXPIRES` | – (no expiry) | first expiry date (YYYY-MM-DD), read once by the first `migrate` |
| `SUBSCRIPTION_GRACE_DAYS` | 15 | days of daily warnings after the expiry date, then locked |
| `SUPPORT_CONTACT` | Mentors Soft Tech | who to contact for a renewal (shown to the estate) |
| `BACKUP_DIR` | `backups/` in the project | folder for the automatic and manual backups |
| `PG_BIN_DIR` | – | folder with `pg_dump` / `pg_restore` if they aren't found by themselves |
| `BACKUP_AUTO` | True | make the monthly / yearly backup automatically while the app runs |
| `DEMO_DB_NAME` | `<DB_NAME>_demo` | demo database |
| `DB_ENGINE=sqlite` (+ `SQLITE_PATH`, `SQLITE_DEMO_PATH`) | – | try the app without PostgreSQL |

### 8. Users
**Admin / Users** (user menu) creates logins. *Superusers* (administrators) can do everything including App Settings.
Users with *Staff status* can change drop-down lists, job types, wage rates and labels; others can enter daily data,
see reports and export.

### 9. Production deployment (summary)
```bash
# .env
DJANGO_DEBUG=False
DJANGO_SECRET_KEY=<long random string>        # required when DEBUG is False
DJANGO_ALLOWED_HOSTS=pms.yourdomain.com
DJANGO_CSRF_TRUSTED_ORIGINS=https://pms.yourdomain.com

python manage.py collectstatic
gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3
```
Put Nginx (or Caddy) in front for HTTPS and to serve `/static/` from `staticfiles/`.
Backups: App Settings → Backup & restore (master login), or from cron: `python manage.py run_backups`.

---

## Recommended daily routine
1. **Morning** – *Mark Daily Attendance* (one screen, all workers).
2. **Evening** – *Daily Labour Count* for each gang of day labourers (with its gang leader), and *Individual* work for registered staff paid differently.
3. Picking days – *Product Details (Harvest)*; after drying *Processed Product Details*.
4. Fertilizer / spray rounds – *Fertilizer & Field Work* with **next due date** (shows on the dashboard).
5. Month end – *Generate Payroll*, add advances / bonus, mark paid, print / download payslips.

> **Avoid counting labour twice.** Labour cost in the analysis = Work Details (individual) + Daily Labour Count
> + any wage entered in Fertilizer & Field Work. If a gang is already recorded in *Work Details*, leave the
> wage in the field-work entry at 0. Payroll is the cash-paid view of the same labour and is not added again.

## Project structure
```
config/        settings (.env), urls
core/          App Settings (models, forms, theme in appsettings.py, subscription.py + renewal_codes.py, master
               login in master.py, backups.py, activity log in audit.py), languages & labels (i18n.py, Label table, translations.json), demo mode (demo.py, dbrouter.py),
               PDF engine (pdf.py), CSV export helper, middleware
estate/        models (lookups, masters, workforce, operations), generic CRUD, attendance, payroll,
               demo data generator, migrations (0002 = starting drop-down values), tests
  registry.py  one entry per module → menu, list columns, filters, totals, exports, report datasets
reports/       dashboard, analysis (analytics.py) and report builder (builder.py)
templates/     Bootstrap 5 responsive templates;  static/  css, js, vendor libraries, fonts
```
Adding a module = a model + one `ModuleConfig` in `estate/registry.py`, then `makemigrations` / `migrate`.
It gets list / add / edit / delete / CSV / PDF screens, a menu item, translatable labels and a Report Builder data source.

Run tests: `python manage.py test` · lint / format: `ruff check . && ruff format .`
