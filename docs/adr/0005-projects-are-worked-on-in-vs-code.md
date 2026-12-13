---
status: accepted
---

# Projects are worked on in VS Code

A project is developed in desktop VS Code, which the project template sets up: the project's
venv as the interpreter, tests, debugging and notebooks on that venv, and buttons that send
lint, format, test and uv commands through toft. The console keeps a project page (status
read from the project's own files, results of the runs toft started, and links), but it has
no code editor and runs no project notebooks.

VS Code's terminal can run anything in the project, and toft does not try to stop it. Control
comes from how toft sets a project up and from recording what toft starts, not from keeping
the owner out of their own tools. Two rules stay enforced: project code cannot reach toft
(toft is not installed in the project's venv, and the project gets no token or tenant), and
secrets reach a project only through runs toft starts. Debugging is one of those runs: toft
starts the program waiting for a debugger, and VS Code attaches to it.

The other choices were project cell groups inside the main notebook (no file tree, no
debugger) and code-server embedded in the console (a heavy Node install with a different
extension store). The cost is that work done in VS Code's terminal is not recorded, and a good
project experience needs VS Code installed. Doctor reports when it is missing, and every
project operation still works from the command line and the console.
