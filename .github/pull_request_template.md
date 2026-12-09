## What and why

<!-- What does this change do, and why is it needed? Link an issue if there is one. -->

## How it was tested

<!-- Tests added or run; anything checked by hand on a local instance. -->

## Checklist

- [ ] **No personal data.** This PR adds no real names, emails, phone numbers, ID or bank numbers,
      grant codes, amounts, data files or screenshots of real records, in code, tests, docs or
      commit messages. Test data is fake (`Test Donor`, `Example Foundation`, `@example.com`).
- [ ] `python3 scripts/pii_scan.py` is clean.
- [ ] `AVANTI_FAKE_LLM=1 AVANTI_FAKE_DRIVE=1 ./venv/bin/python -m pytest -q -n 4` passes.
- [ ] Org-specific values are read with `org_config.get(...)`, not hardcoded.
- [ ] A user-facing change updates its Learn page (`docs/help/`), `whats-new` and `docs/MODULES.md`.
