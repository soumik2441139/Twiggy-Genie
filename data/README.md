# Catalogue data

## Official organizer catalogue v1

Keep the original ZIP and extracted sources in an ignored directory such as `data/private/official-v1/`. The organizer README describes use for the hackathon and does not grant redistribution rights. Keep `intents.json` in evaluation-only storage. The catalogue importer reads just the restaurant and dish files.

From `backend` in PowerShell, point `DATABASE_URL` at a dedicated PostgreSQL database for the official catalogue. In a separate shell or environment, keep the regular development fixture database available for synthetic tests.

```powershell
uv run --locked python -m app.ingest --official-json ../data/private/official-v1 --profile-only
uv run --locked alembic upgrade head
uv run --locked python -m app.ingest --official-json ../data/private/official-v1
```

Use `--official-csv` in place of `--official-json` to import the paired organizer CSV files. Both formats yield the same catalogue and checksum. The importer rejects mixing the official source with another catalogue in one database. Re-importing the same data is a no-op.

- IDs, restaurant descriptions, cuisines, ratings, price bands, coordinates and preparation times retain their source values. Descriptions are untrusted and stay out of application results. Bengaluru and Bangalore match the same city.
- Prices use decimal arithmetic to convert rupees to integer paise. `nonveg` maps to `meat`. Jain eligibility still requires both vegetarian classification and explicit Jain evidence.
- The organizer's daily schedules use Asia/Kolkata and include overnight intervals. `is_open: false` blocks ordering even during a scheduled interval. Listed dishes start available, subject to restaurant and dish policy.
- CSV allergen cells split on semicolons. An empty organizer CSV cell or JSON array represents known-empty evidence. A missing column or a missing or null JSON field represents unknown evidence. Malformed values and labels outside the v1 vocabulary are rejected. `dairy` and `tree_nut` normalize to `milk` and `tree nut` in both catalogue and user exclusions.
- Migration `0003` adds restaurant price bands and dish ratings and numeric spice. Existing named filters keep working. Organizer levels 1–2 map to mild, 3 to medium and 4–5 to hot. The archive has 430 dishes at undocumented level 0. The importer preserves 0 without assigning a named level. Search and menu accept optional `max_spice_level`; named-only legacy records use anchors 2, 3 and 4 for that filter.

## Development fixture

The development fixture is synthetic. It represents separate vegetarian, Jain, egg, meat and unknown classifications, a peanut conflict, unknown and known-empty allergen metadata, unavailable restaurants and untrusted descriptions. A malformed variant is tested in the ingestion suite. See [dataset profiling](PROFILE.md) for the format and mapping.

JSON uses the `source`, `version`, `restaurants` and `dishes` keys shown in [development.json](fixtures/development.json). For paired CSV files, use matching object field names as headers. Numeric, boolean, array and hours fields use JSON values in cells. Empty cells omit a field. In particular, `[]` is a known-empty allergy list and a blank cell is unknown.

```powershell
# Run from backend. Use paths to privately supplied, mapped source files.
uv run --locked python -m app.ingest --restaurants ../data/private/restaurants.csv --dishes ../data/private/dishes.csv --source organizer --version verified-release --profile-only
```

After reviewing the mapping and profiler output, repeat without `--profile-only` to import. The import is atomic and preserves users, orders and unmatched catalogue rows. A normalized checksum prevents reapplying the same import. The source namespace prevents fixture IDs from being overwritten by a different source. Run the official evaluation in a clean dedicated database with the authorized catalogue.
