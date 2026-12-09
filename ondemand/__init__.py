"""On-demand Google-Sheet readers.

Read-only. Nothing in this package is imported by `pipeline.py` or run on a
schedule — these scripts exist only to pull a sheet by hand and preserve
knowledge of its tab/column structure. The nightly pipeline writes nothing to,
and reads nothing from, Google Sheets. See `ondemand/README.md`.
"""
