# GRC_automation_risk_form

Playwright (Python) automation for MetricStream GRC: extend a form, add fields, extend the
infolet and the report to show the new fields.

## Prerequisites

- Windows with Python 3.12 (`py -3.12 --version`)
- Network access to the MetricStream server (the default is `https://192.168.0.148:8085`)
- A MetricStream user that can open Settings > Configuration

## Setup (Windows)

```powershell
git clone https://github.com/Akshay-1999/GRC_automation_risk_form.git
cd GRC_automation_risk_form
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
copy .env.example .env   # then fill in GRC_USERNAME / GRC_PASSWORD
```

`.env` holds credentials and is git-ignored: never commit it.

## Running

Activate the virtual environment first (`.venv\Scripts\activate`), or call
`.venv\Scripts\python` directly.

```powershell
python main.py            # sign in only
python main.py --list     # list available steps
python main.py login         # run named steps; each step's prerequisites run first
python main.py open_form     # sign in, then open (or first extend) the form
python main.py add_fields    # ...then add the fields (preview: nothing is saved)
python main.py publish_form  # ...then validate, save and publish (changes the server)
```

Settings in `.env`:

| Key | Meaning | Default |
|---|---|---|
| `GRC_BASE_URL` | Server root, e.g. `https://192.168.0.148:8085` | required |
| `GRC_USERNAME` / `GRC_PASSWORD` | Login credentials | required |
| `HEADLESS` | `true` hides the browser | `false` |
| `SLOW_MO_MS` | Delay between actions, for watching a run | `0` |
| `DEFAULT_TIMEOUT_MS` | Wait limit for each action | `30000` |
| `POST_LOGIN_WAIT_SECONDS` | Extra pause after the home page has loaded | `5` |
| `CLOSE_DELAY_SECONDS` | Keep the browser open after the last step, then close it | `5` |
| `FORM_NAME` | Form to extend (exact title in the Forms list) | `Risk` |
| `FORM_PACKAGE` | Package the extended form lives in | `GRX` |
| `FORM_SECTION` | Form section the new fields go into | `Additional Details` |
| `FORM_FIELDS` | Fields to add, `label\|data type\|size` separated by `;` (size optional) | `Risk Owner\|Normal Text;Risk Score\|Number\|10` |

## Run evidence (logs, screenshots, report)

Every run creates its own timestamped folder. All times are **IST** (UTC+5:30), whatever the
PC's timezone is. Logs and the report use Indian format (`10-12-2026 03:12:30.123 PM IST`);
folder and file names use `YYYYMMDD-HHMMSS` so they sort in run order.

```
artifacts/runs/20261210-151209/
  run.log                                    every action, timestamped to the millisecond (IST)
  screenshots/20261210-151230_01_login_passed.png   one per step, pass or fail
  report.html                                status, step table with screenshots, full log
```

Open `report.html` in a browser to review a run. If a step fails, its screenshot is named
`..._failed.png`, the steps after it are marked SKIPPED, the full traceback is written to
`run.log`, and the run exits with code 1. The password is never logged.

## Layout

```
main.py                 CLI: picks which steps to run
grc/
  config.py             load_settings(): reads .env (later: Excel)
  runner.py             run_flows(names, settings): one browser, runs steps in order,
                        signs in first, skips the rest after a failure,
                        pauses CLOSE_DELAY_SECONDS before closing the browser
  reporting.py          recorded_run(): per-run folder with run.log, screenshots, report.html
  pages/                One class per application screen; holds selectors and waits
    login_page.py       LoginPage.login(username, password): returns once the home page has loaded
    settings_menu.py    open_configuration(page, "Forms" | "Infolets" | "Reports" | ...)
    forms_list_page.py  FormsListPage.search(text, package) / .row(name) -> FormRow
                        FormRow.is_configurable() / .configure_into(package) / .open()
    form_designer_page.py  FormDesignerPage: wait_until_open, has_field, add_textbox,
                        validate, save, publish_all
    widgets.py          dropdowns, drag-and-drop and dialog helpers shared by all pages
  flows/                One file per step, each exposing run(page, settings)
    __init__.py         FLOWS registry: step name -> Step(run, requires), in run order
    login.py            Step 1: sign in, then pause POST_LOGIN_WAIT_SECONDS
    open_form.py        Step 2: open the extended form, extending it first if needed
    add_fields.py       Step 3: add FORM_FIELDS to FORM_SECTION (skips existing labels)
    publish_form.py     Step 4: Validate > Save > Publish (All, Deploy with CLOB)
artifacts/runs/         One folder per run (git-ignored)
```

Rules that keep it reusable:

- **Pages** know *how* to work a screen (selectors, waits). They don't decide what to do.
- **Flows** decide *what* to do by calling pages. They hold no selectors.
- Log with `logging.getLogger(__name__)` in any module; it lands in the run's `run.log`
  automatically. Step start/end, timings and screenshots are handled by the runner.
- A new step is one file in `flows/` plus one line in `FLOWS`; new screens go in `pages/`.
- All inputs come from `Settings`, so moving from `.env` to Excel only changes `config.py`.

### Adding a step

1. Add any new screen as a class in `grc/pages/` (selectors and waits live there).
2. Create `grc/flows/<step_name>.py` with `def run(page: Page, settings: Settings) -> None`.
   Raise an exception if the step fails; log what it does with `logging.getLogger(__name__)`.
3. Register it in `FLOWS` in `grc/flows/__init__.py`, in run order, with the steps it
   needs in `requires` (e.g. `Step(my_step.run, requires=("open_form",))`).
4. Add any new inputs to `Settings` in `grc/config.py` and to `.env.example`.
5. Run it with `python main.py <step_name>` and update the Steps table below.

## Steps

| # | Step | Status |
|---|---|---|
| 1 | `login`: sign in with username and password, wait for the home page, pause `POST_LOGIN_WAIT_SECONDS` | Done |
| 2 | `open_form`: open the extended form, extending it first if needed (details below) | Done: open path tested; configure path untested |
| 3 | `add_fields`: add Risk Owner (Normal Text) and Risk Score (Number, size 10) to Additional Details | Done: tested (no save) |
| 4 | `publish_form`: Validate, Save (auto derivation), Publish All with CLOB | Done: tested end to end |
| 5 | Infolet: extend the OOTB infolet (or deactivate and modify the existing extension), add the new columns, update the SQL to fetch the whole table | Planned |
| 6 | Report: extend the OOTB report, link the custom infolet, add the columns, check the column data | Planned |

### Step 2 in detail (`open_form`)

1. Settings (wrench icon) > Configuration > Forms & Workflows > **Forms**.
2. Filters: Search = `FORM_NAME` (Risk), Package = `FORM_PACKAGE` (GRX), then **Apply Filters**.
3. Find the row titled exactly `FORM_NAME`:
   - **Configure (gear) button visible**: click it; in the *Forms Configuration* dialog set
     Package = `FORM_PACKAGE` and click **Configure**; then open the new form.
   - **No Configure button**: the form is already extended; open it.
   - **Not listed in `FORM_PACKAGE`** (not extended yet, the original lives in another
     package such as GRC): search `FORM_NAME` in all packages and configure that row into
     `FORM_PACKAGE`.
4. Pass check: the Form Designer opens showing title `FORM_NAME` and package `FORM_PACKAGE`.

The configure path has not run yet, because Risk was already extended into GRX on the test
server. The open path is tested.

### Step 3 in detail (`add_fields`)

For each entry in `FORM_FIELDS`: if a field with that label is already on the form, it is
skipped (so reruns don't duplicate). Otherwise a **Textbox** is dragged from the FIELDS list
on the left into the `FORM_SECTION` section, then clicked, and in the properties panel on the
right: Field Label = label, Data Type = data type, Size = size (if given; Number defaults to
10). The Unique Name is filled in by the designer (e.g. `A_RISK_SCORE`). Nothing is saved, so
`python main.py add_fields` is a safe preview.

### Step 4 in detail (`publish_form`)

1. **Validate**: expects the "Form is valid" dialog, clicks OK. Any other message fails the step.
2. **Save**: if the *Mapping Confirmation* dialog appears (it does when new fields were
   added), clicks **Continue with auto derivation**. A successful save shows **no dialog**:
   only a green banner that goes "Validating Risk..." > "Saving Risk..." > "Risk has been Saved
   Successfully." and disappears after ~5 s. The step watches the app's status element
   (`#announcerPlaceholder`, which keeps the latest banner text) for "Saved Successfully",
   up to 2 min.
3. **Publish > All** (the menu shows Form Structure, Custom Javascript, Business Rules, All),
   then **Deploy with CLOB** in the *Publish* dialog. A "Publishing Form" overlay shows for
   ~30-40 s, then a dialog says **Form Published Successfully**; the step clicks OK. Waits up
   to 5 min.

Any message with words like error, failed or invalid fails the step with that message.

## Troubleshooting

| Problem | Fix |
|---|---|
| `running scripts is disabled on this system` when activating | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then activate again |
| `Missing required settings in .env` | Copy `.env.example` to `.env` and fill in the values |
| Browser never opens / `Executable doesn't exist` | `python -m playwright install chromium` |
| A step fails | Open the run's `report.html`: the failed screenshot shows the screen at the time, and `run.log` has the full traceback |
| Timeouts on a slow server | Raise `DEFAULT_TIMEOUT_MS` in `.env` |
