# Contributing

Use Python 3.10+ and a disposable virtual environment. From the repository root run:

```sh
python -m pip install .
python -m unittest discover -s tests -v
python -O -m unittest discover -s bench
python bench/run.py --replay bench/windows.json
```

Linux tests use isolated child processes. Windows skips legacy Linux integrations. Never run cleanup against real user work, cycle swap, change host services or introduce network calls in tests. Give each fixture a new ZEN_STATE_DIR and ZEN_CONFIG_DIR. Test refusal and stale-owner paths before adding any intervention. Keep the portable core standard-library only.

For interface changes update help, JSON documentation, MCP tool definitions and tests together. Preserve the most restrictive ownership boundary. For performance claims freeze success criteria and controls before collecting data, include negative controls, publish sanitized raw results and report failures. Remove commands, hostnames, private project labels and account data from issues and examples.
