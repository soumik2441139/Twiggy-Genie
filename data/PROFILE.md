# Dataset profiling

The initialized repository contained three setup files and the attachment contained only the brief. No organizer JSON, CSV or sample intents were available. Counts, six-city coverage, duplicate IDs, coordinates, hours, ratings, spice, diet, egg and allergen conventions, units, encoding, relationships, and cross-format consistency therefore remain unverified for organizer data.

The development intake contract uses UTF-8, string source IDs, INR minor units, minutes, WGS84 coordinate pairs, restaurant-local Monday-based hours and a three-level spice enum. A null dietary or Jain field records unknown evidence. A null allergen field records unknown evidence, an empty list records known-empty evidence, and a malformed list rejects the import. A missing availability flag remains unknown. No mapping from organizer columns is assumed.
