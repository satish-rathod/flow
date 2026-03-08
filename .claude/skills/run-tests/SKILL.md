---
name: run-tests
description: Run the Flow test suite. Optional args to filter by test name pattern.
---

# Run Tests

Run the Flow test suite using pytest.

## Default (no args)

```bash
uv run pytest tests/ -x -q
```

## With filter (args provided)

If the user provides arguments, use them as a `-k` filter:

```bash
uv run pytest tests/ -x -q -k "{args}"
```

## With specific file

If the user provides a filename like `test_config` or `test_config.py`:

```bash
uv run pytest tests/test_config.py -v
```

## Rules

- Always use `uv run pytest` (not bare `pytest`)
- Use `-x` to stop on first failure
- Show the full traceback for failures
- If all tests pass, report the count
