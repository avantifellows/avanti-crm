# Tests

## Running

```bash
AVANTI_FAKE_LLM=1 AVANTI_FAKE_DRIVE=1 ./venv/bin/python -m pytest -q -n 4
```

- **`-n 4`** (pytest-xdist, in `requirements-dev.txt`) spreads the suite over 4 workers: ~12s against ~23s serial. Past 4 workers it gets no faster — each worker pays its own ~3s of imports and collection. Drop the flag for a single file or when reading a traceback.

- Use **`./venv/bin/python`** — the venv has the deps; the system Python (3.14) does not.
- **`AVANTI_FAKE_LLM=1 AVANTI_FAKE_DRIVE=1`** stub the LLM + Drive calls so nothing hits a real API and the suite is offline + deterministic.
- Nothing touches the checkout's data: `conftest.py` points `AVANTI_SQLITE_PATH` and `AVANTI_TABLES_DIR` at a per-process temp dir before any test module is imported, and gives **each test module its own migrated DB** (`_module_db`). A test that needs a fresh DB still monkeypatches `webdb.DB_PATH` to `tmp_path`, as before.
- A brand-new DB is a **copy of a template** migrated once per process, not a fresh run of the ~100 migrations — that run was ~70s of what used to be a ~90s suite. A path that already holds a database (a test that hand-builds an old schema to exercise a migration) still gets the real migrations. See `_install_schema_template` in `conftest.py`.

One file per module/feature, named `test_<thing>.py`. Add a test when you fix a bug.

## Money-chain pull safety (the nightly ingest must not corrupt prod)

The `money` cron chain runs three DB-writing pulls nightly (see [`vm/cron/`](../vm/cron/README.md)). Each has tests proving a re-run can never duplicate, drop, or clobber existing data — the fetch/API layer is faked, so only the write behaviour is exercised:

| Pull (task) | Test file | Guarantees |
|---|---|---|
| `bank_pull` → `stripe_fc_import` | [`test_stripe_fc_import.py`](test_stripe_fc_import.py) | insert-only-new; re-import preserves a manual `account_id`/`tag_type`/`bank_deposit_id`; cross-source dedup vs Chase CSV (±date window); CD-transfer trap → Reconciliation; purge keeps tagged dups |
| `razorpay_pull` → `razorpay_api_import` | [`test_razorpay_api_import.py`](test_razorpay_api_import.py) | captured-only; insert-only-new; re-pull idempotent (upsert, no dup); preserves a manual donor mapping; full refund → Reimbursement |
| `reconcile` → `reconcile_only` | [`test_reconcile_db_safety.py`](test_reconcile_db_safety.py) | preserves a manual tag; never drops rows; idempotent 2nd pass; `ensure_individual_accounts` creates no duplicate account |

Shared mechanism: [`test_tag_preservation.py`](test_tag_preservation.py) guards the snapshot/restore helper every importer uses to keep manual tags across re-pulls.

**Pending checks** ([`test_pending_checks.py`](test_pending_checks.py)): an undeposited check (OCR'd from the Virtual Office) surfaces as a taggable **pending** transaction (synthetic `platform=Check`, `source=vo-pending` row). Proven: excluded from giving totals + receipts while pending; when the bank deposit lands, a re-run carries the manual tag onto the real gift and deletes the pending row — **counted once, never double** (the Drive/OCR layer is faked).

Related: [`test_dedup_chase.py`](test_dedup_chase.py), [`test_donations_integrity.py`](test_donations_integrity.py) (invariants: no dangling accounts, no dup ids), [`test_chase_csv_idempotent.py`](test_chase_csv_idempotent.py), [`test_bank_pdf_idempotent.py`](test_bank_pdf_idempotent.py).

## Cron

[`test_pipeline_failure_signal.py`](test_pipeline_failure_signal.py) exercises the `nightly` chain's failure signal (`PIPELINE_SELFTEST=fail` → `logs/pipeline_last_status.json`) without real work or network.
