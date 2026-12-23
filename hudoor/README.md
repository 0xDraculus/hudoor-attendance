# Hudoor server guide

[Project overview](../README.md) · [Configuration template](.env.example) · [Hardware acceptance in Arabic](ACCEPTANCE_AR.md) · [File manifest](PROJECT_TREE.txt)

Run the FastAPI application with Python 3.11 or newer, one Uvicorn worker and one scheduler. Docker uses Python 3.12. SQLite is the default database. This server pulls records from compatible terminals over TCP. It has no ADMS receiver or migration tool for earlier products.

All commands below assume the `hudoor` directory. Use the [Windows instructions](../README.md#use-the-windows-live-launcher) for an existing desktop installation. The launcher selects a profile and forces live mode for its own process.

## Prepare an isolated environment

```sh
python -m venv .venv
```

In PowerShell, run `.\.venv\Scripts\Activate.ps1`. Alternatively, use `.\.venv\Scripts\python.exe` in place of `python` below. On Linux, run `. .venv/bin/activate`.

```sh
python -m pip install -r requirements-test.txt
python -m pytest -q -s
```

The tests use temporary databases. The large import check times insertion and re-import of 50,000 events, including the database transaction. Terminal transfer time is outside that measurement. The uniqueness rule combines device identity, employee code and timestamp.

For a demo, use a fresh directory and run `python configure.py --mock`. Start Uvicorn with the command below. A new mock database seeds two simulated terminals. Keep the demo and live configurations in separate directories.

## Start a new live server

1. Install `requirements.txt` if you skipped the test dependencies. The test requirements already include them.
2. Run `python configure.py --live` once in a new installation. Save the generated administrator password and protect the new `.env`. Existing profiles require their original configuration.
3. Review `ALLOW_NETWORKS`, `TZ` and the remaining settings before connecting a terminal. Restrict outbound TCP access to approved devices on port 4370.
4. Start one process and open [the login page](http://127.0.0.1:8000/login).

```sh
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers
```

Do not run a direct server and a container against the same database at the same time. Disable automatic code reload for live use. Record the package versions from the tested environment with `python -m pip freeze`.

## Docker deployment

Start from a separate checkout. Use the test image to check the environment first.

```sh
docker build --target tests -t hudoor-tests .
docker run --rm hudoor-tests python -m pytest -p no:cacheprovider -q -s
```

Create a new configuration with `python configure.py --live`. If Python is unavailable on the host, run this alternative from PowerShell.

```powershell
docker run --rm -v "${PWD}:/work" -w /work python:3.12-slim python configure.py --live
```

Review the settings, then run `docker compose up -d --build`. After editing `.env`, use `docker compose up -d --force-recreate`. The service stores data in a named volume and publishes only the web port. Preserve the data volume during upgrades.

## Configuration

| Setting | Behavior |
| --- | --- |
| `TZ` | Defaults to `Asia/Baghdad`. Use the same time zone for all terminals. An existing database checks its stored mode, time zone and schema version. |
| `SYNC_TIME` and `SCHEDULER` | Daily sync defaults to 17:30 local time. Set `SCHEDULER=false` to disable it. |
| `WEEKEND` | `4,5` means Friday and Saturday, with Monday numbered 0. Leave empty for no excluded weekdays. |
| `DEBOUNCE_MINUTES` | The default ignores repeat events within two minutes of the last accepted punch, including the boundary. |
| `DELAY_POLICY` | `full` counts the whole delay once grace is exceeded. `after_grace` counts only the excess. |
| `VERIFY_SOURCE` and `VERIFY_CODES` | Control the fallback field and the mapping from terminal codes to verification methods. Verify with known samples. |
| `ALLOW_NETWORKS` | Comma-separated CIDR ranges. Narrow the example ranges to the authorized terminal network. |
| `BIND_IP` and `WEB_PORT` | Compose publishes the dashboard on `127.0.0.1:8000` by default. For a direct server, set the Uvicorn host and port explicitly. |
| `ALLOWED_HOSTS` | Use hostnames or IPs without ports. Retain `127.0.0.1` for the health check. |
| `COOKIE_SECURE` | Enable when serving over HTTPS. For remote administration use a TLS reverse proxy on a restricted management network. |
| `USE_CDN` | Mock configuration enables optional CDN resources. Live mode defaults to local styling and scripts. |
| `DATABASE_URL` | Leave empty for local `data/mock.sqlite3` or `data/live.sqlite3` in WAL mode. Keep SQLite on a local disk. |
| `HUDOOR_DESKTOP` | The Windows launcher enables desktop live mode. Leave disabled for a standalone server. |
| `HUDOOR_TERMINAL_IP` | Leave empty to register devices manually. An optional authorized IPv4 address in the local desktop profile creates a one-time terminal entry on TCP 4370. Review the connection key and verify the serial number before syncing. |

## Verify the first import

Test one authorized terminal. Match its serial number, firmware, clock and record counts with the device display before accepting a report. Reading a full event buffer may briefly interrupt punch collection, so schedule it outside busy entry periods.

- Each employee code must identify the same person on all terminals. The roster retains per-device names and privilege numbers. Biometric templates, employee passwords and card numbers are excluded from the application roster.
- The app prefers `verify_mode`. Otherwise it uses `status` or, with `VERIFY_SOURCE=punch`, the punch field. Some firmware uses that field for direction. Defaults map 15 to face, 1 to finger, 4 to card and 3 or 0 to PIN. Remove ambiguous codes so they remain unknown. Changing the mapping affects new imports only. Raw fields remain available.
- A date filter includes both endpoints. The adapter reads the full buffer before filtering events and imports the user roster separately. Importing leaves the terminal log in place. A failed device transaction rolls back independently. History records fetched, selected and inserted counts.
- The scheduler runs while the server is active. A busy device operation can cause a scheduled run to be skipped. In Windows desktop mode, scheduled reads require a known serial number. Run a manual sync after downtime or a missed run.

## Interpret attendance

The first import uses an employee's earliest event in the batch as the start date, or today if no event is available. Check assignments and the default shift. Manual edits protect names and start dates from subsequent automatic changes.

| Situation | Report behavior |
| --- | --- |
| Two or more accepted events | First and last punches across terminals define elapsed time, including breaks. Shifts must end on the day they begin. |
| One punch | No departure is inferred. An incomplete record appears after the shift ends. |
| No punches | The day remains pending until the shift ends. Confirm that all terminals have synced before acting on an absence. |
| Arrival after grace | For an 08:30 start, 15 minutes of grace and an 08:50 arrival, `full` reports 20 minutes and `after_grace` reports 5. Partial minutes round up. |
| Holiday | Excluded from expected workdays and absences. Recorded work time remains visible. |

A day can show both a late arrival and an early departure. The regular-attendance filter is narrower than the attendance total. Totals follow the selected filters and can include pending workdays. Branch reports can overlap when a person uses multiple entrances. Use an unfiltered report for organization-wide totals. Archive the approved Excel workbook because later edits to shifts, holidays or active status can change historical calculations.

## Backup and recovery

Attendance records contain personal information. Restrict access to the data folder, reports and backups. Keep the matching `.env` in separate protected storage. The administrator password hash and the key used to protect terminal credentials are independent.

- **Standalone SQLite** — Run `python backup.py` from the intended live profile. The script creates and checks a consistent copy under the database's adjacent `backups` folder.
- **Windows launcher** — Confirm the active database path in the console. After the sync finishes, stop the server and preserve the full data directory. If the launcher offers `COPY` for unreadable credentials, it creates a separate working database, normally `data/Hudoor-LIVE/live.sqlite3`. Keep the original. Re-enter affected Comm Keys and test each terminal in the copy.
- **Docker** — Run the following commands and move the resulting backup to protected storage outside the host.

```sh
docker compose exec attendance python backup.py
docker compose cp attendance:/srv/hudoor/data/backups ./backups
```

To restore, stop the service and place a consistent copy in a fresh data directory as `live.sqlite3`. Use the matching encryption key, schema version and time zone. Keep unrelated WAL and SHM files out of the directory. Test the restore in isolation.

For a password reset, run `python configure.py --reset-password`, replace only `ADMIN_HASH` in the active `.env` and restart the service or recreate its container. Preserve `SECRET_KEY` so existing terminal credentials remain readable.

## Limits and references

The SQLAlchemy path accepts a `postgresql+psycopg` URL with `psycopg[binary]` installed. Add the dependency before building the image. Switching the URL does not migrate SQLite records. PostgreSQL, Docker, the Windows launcher and physical hardware need separate validation in the target environment. Keep a single worker and replica.

[pyzk source](https://github.com/fananimi/pyzk) · [pyzk API](https://pyzk.readthedocs.io/en/latest/zk.html) · [Device reference](https://zkteco.ps/download-file/3402)
