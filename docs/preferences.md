# Preferences

F12 opens the dialog. Six tabs: Appearance, Behaviour, Navigation, Display, Advanced, and Shortcuts, the keybinding editor ([Keyboard and mouse](shortcuts.md#changing-keys)).

- Changes apply at once, except the language, the number of thumbnail threads and "Open files in the window that is already open", which are read at start.
- Picking a language offers to restart MComix, keeping the book, page and window size. Declining keeps the choice for the next start.
- "Clear dialog choices", beside Close, sets every prompt answered for good back to asking.
- On the Shortcuts tab that button is "Reset keys": every key back to its default.

## Appearance tab

Option | Explanation
-------|------------
Language (needs restart) | "Auto-detect (Default)" follows the system.
Theme | "Follow the system" takes the desktop's colour scheme; "Light" or "Dark" picks one; "Pitch black" is dark with black backgrounds, for OLED screens. The library's covers are shown on the scheme's ground.
Hide the pointer after (in seconds) | Once the mouse rests over the page, in a window or fullscreen. The Leave fullscreen button goes with it. 2 by default; 0 keeps both.
Use this colour as background | The colour behind the page.
Use dynamic background colour | A colour taken from the page's edges instead: a page with a white border is shown on white. The default, for the page and for the thumbnails.
Use checkered background for transparent images | A grey checkerboard behind transparent parts, instead of white.
Use this colour as the thumbnail background | The colour behind the sidebar's thumbnails.
Show page numbers on thumbnails |
Thumbnail size (in pixels) | 80 by default.
Thumbnail border width (in pixels) | The frame round the sidebar's thumbnails (black) and the library's covers (light on a dark ground, dark on a light one), 1 by default; 0 draws none.
Start in fullscreen |
Automatically hide all toolbars in fullscreen | Menu bar, toolbar, status bar, thumbnails and scrollbars go away in fullscreen.
Page number in fullscreen | The pages on screen and the number of pages, in the lower right corner: "Never" (the default), "Always", or "For a few seconds after a page turn", three seconds.
Show the time beside the page number | The hour and minute after the page number, for reading in fullscreen without the desktop's clock. Off by default.

## Behaviour tab

Option | Explanation
-------|------------
Reopen the last book read | Started without a file, reopen the one open last, at the picture that was shown. After "Save and quit" this happens regardless.
Open the library on startup | As `-l` does: the library comes up beside the window, to pick the book there.
Show the library while no book is open | The window shows the library's covers where the pages would be: the books last read, or every book where none has been read, or the collection picked from the covers' right-click menu. A double click or Enter opens one; the covers go while a book is open and come back when it is closed. On by default.
Open files in the window that is already open | A book opened from a file manager or a command line goes to the MComix that is running, which opens it and comes forward; no second one starts. Off by default: each book gets a window. Read at start. A middle click on a bookmark, a recent file or a library cover still opens a window of its own, as `--new-window` does. Needs a D-Bus session bus.
Remember recently opened files | Keeps File → Recent and each book's last page, which the library's "Recent" collection lists. On by default. Turning it off offers to clear both. Off, the file chooser opens in the home folder rather than on the file chosen last. The page is stored two seconds after the last page turn, so a crash loses no more than that.
Save page as opens at the last folder saved into | Instead of the book's own directory.
Save an edited archive as | A ZIP, where it is one (the default): only a ZIP is written over itself; another format is saved as a CBZ through "Save As". The format it was opened in: the ZIP, tar, 7z or RAR it was read as; 7z and RAR need the `7z` and `rar` programs, which MComix does not install, and a format it cannot write is saved as ZIP. Always a ZIP, replacing other formats: every archive is written as a ZIP, and a RAR, 7z or tar book saved in place is replaced by a ZIP of its name ending in .cbz or .zip; see [Saved archives](editing.md#saved-archives).
Make pages smaller without loss when saving an archive | Each PNG or GIF page is written as a WebP, and each JPEG page with optimised tables, where that keeps every pixel and is smaller; see [Saved archives](editing.md#saved-archives). Off by default, since some other comic readers cannot show WebP.
Keep the original dates when saving an archive | The saved file gets the modification and access dates of the archive it was made from, instead of the time of saving; see [Saved archives](editing.md#saved-archives). Off by default.
Keep empty folders and comments when repacking as ZIP | "Repack as ZIP…" carries over from a ZIP or CBZ its folders that hold no file, its comment and its files' comments; see [Library](library.md). The folders and comments of other formats are not read. On by default.
Comment file extensions | Which files in an archive count as comments. txt, nfo and xml by default.
Prompts answered for good | Every prompt whose answer can be remembered, with its answer: reopening a part-read book, deleting the open file, bookmarking a book that has bookmarks, deleting books removed from the library, deleting a bookmarked file, changing the pages of the open book, leaving a book with pages picked out. "Do not ask again" sets an answer here; "Ask every time" takes it back.

## Navigation tab

Option | Explanation
-------|------------
Use smart scrolling | Space and the mouse wheel follow a comic page's reading order: sideways, down, sideways again. A page that cannot scroll sideways, as in "Fit width mode", scrolls down only. Two pages side by side that scroll down only are read one after the other: the second from its top once the first is at its bottom. A wide page shown alone in double page mode counts as two.
Arrow key step (in pixels) | 50 by default.
Mouse wheel step (in pixels) | 50 by default.
Space key step (in percent of the page) | 50 by default.
Turn the page when scrolling past its edge | Scrolling past a page's end, with the wheel or the arrow keys, turns it.
Steps past the edge before the page turns | Scrolls past a page's end before it turns, so reaching the bottom does not turn it by accident. 3 by default, at least 1.
Count the steps also when the page fits | A page that fits the window turns on the first step past it. With this, it takes as many steps as the line above says. Off by default.
Wheel pause after a page turn (in milliseconds) | Keeps a wheel that spins on from turning several pages. 0, by default, ignores nothing.
Flip pages with a left click | A left click on the page turns to the next one. Off, it does nothing; SHIFT+LeftMouse and ALT+RightMouse still turn pages, and a double click enters or leaves fullscreen.
Where a click lands | With the one above. "Anywhere: the next page", the default. "Halves": the left half turns back, the right half forward. "Thirds": the left third back, the right third forward, the middle third enters or leaves fullscreen, for touch screens. Manga mode swaps left and right.
Skip pages that cannot be shown | Turn past a page that is damaged or unreadable, the way you were going, instead of showing the broken-image icon. Past the last page that can be shown, a turn opens the next book, as from the last page. The thumbnail bar leaves them out once their thumbnails are made. Off by default. In double page mode its partner is shown alone.
Open the next book past the last page | Past the last page, open the next archive in the directory; past the first, the previous one. For a book opened from the library, the next or previous of the books it shows. A RAR book in volumes (name.part1.rar, name.part2.rar, …) counts as one, opened from its first volume.
Go on into the next folder | Past the last book in the directory, open the next directory with a book; past the first, the previous one. The walk stays on the shelf: the directory above the one the book was opened from by hand. It visits the shelf's directories and the ones in those, each before the ones in it, in natural order. It skips directories with no book, and does not go into a linked directory. Archives follow an archive and loose pictures follow pictures. A directory with none of that kind opens its other kind.
Open the previous book at its first page | Instead of its last file, which is shown from its bottom.
Open the previous folder at its first page | Instead of its last file.
Open a folder with the folders in it as one book | A folder is read with the folders in it, two levels down: `Series/Volume/Chapter` opened at `Series` is one book. Its own files come first, then those of each folder in it, in natural order, each folder before the ones in it. Archives are listed the same way. Hidden folders and linked folders are left out. The next directory is then the one beside the folder, not one in it. Off by default. A change reopens the book at the same picture.
Sort files in a folder by | Order of files in a directory: "No sorting", "File name", "File name (GLib)", "File size" or "Last modified", and direction. Not the order inside an archive. A change reopens the book in the new order, at the same picture.
Sort pages inside an archive by | Order of files inside an archive, and direction. "Natural order" reads numbers: Page1, Page3, Page20. "Literal order" compares characters: Page1, Page20, Page3. "GLib order" sorts as many GTK programs do. A change reopens the archive in the new order, at the same picture.
Slideshow delay (in seconds) | 3 by default.
Slideshow step (in pixels) | How far each slideshow step scrolls: forward if positive, back if negative, a page turn if 0. 50 by default.
Let the slideshow go on to the next book |

## Display tab

Option | Explanation
-------|------------
Turn two pages at a time | Turn two pages at a time while two are shown. CTRL with PageUp or PageDown always turns one.
Show a page alone | When double page mode shows one page: "Never", "Only for title pages" (the cover), "Only for wide images", or "Always" (both).
Page auto-resizing | How two pages of different sizes are fitted side by side: "Prefer same scale", "Prefer same size" or "Fit to same size".
Space between two pages (in pixels) | 0 to 100; 2 by default.
Open long strips in continuous mode | A book most of whose first six pages are at least twice as high as wide opens in [continuous mode](reading.md#continuous-mode). On by default. "View → Continuous mode" turns the mode off for that book alone.
Fixed width for wide pages | "Fit size mode" gives wide pages, such as spreads, a size of their own. 3790 by default.
Fixed height for wide pages | 960 by default.
Fixed width for other pages | 1450 by default.
Fixed height for other pages | 1800 by default.
Zoom step (in per cent) | How much one step of zooming in enlarges, or one of zooming out shrinks, the pages, in per cent of the size they stand at. 18.92 by default: four steps of it double a page, as in every MComix before it was settable. The zoom keys, CTRL with the mouse wheel, and a pinch all take steps of this size. However large the step is, the pages stay between a thirty-second and eight times the size the fit mode asks for.
Automatically rotate images according to their metadata | Such as an Exif orientation tag. Thumbnails, the file chooser's preview and library covers turn the same way. Thumbnails in the desktop's shared store stay upright, as other programs expect.
Animation mode | "Normal" plays an animated image; "Never" shows its first frame. P pauses and resumes the one on screen; ] and [ play it faster and slower, from a quarter to four times its speed, until MComix closes.
Scaling quality | "Nearest (pixel art)", "Normal (fast)", "Bilinear", "Bicubic" or "Lanczos (slow)", the default. Slower means sharper. "Nearest" enlarges every pixel to a square, which suits pixel art. Lanczos keeps fine lines and draws no moiré from screentones. On a slow computer, "Bilinear" turns pages faster. The lens scales bilinearly with Bicubic or Lanczos.
Screen colour profile | The path of the screen's ICC profile, such as one made by calibrating it. Pages are converted into it from sRGB, thumbnails and the lens included; animated pages are not. Empty, the default, converts nothing. Leave it empty where the desktop already applies the screen's profile.
Rendering intent | How colours the screen cannot show are fitted in: "Perceptual" (the default), "Relative colorimetric", "Saturation" or "Absolute colorimetric". Only with a screen colour profile.
Lens size (in pixels) | The side of the square lens. 200 by default.
Magnification factor | 2 by default.

## Advanced tab

Option | Explanation
-------|------------
Extraction threads | For formats more than one thread can unpack: ZIP, PDF, and those unpacked by an outside program, such as 7z. 0, the default, is one per processor. Each PDF thread runs a process of its own of about 130 MB, so for PDFs 0 also keeps to a sixteenth of the memory.
Thumbnail threads | Read at start. 0, the default, is one per processor.
Unpack books in | The folder archives are unpacked into while they are read, such as a RAM disk. Pages being stored as WebP are worked on there too. Empty, the system's temporary folder. A folder that is missing or read-only is passed over. Takes effect with the next book. The pages of the two books closed last [stay there](reading.md) until MComix closes.
Pages to keep in the cache | 7 by default. -1 caches the whole book; a large number can run MComix out of memory.
Store thumbnails for opened files | In the freedesktop.org thumbnail directory that file managers and other programs share.
