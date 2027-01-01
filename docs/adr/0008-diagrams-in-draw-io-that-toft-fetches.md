---
status: accepted
---

# Diagrams are draw.io files, drawn in a draw.io that toft fetches and keeps apart

The owner wants to draw in toft's own page, without the internet, and to open a drawing elsewhere. A diagram is therefore kept as
draw.io's text (`.drawio`), and its editor is draw.io's own, run from the disk in a frame. toft doesn't ship it: on the first use it
downloads one fixed version from GitHub and compares each file with a list of sums that is part of toft.

The frame has no origin (`sandbox` without `allow-same-origin`), as its code is a stranger's and a drawing may be too. For that the
console's guard answers GET without a cookie for exactly the files of that list. They are public and hold nothing of the owner's.

The other choices were diagrams.net in a frame (the drawing would stay here, but nothing works without the internet, and a page of somebody
else's changes under it); a port of its own with an origin (it also needs an exception in the guard, and a heavy drawing makes toft's page
stand still for half a second); Excalidraw (MIT, smaller, but no shapes for databases, clouds or UML, and a format that fewer
programs open); and an editor of toft's own. The cost is a version to keep right by hand: its makers support being embedded only on their own
site. Should it fail one day, the texts are XML that other programs read, and every picture has its drawing inside.
