# Contributing

Thanks for taking an interest.

## Issues are welcome

Bug reports, ideas and questions are all useful. Please
[open an issue](https://github.com/nuncaeslupus/research-buddy/issues/new/choose) and pick the
template that fits.

- **Bug:** say what you did, what you expected and what happened, plus your
  version and operating system.
- **Idea:** describe the problem you have before the solution you picture.
- **Security problem:** do not open an issue — see [SECURITY.md](SECURITY.md).

## Pull requests are not accepted for now

This project is maintained by one person, who reviews and writes every change
themselves. Pull requests from outside will be closed without review — not
because they are unwelcome, but because reviewing outside code safely takes
more time than the project has.

If you have a fix, describe it in an issue. A snippet or a diff pasted into the
issue is fine, and if it is used you will be credited in the commit.

This may change as the project grows; this file will say so when it does.

## Secure development

- Ruff runs the `S` (flake8-bandit) security rules over the whole repo; `assert` and
  subprocess rules are relaxed only under `tests/`. Any `# noqa: S###` must say why.
- `tests/test_fuzz.py` (Hypothesis, about 200 examples per property) throws garbled
  Markdown at the build, clean and validate paths, which must never crash.
- Mutation testing: `make mutation` runs mutmut over `src/research_buddy/` and prints the
  results (`mutants/mutmut-cicd-stats.json`). The README badge is not committed: the weekly
  `mutation.yml` workflow publishes it to the `badges` branch.
- Agent-authored HTML is sanitized at render time (`sanitize_html.py`); keep it that way.
- The repo uses Dependabot and OpenSSF Scorecard; report vulnerabilities privately as
  described in [SECURITY.md](SECURITY.md), never in a public issue.
