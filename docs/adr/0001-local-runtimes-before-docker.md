---
status: accepted
---

# Runtimes are local environments, not Docker containers

Runtimes are local environments that toft builds and manages from the tools picked for
them, not Docker containers. Docker can't be installed on some work machines, and for daily
ad-hoc work a container is overkill. What a runtime replaces is the throwaway folder with its
own venv, a pile of hand-installed libraries and credentials saved next to the code, so it
needs to be quick, resettable and managed, not fully isolated. A project is the fully
isolated option. Docker-backed runtimes may come later as a second kind; local runtimes come
first. Docker in CI, to test against real services, is fine.
