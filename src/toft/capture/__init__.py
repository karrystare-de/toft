"""Quick capture in a window of its own (`toft capture --window`), over whatever program one is in,
whether or not a console runs. See README.md here.

It is a root (`toft.ROOTS`) of its own, and not the CLI's or the inbox plugin's, as it has to be
there at once: `python -m toft.capture` imports the tenant list and Tk, shows the window, and only
then reads toft's operations, on a thread beside it. So nothing here imports `toft.session` or a
module at its top."""
