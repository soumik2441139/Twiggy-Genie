# Catalogue data

Organizer restaurants, menus and sample intents were unavailable at initial profiling. Keep authorized files outside this public repository or in the ignored `data/private/` directory. Confirm distribution rights with the organizer before publishing any source records.

The development fixture is synthetic. It represents separate vegetarian, Jain, egg, meat and unknown classifications, a peanut conflict, unknown and known-empty allergen metadata, unavailable restaurants and untrusted descriptions. A malformed variant is tested in the ingestion suite. See [dataset profiling](PROFILE.md) for the format and mapping.

JSON uses the `source`, `version`, `restaurants` and `dishes` keys shown in [development.json](fixtures/development.json). For paired CSV files, use matching object field names as headers. Numeric, boolean, array and hours fields use JSON values in cells. Empty cells omit a field. In particular, `[]` is a known-empty allergy list and a blank cell is unknown.

```powershell
# Run from backend. Use paths to privately supplied, mapped source files.
uv run --locked python -m app.ingest --restaurants ../data/private/restaurants.csv --dishes ../data/private/dishes.csv --source organizer --version verified-release --profile-only
```

After reviewing the mapping and profiler output, repeat without `--profile-only` to import. The import is atomic and preserves users, orders and unmatched catalogue rows. A normalized checksum prevents reapplying the same import. The source namespace prevents fixture IDs from being overwritten by a different source. Run the official evaluation in a clean dedicated database with the authorized catalogue.
