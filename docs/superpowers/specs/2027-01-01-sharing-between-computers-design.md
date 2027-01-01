# Sharing between computers: known computers, Share, the PIN and Arrivals

Status: draft of 1 January 2027, for the owner. It builds on **parcels**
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
anything that runs because it arrived; a door left open after the sharing is done; a colleague's
name for a tenant that they should not learn.

## Words

They go into `GLOSSARY.md` when this is approved.

- **Known computer:** another computer with toft that the owner added once, marked as their own or
  someone else's. _Avoid_: peer, device, friend, connection.
- **Share:** to send a parcel to another computer, or to save it as a file for it. _Avoid_: promote
  (that is from a tenant to personal), publish, sync.
- **Arrivals:** where received parcels wait until they are accepted or refused. _Avoid_: inbox
  (that is for captures), downloads.
- **PIN:** the six digits that let one parcel go to a computer that isn't known. _Avoid_: password
  (that is a file's), code, token.

## Who could do harm, and what stops them

| Who | What they could try | What stops it |
|---|---|---|
| Someone who listens on the network | read the parcel, learn the PIN | TLS 1.3 for everything; the PIN is never sent, and what is sent says nothing about it (SPAKE2) |
| Someone who stands between the two | answer in the other's place | a known computer is recognised by its key; with a PIN both sides prove that they know it *and* whose keys they see, so a third key fails |
| Someone who guesses | try PINs | one try is one connection; a wrong one costs that PIN, and the third ends the sharing: at most 3 in 1,000,000 |
| Someone on the network who is only a nuisance | open many connections, send junk, use up the tries | 8 connections at once, 10 seconds to begin, small limits on every message; used-up tries end the sharing and say from which address they came |
| A known computer that was taken over | send a parcel that does harm | nothing in a parcel runs; it waits in Arrivals, and says what in it *can* run once it is accepted |
| A hostile file | break out of its folder, fill the disk, hang the page | the parcel's reader has caps for members, sizes, depth and ratio, checks every path, and writes into a folder of its own |
| The owner, by mistake | send to the wrong person, send what is not meant to leave | the sheet says what goes, from which level and to whom; confidential things are named and asked about once more; restricted ones stay out for anyone else *(owner)* |

Not stopped, and said in the README: who has the other person's computer has what was sent; who
can write into this account's files can change toft itself; and a network can see *that* two
computers talk, how much, and the name this computer shows while it can be found.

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
  G <-->|TLS 1.3, both keys known or a PIN| H
```

- **A plugin, `toft-share`** (`plugins/share/`), in main alone. It makes parcels and takes them in by
  child dispatch, as every plugin reaches another. Chosen over a managing module: nothing of toft
  needs it to run, and who doesn't want it leaves it out.
- **The share door** is a listener of its own, in the process of the console or of
  `toft share receive`. It serves four messages and nothing else: no page, no operation, no file by
  name. The console's own server stays on `127.0.0.1` and knows nothing of it.
- **The door is closed unless something is going on.** It opens when the owner switches on Receive
  (an hour, or until off *(owner)*), or while a Share sheet waits to be fetched from. It closes with
  that, and with the console. Nothing opens it at a start.
- **One port**, 53420 *(call; a setting of the plugin)*, so that a firewall's rule stays true. Taken by
  another program: the door says so and opens on no other.

### This computer's key

At the first use the plugin makes a key pair (ECDSA P-256) and a certificate that it signs itself,
valid for 20 years. The private key is kept in the system's keyring beside the vault's secrets, never in
a file. The certificate's SHA-256 is what others know this computer by. A new key (`toft share
new-key`) makes every other computer ask again. A backup doesn't hold it: two computers with one key
could not be told apart.

The **name** that others see is the computer's own until the owner gives another.

### Known computers

A row in the plugin's catalog at Global: name, its certificate, "mine" or "someone else's" *(owner)*,
the last address, when it was added and last used. Connecting to one: TLS with both certificates. The
side that listens asks for the other's and accepts only those in the list; the side that connects looks at
the SHA-256 of the one it is shown. No certificate authority takes part, and a date or a name in a
certificate says nothing.

Rename and Forget are on the Known computers page. A computer that was forgotten is a stranger at the
next connection.

### Adding one

*(For the owner: this is one way less than we said on 1 January.)* We had: both type nothing and
compare a number. With the PIN there is a second way to meet, and two ways are twice as much to
build, to test and to get wrong. So adding a computer **is** a PIN share with "Remember this
computer" ticked, on both sides. Typing six digits also can't be waved through, as "Do the numbers
match? Yes" can.

### The PIN

```mermaid
sequenceDiagram
  participant S as Sender
  participant R as Receiver
  S->>S: shows 482 913, new every 30 s
  R->>S: connects (or S connects to R), TLS with no certificate known
  Note over R: types the address once, then the PIN
  R->>S: SPAKE2 message, made with the PIN and both certificates
  S->>R: SPAKE2 message and proof
  R->>S: proof, its own certificate signed for this connection
  Note over S,R: same PIN and same two certificates, or both stop
  S->>R: what the parcel is: things, size, from whom
  R->>S: yes
  S->>R: the parcel, its length and SHA-256
  R->>S: has it, in Arrivals
```

- **Who shows it:** always the sender, as it is their thing. The receiver types it, whoever connected to
  whom.
- **When it counts:** the receiver's try has to begin while the PIN is on the sender's screen. What comes
  after may take as long as it takes. A PIN that was used, rightly or wrongly, is gone: the screen shows
  the next one at once.
- **Three wrong tries end the sharing.** The sheet says so, with the address they came from, and the
  sender begins again. One try at a time: a second one waits.
- **What makes it safe** is SPAKE2, a key exchange with a short password (RFC 9382). Each try tells the
  other side one thing, whether that one PIN was right. Nobody can take what they heard and try the
  million PINs at home. Both certificates' SHA-256 are in what is agreed on, so a third party between the
  two, who has to show a certificate of its own, gets no further with the right PIN either.
- **The library:** `spake2` 0.9 (MIT, September 2024), which needs only `cryptography`, and that is in
  main's extra already. *Chosen over* writing it ourselves, and over a hash of the PIN with both
  certificates, which someone in between could try out in a second. It goes into the share plugin's own
  dependencies.
- **Six digits come from `secrets`.** No PIN is written anywhere: not in run history, a log, an address or
  the browser's storage. The page gets it from the console's server as it shows it.
- **It always counts as someone else's** *(owner)*: no logins, no run history, nothing restricted. When
  both ticked "Remember this computer", each side is asked there whether it is theirs, and only the *next*
  parcel may hold more.
- **Never on a file.** Six digits on a file are a million tries for a program that nobody stops. A file has
  a password or none *(owner)*.

### Finding each other

- **By address:** the sheet and Receive both show this computer's addresses in private networks
  (`192.168.1.20`), and a known computer's last one is tried first.
- **By itself:** while a sheet is open or Receive is on, and only then, a small message goes to the local
  network every 2 seconds (UDP, multicast 239.255.77.20, one hop): name, port, half of the
  certificate's SHA-256. Who hears one shows a tile "nearby". Nothing of a tenant is in it. Many company
  networks don't pass it on, so the sheet never says that nobody is there, only "Not in the list? Type
  the address".
- A tile says what toft knows: known, or nearby and not known. A name alone proves nothing: two
  computers can show one name, so a known one is matched by its key.

### Who has to be reachable

Windows blocks what comes in until an administrator has allowed it; without such rights it stays
blocked, whatever is clicked ([Microsoft on the
firewall's rules](https://learn.microsoft.com/en-us/windows/security/operating-system-security/network-security/windows-firewall/rules)).
So either side can be the one that listens:

1. The receiver has Receive on: the sender connects to it.
2. It can't be reached: the sender's sheet says "Ask them to get it from you", and shows address and PIN.
   The receiver types both under Arrivals, "Get from a computer".
3. Neither works: **As a file**.

The sheet tries 1, and moves to 2 by itself after 5 seconds. Before the first opening of the door the page
says that Windows will ask, and what No means. toft changes no rule of the firewall itself.

## Share, from the sender's side

- **Act `share`**, one key on every page *(the mockup proposes it)*, in the menu of a row, and as
  a button of the bar that shows when rows are ticked.
- **The sheet:**
  - *What goes:* the things by name, what they need beside them, the size. "from **northwind**".
  - *To:* tiles: known computers that answered just now first, other known ones, nearby ones, then
    **Add**, **With a PIN**, **As a file**.
  - *Options:* what it links to (ticked by hand *(owner)*); logins (only to a computer of mine); a password
    (only as a file); a line of text.
  - *What stays here:* restricted things and logins, each with its reason, before Send is pressed.
- **Confidential things** are named, and the sheet asks once more *(owner)*. Production has no part in
  this: a profile's settings go without its login, and say their environment.
- **Send:** the tile fills up, then says "Delivered", then "Accepted" or "Refused" when the other side
  has decided, if it can be reached within a day; else it stays "Delivered". Esc closes the sheet
  and the sending goes on; the header shows it as it shows a running job, with Stop.
- **A run** in the level it came from, `share.send`: the things' ids, the size, the computer's name and
  key, the way (known, PIN, file). Never a PIN, a password or the line of text.

## Arrivals, from the receiver's side

- It is a page at **Global**, as what arrives belongs to no level yet. The menu of every level shows a dot
  when something waits.
- A known computer's parcel comes in by itself while Receive is on, up to 2 GB; a larger one, and every one
  with a PIN, is asked about first, with its size and the space that is left.
- **Look first:** who it is from and how toft knows, when, the line of text, each thing with its kind and
  size. A query, a document and a notebook can be read as text. Nothing is drawn that could call out:
  pictures show as pictures, a page of HTML as its text.
- **What can run is marked:** notebooks, pipelines, projects, queries with a profile. Accepting runs none of
  them, and a project's VS Code settings and tasks are shown as new ones are (the trust question is VS
  Code's).
- **Accept** asks for the level, and for what is taken already: another name, or a new version of the one that
  is there, each time shown beside it *(owner)*. Then it is one run in that level, `share.accept`, with an Undo
  that puts what came in into the trash.
- **A whole tenant** can only be attached, as a tenant, with its own question.
- **Refuse** deletes it. What nobody looked at for 30 days goes to the trash, and from there as all does
  *(owner)*.
- **Never between two of the owner's tenants** *(owner)*. A parcel says where it was made in a way that only
  the home that made it can read (an HMAC of level and home with a key of the home). Accepting one's own
  parcel into another tenant is refused (`PARCEL_OF_ANOTHER_TENANT`). For anyone else the parcel holds no
  tenant's name.

## Operations

All in main, none for a project. S0 reads, S1 changes what can be undone, S2 asks.

| Operation | Tier | What it does |
|---|---|---|
| `share.computers` | S0 | The known computers, and this one's name and addresses. |
| `share.rename`, `share.forget` | S1 | Of a known computer. |
| `share.new_key` | S2 | A new key for this computer: every other asks again. |
| `share.receive` | S1 | Receive on, for how long, or off. |
| `share.send` | S2 | Make a parcel of things or of the tenant and send it: `to` a known computer, `pin=True`, or `file=`. |
| `share.fetch` | S1 | Get what another computer offers, by its address and PIN. |
| `share.arrivals`, `share.look` | S0 | What waits, and what is in one. |
| `share.accept` | S1 | Into a level, with the names that were picked. |
| `share.refuse` | S1 | Delete one that waits. |

In a notebook: `toft.share("sales.orders", to="Anna's laptop")`; a PIN share prints the PIN of the moment
and waits. In a terminal: `toft share send THING… --to NAME | --pin | --file PATH`, `toft share receive`.

## On the wire

One connection is one parcel. Four messages, each a length (4 bytes) and JSON of at most 64 KiB, then the
parcel's bytes: `hello` (version, what is wanted), `prove` (SPAKE2, or nothing for a known one), `offer`
(things, sizes, SHA-256), `take` or `no`. What doesn't parse, is longer, or comes out of turn ends the
connection with no answer. Versions: the lower of the two; a major that isn't known is refused with "update
toft on …".

The parcel is made whole before the first byte goes, in a temp scope of the call, so its size and
SHA-256 are known and a broken line leaves nothing half done here. The receiver writes to
`TOFT_HOME/arrivals/<id>/`, renames it when the SHA-256 is right, and deletes what is left of a broken
one at the next start.

## How it is tested

- Two homes on one computer, both on `127.0.0.1`, each with its own key in `MemorySecrets`. No test listens on
  another address, and none sends to the network.
- A third party in between, written for the test: with its own certificate and the right PIN, it gets
  nothing. One that listens: neither PIN nor parcel in what it heard.
- The clock is handed in, so 30 seconds take none. 1, 2 and 3 wrong tries; a try that begins at second 29 and
  ends at second 31; two at once.
- The parcel's reader and the four messages get junk, cut-off, too long, too deep and too many.
- A marker in the PIN and the password is looked for in runs, logs, temp files and the page's storage.
- By hand, once, by the owner: two real computers, a company network, the firewall's question.

## Order

1. The key, known computers, the door, `send` and `fetch` with a PIN, in the terminal.
2. Arrivals: look, accept, refuse.
3. The Share sheet, Known computers and Arrivals in the console.
4. Finding each other.
5. The notebook's line, and sending a whole tenant.

Steps 1 and 2 get a security review by someone who did not build them, before step 3 begins.

## For the owner

1. Adding a computer with the PIN instead of comparing a number ("Adding one"). Recommended.
2. A parcel of a known computer comes in without a question up to 2 GB while Receive is on. Recommended; the other
   way is to ask each time.
