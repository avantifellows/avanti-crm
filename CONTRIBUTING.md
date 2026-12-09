# Contributing

Thanks for helping. This is the CRM Avanti Fellows runs its fundraising on, published so other
nonprofits can use and improve it. Read [CLAUDE.md](CLAUDE.md) for how the code is laid out and the
hard rules; this page covers how to send a change.

## The one rule: no personal data, ever

This repo is public and its history is permanent. Nothing that identifies a real donor, contact,
staff member or funder may enter it, in any file or commit message: names, emails, phone numbers,
PAN/Aadhaar/bank details, ids that spell a name (`ACC-<DONORNAME>`), real grant codes and amounts,
server IPs, data exports, screenshots of real records. A leaked line cannot be removed by a later
commit, so it must never land.

- **Use fake data in tests, fixtures, docs and examples.** People: "Test Donor", "Asha Example",
  "Ravi Test", "Meera Sample". Organisations: "Example Foundation", "Acme Trust", "Sample Corp".
  Emails: `@example.com` / `@example.org` / `*.test`. Indian phones `90000 xxxxx`, US phones `555-…`.
  Ids: `ACC-EXAMPLE`, `C-TEST01`; grant codes like `EXF-ORG`. Never paste a row from a real database
  into a test.
- **Org-specific values go in org config, not in code.** Read them with
  `org_config.get("<key>", <neutral default>)`; tests set them with
  `org_config.override(key=fake_value)`. See [README → Org config](README.md#org-config).
- **Screenshots** for the Learn pages are not committed (`docs/help/img/` is ignored); the deployment
  serves its own from its bucket.

### Run the scanner

`scripts/pii_scan.py` blocks secrets, emails, phone numbers, PAN, Aadhaar, IFSC and bank-account
numbers, public IPs, data files and files over 1 MB:

```bash
python3 scripts/pii_scan.py              # the whole tree
python3 scripts/pii_scan.py --staged     # what you are about to commit
```

Install it as a pre-commit hook (it calls `.githooks/pre-commit`, which also runs gitleaks when it is
installed):

```bash
ln -s ../../.githooks/pre-commit .git/hooks/pre-commit
```

CI runs the same scan, on the tree and on every commit of a pull request, plus gitleaks
(`.github/workflows/privacy.yml`); a finding fails the PR. Fix a finding by replacing the data with
fake data. `.pii-scan-allow` is only for shared role mailboxes, system senders and public
organisation identifiers, each with a reason; it is not a way to wave real data through.
Maintainers also run a name rule against a private, local list of the names their CRM holds
(`--refresh-names <snapshot>`); CI cannot, so reviewers read diffs for names too.

## Sending a change

1. Fork, branch, and keep the change focused.
2. Run the tests offline:
   `AVANTI_FAKE_LLM=1 AVANTI_FAKE_DRIVE=1 ./venv/bin/python -m pytest -q -n 4`. Add a test when you
   fix a bug.
3. Run `python3 scripts/pii_scan.py`.
4. Open a pull request and tick the checklist in the template. `privacy / pii-scan`,
   `privacy / gitleaks` and `tests / pytest` must pass before a maintainer reviews it.

Report security problems privately, not in an issue: see [SECURITY.md](SECURITY.md). By
contributing you agree your work is released under the [MIT license](LICENSE), and that you follow
the [Code of Conduct](CODE_OF_CONDUCT.md).

---

# Architecture notes

## Tests

```bash
AVANTI_FAKE_LLM=1 AVANTI_FAKE_DRIVE=1 ./venv/bin/python -m pytest -q
```

The `AVANTI_FAKE_*` vars stub the LLM + Drive calls so the suite is offline +
deterministic; use `./venv/bin/python` (the system Python lacks the deps). The
smoke + unit tests cover module imports, env-var helpers, account classification,
email/channel matching, the finance tables, the web-app endpoints, and the
nightly-pull DB-safety guarantees. Add a test when you fix a bug. See
[`tests/README.md`](tests/README.md) for the layout + the money-chain pull-safety
matrix.

## Why the pipeline is many small steps, not one big script

The nightly job (`pipeline.py`) runs ~40 ordered steps, each a thin wrapper
that calls one function in a handful of consolidated modules. Every step
reads some files (parquet / the CRM database) and writes some files back.
This looks inefficient but is deliberate:

- **Inspectable** — you can run any single step in isolation
  (`python pipeline.py --only 6`) and look at its output before continuing.
  Critical when debugging "why did account X end up with type Y".
- **Idempotent** — re-running a step produces the same output for the same
  input. No hidden state between runs.
- **Resumable** — if one step fails (Anthropic outage, Discord rate limit,
  GCS hiccup), you fix it and re-run from there (`python pipeline.py --from 7`).
- **Cheap I/O at our scale** — the largest parquet is a few MB. Reading and
  writing them in a chain costs milliseconds, not seconds.

When the data grows past ~100MB per step (or the job starts taking
>5 minutes locally), revisit. Until then, the cost is paid only in
filesystem syscalls.

## Env vars

Required secrets at module load go through `llm_utils.required_env()` —
exits with a helpful message instead of `KeyError` traceback. Optional
config uses `os.environ.get("X", default)`.

In local dev, `.env` is loaded by `python-dotenv` with `override=True`.
The override matters because Claude Code's parent shell exports
`ANTHROPIC_API_KEY=""` (empty), which would otherwise mask the real key.
On the VM, no `.env` exists and `load_dotenv` is a no-op; env vars come from
the systemd unit and the VM's secret store (`vm/vm_secrets.py`).

## Adding a new pipeline step

1. Add your function to the most relevant existing module (prefer this over a
   new file — see "fewest scripts"). Read inputs as parquet, write outputs as
   parquet; no I/O at module load.
2. Wire it into `pipeline.py` by adding a `Step(...)` to the `STEPS` list,
   between the steps it depends on. Use `python pipeline.py --list` to check.
3. If you did add a new module, add it to
   `tests/test_smoke.py::test_pipeline_modules_import` so import regressions
   are caught.
4. Add to `gcs_sync.py` `SYNC_FILES` if it produces a top-level artifact that
   must persist across runs.

## Avoiding AI smells

- **No I/O at module load.** Put `pd.read_parquet(...)` inside functions
  called by `main()`, never at module top level.
- **No bare `except Exception`** unless you log what was caught.
- **No magic numbers** — name your constants.
- **Don't catch `KeyboardInterrupt`** — Python's `Exception` doesn't
  catch it (it's a `BaseException` subclass), so a bare `except
  Exception` is actually fine here. Don't add `except BaseException`.
- **One source of truth.** If you copy-paste a function across files,
  extract it to `llm_utils.py` or a similar shared module.
- **Comments explain WHY, not WHAT.** If you can rename the variable to
  remove the comment, do that.
