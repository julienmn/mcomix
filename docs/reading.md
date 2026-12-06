# Reading

![MComix' main window](images/mcomix-mainwindow.png)

<sub>Shown: "The Potion of Flight", episode 1 of [Pepper&Carrot](https://www.peppercarrot.com/) by David Revoy, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), scaled down.</sub>

## The window

- Menu bar and toolbar at the top, page thumbnails on the left, the page in the middle, status bar at the bottom.
- "View → Toolbars" shows or hides the menubar, toolbar, statusbar, scrollbars and thumbnails.
- Right-clicking the status bar picks the fields it shows, and copies the file name or the full path of the file being read.
- The status bar's fields keep their place from page to page of a book.
- The status bar's date is the picture's own, as the archive records it. A PDF or MOBI book records none, and shows the file's date.
- "Hide all", in the same menu or the I key, puts them all away at once.
- Fullscreen, the F key, hides them too while "Automatically hide all toolbars in fullscreen" is set.
- Escape leaves fullscreen, and so does "Leave fullscreen" at the top of the right-click menu.
- Moving the mouse in fullscreen shows a button in the upper right corner that leaves it too. It goes again with the pointer when the mouse rests, after "Hide the pointer after" in [Preferences](preferences.md#appearance-tab).
- Where "Flip pages with a left click" is off, a double click on the page enters or leaves fullscreen.
- The arrow keys scroll the page; PageDown and PageUp turn it.
- Space and the mouse wheel scroll in reading order: across, down, across again, then to the next page.
- [Keyboard and mouse](shortcuts.md) lists every binding.
- L, or the middle mouse button, shows a magnifying lens.
- The right-click menu leads with "Page": what can be done to the page it was opened on. The menu and that submenu leave out what cannot be done there. "Delete page" stands apart, below the rest.
- "Properties", in the File menu and the right-click menu, describes the page and its archive, with series, volume, issue, title, year, writer, artist, publisher, genre, tags, characters, age rating and summary from a ComicInfo.xml. For a file opened through a symbolic link, "Link target" names the file it leads to.
- "Go → Go to page" (G) lists the chapters a book names, where it names any, and goes to the one picked. An EPUB names them in its table of contents, a PDF in its outline, a ComicInfo.xml by the bookmarks of its pages.
- "Go → Back" (CTRL+[) returns to the page a jump left. Jumps are Home, End, Go to page, a thumbnail, a bookmark and a random page; page turns are not remembered.
  "Go → Forward" (CTRL+]) goes there again. Both forget their pages when another book opens.
- "File → Open containing folder" shows the open file in the file manager. The right-click menu has it too.
- "Skip this page", under "Page" in the right-click menu, passes an advertisement or a blank page over when the pages are turned. The book is not changed.
  The page keeps its thumbnail, drawn faint; untick "Skip this page" there to read it again.
- "Cover in the library", in the same menu, makes the page the book's cover in the [library](library.md). It is offered for books the library holds.
- "File → Move to", also in the right-click menu, moves the open file or archive to another folder. The folder it is in is not offered, and picked with "Other folder…" moves nothing.
  Where a file of that name is there already, the message offers "Rename" and "Replace".
  "Rename" asks for a new name, starting with a free numbered one such as "Book (1).cbz". Typing a name a file holds offers "Replace" there too.
  "Replace" writes over the file. Moving to another disk needs room for the whole book first.
  Its place in the library, last page, bookmarks and recent-files entry follow it, and so do the turns and marks given to its pages.
  Changes to its pages not yet written are offered to be saved first, as when it closes.
- "File → Rename archive…" (SHIFT+F2), also in the right-click menu, renames the open archive in its folder.
  It goes on at the same page, and what follows a moved book follows a renamed one.
  A name typed without an extension keeps the old one. A name another file holds is refused.
- "File → Free up space → Make pages smaller without loss…" writes the open archive again with each PNG or GIF page a lossless WebP and each JPEG page optimised where that is smaller, as the [library](library.md) does for the books selected there.
  It is offered for an archive MComix can write back in its own format that has PNG or GIF pages, or JPEG pages where jpegtran is installed, and not for one opened with a password or split into volumes.
- "Shrink oversized pages…" and "Repack as ZIP…" in the same submenu do to the open archive what the [library](library.md)'s commands of those names do.
  Shrink is offered for an archive MComix can write back; Repack for any archive of files, a RAR or 7z too, which becomes a .cbz.
  Neither is offered for a book opened with a password or split into volumes.
- The three commands can be done in one go, through the ticks in their questions, as in the library.
  Changes to the book's pages not yet written are offered to be saved first. The book is then opened again at the page being read, and its bookmarks, marks and turns follow the renamed pages.

## Opening books

- CTRL+O opens a file chooser; dropping files on the page opens them too.
- An archive, PDF, DjVu, EPUB, AZW3 or KFX file opens as one book. RAR, 7z, LHA, PDF and DjVu need a helper: see [Install](install.md#requirements).
- A TIFF of several pages, as a scanner saves a document, opens as a book of them when it is the file opened. A page whose dots are not square, as a fax's in standard resolution, is shown in its true shape. Next and Previous book do not go from one such TIFF to the next: a folder's TIFFs are its images.
- A Kindle book in KFX shows its pages in the book's reading order, each at the largest size the book holds its picture in; a picture stored in tiles is put back together, and one in JPEG XR is shown where `JxrDecApp` is installed (see [Install](install.md#requirements)). Pages that are pages of an embedded PDF, as in print replicas, are rendered as a PDF is, where PyMuPDF or MuPDF is installed. A book with DRM does not open.
  A book kept in several files, as a Kindle or the Kindle apps keep one, opens from any of them: the others are found beside it, or in the `.sdr` folder named after the main one. A folder of such parts lists the book once, as the part with its pages, and so does a watched folder in the library. So does a KFX-ZIP, which Calibre's KFX Input plugin gathers such files into.
  A KFX book that reads right to left opens in manga mode, and "File → Properties" gives its title, year, authors and publisher. It lists them as a ComicInfo.xml.
- An EPUB shows the pictures of its pages in the order of its spine, whatever they are called: a comic or manga made into an EPUB, fixed-layout from a store or converted from a CBZ. A chapter of text alone is no page, and an EPUB of text alone has none. A book with DRM does not open.
  An EPUB whose pages turn from right to left opens in manga mode, and "File → Properties" gives its title, year, authors and publisher, as for KFX.
- An image opens with every image in its folder; a folder opens its images.
- A folder with no images opens its first archive.
- With "Open a folder with the folders in it as one book" in the [preferences](preferences.md), a folder opens with the images of the folders in it as well. The title names each page from that folder down. Reopened by "Reopen the last book read" or "Save and quit", the book is that folder again; a bookmark opens the folder its page is in.
- A picture whose name has no extension counts as an image: MComix reads what the file holds. One with an extension it does not read is left out.
- Several files picked at once open as one book of just those.
- CTRL+SHIFT+N and CTRL+SHIFT+P open the next and previous archive in the folder. Past its last archive they go on into the next folder, as "Go on into the next folder" in the [preferences](preferences.md) describes, while that is on.
- For a book opened from the [library](library.md), they open the next and previous of the books it shows, and stop at the last.
- "Go → Books in library order" (CTRL+SHIFT+L) switches such a book between the two while it is open. Off, they walk its folder in natural order, as after CTRL+Enter in the library. On, the library's books again. The book and its page stay.
- With "Go → Shuffle books" on, they open the folder's archives, or the books the library shows, in random order instead, and so do page turns past either end of a book.
  Next picks one not opened yet in this round; Previous goes back through the ones opened, and past the first picks one too.
  Once every archive has had its turn, a new round starts. The folder is not left, unless it holds no other archive.
- The unpacked pages of the two books closed last are kept until MComix closes, so going back to one does not unpack it again. They are dropped sooner where they would take more than half the free room in the folder books are unpacked in, and not kept for a book whose pages were changed or handed to an outside program.
- CTRL+N and CTRL+P open the next and previous folder with a book, the same way.
- CTRL+SHIFT+R or F5 reloads the book. If its file has been deleted, the next one in its folder opens instead, or the last one.
- An encrypted archive asks for its password. MComix keeps it in memory until it closes, so reopening the book does not ask again. It is never written to disk, and forgotten when a page will not unpack with it.
- A RAR book in volumes (name.part1.rar, name.part2.rar, …) is read from its first volume.
  Opening any other volume opens the whole book from name.part1.rar, if it is there.

The file chooser's preview shows:

- name and size, then a picture's size in pixels, or a book's page count and archive type;
- for a book whose file list is encrypted, its type alone; no password is asked;
- for an encrypted book, a padlock; for a file that will not load, the picture MComix shows for one;
- for a folder, its first picture, its name and its page count.

## Fit modes

Mode | Key | What it does
-----|-----|-------------
Best fit | B | Scales a page down to fit the window.
Fit to width | W | Scales a page down to the window's width; a taller page scrolls up and down.
Fit to height | H | Scales a page down to the window's height; a wider page scrolls sideways.
Fit to size | S | Scales pages to the sizes set in the preferences: one for wide pages such as spreads, one for the rest. By default 3790x960 and 1450x1800.
Manual zoom | A | No scaling.

No mode scales a small page up unless "View → Stretch small images" is on.

"View → Crop borders" (O) cuts the plain margins off each page, so the drawing fills more of the window. A margin is the plain paper around the drawing. Dust and specks in it are cut with it. So are a scanner's dark edges, the paper's own edge and a spine's shadow, up to a tenth of the page in from its edge. A drawing that only shades off into the paper, as a gradient does, keeps that side whole. So does a page that would lose more than half its width or height. Animated pages are not cropped. The lens shows the cropped page; copying and saving a page take it whole. The status bar gives the picture's own size, at the scale the cropped page is drawn at.

On a screen scaled above 100 per cent, such as 200 or 150 per cent, pages, the magnifying lens, the thumbnails of the sidebar and the archive editor, and the library's covers are made with the screen's own pixels, so they stay sharp.

Zooming with the keys or the menu, or resizing the window, keeps the middle of the view on the same part of the page.
CTRL and the mouse wheel zoom about the pointer: the part of the page under it stays under it.
The size of a step is a preference of its own, "Zoom step (in per cent)": 18.92 by default, four steps of which double the page.  However large the step is, the pages stay between a thirty-second and eight times the size the fit mode asks for.

Two fingers spread apart or pinched together on a touchpad or a touch screen zoom in or out, in the steps the zoom keys take; in continuous mode they widen or narrow the strip.

## Double page and manga mode

- Double page mode, the D key, shows two pages side by side, so a spread reads as one.
- The cover and pages wider than tall are shown alone, unless the preferences say otherwise.
- "View → Title page alone" turns the cover's half of that on or off, for a book that pairs wrongly with it. Its key can be set under Shortcuts.
- Pages turn two at a time; turning back shows the same pairs as forward.
- CTRL with PageDown or PageUp turns one page, which shifts the pairing by one.
- "Show this page alone", under "Page" in the right-click menu, shifts it for good: that page stands alone in this book, and the pages after it pair up anew.
- Manga mode, the M key, lays out and scrolls pages from right to left.
- A book keeps the way it was set with M, and opens so again, whatever the books read since.
- A book never set either way opens the way M was last set on such a book.
- A book whose ComicInfo.xml gives `YesAndRightToLeft` as its Manga field opens in it by itself. Turned off there, it is off for that book only, and stays off.
- So does a book that keeps its own way: M changes it for that book only.

## Continuous mode

![A book in continuous mode](images/mcomix-continuous.png)

<sub>Shown: the same episode of Pepper&Carrot, pages 2 and 3 as one strip.</sub>

- Continuous mode, the V key or "View → Continuous mode", shows the book as one strip: the pages one below the other with no gap.
- A book of long strips opens in it by itself: one most of whose first pages are at least twice as high as wide. Turned off there, it is off for that book only. The [preferences](preferences.md#display-tab) turn this off.
- It is for webtoons and other long strips, whose pictures are cut anywhere, mid-panel included.
- Double page and manga mode are off while it is on. They come back as they were set when it is turned off.
- Scrolling goes on from one page into the next, and back, with no turn between them.
- The keys and buttons that turn a page scroll by the window's height instead. Smart scrolling goes straight down.
- Past the last page the next book opens, and before the first the previous one, as a page turn does.
- The page at the top of the window is the current page: the one the status bar and the title name, and the one Copy and Save take.
- A page marked "Skip this page" is left out of the strip.
- Rotating turns every page of the strip where it stands. The turn is not remembered for a page, and a page's remembered turn is not applied.
- Pages are not turned by their shape in it.
- The strip is half the window wide to begin with, every page at that width.
- Zoom in and zoom out change the width by a tenth of the window, from a tenth of it to twice its width. Reset zoom goes back to half.
- Zooming keeps the top of the view on the same part of the strip; CTRL and the mouse wheel keep the part under the pointer instead.
- That width is kept for strips alone. The fit modes are not offered, and the zoom of other books is not changed.

## Slideshow

- CTRL+S starts it. It works like pressing the Down arrow at intervals.
- By default it scrolls 50 pixels every three seconds.
- A delay of 0.05 seconds with a step of 1 pixel scrolls smoothly. Both are preferences.
- While it runs, MComix asks the desktop to keep the screen on: on Windows, and on Linux through the desktop portal, in the Flatpak too.
- Closing the book ends it.

## Enhancing the image

"Image → Enhance image…", the E key, sets brightness, contrast, saturation, sharpness and gamma, beside a histogram of the page as enhanced.

- Gamma runs from 0.5 to 2. Above 1 it lightens the middle tones, below 1 it darkens them. Black and white stay as they are.
- "Automatically adjust contrast" stretches each colour band to the page.
- "Invert image colors", also CTRL+I and in the "Image" menu, shows the negative.
- Changes show at once on the pages, thumbnails, magnifying lens and library covers, for every book, until MComix closes.
- "Reset" takes every enhancement off, without saving.
- "Logarithmic scale" draws the histogram so that colours few pixels have still show.
- "Save" keeps the values for the next start; "Revert" goes back to the saved ones; "OK" closes the dialog.
- CTRL+I is kept for the next start straight away.

## Rotating and flipping

The "Image" menu, which the right-click menu has too:

- Turns the page 90° clockwise (R), anticlockwise (SHIFT+R) or 180°, and flips it horizontally or vertically.
- In double page mode both pages turn together.
- A page turned by hand is shown turned again whenever it comes round, also after a restart. Turning it back upright forgets it. A JPEG page's turn can be written into its file: see [editing](editing.md#in-the-main-window).
- Other pages are shown upright, unless "Keep transformation" (K) is on: then every page gets the same turn, also after a restart, and none is remembered on its own.
- "Auto-rotate image" turns every page taller than wide, or wider than tall, 90° either way, until set back to "Never".
  It goes by what is shown: two pages side by side count as one wide page. It adds to a turn given by hand.
- Images whose metadata, such as an Exif tag, says which way up they go are turned that way while "Automatically rotate images according to their metadata" is set.

## Recent files and bookmarks

- Picking an entry in "File → Recent" or the "Bookmarks" menu closes the book and opens the one picked.
- A bookmark in the open book only turns to its page, keeping pages picked out and the undo history.
- A bookmark finds its page by the page's file, wherever sorting the archive has put it.
- Books of the same name in different folders are listed with as much of their folder as tells them apart: "Series A/chapter_01.cbz".
- A middle click on an entry starts a second MComix on it, at the bookmark's page.
- "Clear List", at the bottom of "File → Recent", empties it. Other programs' recent files stay.
- CTRL+D adds a bookmark; CTRL+B edits them.
- In "Edit bookmarks", the "Note" field under the list takes a few words on the selected bookmark. The menu shows them after the page.
- A bookmarked page has an orange ribbon on its thumbnail in the sidebar.
- "Remove bookmark", under "Page" in the right-click menu, removes that page's bookmark. It shows only on a bookmarked page.
- Right-clicking a thumbnail in the sidebar opens the right-click menu for its page.
- "Bookmarks → Remove this book's bookmarks…" removes the open book's, after asking.

## Command line

- `mcomix book.cbz` opens a book; `mcomix --page 42 book.cbz` opens it at page 42.
- `-f`, `-d` and `-m` start in fullscreen, double page and manga mode; `-l` with the library open.
- `-b`, `-w` and `-h` start with the zoom set to best fit, fit width or fit height.
- These are for that start only: the next one opens as before.
- `--new-window` opens a window of its own where "Open files in the window that is already open" is set in the [preferences](preferences.md).
- `mcomix -W debug -o mcomix.log` writes a log: see [Troubleshooting](troubleshooting.md#logs).
- `mcomix --help` lists the other options.

## See also

- [Editing books](editing.md): rename, reorder and delete pages.
- [Library](library.md): collections of books.
- [External commands](external-commands.md): "File → Open with" runs your own programs on the open file.
