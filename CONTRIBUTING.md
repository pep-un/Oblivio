# Contributing to Oblivio

This guide applies to human and automated contributors.

## Workflow

1. Identify the requested outcome and the corresponding backlog item. Discuss material changes to requirements or architecture before implementation.
2. Keep changes focused and reviewable. Follow established conventions; use a feature branch and descriptive commits when working in Git.
3. Implement the functionality and its tests together; update affected documentation and migrations.
4. Run relevant checks and the complete test suite before requesting review. Report commands, actual results and any checks that could not run.
5. Explain the change, rationale, risks, migration impact and remaining limitations in the review description. Link the relevant backlog item. Do not merge or publish without authorization.

## Engineering expectations

- Prefer native Django conventions, clear domain naming, typed public boundaries where useful, and readable, maintainable object-oriented code. Avoid abstraction without a demonstrated need.
- Use standard Python formatting, concise docstrings for non-obvious contracts and comments that explain decisions rather than restating code.
- Handle expected failures explicitly. Avoid broad exception swallowing, hidden side effects and unbounded operations.
- Keep direct dependencies minimal, maintained and versioned in requirements.txt; let pip resolve their transitive dependencies. Document new direct dependencies and review security and license compatibility.
- Use synthetic examples only. Never commit secrets, real personal data, databases, exports or identifying logs. Report suspected security issues privately to the maintainers, not in public issues.
- Contributions must comply with [LICENSE](LICENSE). Retain notices for third-party code and assets. Do not copy code or assets without permission. Keep the corresponding source accessible in accordance with the license.

## Simplicity checklist

- Use native Django CRUD and existing widgets where they fit. Justify new dependencies or abstractions with a current need.
- Keep each rule in one place. Put predicates on models and coordinate multi-object writes in transactional services.
- Remove obsolete paths and duplicate explanations. Preserve public URLs, profile isolation, validation and rollback guarantees.
- Test observable behavior. Keep implementation assertions only for explicit contracts.

## Testing strategy

Use Django's test runner and deterministic, isolated tests by default. Test against the supported database, not an unrelated engine.

| Level | Expectations |
|---|---|
| Unit | Domain transitions, normalization, forms, parsers and provider contracts; table-driven boundary cases. |
| Integration | ORM constraints, transactions, migrations, multi-object changes, rendered views and authorization. |
| Security | Two independent users, forged IDs and POSTs, direct URLs, CSRF, escaping, scoped downloads, minimal logs; outbound safety and parser isolation once network features exist. |
| Regression | Reproduce each corrected defect with a test that would fail without the fix. |
| Operational | Clean local startup, environment validation, persistent storage, backup/restore and upgrades; scheduled command behavior when applicable. |

Use fixtures or injected transports instead of live websites and search engines in automated tests. Security-sensitive network behavior can additionally be verified in a controlled isolated environment using synthetic data. Do not make external requests in ordinary tests. Include success, failure, empty, duplicate and unauthorized cases where relevant. Avoid a numeric coverage target in place of meaningful behavior coverage.

Run the applicable commands from the repository root:

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

Set the local environment as described in README before running these checks. Test fresh migrations and upgrades from supported releases on disposable databases. Never run destructive checks against user data.

## Definition of done

A backlog item is done only when:

- Its acceptance criteria are met and the change is within the intended scope.
- New and changed behavior is covered by meaningful tests; regressions and security boundaries are tested.
- Relevant checks and the full test suite pass; any deferred check is explicitly reported and prevents claiming full verification.
- Database migrations preserve supported existing data; schema changes and operational consequences are documented.
- Failure paths are comprehensible, safe and free of private information or secrets in diagnostics.
- The implementation is idiomatic, maintainable, accessible where applicable, and adds no unnecessary dependencies or code.
- Documentation, setup instructions and affected backlog status are accurate.
- The change is ready for independent review, with no known blocking defects.

## References

- [Django testing](https://docs.djangoproject.com/en/5.2/topics/testing/)
- [Django migrations](https://docs.djangoproject.com/en/5.2/topics/migrations/)
- [Django local development tutorial](https://docs.djangoproject.com/en/5.2/intro/tutorial01/)
