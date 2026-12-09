"""Errors whose MESSAGE is meant for the person who triggered them.

`/api/rpc` deliberately replaces every exception message with a generic "Something went
wrong (ref …)" — the right call, because raw exception text leaked SQLite errors, file
paths and column names to any logged-in user. The cost is that a *validation refusal*,
where the message is the entire point, arrives as an opaque ref too: the budget gate
correctly blocked a grant from going Approved on prod and the user was told nothing.

`UserError` marks the messages that are safe and necessary to show. It subclasses
`ValueError` so every existing `except ValueError` handler and test keeps working, and the
RPC layer passes through only this type — anything unexpected still gets the generic ref.

Raise it only with text you wrote for a human. Never interpolate a database error, a path,
or anything the caller isn't already entitled to see.
"""


class UserError(ValueError):
    """A deliberate refusal whose message should reach the caller verbatim."""


class Forbidden(UserError, PermissionError):
    """A permission refusal: shown verbatim like UserError, but `/api/rpc` answers 403, and it
    still satisfies `except PermissionError`."""
