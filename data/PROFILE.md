# Dataset profiling

The initialized repository contained three setup files and the attachment contained only the brief. No organizer JSON, CSV or sample intents were available. Counts, six-city coverage, duplicate IDs, coordinates, hours, ratings, spice, diet, egg and allergen conventions, units, encoding, relationships, and cross-format consistency therefore remain unverified for organizer data.

The development intake contract uses UTF-8, string source IDs, INR minor units, minutes, WGS84 coordinate pairs, restaurant-local Monday-based hours and a three-level spice enum. A null dietary or Jain field records unknown evidence. A null allergen field records unknown evidence, an empty list records known-empty evidence, and a malformed list rejects the import. A missing availability flag remains unknown. No mapping from organizer columns is assumed.

| Intake field | Fixture evidence and normalized mapping |
| --- | --- |
| Restaurant and dish counts | 4 restaurants, 13 dishes, 2 city values |
| IDs and relationships | Unique within each type. Every dish references a supplied restaurant. Duplicate and orphan inputs reject. |
| Money and prep | Exact integer minor units and minutes. Nonpositive or malformed prices reject. |
| Ratings and coordinates | Rating constrained to 0–5. Coordinates require paired finite latitude and longitude within WGS84 bounds. |
| Diet, Jain and spice | Verified fixture labels veg, egg, meat and unknown. Jain true requires veg. Spice labels mild, medium and hot. |
| Allergens | Peanut, egg and milk labels are present. 9 dishes have known-empty lists and 1 has unknown allergen information. Common aliases normalize to a single label. |
| Hours and availability | Fixture uses explicit availability and has no restaurant hours. Unit tests use an overnight Saturday interval. |
| Text and encoding | UTF-8 input, 1 flagged synthetic description, no descriptions in agent-facing results. |

The intake does not infer new meanings for organizer values. Compare the canonical records derived from each authorized format, adjudicate mismatches, and record the exact source checksum and transformations before judge deployment.
