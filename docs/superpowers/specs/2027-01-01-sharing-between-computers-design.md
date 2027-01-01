# Sharing between computers: known computers, Share, the PIN and Arrivals

Status: approved by the owner on 1 January 2027, after a security review. Its mockups are the boards *Share* and *Arrivals* of
https://claude.ai/artifact/QqP13S1zJPrGwi8TG26Ush. It builds on **parcels**
(`2027-01-01-after-the-rebuild-design.md`, "Parcels"), and is the last part that is built.
What the owner decided is marked *(owner)*; the rest are calls, each with what it was chosen over.

## Intent

The owner works on two computers, and with colleagues at the same employer who have toft. Today a
query, a document or a whole tenant gets from one to the other by hand: saved as a file, mailed,
put in a folder. Share does it from the thing itself, as AirDrop does on a phone: pick who gets it,
press Send.

It is for one owner and the few people they know. It is no server, no sync and no team store.

## What it must do

1. Every thing has **Share**: on its page, in lists (also for several ticked), and on a tenant
   *(owner)*.
2. The Share sheet has what goes and its size, a tile for each receiver, and the options
   *(owner)*.
3. A **known computer** is added once and then needs nothing typed *(owner)*.
4. A computer that isn't known gets one parcel with a **PIN** of six digits that is new every 30
   seconds *(owner)*.
5. What comes in waits in **Arrivals** until the owner has looked at it and picked where it goes
   *(owner)*.
6. It works when one of the two computers can't be reached from outside. When neither can, the
   parcel goes as a file *(owner)*.
7. A notebook of main sends with one line. A project can't *(owner)*.

**Not in it:** sending over the internet or through any server between, keeping two copies the
same, seeing what another computer has, sending to several at once, going on with a transfer that
broke (it starts again), groups, and phones.

**What would make it a failure even if it works:** a parcel that reaches someone who was not meant;
anything that runs because it arrived; a door left open after the sharing is done; a login that ends
up at another server; a colleague who learns the name of a tenant, or of a thing that stayed here.

## Words

They are in `GLOSSARY.md`: **Known computer**, **Share**, **Arrivals**, **PIN**. Two more are used
here alone, as who connects has nothing to do with whose parcel it is: the **listener** waits and the
**caller** connects; the **sender** has the parcel and the **receiver** gets it.

## Who could do harm, and what stops them

| Who | What they could try | What stops it |
|---|---|---|
| Someone who listens on the network | read the parcel, learn the PIN | TLS 1.3 for everything; the PIN is never sent, and what is sent says nothing about it (SPAKE2) |
| Someone who stands between the two | answer in the other's place | a known computer is recognised by its key. With a PIN, someone in between who doesn't know it has one guess at each side and can't pass the messages on, as both sides prove which key they see |
| Someone who guesses | try PINs | a PIN is looked at once. At most 3 in 1,000,000 at the sender and 3 at the receiver, for each time a sharing is started; a hundred starts are 6 in 10,000 |
| Someone on the network who is only a nuisance | open many connections, send junk, use up the tries | 8 connections at once and 2 from one address, small limits on every message, and none waits for another; used-up tries end the sharing, say from which address they came, and offer the ways round |
| A known computer that was taken over | send what does harm | nothing in a parcel runs; it waits in Arrivals; what can run is named, and asks at its first run |
| A hostile file | break out of its folder, fill the disk, hang the page | the parcel's reader has caps for members, sizes, depth and ratio, checks every path, and writes into a folder of its own |
| A parcel with *my* things in it, changed | replace a pipeline that I run; send a stored login to another server | from someone else nothing that is here is changed by default; a profile is never a new version of one that is here and never gets a login that is here |
| A web page in the browser | reach the door | no cookie or login counts at the door, and `http` is no TLS |
| The owner, by mistake | send to the wrong person, send what is not meant to leave | the sheet says what goes, from which level and to whom; confidential things are named and asked about once more; restricted ones stay out for anyone else *(owner)* |

**Not stopped, and said in the README:**

- **Who knows the PIN while it counts is the receiver**, for toft. Whoever reads it out reads it to everyone
  who hears it: one of them can get that one parcel, or stand in the middle of it.
- Who has the other person's computer has what was sent to it. Who can write into this account's files can
  change toft itself.
- A network can see *that* two computers talk, how much, and the name that this computer shows while it can be
  found.

## The pieces

```mermaid
flowchart LR
  subgraph A["This computer"]
    T[A thing, or a tenant] --> S[Share sheet]
    S --> P[Parcel in a temp scope]
    P --> G[Share door]
  end
  subgraph B["The other computer"]
    H[Share door] --> R[Arrivals]
    R -->|look, pick a level| L[A level]
  end
  G <-->|TLS 1.3, a known key or a PIN| H
```

- **A plugin, `toft-share`** (`plugins/share/`), in main alone. It makes parcels and takes them in by
  child dispatch, as every plugin reaches another. Chosen over a managing module: nothing of toft
  needs it to run, and who doesn't want it leaves it out.
- **The share door** is a listener of its own, in the process of the console or of
  `toft share receive`. It serves the messages of "On the wire" and nothing else: no page, no operation, no
  file by name. The console's own server stays on `127.0.0.1` and knows nothing of it (ADR 0007).
- **The door is closed unless something is going on.** It opens when the owner switches on Receive
  (an hour, or until off *(owner)*), or while a Share sheet waits to be fetched from. Nothing opens it at a
  start.
- **It listens on one IPv4 address**, the one that the page shows: the private one of the network in use (`10/8`,
  `172.16/12`, `192.168/16`), or another that the owner picks from the list (a VPN). Never on `0.0.0.0`, never on
  IPv6, never on a public address. A call from outside the private ranges is closed at once.
- **It closes** at the time of day that is shown; when Receive ends; when a sheet that shows a PIN is closed, as that ends the sharing. A parcel that
  waits for a known computer goes on waiting without its sheet, an hour at most, with Stop in the header. It closes too when that address is gone; when
  the computer slept (its own tick of 5 seconds came more than a minute late), so that "an hour" doesn't go on the next
  morning in a café; and with the console. After that the owner switches it on again. A parcel that was agreed to goes on
  to its end.
- **One port**, 53420 *(call; a setting of the plugin)*, so that a firewall's rule stays true. Taken by
  another program: the door says so and opens on no other.

### This computer's key

At the first use the plugin makes a key pair (ECDSA P-256) and a certificate that it signs itself. Its subject is
`toft`, with no name of a person or a computer, as everyone who connects is given it; it is valid from 2020 to 9999, as a
wrong clock must not matter. Its SHA-256 is what others know this computer by.

The private key is kept in the system's keyring, named after the certificate and not after the computer, so two homes of
one account don't replace each other's. Python's `ssl` reads a key only from a file. So at each opening of the door toft
writes it encrypted (PKCS#8, with a random password of 32 bytes that is only in memory), loads it and deletes it. A backup
doesn't hold it: two computers with one key could not be told apart.

**A new key** (`toft share new-key`) makes every other computer ask again, and **doesn't end the old one**: only Forget on each
other computer does. `new-key` says so and lists them. For a computer that was stolen or sold the page says what helps: Forget it
on every other one, and change the logins that were sent there.

### Known computers

A row in the plugin's catalog at Global: the name that the owner gave it, its certificate, "mine" or "someone else's" *(owner)*,
the last address, when it was added and last used. Names in the list are unique, as `to="Anna's laptop"` picks by name, and the
other side can't change one later. When one is added whose name is there, the page asks "Is this *Anna's laptop* with a new key?",
and then forgets the old one.

No certificate authority takes part, and a date or a name in a certificate says nothing. Rename, Forget and "mine" or "someone else's" are on the Known
computers page, and so is this computer's own name for others. To make someone else's computer mine asks first, as logins may go there then. One that was forgotten is a stranger at the next connection. After a restore of Global the list is shown, as a backup
may bring back one that was forgotten.

### Adding one

*(Owner.)* First we had: both type nothing and compare a number. With the PIN there is a second way to meet, and two ways are twice as much to
build, to test and to get wrong. So adding a computer **is** a PIN share with "Remember this
computer" ticked, on both sides. It needs no parcel: *Add* is a PIN share of nothing. Typing six digits also can't be waved through, as "Do the numbers
match? Yes" can.

### The PIN

```mermaid
sequenceDiagram
  participant S as Sender
  participant R as Receiver
  S->>S: shows 482 913, new every 30 s
  R->>S: connects (or S connects to R): TLS, hello both ways
  Note over R: the owner there types the PIN
  R->>S: SPAKE2 message, and how long ago the first digit was typed
  S->>R: SPAKE2 message
  R->>S: proof, first
  Note over S: the PIN is spent now, right or wrong
  S->>R: proof, and what the parcel is: things, size
  R->>S: take it
  S->>R: the parcel
  R->>S: has it, in Arrivals
```

- **Who shows it:** always the sender, as it is their thing. The receiver types it, whoever connected to whom.
- **When it counts:** the PIN that stood on the sender's screen as the receiver typed its first digit, so who reads it at second
  28 isn't punished. It is the current one or the one before.
- **A PIN is looked at once.** It is spent when a proof made with it was looked at, right or wrong; taking it is one step under a
  lock, whatever connection or direction it came by, and the screen shows the next one at once. One PIN sharing at a time on a
  computer (`SHARE_BUSY`). The receiver's toft uses what was typed for one try and then asks again. A connection that ends before its
  proof has learned nothing and costs nothing: a port scan uses up no try.
- **In its last five seconds** the sheet says to wait for the next one, and the page where one types says that the PIN of the moment counts in which
  the first digit is typed.
- **Three wrong tries end the sharing** *(owner)*, at either side. The sheet says "Somebody at 192.168.1.77 typed wrong PINs", and offers
  what gets round a nuisance: the other way round (I connect to them, so nobody can reach me), As a file, Start again.
- **The receiver proves first.** Were it the sender, who guesses could test the guess against the sender's proof and hang up, and
  nobody would count it.
- **What makes it safe** is SPAKE2, a key exchange with a short password. Each try tells the other side one thing, whether that one PIN
  was right, and nobody can take what they heard and try the million PINs at home. Which certificate the listener has is in what both
  prove, so who hands the messages on fails.
- **The library:** `spake2>=0.9,<0.10` (MIT, September 2024), used in one module of the plugin, which checks the length first and takes
  every error as a wrong PIN without a reason. It is the one that Magic Wormhole uses. It is older than RFC 9382 and not the same, is barely
  maintained, and proves no key by itself: that is ours ("On the wire"). *Chosen over* CPace, 20 lines of ours over `cryptography`:
  cryptography that we would write ourselves; to be looked at again when it has an RFC number. *And over* a hash of the PIN, which
  someone in between could try out in a second.
- **Six digits come from `secrets`.** No PIN is written anywhere: not in run history, a log, an address or the browser's storage. In a
  notebook one line is updated and cleared at the end. `share.fetch` asks for it as for a password, so it is in no shell's history.
- **It always counts as someone else's** *(owner)*: no logins, no run history, nothing restricted. When
  both ticked "Remember this computer", each side is asked there whether it is theirs, and only the *next*
  parcel may hold more.
- **Never on a file.** Six digits on a file are a million tries for a program that nobody stops. A file has
  a password or none *(owner)*.

### Finding each other

- **By address:** the sheet and Receive both show the address the door listens on (`192.168.1.20`), and a known computer's last
  one is tried first.
- **By itself:** who can be *reached* says so, and nobody else: with Receive on, or a sheet that waits, a small message goes to the
  local network every 2 seconds (UDP, multicast 239.255.77.20, one hop, at most 512 bytes): name, port, half of the certificate's
  SHA-256. An open sheet only listens for them. Many company networks don't pass them on, so the sheet never says that nobody is
  there, only "Not in the list? Type the address".
- **A message is a hint.** The address is the one it came from; a tile reads "known" only after a connection has shown the key, and only
  that changes the last address. At most 30 tiles. Nothing is ever connected to because of one.

### Who has to be reachable

Windows blocks what comes in until an administrator has allowed it; without such rights it stays
blocked, whatever is clicked ([Microsoft on the
firewall's rules](https://learn.microsoft.com/en-us/windows/security/operating-system-security/network-security/windows-firewall/rules)).
So either side can be the one that listens:

1. The receiver has Receive on: the sender connects to it.
2. It can't be reached: the sender's sheet offers "Let them get it from you", and shows the address. Under Arrivals there, "Get from a
   computer" has the known ones, and a field for an address.
3. Neither works: **As a file**.

**A parcel is made for one receiver and goes to no other.** A sheet that waits, waits for the computer that was picked: the same key, and no
PIN. Another known computer that asks first gets nothing. A PIN is shown only for the tile "With a PIN", and that parcel was made for
someone else from the start. To go from a known computer to a PIN is a new choice, and makes the parcel anew: a parcel with logins is never
behind six digits because somebody blocked the first way.

**Before the first opening** the page says that Windows will ask, and about what: the program that listens is the Python that uv installed,
so a yes may hold for more than toft, and a No stays until an administrator takes it back. It shows the narrow rule to copy for an
administrator instead (this port, private networks, the local subnet). toft changes no rule of the firewall itself.

## Share, from the sender's side

- **Act `share`**, **Alt+,** on every page *(owner: each Alt+letter is taken on some page, and the comma lies beside the full stop that pins)*, in the menu of a row, and as
  a button of the bar that shows when rows are ticked.
- **The sheet:**
  - *What goes:* the things by name, what they need beside them, the size. "from **northwind**".
  - *To:* tiles: known computers that can be reached first, other known ones, nearby ones, then
    **Add**, **With a PIN**, **As a file**.
  - *Options:* what it links to (ticked by hand *(owner)*); logins (only to a computer of mine); a password
    (only as a file); a line of text.
  - *What stays here:* restricted things and logins, each with its reason, before Send is pressed, and the links in the texts that lead to
    one of them. **The parcel says nothing of it**: "Left out: layoffs_2027" would be the leak itself.
- **Confidential things** are named, and the sheet asks once more *(owner)*. Production has no part in
  this: a profile's settings go without its login, and say their environment.
- **A project for someone else goes without its history**, which holds names, mail addresses and every secret that was ever committed and
  taken out again. Ticked, it goes as a `git bundle`, which has no config and no hooks, and the sheet says that nobody looked through it.
- **Send:** where the other side is asked first it says "Waiting for Anna's laptop", then "Accepted" or "Refused" *(owner)*; the tile fills
  up, and it ends with "Delivered". What they do with it in Arrivals later isn't told: that would need a door that stays open, for a word one
  can ask for in the chat. Esc closes the sheet and the sending goes on; the header shows it as it shows a running job, with Stop.
- **A run** in the level it came from, `share.send`: the things' ids, the size, the computer's name and
  key, the way (known, PIN, file). Never a PIN, a password or the line of text.

## Arrivals, from the receiver's side

- It is a page at **Global**, as what arrives belongs to no level yet. The menu of every level shows a small number
  beside toft's name when something waits; a dot alone didn't say what it is.
- **"Open a file…"** is here too, for a parcel that came as a file: it waits and is looked at as the others.
- **A known computer's parcel comes in by itself** *(owner)* while Receive is on: up to 2 GB each, 5 GB and 20 parcels in all that wait, and only
  while 10 GB stay free. Above that, and always with a PIN, it is asked about first, with its size and the room that is left.
- **A question from a stranger** reads: *A computer that isn't known calls itself "Anna" (192.168.1.77)*. One such question at a time, and none
  from an address that was refused in this hour. A name from outside is at most 40 characters, without control or direction characters, and
  never formatted; the same for the names of things, here and on the sheet.
- **Look first:** who it is from and how toft knows, when, the line of text, each thing with its kind and
  size. A query, a document and a notebook can be read as text. Nothing is drawn that could call out:
  pictures show as pictures, a page of HTML as its text. The parcel stays one file, never unpacked, until it is accepted.
- **What can run is marked,** from whomever it comes; only someone else's asks at its first run: notebooks, projects, pipelines, presets, queries, profiles (they say *where to*), kits; and in a project also
  `.vscode`, `.claude`, `.cursor`, `.mcp.json`, `conftest.py` and the build settings. Accepting starts nothing: no `uv sync`, no
  environment, no VS Code. After that the thing keeps "from Anna's laptop, 3 January, not run here yet", and **its first run asks once** *(owner)*, with
  what it reaches: profile, host, tables it writes. The question stands where the harm would happen, and goes with that run or the
  first edit. `.git` and `.venv` in a parcel from someone else, at any depth, are refused.
- **Accept** asks for the level. From a computer of mine the one it came from is picked already; from someone else's none is. For a whole tenant it leads
  to Attach, which needs a name and a number. Then it is one run in that level, `share.accept`, with an Undo that puts what came in into the trash, and the
  old version of what it changed back on top.
- **From someone else nothing that is here is changed by default.** A thing whose id or name is here comes in beside it, with an id and a name
  of its own. "As a new version of mine" is a choice for one thing at a time, with the difference on the screen and a list of what uses it
  (pipelines, presets, documents) *(owner)*. Else who ever got a pipeline from me could send it back with one step
  changed, and my next run would run theirs.
- **A profile is never a new version of one that is here, and never gets a login that is here**, from whomever it comes, except in a tenant of
  one's own that is attached: it arrives as "needs a login". Else a "newer" profile with another host would make toft send my stored password
  there. A query, preset or pipeline from someone else names no profile of mine until I pick one, with its host and environment shown. The
  sheet never picks one because the names are the same.
- **A whole tenant** becomes a tenant, with its own question, and is never mixed into one. From a computer of mine it is attached. **From someone else it
  comes as things**, each written and read as a single one is, and toft's own operations make a new tenant of them. Raw catalogs would be
  another toft's state taken as one's own: jobs that wait to be applied, approvals, paths. A parcel with catalogs that comes from a computer
  that isn't mine, or with a PIN, is refused (`PARCEL_NOT_FOR_YOU`).
- **Refuse** deletes it, so it asks once. What nobody looked at for 30 days goes to the trash, and from there as all does
  *(owner)*.
- **Never between two of the owner's tenants** *(owner)*. A thing whose id is in *another* tenant of this toft is that tenant's, and is refused
  (`PARCEL_OF_ANOTHER_TENANT`, without the name of the thing there). It finds what came back through a colleague too. What was deleted
  here for good is missed; so be it. A parcel for a computer of mine names its tenant; for anyone else it holds no tenant's name.

### Logins on the way

Logins go only to a computer of mine. **A parcel with logins is always the encrypted one.** For Share toft makes the password itself (32
random bytes) and sends it in the offer, inside TLS; the other side keeps it in its keyring until the parcel is accepted or refused. Nobody
sees it, and no login lies readable in a temp scope here or in Arrivals there.

## Operations

All in main, none for a project. S0 reads, S1 changes what can be undone, S2 asks.

| Operation | Tier | What it does |
|---|---|---|
| `share.computers` | S0 | The known computers, and this one's name and addresses. |
| `share.rename`, `share.forget` | S1 | Of a known computer; `rename` also this one's own name for others. |
| `share.mark` | S2 | A known computer is mine, or someone else's. To someone else's needs no question. |
| `share.new_key` | S2 | A new key for this computer: every other asks again. It lists where the old one still counts. |
| `share.receive` | S1 | Receive on, for how long and on which address, or off. |
| `share.send` | S2 | Make a parcel of things or of the tenant and send it: `to` a known computer, `pin=True`, or `file=`. |
| `share.fetch` | S1 | Get what another computer offers: a known one, or by its address and PIN. With `dry_run` it says what is offered, or that nothing waits, and takes nothing. |
| `share.arrivals`, `share.look` | S0 | What waits, and what is in one. |
| `share.accept` | S1 | Into a level, with the names that were picked. |
| `share.refuse` | S1 | Delete one that waits. |

In a notebook: `toft.share("sales.orders", to="Anna's laptop")`; a PIN share shows the PIN of the moment
and waits. In a terminal: `toft share send THING… --to NAME | --pin | --file PATH`, `toft share receive`.

## On the wire

One connection is one parcel. A frame is 4 bytes of length and JSON; bytes in JSON are base64. `lp(a, b, …)` is each part
after its length in 8 bytes. The reviewer built this flow and ran it both ways round: right PIN, wrong PIN, a third party that
passes everything on, and a known computer that hands a proof on to another.

**0. TLS.** The door has one setting for everyone: TLS 1.3 alone, its own certificate, no client certificate, no session tickets, ALPN
`toft-share/1`, closed when that wasn't agreed on. `C` is the SHA-256 of the listener's certificate. The caller takes it from the certificate it
is shown; for a known computer it has to be that of *the one that was picked*, else it closes before it has sent a byte. (`ssl` can't ask for a
client certificate that it doesn't know without ending the handshake, so who calls is shown by a signature inside TLS. Not by
`tls-unique`, which TLS 1.3 doesn't define.)

**1. Hello.** `hello1`, from the caller: `v` (the versions it knows), `way` (`known`, `pin`), `want` (`send`, `fetch`), `nonce` (32 random bytes),
and for a PIN sending its `name`, which is worth nothing. `hello2`, from the listener: `v` (the highest that both know and that it still allows) and its
`nonce`. A listener that isn't waiting for this `way` and `want` closes.

`BIND = SHA-256(lp("toft-share/1", DIR, C, hello1, hello2))`, both hellos as the bytes that went over the line, `DIR` = `receiver listens` or
`sender listens`. It holds the version, the way, the direction, the listener's key and this one connection, and is in every proof.

**2. Who it is.**

| Way | Who | Sends | Then |
|---|---|---|---|
| known | caller | `prove`: its certificate, and ECDSA over `lp("toft-share/1 known", SHA-256(certificate), BIND)` | The listener checks the signature against the certificate *in its list*. To fetch, it has to be the computer this parcel was made for; to send, Receive has to be on |
| PIN | receiver | `spake`: `pA` (33 bytes), `age` (0 to 30 seconds) | The sender takes the PIN of then, if it isn't spent |
| | sender | `spake`: `pB` (33 bytes) | Both have `K` |
| | **receiver** | `proof`: `cA = HMAC(KA, lp(BIND, pA, pB))` | The sender, under the lock: is the PIN unspent? Now it is spent. Compared in constant time; wrong: counted, closed, nothing said |
| | sender | `proof`: `cB = HMAC(KB, lp(BIND, pA, pB, cA))` | The receiver compares |

The receiver is always SPAKE2's A and the sender its B, with the names `"receiver" + BIND` and `"sender" + BIND`. `KA` and `KB` come from `K`
by HKDF-SHA256 with `toft-share/1 receiver proves` and `toft-share/1 sender proves`; `K` is used for nothing else. An answer that depends on the PIN
goes out 250 ms after what it answers, right or wrong.

**3. Remember**, with a PIN and when both ticked it: each side's yes and name, and the caller's certificate with its signature over
`lp("toft-share/1 remember", SHA-256(certificate), BIND)`. Whose computer it is, each owner is asked at home, and the answer is never sent.

**4. The parcel.** `offer` from the sender: things (kind, name, size), size, SHA-256, the line of text, and for a computer of mine the
password. `take` or `no` from the receiver. The bytes, exactly as many. `has` from the receiver, once the SHA-256 is right and the file has its name.

| What | Limit |
|---|---|
| From the connection to the end of step 2, in all | 10 s; 2 min where a person has to type the PIN first, one at a time |
| From `pA` to `cA` | 5 s |
| Waiting for the owner's `take` | 5 min |
| Bytes that stand still | 30 s |
| Connections at once | 8, and 2 from one address |
| A frame before the proof, and after | 4 KiB, 64 KiB |
| Every end before the proof | the same: closed, with no reason. Only "update toft" is said, after `hello1` |

JSON that is nested too deep ends the connection like any other junk (Python raises `RecursionError` there, no `ValueError`).

The parcel is made whole before the first byte goes, in a temp scope of the call, so its size and
SHA-256 are known and a broken line leaves nothing half done here. The receiver writes to
`TOFT_HOME/arrivals/<id>/`, an id of its own making, renames it when the SHA-256 is right, and deletes what is left of a broken
one at the next start.

## How it is tested

- Two homes on one computer, both on `127.0.0.1`, each with its own key in `MemorySecrets`. No test listens on
  another address, and none sends to the network.
- **A third party in between**, written for the test: one with its own certificate that passes every message on gets nothing; one that
  guesses has one guess at each side; one that only listens has neither PIN nor parcel in what it heard.
- **Each row of "On the wire" with one field changed** (another `C`, another `DIR`, a swapped nonce, `v` cut down): both stop.
- Guess, don't prove, hang up, a thousand times: no try is used, and no proof was ever sent. Two right proofs for one PIN at the same
  moment: one gets in.
- A second known computer asks for the first one's parcel: nothing. The first can't be reached: no PIN is shown by itself.
- A parcel with *my* profile's id and another host: no login moves. *My* pipeline with a step changed: mine still runs.
- The clock is handed in, so 30 seconds take none. 1, 2 and 3 wrong tries; a PIN typed at second 28; the clock jumps an hour: the door is
  closed.
- The parcel's reader and every message get junk, cut-off, too long, too deep and too many.
- A marker in the PIN, the password and a login is looked for in runs, logs, temp files, Arrivals and the page's storage.
- By hand, once, by the owner: two real computers, a company network, the firewall's question and what its yes opens.

## Order

1. The key, known computers, the door, `send` and `fetch` with a PIN, in the terminal.
2. Arrivals: look, accept, refuse.
3. The Share sheet, Known computers and Arrivals in the console.
4. Finding each other. It may wait: an address that is typed once does the work where multicast doesn't arrive.
5. The notebook's line, and sending a whole tenant.

Steps 1 and 2 get a security review by someone who did not build them, before step 3 begins.

## What the owner decided last

On 1 January 2027, with the mockups: a computer is added with the PIN, not by comparing a number ("Adding one"); a known computer's parcel comes in
without a question while Receive is on, up to 2 GB each and 5 GB in all; what came from someone else asks once before its first run here ("What
can run is marked").

## What the review changed

A security review on 1 January 2027 found the idea sound and the first text not ready to build: eleven musts, all in here. Three things
it found are easy to lose again: the receiver proves first; a PIN never follows by itself on a known computer that can't be reached; and a
profile that arrives never meets a login that is here. Not taken: to shut an address out after its first wrong PIN, as that is also who
mistyped. Dropped with it: a mark of level and home in each parcel (ids say it already, and two colleagues could have told that theirs come
from one tenant), and "Accepted" or "Refused" a day later.
