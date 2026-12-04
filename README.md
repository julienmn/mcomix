# MComix

**A fast, keyboard-friendly comic and manga reader for Linux and Windows, built on GTK 4.**

[![Tests](https://github.com/twwn/mcomix/actions/workflows/tests.yml/badge.svg)](https://github.com/twwn/mcomix/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/twwn/mcomix?sort=date)](https://github.com/twwn/mcomix/releases/latest)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)](https://www.python.org/)
[![License: GPL v2+](https://img.shields.io/badge/license-GPL%20v2%2B-green)](https://github.com/twwn/mcomix/blob/main/COPYING)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/twwn/mcomix/badge)](https://scorecard.dev/viewer/?uri=github.com/twwn/mcomix)

![MComix' main window](https://raw.githubusercontent.com/twwn/mcomix/main/docs/images/mcomix-mainwindow.png)

<sub>Shown: "The Potion of Flight", episode 1 of [Pepper&Carrot](https://www.peppercarrot.com/) by David Revoy, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), scaled down.</sub>

![The covers in MComix' main window while no book is open](https://raw.githubusercontent.com/twwn/mcomix/main/docs/images/mcomix-covers.png)

<sub>Shown: the library's covers in the main window while no book is open, at the Normal size with one selected, in the "Pitch black" theme. The covers were drawn by a program for this picture.</sub>

## Highlights

- **Opens everything** – images, folders, CBZ/ZIP, CBR/RAR (split volumes too), CB7/7z, CBT/tar, LHA, CBP/PDF, DjVu, EPUB, AZW3, KFX and TIFFs of several pages.
- **Reads your way** – single or double page, one continuous strip for webtoons, manga right-to-left, fit to width, height or both, and smart scrolling that walks a page in reading order.
- **Finds the way** – chapters from an EPUB's contents, a PDF's outline or a ComicInfo.xml; Back and Forward after a jump; with no book open, the covers of the books last read.
- **Sharp pages** – Lanczos scaling with no moiré on screentones, and the plain margins of scans cropped away.
- **Edits books** – rename, reorder, swap, turn and delete pages while reading or in the archive editor, with undo. The archive is written back in its own format or as a ZIP, with a ComicInfo.xml.
- **Library** – collections, reading lists, covers, reading progress and watched folders that follow a moved book. Search word by word, show only unread, started or finished books, rename and move books with their bookmarks.
- **Frees up space** – finds duplicate books, even scanned again or resized. Makes pages smaller without loss, shrinks oversized scans, and repacks books as ZIPs that read fast.
- **Looks at home** – follows your light or dark theme, with a pitch-black variant for OLED screens.
- **Speaks your language** – 24 complete translations.
- **Plus** bookmarks, a magnifying lens, image enhancement and your own external commands.

## Install

**Windows** – grab the MSI installer or the portable zip from the [latest release](https://github.com/twwn/mcomix/releases/latest).
Neither is code-signed yet: SmartScreen may warn on the first start ("More info", then "Run anyway").

**Linux** – install GTK 4 and PyGObject from your distribution, download the source archive from the [latest release](https://github.com/twwn/mcomix/releases/latest), then:

```bash
python3 -m venv --system-site-packages ~/mcomix-venv
~/mcomix-venv/bin/pip install "./mcomix-<version>.tar.xz[fileformats]"
~/mcomix-venv/bin/mcomix
```

Or install `mcomix-<version>.flatpak` (`-aarch64.flatpak` for 64-bit ARM) from the same release: see [Flatpak](https://github.com/twwn/mcomix/blob/main/docs/install.md#flatpak).

[Install](https://github.com/twwn/mcomix/blob/main/docs/install.md) has the details: optional helpers (unrar, 7z, MuPDF), desktop integration, uninstalling.

### Not available yet

The release page is the only source for now.
These channels are prepared, but not live:

- **Chocolatey** (`mcomix-gtk`) – not published yet.
- **WinGet** – not submitted yet.
- **Flathub** – not submitted yet; each release attaches the Flatpak bundle instead.
- **PyPI** – not published yet; install from the release's source archive.
- **Windows code signing** – the MSI and `MComix.exe` are unsigned; signing through the SignPath Foundation is pending.

> [!NOTE]
> The `mcomix` packages in Linux distributions, Flathub, WinGet and Scoop are the original MComix 3 on GTK 3, not this version.

## Documentation

- [Reading](https://github.com/twwn/mcomix/blob/main/docs/reading.md) – opening books, fit modes, double page and manga, slideshow
- [Editing books](https://github.com/twwn/mcomix/blob/main/docs/editing.md) – rename, reorder and delete pages; save archives
- [Library](https://github.com/twwn/mcomix/blob/main/docs/library.md) – collections, reading lists, covers, watched folders, freeing up space
- [Preferences](https://github.com/twwn/mcomix/blob/main/docs/preferences.md) · [Keyboard and mouse](https://github.com/twwn/mcomix/blob/main/docs/shortcuts.md) · [External commands](https://github.com/twwn/mcomix/blob/main/docs/external-commands.md)
- [Troubleshooting](https://github.com/twwn/mcomix/blob/main/docs/troubleshooting.md) – logs, common problems, reporting a bug
- [Changelog](https://github.com/twwn/mcomix/blob/main/ChangeLog.md) – what changed, release by release

All pages: [docs](https://github.com/twwn/mcomix/blob/main/docs/README.md).

## About this fork

MComix continues [Comix](https://comix.sourceforge.net/), which stopped in 2009. This repository takes [MComix 3](https://sourceforge.net/projects/mcomix/) from GTK 3 to GTK 4 and keeps going:

- **Modern code** – Python 3.12+, fully typed (`mypy --strict`), and a large test suite run on every push, at the newest Python and at the oldest supported dependencies.
- **Faster** – adding books to the library is hundreds of times quicker, watched-folder scans over ten times, and animated pages play at their full frame rate.
- **Sturdier** – hundreds of fixes, from lost settings and garbled file names to PDFs past page 9,999.

The GTK 4 port is offered back upstream.

## Contributing

Issues and pull requests are welcome: see [Contributing](https://github.com/twwn/mcomix/blob/main/CONTRIBUTING.md) and [Development](https://github.com/twwn/mcomix/blob/main/docs/development.md).
Questions go to [Discussions](https://github.com/twwn/mcomix/discussions).

## Credits

Comix was created by Pontus Ekberg; thanks to him and to everyone who has contributed code, translations and bug reports since. Icons come from The GIMP, the Tango Desktop Project and Victor Castillejo's GNOME-Colors, and the fit-mode icons were drawn for MComix after GNOME's Adwaita.

## License

[GPL v2](https://github.com/twwn/mcomix/blob/main/COPYING) or any later version.
