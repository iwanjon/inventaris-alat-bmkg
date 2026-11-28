# Testing Guide

How to test Sistem Inventaris Alat BMKG, automatically and by hand. To install the app, see
[README.md](README.md).

| I want to test | Section | Time |
|---|---|---|
| Backend, automatically | [3](#3-backend-tests) | 6 minutes |
| Backend API, by hand | [6](#6-test-the-api-by-hand-swagger) | as you like |
| Frontend, quick checks | [7](#7-frontend-quick-checks) | 1 minute |
| Frontend, in a real browser, automatically | [8](#8-frontend-browser-tests) | 5 minutes |
| Frontend, by hand | [9](#9-test-by-hand-in-the-browser) | 30 minutes |

> **Warning:** the automated tests **delete everything** in the database you point them at.
> Use an empty test database only. The tests refuse to run unless the database name ends in
> `_dummy` or `_test`.

---

## 1. What you need

| Item | Notes |
|---|---|
| MySQL 8 | Tested with 8.0.43 |
| Python environment | conda `invent315` (Python 3.15) |
| An empty test database | for example `invent_dummy` |
| Node.js 18 or 20+ | frontend tests (tested with 24) |
| Microsoft Edge or Chrome | frontend browser tests |

The tests don't read your database or email settings from `backend/.env`. No email is really sent.

## 2. One-time setup

Create the test database if you don't have it:

```sql
CREATE DATABASE invent_dummy CHARACTER SET utf8mb4;
```

Then create your local test settings file:

```powershell
cd backend
Copy-Item tests\test.env.example tests\test.env
```

Open `backend\tests\test.env` and put in your MySQL user and password:

```
TEST_DATABASE_URL=mysql+mysqlconnector://root:YOUR_PASSWORD@localhost:3306/invent_dummy
```

`test.env` is ignored by git, so your password isn't committed. If the password contains
characters such as `@` or `#`, URL-encode them (`@` becomes `%40`).

If the environment is new, install the packages:

```powershell
conda activate invent315
pip install -r requirements_315_win11.txt
```

## 3. Backend tests

```powershell
conda activate invent315
cd backend
python -m pytest
```

The full run takes about 6 minutes. Expected result:

```
358 passed, 14 xfailed
```

- **passed**: behaves correctly.
- **xfailed**: a known, unfixed bug (see [BACKLOG.md](BACKLOG.md)). This is expected.
- **failed**: something is broken. Read the message below it.

The tests run the database migrations first, so they also check that `alembic upgrade head` works.

### Run only part of the tests

| Command | Runs |
|---|---|
| `python -m pytest tests/test_borrow_and_return.py` | one file |
| `python -m pytest -k extension` | tests with "extension" in the name |
| `python -m pytest -x` | stops at the first failure |
| `python -m pytest -v` | prints every test name |
| `python -m pytest tests/test_known_issues.py --runxfail` | shows why each known bug fails |

## 4. What each file checks

| File | Checks |
|---|---|
| [test_auth_and_access.py](backend/tests/test_auth_and_access.py) | Login, tokens, and which endpoints work without login |
| [test_master_data.py](backend/tests/test_master_data.py) | Borrowers, officers, UPT, users, duplicates, activity log |
| [test_inventory.py](backend/tests/test_inventory.py) | Units, serial numbers, quantity changes, Excel import, photo upload |
| [test_serial_numbers.py](backend/tests/test_serial_numbers.py) | Units with and without serial numbers, import, and the data update |
| [test_borrow_and_return.py](backend/tests/test_borrow_and_return.py) | Borrow, approval, extension, return, archive |
| [test_handover_and_maintenance.py](backend/tests/test_handover_and_maintenance.py) | Handover to UPT, maintenance, unit status |
| [test_documents_and_reminders.py](backend/tests/test_documents_and_reminders.py) | PDF, dashboard, email reminders, P3 and P4 |
| [test_concurrency.py](backend/tests/test_concurrency.py) | Many people acting at the same moment |
| [test_performance.py](backend/tests/test_performance.py) | P1 and P2: query counts and paging |
| [test_performance_fixes.py](backend/tests/test_performance_fixes.py) | PERF fixes: waiting requests, reminders, batched writes, thumbnails, cleanup, compression |
| [test_security.py](backend/tests/test_security.py) | Public reading and admin-only changes, sessions, uploads, headers, `clear_data.py` |
| [test_known_issues.py](backend/tests/test_known_issues.py) | One test per unfixed backend bug |

Shared setup is in [conftest.py](backend/tests/conftest.py) and helper functions are in
[helpers.py](backend/tests/helpers.py).

**Not covered:** a real mail server, a real load of many users (PERF-01 was checked with a separate
trial), speed in seconds (the tests count database commands instead), and
many screen actions (see sections 8 and 9).

## 5. Writing a new test

Each test starts with an empty database containing only roles, statuses and the admin account.

```python
from helpers import day

def test_borrowed_item_is_not_available(api):
    unit = api.component(quantity=2)                 # unit with 2 items
    item = unit["item_ids"][0]

    api.borrowed(unit, [item])                       # borrow and approve

    assert api.item_status(item) == "Borrowed"
```

Useful fixtures: `api` (logged in as admin), `client` (not logged in), `db` (database session),
`mailbox` (emails the app tried to send).

When you fix a known bug, its test reports **XPASS** as a failure. Remove the `@known_bug(...)`
line above it so it becomes a normal test.

When you add an endpoint, `test_auth_and_access.py` expects it to require login. If it should be
public, add it to `PUBLIC_ROUTES` in that file.

## 6. Test the API by hand (Swagger)

Use this to try one endpoint without the screens. Start the backend against the test database as
shown in [section 9](#start-the-app-against-the-test-database), then:

1. Open http://localhost:8001/health. Expected: `{"status":"ok","database":"connected"}`.
2. Open http://localhost:8001/docs.
3. Click **Authorize**, enter `admin` / `admin123`, and click **Authorize** again.
4. Open an endpoint, click **Try it out**, fill the fields, and click **Execute**.

A short round trip to try:

| Step | Endpoint | Body | Expected |
|---|---|---|---|
| Add a unit without serial numbers | `POST /api/v1/inventory/components` | `{"item_name":"Kabel","brand":"B","model":"M","procurement_year":2024,"procurement_month":1,"division":"Tsunami","total_quantity":3,"has_serial_number":false}` | 201 |
| The same with serial numbers required | same | remove `has_serial_number` | 400, serial number required |
| Add 2 more items | `POST /api/v1/inventory/components/{id}/items` | `{"quantity":2}` | 201, quantity 5 |
| List items | `GET /api/v1/inventory/components/{id}/items` | | 5 items |

To check that an endpoint needs login, click **Logout** in the Authorize window and run it again.
Compare with the list of public endpoints in
[test_auth_and_access.py](backend/tests/test_auth_and_access.py).

## 7. Frontend quick checks

No server or database needed. Run once first: `cd frontend; npm install; cd e2e; npm install`.

| Command (from `frontend`) | Checks | Expected |
|---|---|---|
| `npm run build` | The code builds | `built in ...` |
| `node e2e/node_modules/eslint/bin/eslint.js --config e2e/eslint.config.js src` | Missing imports and undefined names | no output |
| `node --test e2e/fetchAll.test.mjs` | Loading all pages for exports | 4 tests pass |
| `node e2e/loopback_check.mjs` | This computer delivers large responses | `Baik` |
| `npm audit` | Known problems in libraries | fix or record what it reports |

## 8. Frontend browser tests

These open the app in Microsoft Edge (no window appears). They use the same test database and
**erase it**. They take about 5 minutes.

```powershell
conda activate invent315
cd frontend\e2e
npm install                  # first time only
python run.py                # all
python run.py SN-RULE        # only checks whose name contains SN-RULE
```

Expected result: `36/36 lulus`. Close anything using ports 8011 and 8091 first. To use Chrome
instead, run `$env:UI_BROWSER = "chrome"` first.

| Name starts with | Checks |
|---|---|
| `FE-04`, `FE-05` | Every entry can be found in the dropdowns; history is complete |
| `FE-06`, `FE-13`, `FE-14`, `422` | Error and success messages appear |
| `FE-07` | Default date before 07:00 WIB |
| `FE-08` | Login renewal and expired sessions |
| `FE-10`, `CSV` | Excel, PDF and CSV exports |
| `FE-11` | Editing a unit with quantity 0 |
| `SN-ALL` | Check all and uncheck all serial numbers |
| `SN-RULE` | Units with and without serial numbers |
| `BUG-11` | Borrower search with filter |
| `PUBLIK` | Read pages work without login, show no manage buttons; admin pages ask for login |
| `SEC-` | Security fixes: log out, own account |
| `PERF-` | Long lists shown in steps, export libraries loaded late, small photos, saving from the new dropdowns |
| `semua halaman` | Every main page opens without errors |

The checks are in [ui.test.mjs](frontend/e2e/ui.test.mjs). To add one, copy an existing
`await check("name", async (page) => { ... })` block.

If checks fail with a timeout, and different ones each time, run `node loopback_check.mjs` in the
same folder. See "Large transfers stall" in section 11. On the development computer the export check
(`FE-10`) sometimes fails for this reason.

## 9. Test by hand in the browser

The automated tests cover only part of the screens, so do this before releasing.

### Start the app against the test database

Terminal 1 (backend). These variables apply only to this terminal and override `.env`:

```powershell
conda activate invent315
cd backend
$env:DATABASE_URL = "mysql+mysqlconnector://root:YOUR_PASSWORD@localhost:3306/invent_dummy"
$env:SMTP_ENABLED = "false"
$env:UPLOAD_DIR = "$env:TEMP\inventaris-manual-test"   # keeps test files out of real uploads
alembic upgrade head
python seed.py
uvicorn app.main:app --reload --port 8001
```

Terminal 2 (frontend):

```powershell
cd frontend
npm install
npm run dev
```

Open the address Vite prints. Log in with `admin` / `admin123`. Close terminal 1 afterwards so
the test settings are gone.

The frontend forwards requests to port 8001 by default. If your `frontend/.env` sets a different
`VITE_BACKEND_URL`, use that port in terminal 1.

### Checklist

| # | Do this | Expected | Result |
|---|---|---|---|
| 1 | Log in with a wrong password, then the right one | Error, then the dashboard | |
| 2 | Add a unit with 3 serial numbers | Appears with 3 available | |
| 3 | Add a unit with a photo | Photo shows on the detail page | |
| 4 | Download the Excel template, fill one sheet, import it | One unit imported | |
| 5 | Add an officer and a borrower | Both appear in lists, and in dropdowns when you type the name | |
| 6 | Create a borrow with 2 items | Status "Menunggu", items "Ditahan" | |
| 7 | Download its PDF, upload it as the signed document, approve | Status "Dipinjam" | |
| 8 | Request an extension and approve it | Return date changes | |
| 9 | Create a return, then reject it | Borrow stays "Dipinjam" | |
| 10 | Create a new return with one damaged item, upload, verify | Borrow "Dikembalikan", item "Rusak" | |
| 11 | Create a handover, upload the document, complete it | Items "Dilimpahkan", quantity drops | |
| 12 | Start maintenance on a damaged item, then complete it | Item "Tersedia" | |
| 13 | Type a serial number longer than 100 characters in a unit | A readable error, no blank screen | |
| 14 | Open dashboard, activity log and each list page | Loads quickly, numbers make sense | |
| 15 | Export a list to PDF and Excel | Files open and match the screen | |
| 16 | Log out, then open the borrow list and a unit page | They open, without add, edit or delete buttons | |
| 17 | Add a unit with "Ya" and leave one serial number empty or type `-` | It refuses to save | |
| 18 | Add a unit with "Tidak" and quantity 10 | No serial inputs; 10 items "Tanpa SN" | |
| 19 | "Tambah Barang" on that unit | Asks only for a quantity | |
| 20 | Import a new Excel template with "Pakai SN" = "Tidak" and an empty serial table | Unit imported | |
| 21 | In a borrow, "Pilih semua", uncheck two, add | The right number is added | |
| 22 | Press "CSV" on Unit Inventaris and Daftar Barang after searching | The file holds all matching rows | |
| 23 | Replace a signed document, then open it | The new file opens | |
| 24 | In each dropdown, type part of a name, choose it, then clear it with ✕ | The choice shows, and clears | |
| 25 | Open a unit with more than 100 items | 100 rows and a "Tampilkan ... lagi" button | |
| 26 | Change your own password on the admin screen or Swagger | You must log in again | |

Items that currently fail or look odd are listed in [BACKLOG.md](BACKLOG.md).

## 10. Before updating the real system

1. Back up the real database.
2. Run the automated tests. Continue only if nothing **failed**.
3. Run `alembic upgrade head` on the real database, then `alembic current` (must show `(head)`). This is required for the current code.
4. Restart the backend, rebuild the frontend (`npm run build`).
5. Once, run `python make_thumbnails.py` in `backend` (small pictures for older photos).
6. Repeat checklist steps 1, 6, 7, 10 and 18 on the real system.

## 11. Troubleshooting

| Message or problem | Fix |
|---|---|
| `TEST_DATABASE_URL belum diisi` | Create `backend\tests\test.env` (section 2) |
| `DITOLAK: database ... tidak berakhiran` | Use a database named `..._dummy` or `..._test` |
| `Access denied for user` | Check the user and password in `test.env` |
| `Unknown database` | Create the database (section 2) |
| `Can't connect to MySQL server` | Start the MySQL service |
| `No module named ...` | `conda activate invent315`, then install requirements |
| Tests hang | Close other programs using the test database, such as an open transaction in MySQL Workbench |
| Run was interrupted | Just run again; each test cleans the database first |
| Large transfers stall: `loopback_check.mjs` says `BERMASALAH` | This computer, not the app, loses some large answers on `localhost`. Pause antivirus web protection (AVG on the development PC is the suspect) and check again. See OPS-12 in [BACKLOG.md](BACKLOG.md) |
