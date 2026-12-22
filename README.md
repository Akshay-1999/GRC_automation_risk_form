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
pip install -r requirements-llm.txt   # only for LLM_PROVIDER=anthropic/openai/gemini
python -m playwright install chromium
copy .env.example .env   # then fill in GRC_USERNAME / GRC_PASSWORD
```

`.env` holds credentials and is git-ignored: never commit it.

## Running

Activate the virtual environment first (`.venv\Scripts\activate`), or call
`.venv\Scripts\python` directly.

```powershell
python main.py full       # the whole flow: form > infolet > report > view report
python main.py            # sign in only
python main.py --list     # list available steps
python main.py login         # run named steps; each step's prerequisites run first
python main.py open_form     # sign in, then open (or first extend) the form
python main.py add_fields    # ...then add the fields (preview: nothing is saved)
python main.py publish_form  # ...then validate, save and publish (changes the server)
python main.py update_infolet  # sign in, open the form, read the fields' mapping attributes,
                               # then add them to the infolet SQL and validate it
                               # (saved only with INFOLET_SAVE=true)
python main.py activate_infolet  # ...then save the infolet's Columns and Activate it
python main.py create_report # sign in, extend (or reuse) the report, publish it, then view it
python main.py view_report   # only view the report: play button, scroll left end to right end
python main.py publish_form activate_infolet create_report  # same as `full`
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
| `REPORT_SOURCE_NAME`, `REPORT_SOURCE_PACKAGE` | The report to copy, by its Name (not title) and package | `MS_GRC_Risk Report`, `GRC` |
| `REPORT_TITLE`, `REPORT_NAME` | Title and Name of the new report | `Risk Information Report`, `MS_GRX_RISK_INFORMATION_REPORT` |
| `REPORT_PACKAGE` | Package of the new report | `FORM_PACKAGE` |
| `REPORT_INFOLET` | Data source of the new report | `INFOLET_NAME` |
| `REPORT_COLUMN_LABELS` | Report column labels, `COLUMN=Label;...`. Without it, columns get the source report's labels (e.g. `RISK_ID` "ID") and fields added in the run get their form label; this overrides both | empty |
| `RECORD_VIDEO` | Record the browser session to `recording.webm` in the run folder | `true` |
| `RECORD_TRACE` | Write a Playwright trace (`trace.zip`: each action with screenshots, page snapshot and network) to the run folder; open with `playwright show-trace <path>`. Starts after sign-in, so the password is not in it | `true` |
| `INFOLET_NAME` | Infolet to add the fields to (exact title in the Infolets list) | `MS GRX Risk Infolet` |
| `INFOLET_PACKAGE` | Package of that infolet | `FORM_PACKAGE` |
| `INFOLET_SOURCE_NAME`, `INFOLET_SOURCE_PACKAGE` | When `INFOLET_NAME` is not in `INFOLET_PACKAGE` yet, this infolet is copied (three-dot menu > Copy) with Title `INFOLET_NAME`, Name `INFOLET_SYSTEM_NAME` and Package `INFOLET_PACKAGE`. Needs `INFOLET_SAVE=true` | `MS GRC Risk Infolet`, `GRC` |
| `INFOLET_SYSTEM_NAME` | Name field of the copy | `INFOLET_NAME` |
| `INFOLET_FIELDS` | Form field labels to add as infolet columns, separated by `;` | the `FORM_FIELDS` labels |
| `INFOLET_SQL_HINTS` | Extra guidance for the LLM, e.g. the table and join the columns come from | none |
| `INFOLET_GROUP` | Infolet Group to add the infolet to when it is in none (reports can only use an infolet that is in a group) | the group chosen at copy |
| `INFOLET_ALIAS_STRIP_PREFIX` | New column alias = the field's Unique Name without this prefix, e.g. `A.A_RISK_IMPACT_X13 AS RISK_IMPACT`; the LLM's SQL is rejected if it uses another alias. Empty keeps the Unique Name | `A_` |
| `INFOLET_COLUMN_LABELS` | Columns page labels to set before saving, `COLUMN=LABEL;COLUMN=LABEL`, e.g. `CREATED_BY=RISK_CREATED_BY` | none |
| `INFOLET_LABEL_FIX_PREFIX` | Fallback when no LLM is set up or its label fix fails the checks: a label MetricStream's message names becomes prefix + label (`CREATED_BY` -> `RISK_CREATED_BY`). Also the style the LLM is asked to follow. Empty: no fallback | empty |
| `INFOLET_DEACTIVATE_REFUSED` | When MetricStream refuses to deactivate the infolet (a report or another object depends on it): `continue` logs its reason and updates the SQL with the infolet active, then saves its columns; `stop` fails the step | `continue` |
| `INFOLET_FIX_ATTEMPTS` | Automatic fix rounds when MetricStream rejects the SQL at Validate or the column labels at Save: the LLM gets the message as shown, its fix is checked, then tried again. `0`: stop at the first error | `2` |
| `INFOLET_SAVE` | `false`: stop after Validate (preview). `true`: Save Changes, then reopen the infolet and check the columns were saved | `true` |
| `LLM_PROVIDER` | Who writes the updated SQL: `anthropic`, `openai`, `gemini` or `cli` | required for `update_infolet` when a column is missing |
| `LLM_MODEL` | Model name. `anthropic` defaults to `claude-opus-5-5`; `openai` and `gemini` need one | per provider |
| `LLM_SQL_FIX_PROMPT_FILE`, `LLM_LABEL_FIX_PROMPT_FILE` | Prompts for the two automatic fixes | `grc/prompts/infolet_sql_fix.txt`, `infolet_labels_fix.txt` |
| `LLM_EFFORT` | `anthropic` only: `low` … `max` | `high` |
| `LLM_CLI_COMMAND` | `cli` only: a command that reads the prompt on stdin, e.g. `claude -p`, `gemini`, `codex exec -` | none |
| `LLM_TIMEOUT_SECONDS` | Longest wait for the LLM's answer | `300` |
| `LLM_PROMPT_FILE` | Prompt template (`{{EXISTING_SQL}}`, `{{NEW_COLUMNS}}`, `{{HINTS}}`) | `grc/prompts/infolet_sql.txt` |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GEMINI_API_KEY` | API key for the chosen provider (read by its SDK) | none |

## Chat (ask in plain words, click Run)

```powershell
pip install -r requirements-llm.txt
python -m grc.chat      # then open http://127.0.0.1:8000
```

How the chat reaches Claude (`CHAT_BACKEND`, chosen automatically when not set):
- `cli` (when no `ANTHROPIC_API_KEY` is set): uses `LLM_CLI_COMMAND` from `.env`, e.g. `claude -p`,
  with your Claude Code sign-in. No API key needed. Slower: about 1 minute per reply, as
  `claude -p` starts fresh each time. Claude answers with one JSON action per call
  (say / check_server / propose_run), which the app checks before doing anything.
- `api` (when `ANTHROPIC_API_KEY` is set, or `CHAT_BACKEND=api` after `ant auth login`): the Claude
  API with real tool calls. Faster; billed to the Console organization.

Describe the change ("Add a Risk Remarks text field (255) to Risk and show it in the report").
Claude reads the current `.env` settings, checks the server **read-only** (form extended or not,
infolet and its Infolet Group, report and the infolet it reads), and shows a **plan card**. Nothing
changes until you click **Run**: the run is the same code as `python main.py`, with `.env` plus the
values on the card for that run only (`.env` itself is not edited). One run at a time; progress and
the live log show on the right, and the result links to the run's `report.html`.

- Claude has no tool that runs anything; only the Run button starts a plan it proposed.
- The read-only check aborts every request that could write (see `grc/chat/lookups.py`).
- The app listens on 127.0.0.1 only; the password never goes to Claude.
- Settings the chat may change: `OVERRIDABLE` in `grc/config.py`. `CHAT_MODEL` (default
  `claude-opus-5-5`), `CHAT_EFFORT` (default `medium`), `CHAT_PORT` (default `8000`).
- New conversation reloads `.env`.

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
  config.py             load_settings(): reads .env (later: Excel); LlmSettings
  model.py              plain data: FieldSpec, FieldAttributes, ValidationResult
  infolet_sql.py        missing_columns() / add_columns(): LLM edits the SQL, answer is checked
  llm/                  LLM providers by LLM_PROVIDER: get_provider(settings.llm).complete(prompt)
    anthropic_provider.py, openai_provider.py, gemini_provider.py, cli_provider.py
  prompts/infolet_sql.txt  prompt template for the SQL change (edit without touching code)
  runner.py             run_flows(names, settings): one browser, runs steps in order,
                        signs in first, skips the rest after a failure,
                        pauses CLOSE_DELAY_SECONDS before closing the browser
  reporting.py          recorded_run(): per-run folder with run.log, screenshots, report.html
  pages/                One class per application screen; holds selectors and waits
    login_page.py       LoginPage.login(username, password): returns once the home page has loaded
    settings_menu.py    open_configuration(page, "Forms" | "Infolets" | "Reports" | ...)
    forms_list_page.py  FormsListPage.search(text, package) / .row(name) -> FormRow
                        FormRow.is_configurable() / .configure_into(package) / .open()
    form_designer_page.py  FormDesignerPage: wait_until_open, has_field, field_attributes,
                        add_textbox, validate, save, publish_all
    infolets_list_page.py  InfoletsListPage.search(name) / .row(name) -> InfoletRow
                        InfoletRow.status() / .is_active() / .deactivate() / .activate() / .open()
    infolet_editor_page.py InfoletEditor: go_to_configuration, go_to_columns, columns, sql, set_sql,
                        validate, save, discard
    widgets.py          dropdowns, drag-and-drop, dialog helpers; app_dialog_message() reads
                        MetricStream's message pop-up word for word
  flows/                One file per step, each exposing run(ctx: StepContext)
    context.py          StepContext: page, settings, run_dir (evidence), state (passed between steps)
    __init__.py         FLOWS registry: step name -> Step(run, requires), in run order
    login.py            Step 1: sign in, then pause POST_LOGIN_WAIT_SECONDS
    open_form.py        Step 2: open the extended form, extending it first if needed
    add_fields.py       Step 3: add FORM_FIELDS to FORM_SECTION (skips existing labels)
    publish_form.py     Step 4: Validate > Save > Publish (All, Deploy with CLOB)
    collect_field_attributes.py  Step 5a: read INFOLET_FIELDS' mapping attributes from the designer
    update_infolet.py   Step 5b: deactivate if active, add missing columns to the SQL (LLM), Validate, Save
    activate_infolet.py Step 5c: check the new columns on the Columns page, Save Changes, Activate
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
2. Create `grc/flows/<step_name>.py` with `def run(ctx: StepContext) -> None` (`ctx.page`,
   `ctx.settings`, `ctx.run_dir` for evidence files, `ctx.state` to hand values to later steps).
   Raise an exception if the step fails; log what it does with `logging.getLogger(__name__)`.
3. Register it in `FLOWS` in `grc/flows/__init__.py`, in run order, with the steps it
   needs in `requires` (e.g. `Step(my_step.run, requires=("open_form",))`).
4. Add any new inputs to `Settings` in `grc/config.py` and to `.env.example`.
5. Run it with `python main.py <step_name>` and update the Steps table below.

## Steps

| # | Step | Status |
|---|---|---|
| 1 | `login`: sign in with username and password, wait for the home page, pause `POST_LOGIN_WAIT_SECONDS` | Done |
| 2 | `open_form`: open the extended form, extending it first if needed (details below) | Done: open path tested; configure path tested up to the server call (writes blocked) |
| 3 | `add_fields`: add Risk Owner (Normal Text) and Risk Score (Number, size 10) to Additional Details | Done: tested (no save) |
| 4 | `publish_form`: Validate, Save (auto derivation), Publish All with CLOB | Done: tested end to end |
| 5a | `collect_field_attributes`: read each field's Unique Name and Mapping Attribute; saved to `field_attributes.json` | Done: tested |
| 5b | `update_infolet`: deactivate `INFOLET_NAME` if active, add the missing columns to its SQL with the LLM, Validate (details below) | Done: tested; deactivate path untested (the infolet was already inactive) |
| 5c | `activate_infolet`: Columns page (new columns listed), Save Changes, three-dot menu > Activate; passes on the green Active label | Done: read-only parts tested; Save and Activate not yet run by the automation |
| 6 | `create_report`: extend (or reuse) the report, link the custom infolet, add the columns, publish, then view it (step 7) | Done: tested end to end |
| 7 | View the report, at the end of `create_report` (or alone with `view_report`): play button, scroll the grid from the left end to the right end with screenshots. Ends the flow; changes nothing | Done: tested |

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

The open path is tested. The configure path has not configured Risk for real, because Risk was
already extended into GRX on the test server (once a form is extended, its original row no longer
shows the Configure button). It was run with server writes blocked on a form not extended yet
(Risk Treatment, RSK): the dialog opened, GRX was picked, and Configure sent
`form/derive` with `module: GRX` and `pushform-name: MS_GRX_RISK_TREATMENT`.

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

### Step 5 in detail (`collect_field_attributes`, `update_infolet`)

1. **Read the attributes** (5a), on the open Risk form: click each `INFOLET_FIELDS` field and read
   Field Label, Unique Name, Size and **Mapping Attribute** (the database column, e.g.
   `A_RISK_OWNER_X11`). A field with no Mapping Attribute has not been saved yet: run `publish_form` first.
   This happens before the infolet is opened, so the infolet editor is never left half-way.
2. **Infolet** (5b): Settings > Configuration > Infolets, search `INFOLET_NAME` with Package `INFOLET_PACKAGE`
   (the search also matches SQL and descriptions, so the list is scrolled until the exact title shows).
   If it is not there (not extended yet), `INFOLET_SOURCE_NAME` in `INFOLET_SOURCE_PACKAGE` is copied:
   three-dot menu > **Copy**, Title `INFOLET_NAME`, Name `INFOLET_SYSTEM_NAME`, Package `INFOLET_PACKAGE`
   (+ > Select Package; MetricStream then sets that package's Infolet Group), **Duplicate**; the copy must then be in
   the list. If it is there, it is used as it is.
   If the row shows **Active**, three-dot menu > **Deactivate**; otherwise carry on. Open it, **Next** to
   the Configuration page.
3. **SQL**: a field whose Mapping Attribute already appears in the SQL is skipped (so reruns add nothing
   twice). If any are missing, the prompt in `LLM_PROMPT_FILE` (existing SQL + the missing columns as JSON
   + `INFOLET_SQL_HINTS`) goes to `LLM_PROVIDER`. Its answer is used only if it is a SELECT, keeps every
   bind variable (`:LOGIN_ID`, ...) of the original, and selects every new column under its alias
   (`A.A_RISK_IMPACT_X13 AS RISK_IMPACT`, see `INFOLET_ALIAS_STRIP_PREFIX`); otherwise the step fails
   before anything is typed into MetricStream.
4. **Validate**: passes on **Valid Infolet**. Otherwise the LLM gets MetricStream's message as shown
   (e.g. `ORA-00936: missing expression`) and returns a corrected SQL. The fix is used only if it keeps
   every bind variable, every existing column alias and the new columns, and actually changes
   something; then Validate runs again, up to `INFOLET_FIX_ATTEMPTS` times. Every fix is in the run
   folder (`llm_sql_fix_<n>_prompt.txt`, `_reply.txt`, `infolet_sql_fix_<n>.sql`). If it still fails,
   the step stops with what MetricStream showed, word for word.
5. **Save** (only with `INFOLET_SAVE=true`, and only after Valid Infolet): Save Changes, answering any
   dialog and recording its text in `infolet_save.txt`. Then the infolet is reopened and the step passes
   only if the saved SQL contains every new column (`infolet_sql_saved.sql`). With `INFOLET_SAVE=false`
   nothing is saved.

6. **Activate** (`activate_infolet`, step 5c): stops if the SQL was only previewed (`INFOLET_SAVE=false`);
   does nothing if the infolet is already Active. Otherwise opens the **Columns** page, checks every new
   column is listed under its alias (`infolet_columns.json`), clicks **Save Changes** (messages in
   `infolet_columns_save.txt`), then three-dot menu > **Activate**. Passes when the row shows the green
   **Active** label; otherwise fails with MetricStream's dialog as shown. Labels in `INFOLET_COLUMN_LABELS`
   are set before saving. If Save is refused (e.g. *"Column label CREATED_BY is a reserved word"*), the
   LLM gets the message and the column list and proposes new labels. They are used only if they touch
   existing columns, only the labels the message names, are plain identifiers and create no duplicates;
   then Save runs again, up to `INFOLET_FIX_ATTEMPTS` times. Without an LLM, or if its answer fails
   those checks, `INFOLET_LABEL_FIX_PREFIX` is applied to the label the message names. Renames are in
   `run.log` and `infolet_columns_save.txt`.

7. **Report** (`create_report`, step 6): Settings > Configuration > Reports.
   - If `REPORT_NAME` already exists in `REPORT_PACKAGE`, it is reused. Otherwise `REPORT_SOURCE_NAME`
     is duplicated (three-dot menu > Duplicate) with Title `REPORT_TITLE`, Name `REPORT_NAME` and
     Package `REPORT_PACKAGE`, and the copy must then appear in the list.
   - Data Source: if it is not `REPORT_INFOLET`, the current infolet is removed and `REPORT_INFOLET`
     chosen (MetricStream then clears the columns). If it already is, it is left alone, so a rerun
     keeps the columns and their labels.
   - Next > Next to Data Setup > Add Columns: every column not in the report yet is moved across
     (`>>`) and applied. After new fields, only they are added.
   - Labels: each column the source report labels gets that label (`RISK_ID` "ID", `CREATED_DATE`
     "Created On"; read from the source report with a read-only API call), each field added in the run
     gets its form label, and `REPORT_COLUMN_LABELS` overrides both. A label already used by another
     column is not set twice.
   - Publish (only if something changed). Passes when the reopened report uses `REPORT_INFOLET`,
     Add Columns has nothing left to add and the saved labels are the ones set. Evidence:
     `report_columns_added.json`, `report_labels.json`, `report_publish.txt`.

8. **View** (step 7, the last; run at the end of `create_report`, or alone with `view_report`): search `REPORT_NAME` in `REPORT_PACKAGE`, click the
   **play** button on the right of the row; the report opens and its data must load. Hide Filters, then
   scroll the grid from the left end to the right end, one screen at a time, with a screenshot of each
   screen (`report_view_<n>.png`). Then the flow ends. Changes nothing.

If the infolet is Active and a report depends on it, MetricStream refuses to deactivate it and lists
the dependencies (e.g. `PERMIT / LICENSE REPORT - Input Infolet`). With `INFOLET_DEACTIVATE_REFUSED=continue`
the SQL is then updated with the infolet active (the save is still checked by reopening it), and
`activate_infolet` saves the columns again; with `stop` the step fails with that list.

Evidence in the run folder: `field_attributes.json`, `infolet_sql_original.sql`, `infolet_sql_updated.sql`,
`llm_prompt.txt`, `llm_reply.txt`, `infolet_validation.txt`.

The LLM path was tested with Claude (`claude -p`) on the real Risk infolet SQL with the two columns
removed: it added both columns and the `A_MS_GRX_RISK` join, and MetricStream returned Valid Infolet.

## Troubleshooting

| Problem | Fix |
|---|---|
| `running scripts is disabled on this system` when activating | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then activate again |
| `Missing required settings in .env` | Copy `.env.example` to `.env` and fill in the values |
| Browser never opens / `Executable doesn't exist` | `python -m playwright install chromium` |
| A step fails | Open the run's `report.html`: the failed screenshot shows the screen at the time, and `run.log` has the full traceback |
| Timeouts on a slow server | Raise `DEFAULT_TIMEOUT_MS` in `.env` |
| Edited `.env` but the run's `Settings:` log line shows old values | `.env` always wins over values already in the terminal (VS Code copies `.env` into a terminal when it opens). If you still see old values, check you saved `.env` and that a key isn't listed twice (the last one counts) |
| `Set LLM_PROVIDER in .env` | Choose `anthropic`, `openai`, `gemini` or `cli` (only needed when a column is missing from the SQL) |
| `claude ... does not support this model; version ... or newer is required` | Run `claude update`, or pin a model: `LLM_CLI_COMMAND=claude -p --model claude-opus-4-8` |
