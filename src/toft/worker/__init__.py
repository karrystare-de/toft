"""The worker: `python -m toft.worker` runs one ticket inside a runtime.

Main starts it in a runtime's environment, sends it one ticket over stdin and reads one
result back over stdout (`toft.dispatch.channel`). See `__main__`, README.md and the design,
"The worker: running one ticket". `--doctor` reports what imports in the runtime instead
(`storage.env_doctor` runs it).
"""
