# Development and verification

Changes to tool outputs, side effects or reconciliation semantics require a tool version change and a replay or recovery regression test. Preserve the verifier's independence from the component that produces the candidate result. Include the affected public workflow, measured outcome and limitations in a pull request. Report issues with the version, environment, expected outcome and a sanitized task trace.

Use the local deployment and test commands in the README. Application tests that exercise PostgreSQL require an isolated database specified through `P8_TEST_DSN`. Keep credentials, model weights, third-party corpora and recordings outside source control. Cite source licenses and use short evidence passages within permitted usage. Update the relevant experiment report whenever an implementation change alters a published result.
