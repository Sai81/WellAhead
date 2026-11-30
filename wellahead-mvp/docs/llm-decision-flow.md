# Model decision flow

The configured LLM selects the next workflow decision: an applicable unanswered question, an eligible small-plan offer, a recorded-step summary, or a deferral. It receives aggregate comparison facts, confirmed settings and answers, the bounded choice catalog, and approved guidance. The application does not send a precomputed answer for the model to repeat.

Python still calculates the recorded-step comparison and candidate schedule. It enforces consent, adult confirmation, safety, question limits, data freshness, evidence and guidance references, ownership, and explicit plan approval. It renders explanations from validated reason codes. Those checks restrict what the model may choose; they do not choose among the remaining strategies.

Model requests use temperature zero and a versioned policy. A validated decision is saved with the assessment and reused for identical facts, model, and policy within 24 hours. This makes a saved review repeatable and avoids needless requests. A remote model is not guaranteed to reproduce identical output on a fresh request forever. If the model is disabled, consent is missing, or the response fails validation, the review pauses without an adaptive question or plan offer.

Tests and browser journeys inject a clearly labeled scripted adapter. `make demo-rules` disables model processing; it is useful for inspecting records but does not provide adaptive decisions. Real Gemini checks use fictional aggregates only and require the explicit `ALLOW_MODEL_SMOKE=yes` opt-in.
