---
status: accepted
---

# toft listens on the network only while the owner shares, and on a door of its own

Until now nothing of toft could be reached from another computer: the console and JupyterLab listen on `127.0.0.1`. Sending a
parcel to another computer needs one of the two to listen. So toft has a **share door**: a listener of its own, closed unless the
owner switched Receive on or a Share sheet waits to be fetched from. It serves the few messages that move one parcel, on one port and
one private IPv4 address, and closes with the time that is shown, when the computer slept, and with the console. The console's server
stays on `127.0.0.1` and knows nothing of it: no page, no operation and no file can be asked for from outside.

A computer is known by its own key (TLS 1.3, a certificate that it signed itself), or gets one parcel by a PIN of six digits
through a password-authenticated key exchange (SPAKE2, the library `spake2`).

The other choices were the console's server on the network (each of its operations one mistake away from a colleague's
browser); a server between the two (somebody has to run and trust it, and what the owner works on would leave their computers); an authority for
certificates, or accounts (more to keep than the sharing is worth, for two computers and a few people); and no sending at all, which is
what a file is for, and stays possible. The cost is a listener to keep right, a small library that is barely maintained, and a question of
the Windows firewall that only an administrator can answer. Where nobody may answer it, the other side listens, or the parcel goes as a
file.
