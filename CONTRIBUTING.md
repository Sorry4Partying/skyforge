# Contributing

Thanks for taking a look. SkyForge is small on purpose, and the MILP is checked by tests on
instances small enough to verify by hand. Please keep it that way.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
make install      # pip install -e ".[dev]"  (includes matplotlib)
make check        # ruff, mypy --strict, pytest, offline demo
```

## Ground rules

* **Synthetic data only.** Don't commit real schedules, fleets or company data. Fleet types stay
  generic, and example outputs stay labelled synthetic.
* **No secrets.** The xAI key comes from `XAI_API_KEY`. `.env` is git-ignored, and `.env.example`
  holds a placeholder.
* **The solver decides, Grok explains.** Explanations may only use numbers from
  `scenarios.compare`. If Grok needs more context, add it to the comparison JSON rather than the
  prompt text.
* **Constraints get tests.** A new constraint or variable ships with a tiny instance whose optimum
  you can verify by hand (see `test_tiny_rotation_respects_fleet_count`).
* **Typed and formatted.** Code is `mypy --strict` clean and `ruff format`ted.
* **Dashboard data stays real.** If you change the model, run `make web` so `docs/data/skyforge.json`
  matches, and `make preview` if the visuals change.

## Commit style

Use short imperative subjects ("Add hub gate limit"), and explain the why in the body when it isn't
obvious.
