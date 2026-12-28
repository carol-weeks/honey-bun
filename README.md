# Family Sharing

Shared folders for Sona people, on Sona and on Windows. It works like Dropbox, OneDrive or Google Drive, but only people who are invited, or let in by an administrator, can join, and there are no public links. Made for screen readers first: everything works from the keyboard, and every control has a name.

## What it does

- Everybody has folders of their own, and can share each of them with other people. For each person you choose whether they can change files or only look.
- Invitations go by email, and people accept from the email: a link opens a page to accept or say no, and to make an account. The server sends the email, or your own mail program does.
- People can also sign up, in the app or on the web page of the server. An administrator says yes or no to each of them.
- A Family Sharing folder on your computer keeps itself up to date with the server, in both directions, also while the window is closed.
- Family Sharing says what others do, such as "Josh added song.mp3, in Music".
- Deleted files and earlier versions are kept for 30 days. When two people change the same file at once, both files are kept. Before many deletions it asks.
- Each shared folder can be kept on this computer, or only used in the window.

## Install

- Sona or another Linux with Nix: `nix profile install -f https://github.com/sona-groop/family-sharing/archive/main.tar.gz` or `nix-build`, then `result/bin/family-sharing`.
- Windows 10 and 11: run FamilySharing-Setup.exe from the newest release. It needs no administrator rights. It is not signed, so Windows may ask whether you trust it: choose More info, then Run anyway.

Press F1 in the app for the guide ([data/GUIDE.txt](data/GUIDE.txt)).

## The server

The files are kept on a server that one person runs for the group. [DEPLOY.md](DEPLOY.md) says how to run one on the internet. To try it, or for a home, choose "Set up Family Sharing on this computer" at the first start.

The person who runs the server can read the files on it, so use a server run by somebody you trust. Files are not encrypted on the server's disk by Family Sharing.

## For developers

- `family_sharing/server.py`: the server (Python and SQLite, no other libraries)
- `family_sharing/sync.py`: keeps the folder up to date
- `family_sharing/app.py`: the window (wxPython on both systems)
- Tests, inside `nix-shell`: `tests/run.sh`, `tests/window_test.sh first`, `tests/window_test.sh daily`, and for Windows `windows/build.sh` (in `nix-shell windows/shell.nix`), then `tests/windows_test.sh`

## License

Copyright (C) 2026 Carol and Josh (jhdrummer3). GNU Affero General Public License, version 3 or later. See [LICENSE](LICENSE).
