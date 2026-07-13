# Contributing

Issues and PRs are welcome.

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/your-idea`)
3. Keep changes focused -- one behavior change per PR
4. Verify the bot still starts cleanly (`./.venv/bin/python -m py_compile bot.py`) and, if you
   have a running CLI server, smoke-test the affected command manually
5. Open a Pull Request describing what changed and why

## Reporting a new compatible CLI fork

If you get this working against another OpenCode-fork CLI, please open an issue or PR with:
- The CLI name and version
- Whether it needs `API_PREFIX=/api` or `API_PREFIX=` (empty)
- Any endpoint differences you had to work around

This helps keep the README's compatibility notes accurate for everyone else.
