# Local demonstration script

## Prepare

Run `make setup` and `make demo` from `wellahead-mvp/`, then open http://localhost:5173. This path uses synthetic records and a real SQLite database. With Gemini configured and explicit Settings consent, the model selects workflow decisions; otherwise the review pauses after showing evidence. Browser tests use an explicit scripted adapter and never call a provider. The persistent banner and content notice identify these boundaries.

## A — Context supports a small plan

1. Confirm adult participation and select **Profile A · usual device wear**.
2. Inspect recorded steps, main sleep, missing dates, and separate retrieval timestamps.
3. Click **Review my activity**. Inspect reference/recent dates, medians, and observed counts.
4. Open evidence. Explain that this is a frozen snapshot, and that the 25% rule is a prototype threshold.
5. Answer **Usual wear**. Reload, reopen Activity review, and verify the answered question does not repeat.
6. Answer **A busy week**. Explain what the answer changed.
7. Choose the easy-walk habit. Verify the three explicit dates and times. The plan is still a draft.
8. Click **Approve this three-day plan**. Verify the active status. Future check-ins remain closed.

## B — Same measurements, measurement uncertainty

1. Switch fictional profiles using the banner; select Profile B.
2. Review activity and answer **Less wear**.
3. Show the deferral and absence of a practical-barrier question or plan offer. Lower recorded steps do not establish lower actual activity.

## C — Persist an honest check-in

1. Open My small plan for a profile without an active plan, or cancel the active plan.
2. Click **Try a fictional past-plan check-in**. These past items are explicitly fictional; no clock is advanced.
3. Record **Partly done** and practicality **2**. Save, reload, and verify both remain recorded.
4. Explain that unknown completion remains unknown; wearable steps cannot mark a plan complete.

## D — Settings and data controls

Change availability or safety under Settings. Previously created drafts must be re-reviewed before approval. Demonstrate disconnect and local deletion only with the fictional profile. Deletion signs the session out and purges owned rows; it does not claim forensic secure erasure.

## Separate live-data demonstration

Only attempt after local Google prerequisites are configured. Start live mode using its separate database, authorize read-only permissions, verify health linkage, retrieve actual records, and refresh again. Document sanitized counts, ranges, and blockers in `provider-access.md`. Stable, short, or missing real history must remain no-change/insufficient-history. Do not present the synthetic interaction as a live-data result.

Live action guidance remains disabled pending genuine team review. The real model demonstration also needs a configured model/key, explicit opt-in, successful read-only tool calls on both branches, and recorded actual metrics. A disabled model or failed model request does not generate a replacement question or offer.
