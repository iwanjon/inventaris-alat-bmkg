# Production Setup

How to run Sistem Inventaris Alat BMKG on a server: HTTPS, a web server in front, no development
servers, a limited database account, and backups.

> These files were prepared on a development PC. The Windows start script and both backup scripts
> were tried there against a test database. **The nginx configuration, the Linux service and the
> MySQL account script have not been tried.** Test everything on a staging server first.

## Layout

```
Browser ──HTTPS──> web server (nginx) ──> frontend/dist  (static files)
                           └────────────> uvicorn on 127.0.0.1:8001 ──> MySQL
```

| File | Purpose |
|---|---|
| [nginx.conf.example](nginx.conf.example) | HTTPS, static files, proxy, security headers, compression |
| [run_backend.ps1](run_backend.ps1) | Start the backend on Windows |
| [inventaris-backend.service](inventaris-backend.service) | Backend as a Linux service |
| [mysql-user.sql.example](mysql-user.sql.example) | Database accounts without root rights |
| [backup.ps1](backup.ps1), [backup.sh](backup.sh) | Daily backup of the database and uploads |

## 1. Database

1. Create the database (see [README.md](../README.md)).
2. Edit and run `mysql-user.sql.example` as a MySQL administrator.
3. Allow MySQL connections from this computer only.

## 2. Backend

Create `backend/.env`:

```env
DATABASE_URL=mysql+mysqlconnector://inventaris:PASSWORD@localhost:3306/inventaris_bmkg
SECRET_KEY=...            # python -c "import secrets; print(secrets.token_urlsafe(48))"
DEBUG=false
BASE_URL=https://inventaris.example.go.id
PREFIX_DEPLOY_PATH=
```

Add the SMTP settings from the README. Let only the service account read this file.

Each backend process holds up to `DB_POOL_SIZE` + `DB_MAX_OVERFLOW` database connections
(10 + 20). With the two processes in these examples that is 60, below the MySQL default limit of
151. If you add processes, check this sum.

To remove old logs automatically, set `ACTIVITY_LOG_RETENTION_DAYS` and
`EMAIL_LOG_RETENTION_DAYS` (default 0: keep everything).

```bash
python -m venv /opt/inventaris/venv                 # Windows: use a conda environment
/opt/inventaris/venv/bin/pip install -r requirements.txt   # see the note below
cd /opt/inventaris/backend
alembic upgrade head
python seed.py                                      # first installation only
python make_thumbnails.py                           # once, if photos already exist
```

The code is tested with `requirements_315_win11.txt` (Python 3.15). The older `requirements.txt`
has not been tested with the current code and contains libraries with known problems (S4 in
the internal audit report).

Start it:

- **Linux:** install `inventaris-backend.service`.
- **Windows:**
  `powershell -File deploy\run_backend.ps1 -Python C:\path\to\envs\invent315\python.exe`.
  To start it with the computer, use Task Scheduler or a service wrapper.

Change the `admin` password straight away (README, "Akun awal").

## 3. Frontend

`frontend/.env` before building:

```env
VITE_APP_BASE_PATH=/
VITE_API_BASE_URL=/api/v1
```

```bash
cd frontend
npm ci
npm run build          # result: frontend/dist
```

## 4. Web server

1. Get a TLS certificate for your server name.
2. Copy `nginx.conf.example`, change the server name and paths, run `nginx -t`, then reload.
3. Open only ports 80 and 443 in the firewall.

**Under a sub-path** (such as `/inventaris-app/`): set `VITE_APP_BASE_PATH` and
`PREFIX_DEPLOY_PATH`, serve `dist` under that path, and keep forwarding `/uploads/` at the top
level, because document links use it. The example file covers a whole server name only.

## 5. Backups

Create the option file described at the top of the backup script, outside the application folder,
readable only by the account that runs the backup. Then schedule the script daily.

Copy backups to another machine, and **try restoring one**:

```bash
mysql -u root -p inventaris_restore < db-inventaris_bmkg-YYYYMMDD-HHMMSS.sql
```

## 6. Check after installing

| Check | Expected |
|---|---|
| `http://your-server` | Redirects to `https://` |
| `https://your-server/health` | `database: connected` |
| `https://your-server/docs` | Not found |
| `https://your-server/api/v1/borrowers` without login | The list (public by design, S1) |
| `https://your-server/api/v1/users` without login | 401 |
| Port 8001 from another computer | No connection |
| Log in, open a unit photo and a signed document | Both open |
| The backup script | Creates a database file and an uploads archive |

## Known limits

Read the internal audit report (AUDIT.md, kept out of git on purpose) before going live. The read pages are public, including personal data:
decide whether the server should be reachable from outside your network. Speed and load were
measured only on the development PC; measure again on the server.
