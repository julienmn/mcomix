# Troubleshooting

## Logs

A log says what MComix did, and is the first thing a bug report needs.

```bash
mcomix -W debug -o mcomix.log
```

On Windows, in PowerShell (the installer puts MComix in `C:\Program Files\MComix`; for the zip, use its folder):

```powershell
& 'C:\Program Files\MComix\MComix.exe' -W debug -o "$HOME\mcomix.log"
```

- `-W` sets the detail: `all`, `debug`, `info`, `warn` (default) or `error`.
- `-o` writes the log to a file as well. `MComix.exe` has no console, so on Windows the file is the only way to see it.
- An error MComix did not expect is logged with its traceback.
- From `info` on, the log names the desktop: Wayland, X11 or Windows, and the desktop and session type the system reports.

## A book does not open

- RAR, 7z, LHA and PDF need a helper program or library: see [Install](install.md#requirements). The Windows packages carry them.
- MComix does not use `unrar-free`.
- A PDF that will not open although PyMuPDF is installed: PyMuPDF may fail to load, such as after a system update replaced a library it was built against. MComix then logs a warning saying why, and opens PDFs with `mutool` where that works. Reinstall or update PyMuPDF.
- Every page missing, and the status bar saying there is no room left to unpack: the folder books are unpacked in is full. Free room there, or choose another folder under "Unpack books in" on the preferences' Advanced tab.
- Otherwise, run MComix with a log as above, open the book, and attach the log to a bug report.

## The window stays black, flickers or crashes at start

GTK draws with the graphics card, and some drivers fail at it. Its software renderer avoids them:

- Linux: `GSK_RENDERER=cairo mcomix`
- Windows, in PowerShell: `$env:GSK_RENDERER = 'cairo'; & 'C:\Program Files\MComix\MComix.exe'`

If that helps, set `GSK_RENDERER=cairo` in your environment for good, and mention the driver in a bug report.

## MComix stops responding

On Linux and macOS, MComix writes where each of its threads is when it receives `SIGUSR1`.
`pgrep -af mcomix` lists its process; send the signal to its number, not to a process naming `multiprocessing`:

```bash
kill -USR1 <number>
```

The threads go to the log file `-o` names, or to standard error without one.
MComix keeps running.
Attach what it wrote, and the log, to a bug report.

## MComix takes long to start

Start it with a log, as above, at `-W debug`.
Each step of the start is logged as it begins, to the millisecond: the session bus (where "Open files in the window that is already open" is on), GTK, building the main window, showing it, the fonts of the status bar, "Started".
On Windows the first line says how long the process ran before Python started: that time goes to Windows loading MComix' files, an antivirus scanning them for instance.
The second says how long MComix' own modules took to load, GLib's libraries among them.
Each step also says how much processor time MComix had used.
Far less processor time than time taken means MComix waited: for the disk, or for an antivirus, which scans in a process of its own.
About as much means the processor was busy with MComix: a slow or emulated one, as on Windows on Arm.
On Windows 11, Smart App Control checks every file of a program that is not signed, and MComix' package is not.
Windows may then say it scans MComix before it opens.
A log of such a start shows little processor time against a long wait.
Attach the log to a bug report.

## Wrong version

- "Help → About" shows the version; so does `mcomix --version` on Linux.
- This MComix counts year and month, as 26.09.
- MComix 3.x is the original on GTK 3: the `mcomix` package of Linux distributions, Flathub, WinGet and Scoop.

## Settings and data

What | Linux | Windows
-----|-------|--------
Preferences (`preferences.conf`), keys (`keybindings.conf`) | `~/.config/mcomix` | `%APPDATA%\MComix`
Library, bookmarks, last pages, page turns, reading directions, pages to skip or to show alone, library covers | `~/.local/share/mcomix` | `%APPDATA%\MComix`
Thumbnails of books and images | `~/.cache/thumbnails`, shared with other programs | `%APPDATA%\MComix\.thumbnails`
Library covers as last drawn, to show them sooner | `~/.cache/mcomix` | `%APPDATA%\MComix`

On Linux, `XDG_CONFIG_HOME`, `XDG_DATA_HOME` and `XDG_CACHE_HOME` move these.

A book's covers go when it leaves the library. Once a day, as MComix starts, it also removes the covers that belong to no book and are more than a day old, and the `library_covers_sized` folder older versions left in `~/.local/share/mcomix`.

Preferences MComix cannot read (`preferences.conf`) are renamed `preferences.conf.broken`, and the defaults are used.
Preferences from an older version are copied to `preferences.conf.v<N>` before they are converted, `<N>` being the old format's number.

A library MComix cannot read (`library.db`) is renamed `library.db.broken`, and an empty one is started.
One it cannot open at all is left alone; the library then lasts until MComix quits.

A damaged bookmarks file (`bookmarks.pickle`) is renamed `bookmarks.pickle.broken`.
The bookmarks read before the damage are kept.

To start over, quit MComix and delete `preferences.conf`, `keybindings.conf`, or the whole folder.
Without quitting: "Clear dialog choices" in the preferences asks every question again, and "Reset keys" on the Shortcuts tab puts back the default keys.

## Reporting a bug

1. Check the [open issues](https://github.com/twwn/mcomix/issues).
2. [Open a bug report](https://github.com/twwn/mcomix/issues/new/choose): the form asks for the version, the system and the steps.
3. Attach the log, and a book that shows the problem if you can share one.

A question goes to [Discussions](https://github.com/twwn/mcomix/discussions).

A security problem goes to a [private advisory](https://github.com/twwn/mcomix/security/advisories/new) instead: see [Security](../SECURITY.md).
