# Optimization Case Library

The historical case-retrieval feature loads **OptimizationCase JSON** files from
this directory (default: `ueperfagent/cases`, overridable via `--cases-dir`).

## Case format

A case must satisfy `case_library.validate_case` (19 required keys) and carry a
valid 64-hex `sha256` of its own content (excluding the `sha256` field). See
`case_library.py` for the exact `CASE_REQUIRED_KEYS` and enums. Cases that are
missing a key, have an invalid enum, or a mismatched `sha256` are **silently
skipped** by `CaseStore.load_all()`.

## Initialization

The release ships **no cases by default** (an empty store — case retrieval
returns no hits until you add your own). To add a case:

1. Author a JSON case file matching the schema (see `case_library.py`).
2. Compute its `sha256` (excluding the `sha256` field) and write it into the
   `sha256` field.
3. Drop the file into this directory (or your own `--cases-dir`).

Only finalized cases with a valid SHA are loaded; a pending/empty SHA is never
loaded from disk. This keeps the knowledge base traceable and tamper-evident.

## Note

The case data is user-provided content, not part of UEPerfAgent's core
read-only diagnosis. It is safe to leave this directory empty.
