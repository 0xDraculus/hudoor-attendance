# Hudoor

**Local attendance reporting for ZKTeco iFace950 Plus terminals.**

Hudoor imports attendance events into a local database and presents them in an Arabic right-to-left dashboard. Operators can trace a late arrival, early departure or absence back to the original punches and export daily detail and period totals in one Excel workbook.

[Server guide](hudoor/README.md) · [Windows guide in Arabic](READ_ME_AR.txt) · [Hardware acceptance checklist in Arabic](hudoor/ACCEPTANCE_AR.md) · [Tests](hudoor/tests/)

## Try it without a terminal

Start in a fresh copy with Python 3.11 or newer. The simulator uses a separate database and generates sample employees and punches on its first launch.

```sh
cd hudoor
python -m venv .venv
```

Activate the environment with `.\.venv\Scripts\Activate.ps1` in PowerShell or `. .venv/bin/activate` on Linux. Then run the following commands.

```sh
python -m pip install -r requirements.txt
python configure.py --mock
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers
```

Open [the local login page](http://127.0.0.1:8000/login). Sign in as `admin` with the password printed during configuration. Review a sample employee's raw events alongside the daily report, then export the period to Excel. Keep this test profile separate from live records.

## Use the Windows live launcher

The Windows launcher starts with no configured device on a fresh installation. You can also [run the server directly](hudoor/README.md#start-a-new-live-server).

1. Install Python 3.11 or newer. Wait for any running sync to finish, stop the old server and back up the existing profile.
2. Download the project using **Code → Download ZIP**. Extract the entire folder, then double-click [START_LIVE.cmd](START_LIVE.cmd). Keep the script alongside `live.py` and the `hudoor` folder.
3. For a fresh installation, type `NEW` and create an administrator password. The new profile stays under `%LOCALAPPDATA%\Hudoor\Desktop\Live`. To reopen a compatible desktop profile, drag its folder containing `.env` onto `START_LIVE.cmd`. Keep the console open and sign in at the address it prints.
4. Choose **Devices → Add device**. Enter your own terminal address, port, branch and connection key. Save the device, test the connection and compare the serial number with the terminal. The terminal's **Comm Key** and the web administrator password serve different purposes. Enter the configured device key only in the local application.
5. Run **Sync now** during a quiet period. Check the counts in **Sync history** and verify employee IDs, start dates and shifts before interpreting absences.

> **Hardware support**  
> The adapter uses direct TCP communication through `pyzk` on port 4370. An open port alone cannot confirm firmware compatibility. Complete the [acceptance checks](hudoor/ACCEPTANCE_AR.md) on an authorized terminal. PUSH-only devices require a different integration.

## Recover an existing profile

When a startup message reports a key mismatch, first locate the original `.env` that belongs to that database. Preserve the original files. Regenerating `SECRET_KEY` would leave previously encrypted terminal keys unreadable.

If the launcher offers `COPY`, check both paths before accepting. It creates a separate working database and keeps the original. Re-enter affected device keys in the working copy and retest each terminal. Future events are saved in that copy. If a working copy already exists, restore the configuration used to create it. See the [recovery guide](hudoor/README.md#backup-and-recovery).

## Explore the implementation

| Component | Responsibility |
| --- | --- |
| [Terminal adapter](hudoor/app/terminals.py) | Connects to terminals and supplies simulated responses for development |
| [Import service](hudoor/app/sync.py) | Selects events, avoids duplicates and records results for each device |
| [Attendance rules](hudoor/app/report.py) | Calculates workday status from shifts, holidays and accepted punches |
| [Excel export](hudoor/app/excel.py) | Builds right-to-left worksheets for detail and summary views |
| [Windows launcher](live.py) | Selects the operator profile, checks the database and starts the server |

## Test and package

With the virtual environment active, run `python -m pip install -r requirements-test.txt` and `python -m pytest -q` from `hudoor/`. Tests use temporary storage and simulated terminal traffic.

The repository ships the source and the Windows start script. To build an optional standalone launcher locally, review [the package manifest](hudoor/PROJECT_TREE.txt) and run `python packaging/windows/build.py` from the repository root. The build writes `dist/RUN_HUDOOR_LIVE.cmd`. A fresh build is required after source changes.

Keep profiles, device credentials, attendance databases, backups and employee reports out of Git and issue attachments.
