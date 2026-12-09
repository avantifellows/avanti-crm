"""Unified email pull engine.

One orchestrator for every email pull — nightly (since-last-run), on-demand range,
and account/contact enrichment (custom Gmail search) — across all authorised users
and providers. The provider-specific auth + fetch stay in gmail_pull / calendar_pull
(each exposes connect() + pull()); the engine owns user discovery, window
resolution, the since-last-run watermark, and stats. Built on email_common.

    from email_engine import EmailEngine
    EmailEngine().pull(since_last_run=True)                       # nightly
    EmailEngine().pull(start="2016-01-01")                        # on-demand backfill
    EmailEngine().pull(users=["asha"], query="from:cisco.com",  # enrichment
                       min_people=1, days=3650)

CLI:
    python email_engine.py --since-last-run
    python email_engine.py --start 2016-01-01
    python email_engine.py --users asha --query "from:cisco.com" --min-people 1 --days 3650
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone

import email_common


def _default_registry() -> dict:
    """name -> (module, token_prefix, file_prefix, supports_query). Imported lazily
    so tests can inject a fake registry without importing the provider SDKs."""
    import gmail_pull
    import calendar_pull
    return {
        "gmail": (gmail_pull, "token", "gmail", True),
        "calendar": (calendar_pull, "token", "calendar", False),
    }


def _resolve_window(start, end, days, now):
    """(start_dt, end_dt) from start/end (YYYY-MM-DD) or a days-back window."""
    end_dt = (datetime.strptime(end, "%Y-%m-%d").replace(tzinfo=timezone.utc)
              if end else now)
    if start:
        start_dt = datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    else:
        start_dt = end_dt - timedelta(days=days if days is not None else 30)
    return start_dt, end_dt


def _as_set(users):
    if users in ("all", None):
        return None
    return {users} if isinstance(users, str) else set(users)


class EmailEngine:
    def __init__(self, registry=None, now=None):
        self._registry = registry if registry is not None else _default_registry()
        # `now` injectable so tests get a deterministic window.
        self._now = now or datetime.now(timezone.utc)

    def _provider_names(self, providers):
        if providers in ("all", None):
            return list(self._registry)
        names = [providers] if isinstance(providers, str) else list(providers)
        return [n for n in names if n in self._registry]

    def search(self, query, *, users="all", days=3650, min_people=1, cap=200):
        """Ad-hoc Gmail search across authorised users → {messages, errors, users}.
        Returns the matching messages (each tagged with `account`); writes nothing
        (won't touch the nightly dumps). Gmail-only — the search is query-based.
        `cap` is per-user."""
        import gmail_pull
        want = _as_set(users)
        end_dt = self._now
        start_dt = end_dt - timedelta(days=days or 3650)
        msgs: list = []
        errors: list = []
        searched: list = []
        for token_path, label in email_common.discover_user_tokens("token"):
            if want is not None and label not in want:
                continue
            searched.append(label)
            try:
                svc = gmail_pull.connect(token_path)
                for m in gmail_pull.search_messages(svc, query, start_dt, end_dt,
                                                    min_people=min_people, cap=cap):
                    m["account"] = label
                    msgs.append(m)
            except Exception as e:  # noqa: BLE001
                errors.append({"user": label, "error": f"{type(e).__name__}: {e}"})
        msgs.sort(key=lambda m: m.get("date") or "", reverse=True)
        return {"messages": msgs, "errors": errors, "users": searched}

    def pull(self, *, users="all", providers="all", start=None, end=None, days=None,
             since_last_run=False, min_people=3, query=None, progress_fn=None):
        """Run a pull. Returns {label: {provider: {messages|error}}}.

        - since_last_run: per-user start = latest dumped message - 2 days (nightly).
        - start/end/days: explicit window (on-demand / backfill).
        - query: a Gmail search for enrichment (scoped to the window); only applied
          to providers that support it (Gmail).
        - min_people: privacy filter; pass 1 to include 1:1 mail (enrichment).
        """
        want_users = _as_set(users)
        start_dt, end_dt = _resolve_window(start, end, days, self._now)
        results: dict = {}
        for pname in self._provider_names(providers):
            module, token_prefix, file_prefix, supports_query = self._registry[pname]
            q = query if (query and supports_query) else None
            for token_path, label in email_common.discover_user_tokens(token_prefix):
                if want_users is not None and label not in want_users:
                    continue
                user_start = start_dt
                if since_last_run:
                    latest = email_common.latest_pull_date_for(label, file_prefix)
                    if latest is not None:
                        user_start = latest - timedelta(days=2)
                slot = results.setdefault(label, {})
                try:
                    svc = module.connect(token_path)
                    kept = module.pull(svc, label, user_start, end_dt, min_people, query=q)
                    slot[pname] = {"messages": kept}
                except Exception as e:  # noqa: BLE001
                    slot[pname] = {"error": f"{type(e).__name__}: {e}"}
                if progress_fn:
                    progress_fn(label, pname, slot[pname])
        return results


def main():
    ap = argparse.ArgumentParser(description="Unified email pull (Gmail + Calendar).")
    ap.add_argument("--users", default="all",
                    help="comma-separated user slugs, or 'all' (default)")
    ap.add_argument("--providers", default="all", help="gmail,calendar or 'all'")
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--days", type=int)
    ap.add_argument("--since-last-run", action="store_true")
    ap.add_argument("--min-people", type=int, default=None,
                    help="privacy filter (default: pull=3, search=1)")
    ap.add_argument("--query", help="Gmail search (enrichment pull, or --search)")
    ap.add_argument("--search", action="store_true",
                    help="ad-hoc search mode: print matching messages across all "
                         "authorized inboxes; returns nothing to disk")
    ap.add_argument("--cap", type=int, default=200, help="max messages per inbox (--search)")
    ap.add_argument("--json", action="store_true", help="emit JSON (--search)")
    args = ap.parse_args()

    users = "all" if args.users == "all" else [u.strip() for u in args.users.split(",") if u.strip()]
    providers = "all" if args.providers == "all" else [p.strip() for p in args.providers.split(",") if p.strip()]

    if args.search:
        if not args.query:
            ap.error("--search requires --query (e.g. --query 'from:cisco.com OR to:cisco.com')")
        res = EmailEngine().search(args.query, users=users, days=args.days or 3650,
                                   min_people=args.min_people if args.min_people is not None else 1,
                                   cap=args.cap)
        if args.json:
            import json
            print(json.dumps(res, indent=2))
            return
        for m in res["messages"]:
            who = ("→ " + ", ".join(m.get("to", [])[:2])) if m.get("is_sent") else (m.get("sender") or "")
            print(f"  {str(m.get('date') or '')[:10]:10} {m.get('account',''):18} {who[:30]:30} {(m.get('subject') or '')[:64]}")
        print(f"\n=== {len(res['messages'])} message(s) across {len(res['users'])} inbox(es) for {args.query!r} ===")
        for e in res["errors"]:
            print(f"  ✗ {e['user']}: {e['error']}")
        return

    def progress(label, provider, res):
        print(f"  {label}/{provider}: {res}", flush=True)

    out = EmailEngine().pull(
        users=users, providers=providers, start=args.start, end=args.end,
        days=args.days, since_last_run=args.since_last_run,
        min_people=args.min_people if args.min_people is not None else 3,
        query=args.query, progress_fn=progress)
    kept = sum(v.get("messages", 0) for u in out.values() for v in u.values())
    errs = [(u, p, v["error"]) for u, slots in out.items() for p, v in slots.items() if "error" in v]
    print(f"\n=== Done: {kept} messages kept across {len(out)} user(s). ===")
    for u, p, e in errs:
        print(f"  ✗ {u}/{p}: {e}")


if __name__ == "__main__":
    main()
