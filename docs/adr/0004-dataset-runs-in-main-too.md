---
status: accepted
---

# Dataset reads and writes lake tables in main too

Main is the owner's data workspace, and reading and saving lake tables is what happens there
most. So the dataset plugin runs in two places. In main, it reads lake tables into Arrow and
writes Arrow back to them, and does nothing else. In a runtime, it is a step in a job, such as
an Oracle read whose rows a dataset write puts into a lake. Linking a source to a lake always
needs a runtime.

This means deltalake is installed in main (about 160 MB), against the earlier rule that main
never installs a driver. Only dataset's code may import it, so main cannot touch a Delta table
except through dataset. The other choices were a worker start for every read and save from a
notebook (slow for the most common action) or moving the notebook into a runtime (which would
need every driver and credential in one place). The cost is that the same operations run in
two places and are tested in both.
