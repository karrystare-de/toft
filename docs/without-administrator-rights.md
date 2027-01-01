# Without administrator rights

toft needs none, and no `sudo`: all of it lies in folders of yours, and it listens on your own computer
alone. Only what it is installed with may ask for them.

## Git and uv for you alone

On Windows, in place of the two `winget` lines of the [README](../README.md#install):

```powershell
winget install --id Git.Git -e --scope user
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

- **Windows still asks for an administrator as Git is installed:** take the portable Git from
  [git-scm.com](https://git-scm.com/downloads/win), which is unpacked and not installed, and put its `cmd`
  folder on your `PATH`.
- **uv with `winget`** brings a package of Microsoft's with it, which asks for an administrator where it is
  not there yet. uv's own installer, above, puts uv into your user folder.
- **Linux and macOS:** uv's installer needs no `sudo`. Git is mostly there; where it is not, an
  administrator installs it once.

## What can stand in the way

- **A company's computer that lets no program start from your own folders.** uv, Python and toft's
  environment are such programs. Only its administrator can allow them.
- **Paths of more than 260 characters on Windows.** An administrator can allow longer ones; a short folder
  for `TOFT_HOME` does as well, and toft says so when it meets one.
- **Linux without a desktop** may have no Secret Service for the vault: see
  [the vault's README](../src/toft/vault/README.md).

## Never as administrator

Don't run toft in a terminal opened "as administrator", nor with `sudo`. What it makes there may be closed to
you afterwards. `toft storage doctor` finds that and says how to take it back.
