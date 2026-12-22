# CI auth-page regression

The CI run after deployment failed two independent checks: Ruff formatting in
the database URL tests, and Lighthouse performance on login and registration.
The auth pages scored 93–94 against the existing 95 threshold; their reports
showed main-thread JavaScript blocking rather than layout shift.

Apply Ruff's formatter to the test. Keep validation schemas unchanged, but load
their Zod resolvers through an async import when React Hook Form validates.
This removes validation code from the initial auth-page download and execution.
Regression tests cover invalid login fields, password boundaries, and trimmed
registration names. Preserve Lighthouse's performance and accessibility limits.
Upload Lighthouse reports when CI fails so future regressions have evidence.

Local verification: frontend build, TypeScript, and all 11 unit tests passed.
Backend lint, format, and strict typing passed. GitHub CI is the final check.

## Interview questions

1. Why did CI fail? A formatting mismatch and excess auth-page JavaScript.
2. Why lazy-load validation? It is needed on interaction, not initial rendering.
3. Does this remove validation? No, the same resolver runs asynchronously.
4. Why keep the threshold? It preserves the performance requirement.
5. Why retain reports? They identify which metric regressed and where time went.
