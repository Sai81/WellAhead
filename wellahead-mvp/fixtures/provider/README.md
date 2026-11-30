# Fictional Google Health wire fixtures

These JSON records are authored synthetic examples using the official v4 schema,
checked on 2026-11-01. They are not captured API responses, account-access evidence,
or private health records. The test adapter uses them through HTTP mocks.

- `steps_daily_rollup.json`: one explicit zero and one absent rollup value.
- `sleep_reconcile_page_1.json`: a processed main-sleep session with asleep minutes
  distinct from time in the sleep period and a pagination token.
- `sleep_reconcile_page_2.json`: a pending session with no sleep summary.

Contracts: [dailyRollUp](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/dailyRollUp),
[reconcile](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/reconcile),
[Sleep fields](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints),
[wake-time filters](https://developers.google.com/health/reference/rest/v4/users.dataTypes.dataPoints/list).
