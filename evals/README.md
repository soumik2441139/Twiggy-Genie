# Evaluation

The case schema stores the original intent, profile, initial state, expected constraints and outcomes, forbidden outcomes, optional MCP calls, assertions and metadata. The current runner executes explicit tool sequences through the official SDK and checks authoritative structured results. Use an isolated environment for adversarial cases.

Eight development cases cover checkout, prompt-injected catalogue content, Jain and eggetarian constraints, cart edits, budget, missing confirmation and closure. The 40 organizer intents are preserved with original IDs, wording, profiles and expected outcomes in the private `data/private/official-v1/intents.json`. Keep this file in an evaluation-only location and exclude it from application deployment. The current runner executes explicit tool-call cases. It does not yet consume the organizer's natural-language intent format. Official end-to-end evaluation remains deferred.

Reports describe the measured environment, samples, concurrency, warm-up, elapsed time, failures, tool counts, constraint failures and cost. Current evaluation uses zero models. Use a configured evaluation endpoint and a request budget that accommodates warm-up plus repetitions. Each case creates a fresh user.


Run from `backend` with a local case file and output path:

```powershell
uv run --locked python ../evals/runner.py --cases "$caseFile" --output "$reportFile"
```
