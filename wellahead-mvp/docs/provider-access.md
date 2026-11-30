# Provider access evidence

Recorded: 2026-11-01. Mode: offline tests only.

**G1 Access: BLOCKED. G2 Real data sufficiency: BLOCKED.**

No Google Cloud client, authorized test-account session, token encryption key,
wearable account linkage, or real retrieval was available to this implementation
session. No identity request or real health request was sent. Granted capabilities,
real record counts, and real date ranges are **not established**. Mocked tests are
contract checks and do not pass these gates.

## Verified implementation contracts

The adapter uses Google Health v4, read-only activity/sleep scopes, provider civil-day
step rollups, and sleep reconciliation filtered by provider-local wake date. Sleep
pages are staged before publication. Missing summaries remain null; recorded asleep
minutes are never calculated from time in bed. A successful Google login alone
cannot mark a health connection usable.

Official references checked on 2026-11-01:

- [Cloud project, API, and OAuth setup](https://developers.google.com/health/setup)
- [Health-account linkage and ACCOUNT_NOT_LINKED](https://developers.google.com/health/migration)
- [Identity response](https://developers.google.com/health/reference/rest/v4/users/getIdentity)
- [Civil-day request and rollup response](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/dailyRollUp)
- [Reconciliation and pagination](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/reconcile)
- [Sleep end-time filter syntax](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/list)
- [Sleep summary and interval fields](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints)
- [OpenAI function-calling SDK protocol](https://developers.openai.com/api/docs/guides/function-calling)

## Local access procedure

Configure the Google Cloud project, enable Google Health API, register the exact
local callback URI, configure consent testing and add the intended adult account.
Link that account through the Google Health mobile app. Put OAuth client credentials
and a persistent Fernet encryption key in the local ignored environment file.
Connect through the application, verify identity and granted capabilities, then run
the initial pull and a subsequent refresh. Update this document with sanitized result
categories, timestamps, stream counts, and date ranges. Never add account IDs,
tokens, callback codes, raw records, or private screenshots.

Remote revocation failure does not undo local disconnect. Account permissions can
also be removed through Google Account's third-party connections settings.
