# MComix 26.12
## Release date: 2026-12-01

### New

- With no book open, the window shows the library's covers: the books last read, or every book. Enter or a double click opens one; files dropped on them open.
- "Collection" in those covers' right-click menu picks the collection they show, and CTRL+F searches every book by name or path. "Show the library while no book is open" in Preferences turns them off.
- "Go to page" lists a book's chapters: an EPUB's table of contents, a PDF's outline or a ComicInfo.xml's bookmarks.
- A TIFF of several pages opens as a book of them.
- "Go → Back" (CTRL+[) returns to the page a jump left: Home, End, Go to page, a thumbnail, a bookmark or a random page. "Go → Forward" (CTRL+]) goes there again.
- "Go → Shuffle books" opens the folder's books in random order, each once before any comes again.
- "Go → Books in library order" (CTRL+SHIFT+L) switches a book opened from the library between the library's books and its folder's for Next and Previous book.
- A book keeps the reading direction set for it with M. Books never set open the way M was last set.
- CTRL and the mouse wheel zoom about the pointer.
- The size of a step of manual zoom is a preference: "Zoom step (in per cent)" in Preferences, 18.92 by default, four steps of which double a page.  Zooming out and back in lands where it started, however the step is set.
- A running slideshow keeps the screen from dimming or locking.
- "Hide the pointer after" in Preferences sets how long the pointer and the Leave fullscreen button stay; 0 keeps them.
- A border width for thumbnails and library covers, in Preferences, Thumbnails; 0 draws none.
- The log names the desktop: Wayland, X11 or Windows, and the desktop and session type.
- On Linux and macOS, SIGUSR1 writes where each thread of MComix is, for a bug report on a hang (see Troubleshooting).

### Library

- "Find duplicates..." lists the copies among the books on show: the same file, the same pages packed again, or pages that look the same (scanned again, resized, recompressed, turned).
- It marks the copy to keep (most pages, then largest pages, then smallest file) and ticks the others, to select, remove, trash, delete or put in a "Duplicates" collection. A second search reads only books added or changed.
- "Select books" selects every book on show, those with no pages, those whose file is not there, or those that cannot be read in full: damaged, encrypted, not an archive, or in a format nothing installed reads.
- "Properties" (ALT+Return) describes the selected book, with what its ComicInfo.xml says, or sums up several.
- "Rename" (F2) and "Move to", for books open or not; bookmarks, last page and settings go with them.
- "Add to collection" and "Move to collection" file the selected books without dragging, in the library and over the main window's covers.
- "Open with" runs an external command on the selected books.
- "Open in a new window" opens the selected book in a second MComix, as a middle click does.
- CTRL+Enter, CTRL and a double click, or "Open among its folder's books", open a book so that Next and Previous archive walk its folder.
- "Delete permanently" (SHIFT+Delete), under Remove, as in the main window.
- The search matches word by word: "batman 01" finds "Batman - 01.cbz".
- A choice beside the search shows only the unread, started or finished books; the count of started books leaves out the finished ones, to match.
- The covers sort by "Date modified" and by "Pages".
- The scan of watched folders follows a book moved or renamed within a folder, with its collections, cover, bookmarks and last page, and removes a book deleted. A folder missing or empty, as on a drive not connected, keeps its books.
- A book whose file is not there has its cover drawn faded.
- The right-click menu keeps its ways to take books out under "Remove", and its commands that make books smaller, with "Find duplicates...", under "Free up space".

### Free up space

These are in the library's right-click menu.

- "Repack as ZIP..." packs books to read fast: pages already compressed are stored, so a book of JPEG pages reads back about seventeen times as fast as one deflated. The rest is compressed.
- A RAR, 7z or tar book is replaced by the ZIP: .cbr, .cb7 and .cbt become .cbz. A ZIP is replaced where that makes it smaller or faster to read. The library, bookmarks and cover follow a renamed book.
- "Make pages smaller without loss..." writes each PNG or GIF page as a lossless WebP where that is smaller, and optimises JPEG pages with jpegtran. Names, other files and the format stay.
- "Shrink oversized pages..." makes pages taller than a limit (4320 pixels to begin with) that high, as WebP. It ticks the books that would save at least a share set beside it (a quarter to begin with); each book as it was goes to the trash.
- Each of the three offers the other two as ticks, done in the same pass over each book.
- They ask first, show progress and the room saved, stop without losing a book, and sum up the books left alone and why. "Save Log…" lists every book.
- A book with a damaged file is left alone, unless the question's tick says to write it without that file.

### Editing and saving

- "Save an edited archive as", in Preferences: a ZIP where the book is one (the default), the format it was opened in, or always a ZIP. Earlier settings carry over.
- With "Always a ZIP", a RAR, 7z or tar book saved with changes is replaced by a ZIP, read back first. Before, it could not be saved in place.
- With "Always a ZIP", the archive editor's Save As under the ZIP name it offers replaces the book too; any other name writes a copy.
- "Make pages smaller without loss when saving an archive", in Preferences, writes PNG and GIF pages as lossless WebP where smaller, and optimises JPEG pages with jpegtran. Off by default: some readers cannot show WebP.
- "File → Make pages smaller without loss..." does the same for the open book.
- "File → Rename archive..." (SHIFT+F2) renames the book being read; its place, bookmarks and settings stay.
- "Move to" is in the File menu too.
- "Move to" offers "Rename" and "Replace" where a file of the book's name is there already. A move to another disk checks the room first.
- "Save rotation to file", under Page, writes a JPEG page's turn into its file without loss.
- A save that takes over half a second shows its progress and can be cancelled. The window no longer freezes while it writes.
- CTRL+E opens the archive editor.
- The archive editor saves a page to a file of its own with "Save page as...".
- Pages drag out of the archive editor into another MComix's editor or a file manager; pictures dropped in go where dropped. Shift moves them instead.
- The archive editor copies pages with CTRL+C and pastes files or a picture with CTRL+V.

### Changes

- A CBZ MComix writes stores JPEG, PNG and WebP pages as they are: written about six times and read about seventeen times as fast, for 0.1% more room.
- "Use dynamic background colour" is on by default. A saved preference is kept.
- The library stores its covers as WebP, a fifth of PNG's room. Older ones are converted as they are read.
- The page's right-click menu keeps its page actions in a "Page" submenu; "Delete page" stands at its end.
- pip's [fileformats] and the Flatpak install pymupdf-lite, PyMuPDF without its layout analysis: the Flatpak's PDF support shrinks from 69 MB to 26 MB.

### Faster

- The window opens about 30 ms sooner.
- The first book opened in a large folder or library no longer reads the start of every other book; with 17,000 books that stalled the window for seconds.
- A book among 2,000 in its folder opens in 20 ms rather than 54.
- A 200-page book with thumbnails or the archive editor shown opens in 0.15 to 0.7 s rather than 1.5.
- Each page's thumbnail is made once; some were made up to ten times.
- A folder of 2,000 books sorts in 1.3 ms rather than 11; a library of 10,000 by name in 46 ms rather than 441.
- A large library opens, changes collection and searches in 66 ms rather than 113 (10,000 books); a sort takes 45 ms rather than 81.
- A large library builds only the covers in view, where it built up to 1,920; the archive editor's pages likewise.
- The library's first covers are drawn in about half the time.
- Covers come up sooner at each start: they are cached at the size drawn (0.1 s rather than 0.2).
- After a jump across a large library the covers in view are drawn first (0.5 s rather than 0.8).
- A collection switched back to, or a search cleared, shows its covers in the first frame, in 4 ms rather than 44.
- Stored covers and thumbnails come up faster on many processors: 400 in 120 ms rather than 310 on 24.
- "Crop borders" takes half the time.
- The histogram in Enhance image draws four times as fast, keeping up with a dragged slider.

### Windows

- MComix no longer loads the PDF library at every start: 67 MB less to load and scan.
- The installer is packed with LZX and smaller to download.
- An animated page on screen can be renamed, moved or deleted.
- A save, a setting or a thumbnail no longer fails while a virus scanner or Explorer's preview holds the file.
- The pages of an archive inside an archive no longer go missing while a virus scanner reads it.
- A RAR of read-only files, such as files off a CD, no longer leaves its pages in the temporary folder.
- A read-only book can be deleted permanently; it failed with "Access is denied".
- A failed save over a read-only archive leaves no tmp.….cbz beside it.
- A page renamed with a character Windows refuses, such as ":", is no longer lost from a 7z or RAR save: it becomes "_".
- The library's "Remove from library and disk" deletes the book open in the main window too.
- A book with a picture imported from another drive saves; the archive editor got stuck.
- Properties no longer lists an owner of 0 and made-up permissions.

### Fixes

- Closing the book ends a slideshow; it went on in the next book.
- Previous book pressed while the next book opens goes back to the book left; MComix could lose track of the open book and show two books' pages in one window.
- "Continue reading from page N?" goes when another book opens over it, and keeps its page when left unanswered.
- A page turned from the menu, the toolbar or a thumbnail no longer turns on at the first key press past its edge.
- In fullscreen the pointer and the Leave fullscreen button no longer come back every two seconds ([#73](https://github.com/twwn/mcomix/issues/73)).
- "Crop borders" cuts margins with dust, a scanner's dark edge, the paper's edge or a spine's shadow.
- "Crop borders" no longer keeps every page looked at in memory, which could fill gigabytes.
- A transparent page with "Crop borders" on is drawn; it showed nothing.
- A camera's JPEG with a preview, and a TIFF of several pages, no longer play as animations.
- End or Home onto a page picked out no longer outlines the page left for a moment.
- G with no book open no longer opens an empty "Go to page".
- Next and previous folder skip hidden folders, and on Windows the recycle bin and System Volume Information.
- With the folder sorted by date or size, a book saved keeps its place for Next and Previous archive.
- `-m`, `-d`, `-b`, `-w` and `-h` hold for that start only; one `mcomix -m` made every later start manga mode.
- A book whose name the system's code page cannot write (Windows, or LC_ALL=C) no longer makes the next start forget every book's reading direction, page marks and rotations.
- On Linux, a second MComix is named mcomix, not python3, so `pkill mcomix` ends it.
- A quit on a full disk or a read-only home ends the program; it stayed running with no window.
- The "._" files macOS writes beside each page in a zip or tar are no longer shown as broken pages or taken as the cover.
- A tar, RAR or 7z of uncompressed cbz volumes opens whole, not as its last volume.
- A page updated inside a tar shows once, in its new version.
- Next archive, the folder walk and the library find a book named .tgz, .tbz, .tbz2 or .txz.
- An archive cut short by a download says "Could not read"; it showed its folder's pictures as pages.
- A book holding an archive cut short or locked by a password shows its own pages.
- On Windows and macOS, pages whose names differ only in case each show their own picture; on Windows a page named CON.jpg or another device name opens.
- On Windows and macOS, a book opened by a path typed in another case is the same book.
- An EPUB's pages show their own date in the status bar.
- A part of a split KFX book copied in or briefly locked is no longer missed.
- Closing an encrypted book while its password prompt is up no longer hangs MComix.
- An encrypted 7z or RAR book opened a second time no longer loads its pages for ever.
- A wrong password for a 7z book, or a RAR read by the unrar program, is asked for again at the next opening.
- A book unpacked into a full temporary folder says so in the status bar, whatever reads it, and its pages are unpacked again later.
- A RAR page whose name holds a `*`, which the UnRAR library 7.3.2 leaves out, is read with `unrar` or `7z`.
- `unrar` and `7z` no longer take a page name with `*` or `?` for a pattern and run pages together.
- Pages removed or reordered in the archive editor and applied are written when the book is left; they were dropped.
- A book saved after editing is no longer offered for saving again at closing.
- A save asks first where another program has written the archive since it was opened.
- A book whose name is near the file system's longest can be saved again.
- Moving a book with unsaved page changes no longer saves them where it was.
- A page rename or swap the file system refuses in a folder of images says why.
- "Save page as" onto a disk that fills keeps the file it would have replaced.
- Saving a book with an imported picture no longer logs an error for it.
- "Copy page" puts the picture on the clipboard for other programs, not only its path.
- A sidebar thumbnail dragged to a file manager copies its page there.
- A page dragged from another MComix onto the archive editor no longer moves one of its own pages.
- In the archive editor, a dragged page scrolls the pages at the top or bottom edge.
- In the archive editor, a comment file's right-click menu acts on the file clicked.
- A failed move to another drive leaves no copy at the target.
- Moving an encrypted book no longer asks for its password again.
- A RAR book in volumes is deleted, moved and renamed whole, in the window and the library.
- A book the main window moves or renames shows under its new path in the library at once.
- A book picked in the library and then moved, renamed or deleted gives way to the next book the library showed.
- The library no longer adds an archive with no picture in it.
- The library opened the first time shows "All books".
- "Clean up" keeps the books on a drive not connected, and says how many it kept.
- "Scan now" and the watched-folder scan count only the books they added, and name those they could not add.
- A watched folder that cannot be read no longer stops the scan of the rest.
- A book already read, in a folder watched into no collection, is no longer added again at every scan.
- Books copied into a new folder on a watched drive root (D:\ or /) are added.
- Choosing a collection or typing a search no longer freezes the library until its covers are read.
- A cover chosen while the old one was being read stays.
- A cover made while the cover size changes takes the new size.
- A book removed while its cover was being read leaves no cover on disk.
- Closing the library no longer waits for a cover being read, nor refills its covers afterwards.
- Library covers on a HiDPI or 4K screen are stored as large as drawn, not blurred up from 500 pixels.
- On a HiDPI screen the file chooser's previews go to the thumbnail folder for their size, and the desktop's thumbnails are used.
- The rows of covers stand as close as the columns.
- A selected cover stands out; it was a dark blue on black.
- Adding books fills the progress bar even where some could not be added.
- With several books selected, the line under the covers sums them all up.
- The search finds a name whatever its capitals, in any script.
- A right click on a cover, collection or archive editor page moves the keyboard focus there, so Enter acts on it.
- A right click on a collection selects it, so its menu acts on it.
- ALT+KeyPadLeft and ALT+KeyPadRight move covers sorted by hand.
- A damaged bookmarks file keeps the bookmarks read before the damage, as bookmarks.pickle.broken.
- A bookmark that cannot be written to disk shows in the menu, and a dialog says why.
- In Edit Bookmarks, typing or deleting moves the keyboard to that row.
- The keypad's Delete, Enter and 0 work as their main keys do, and ALT turns pages with its arrows.
- The shortcut editor binds Shift+Delete, Ctrl+BackSpace, Alt+Return and the like.
- A right-click menu opened low on the page shows all its entries.
- The library's right-click submenus open beside the menu, not in its place.
- A double click on a file chooser's sidebar no longer answers the dialog; "Save page as" wrote into the folder being left.
- The Open and Save dialogs no longer draw a line under their buttons.
- Long names in Properties wrap inside the window.
- Properties for a single picture no longer opens with the name selected.
- A long comment file name, command label or library folder no longer widens its window past the screen.
- Closing Preferences frees its Shortcuts tab; each opening kept a copy in memory.
- The Close button no longer reads "Close file" in Spanish, Swedish and Indonesian.

# MComix 26.11.1
## Release date: 2026-11-03

### Security

- A crafted RAR read through the UnRAR library could write or overwrite files outside the temporary folder.

### New

- Ctrl+click and the swap gesture work on the sidebar's thumbnails, as they do on the page.

### Fixes

- On Windows, a RAR page with `*` or `?` in its name, read through the UnRAR library, now shows.
- The archive counter no longer counts the later volumes of a RAR set as books.
- A page whose name is too long for a file (about 85 Japanese characters) now shows.
- Two pages of one name in a ZIP or a RAR read through the UnRAR library each show their own picture.
- "Add books" names in the library's status bar the books it could not add.
- A page read through lha or unzip shows its own date in the status bar.

# MComix 26.11
## Release date: 2026-11-01

### New

- "View → Crop borders", or O, cuts the plain margins off each page, so the drawing fills more of the window.
- "Scaling quality" offers Lanczos and Bicubic. Lanczos keeps fine lines sharp and draws no moiré from screentones.
- Lanczos is the default scaling quality. "Bilinear" turns pages faster on a slow computer.
- "Hyperbolic" left the scaling qualities; who chose it scales with Lanczos.
- An older MComix sharing the preferences reads Lanczos or Bicubic as Bilinear, and keeps drawing pages.
- "Nearest (pixel art)" among the scaling qualities enlarges each pixel to a square.
- Thumbnails and library covers are scaled with Lanczos too, so screentones show no moiré there.
- Kindle KFX books open: their pages in reading order, each at the largest size the book holds. A book with DRM does not open.
- A KFX manga opens in manga mode, and "File → Properties" gives a KFX book's title, year, authors and publisher.
- A KFX book's pictures in JPEG XR are shown where jxrlib's JxrDecApp is installed.
- A KFX book kept in several files, as a Kindle or the Kindle apps keep one, opens from any of them.
- A KFX-ZIP, which Calibre's KFX Input plugin gathers a book's files into, opens as that book.
- A book whose ComicInfo.xml says it reads right to left opens in manga mode.
- Properties shows a comic's volume, year, artist and publisher from its ComicInfo.xml.
- EPUB books open, their pages in the order of the book; one that reads right to left opens in manga mode.
- A KFX book whose pages are pages of an embedded PDF, such as a print replica, shows them where PDF files can be read.
- The Windows packages and the Flatpak bring jxrlib along, so a KFX book's JPEG XR pictures show without installing anything.
- A ComicInfo.xml in Shift_JIS, GB2312, Big5, EUC-KR or another multi-byte encoding is read.
- A ZIP whose pages are compressed with bzip2, LZMA or (Python 3.14) Zstandard opens without 7-Zip.
- Menus and software centres describe MComix in all 24 of its languages.
- A Flatpak for 64-bit ARM comes with each release.

### Library

- The search follows the typing.
- Typing over the covers begins a search.
- Escape empties the search before it hides the window.
- The covers can be sorted by when they were last read.
- Delete takes the selected folder off the watch list.
- A book copied into a watched folder is added while the library is open.
- A folder of a split KFX book's parts lists the book once, quickly even with a thousand books in it.

### Keys

- F5 reloads the book, as in file managers and browsers.
- CTRL+Plus and CTRL+Minus zoom, as in other programs.
- CTRL+C copies the page again, as Edit → Copy did before GTK 4.
- In the library: CTRL+C copies the selected book, CTRL+F goes to the search, CTRL+W closes the window, F2 renames the selected collection.
- Delete takes the selected command out of the "Open with" editor.

### Faster

- Lanczos and Bicubic scale on several threads: a page turn with Lanczos took 10 ms here rather than 18.
- Very large pages are averaged in blocks before Lanczos: twice as fast for a 6000x9000 scan.
- A page turn no longer restyles every thumbnail in the bar.
- chardet is loaded only when a text's encoding has to be guessed, which shortens the start.

### Windows

- The package leaves out OpenSSL, which MComix never used: four files and 6 MB fewer to load and scan at each start.
- "Move to" no longer leaves a page in both folders when Windows holds the file for a moment.
- An animated page's file is let go as soon as it stops playing, rather than whenever Python collects it.
- The installer replaces an older MComix instead of refusing to run over it.
- The installer offers MComix in Explorer's "Open with" for comic books, PDF, DjVu, EPUB and Kindle books.
- The release carries an SBOM of what the Windows packages hold, and Sigstore bundles of its attestations.
- The packages carry 7-Zip's newest release, 26.05, with its fixes for vulnerabilities.

### Fixes

- With "Remember recently opened files" off, the Open dialog no longer opens on the book chosen last.
- PyMuPDF installed as pymupdf-lite (Arch Linux's 2.0) is no longer loaded into MComix' own process.
- Enter on one of several books picked out in the library opens that one alone.
- "Go to page" no longer needs Enter twice after a number is typed.
- Preferences keeps a number or folder typed just before the window is closed.
- A shortcut cell waiting for a key stops waiting when left.
- Save in the "Open with" editor keeps a command still being edited.
- A row of the "Open with" editor can be selected with the mouse.
- Choosing light or dark no longer prints a GTK warning on GTK 4.20 and later.
- A damaged KFX or EPUB book is refused with a message, and a damaged page left out, instead of failing with an internal error.
- A damaged MOBI book is refused with a message instead of an internal error.

# MComix 26.10
## Release date: 2026-10-17

### New

- Continuous mode, "View → Continuous mode" or V: the book as one strip, its pages one below the other with no gap, for webtoons and other long strips ([feature request 126](https://sourceforge.net/p/mcomix/feature-requests/126/), [feature request 123](https://sourceforge.net/p/mcomix/feature-requests/123/)).
- In continuous mode, zooming changes the strip's width, and a page turn scrolls by the window's height.
- A book of long strips opens in continuous mode by itself. "Open long strips in continuous mode", on the Display tab, turns that off.
- Reading lists: "Sort", "By hand" puts a collection's books in order by dragging covers, or with ALT+Left and ALT+Right ([feature request 19](https://sourceforge.net/p/mcomix/feature-requests/19/)).
- A book opened from the library goes on to the next book the library shows, not the next in its folder ([bug 42](https://sourceforge.net/p/mcomix/bugs/42/)). It still does after a restart that reopens it.
- "Open a folder with the folders in it as one book", under Navigation: `Series/Volume/Chapter` opened at `Series` is one book ([feature request 97](https://sourceforge.net/p/mcomix/feature-requests/97/), [feature request 104](https://sourceforge.net/p/mcomix/feature-requests/104/)).
- "Open files in the window that is already open", under Behaviour: a book opened from a file manager goes to the running MComix. `--new-window` opens a window of its own ([feature request 130](https://sourceforge.net/p/mcomix/feature-requests/130/)).
- "Relocate...", in the library's collection menu, follows a folder of books moved or renamed outside MComix, with their collections, covers, bookmarks and last pages ([feature request 122](https://sourceforge.net/p/mcomix/feature-requests/122/), [feature request 56](https://sourceforge.net/p/mcomix/feature-requests/56/), [feature request 102](https://sourceforge.net/p/mcomix/feature-requests/102/)).
- "Cover in the library", in the page's right-click menu, makes that page the book's cover in the library ([feature request 65](https://sourceforge.net/p/mcomix/feature-requests/65/)).
- "Skip this page", in the right-click menu, passes a page over when turning, without changing the book ([merge request 10](https://sourceforge.net/p/mcomix/git/merge-requests/10/)).
- "Show this page alone", in the right-click menu in double page mode, keeps a page on its own, so the pages after it pair up anew ([merge request 10](https://sourceforge.net/p/mcomix/git/merge-requests/10/)).
- A page turned by hand is shown turned again when it comes round ([feature request 32](https://sourceforge.net/p/mcomix/feature-requests/32/)).
- Deleting a book or page moves it to the trash where there is one ([feature request 107](https://sourceforge.net/p/mcomix/feature-requests/107/)).
- Shift+Delete, and "Delete permanently" in the File menu, delete the open file for good after asking.
- Where the trash would refuse a file, such as one in a bind-mounted folder, Delete asks to delete it permanently instead.
- The right-click menu leads with what can be done to its page, and leaves out what cannot ([feature request 105](https://sourceforge.net/p/mcomix/feature-requests/105/), [feature request 98](https://sourceforge.net/p/mcomix/feature-requests/98/)).
- A right click on a thumbnail opens the page menu for that page.
- "Leave fullscreen" at the top of the page's menu while fullscreen ([feature request 135](https://sourceforge.net/p/mcomix/feature-requests/135/), [feature request 86](https://sourceforge.net/p/mcomix/feature-requests/86/)).
- Moving the mouse in fullscreen shows a button in the upper right corner that leaves it ([feature request 135](https://sourceforge.net/p/mcomix/feature-requests/135/)).
- Where "Flip pages with a left click" is off, a double click enters or leaves fullscreen ([feature request 86](https://sourceforge.net/p/mcomix/feature-requests/86/)).
- "Where a click lands", under Navigation: halves, or thirds whose middle enters or leaves fullscreen, for touch screens ([feature request 103](https://sourceforge.net/p/mcomix/feature-requests/103/), [feature request 91](https://sourceforge.net/p/mcomix/feature-requests/91/)).
- "Flip pages with a left click", under Navigation, can stop a plain click from turning the page ([patch 53](https://sourceforge.net/p/mcomix/patches/53/)).
- The wheel can be ignored for a moment after it turns a page, so a fast wheel does not turn several ([bug 36](https://sourceforge.net/p/mcomix/bugs/36/)).
- "Count the steps also when the page fits", under Navigation ([bug 145](https://sourceforge.net/p/mcomix/bugs/145/)).
- CTRL with Left or Right turns a single page in double page mode, the way the arrow points ([feature request 134](https://sourceforge.net/p/mcomix/feature-requests/134/)).
- SHIFT+ALT+Left and SHIFT+ALT+Right turn ten pages ([bug 57](https://sourceforge.net/p/mcomix/bugs/57/)).
- View → "Title page alone" switches whether the cover stands alone in double page mode ([feature request 132](https://sourceforge.net/p/mcomix/feature-requests/132/)).
- Smart scrolling reads two pages side by side one after the other where they scroll down only. A wide page alone in double page mode is read the same way ([feature request 124](https://sourceforge.net/p/mcomix/feature-requests/124/)).
- Zooming or resizing keeps the middle of the view on the same part of the page ([feature request 74](https://sourceforge.net/p/mcomix/feature-requests/74/)).
- "Random page" and "Random archive in the folder", keyless until given one in the Shortcuts tab ([feature request 96](https://sourceforge.net/p/mcomix/feature-requests/96/), [feature request 121](https://sourceforge.net/p/mcomix/feature-requests/121/)).
- Next book and Previous book (Ctrl+Shift+N, Ctrl+Shift+P) cross into the neighbouring folder while "Go on into the next folder" is on.
- The walk to the next folder passes over folders with no book, and stays on the shelf the book was opened from.
- An animated page can be paused with P, and played faster or slower with ] and [ ([feature request 11](https://sourceforge.net/p/mcomix/feature-requests/11/)).
- A bookmark can carry a note: "Edit bookmarks" has a "Note" field, and the menu shows it ([feature request 138](https://sourceforge.net/p/mcomix/feature-requests/138/)).
- A bookmarked page has an orange ribbon on its thumbnail ([patch 24](https://sourceforge.net/p/mcomix/patches/24/)).
- "Remove bookmark" in the page menu, and "Remove this book's bookmarks..." in the Bookmarks menu ([patch 24](https://sourceforge.net/p/mcomix/patches/24/), [feature request 17](https://sourceforge.net/p/mcomix/feature-requests/17/)).
- The Bookmarks menu shows enough of the folder to tell same-named books apart ([feature request 90](https://sourceforge.net/p/mcomix/feature-requests/90/)).
- Library: "Mark as read" and "Mark as unread" in the book menu ([feature request 59](https://sourceforge.net/p/mcomix/feature-requests/59/)).
- Library: with no book selected, it counts the books on show: started, finished, pages read, last read ([feature request 46](https://sourceforge.net/p/mcomix/feature-requests/46/)).
- Library: CTRL while dragging books onto a collection copies them ([feature request 67](https://sourceforge.net/p/mcomix/feature-requests/67/)).
- Library: collections are sorted naturally, "Vol 2" before "Vol 10" ([feature request 84](https://sourceforge.net/p/mcomix/feature-requests/84/)).
- Preferences: "Open the library on startup" ([feature request 100](https://sourceforge.net/p/mcomix/feature-requests/100/)).
- Preferences: a Navigation tab.
- Preferences: each tab holds one subject. Fullscreen is under Appearance, startup under Behaviour, page turning and the slideshow under Navigation, images and the lens under Display.
- Preferences: the folder books are unpacked into, such as a RAM disk ([feature request 114](https://sourceforge.net/p/mcomix/feature-requests/114/)).
- Preferences: a screen colour profile and a rendering intent ([feature request 128](https://sourceforge.net/p/mcomix/feature-requests/128/)).
- Pages with a colour profile, CMYK scans included, are shown in sRGB ([feature request 137](https://sourceforge.net/p/mcomix/feature-requests/137/), [feature request 128](https://sourceforge.net/p/mcomix/feature-requests/128/)).
- Enhance dialog: Gamma, a histogram of the page as enhanced, and "Logarithmic scale" ([feature request 70](https://sourceforge.net/p/mcomix/feature-requests/70/)).
- Enhance dialog: "Reset" takes every enhancement off without saving ([bug 70](https://sourceforge.net/p/mcomix/bugs/70/)).
- "Page number in fullscreen" keeps the page number in a corner, always or for a few seconds after a turn ([feature request 81](https://sourceforge.net/p/mcomix/feature-requests/81/)).
- The status bar's right-click menu copies the file name or the full path ([feature request 14](https://sourceforge.net/p/mcomix/feature-requests/14/)).
- "Show date modified" in the status bar's menu: each picture's date, as the archive records it ([feature request 94](https://sourceforge.net/p/mcomix/feature-requests/94/)).
- "File → Open containing folder" shows the open file in the file manager ([feature request 14](https://sourceforge.net/p/mcomix/feature-requests/14/)).
- "Clear List" at the bottom of File → Recent.
- An encrypted book's password is kept until MComix closes ([feature request 110](https://sourceforge.net/p/mcomix/feature-requests/110/)).
- The reading position is stored two seconds after the last page turn, so a crash no longer loses it ([feature request 47](https://sourceforge.net/p/mcomix/feature-requests/47/)).
- The unpacked pages of the two books closed last are kept, so going back does not unpack again ([feature request 129](https://sourceforge.net/p/mcomix/feature-requests/129/)).
- DjVu books open through DjVuLibre where it is installed ([feature request 50](https://sourceforge.net/p/mcomix/feature-requests/50/)).
- AVIF pages with an older Pillow, through pillow-avif-plugin ([patch 60](https://sourceforge.net/p/mcomix/patches/60/)).
- A picture saved without an extension is a page of its folder ([patch 29](https://sourceforge.net/p/mcomix/patches/29/)).
- Open with has %n, the archive's name without its extension ([bug 108](https://sourceforge.net/p/mcomix/bugs/108/)).
- An archive no installed program opens says which one it needs ([forum topic d6af396b68](https://sourceforge.net/p/mcomix/discussion/1199430/thread/d6af396b68/)).
- The extraction and thumbnail thread counts default to one per processor; the ceiling of 16 is gone.
- A Flatpak, io.github.twwn.mcomix, with every format, attached to the release; not on Flathub yet ([feature request 119](https://sourceforge.net/p/mcomix/feature-requests/119/)).
- The manual is published on GitHub Pages.
- Help menu: the manual (F1), the keyboard shortcuts (CTRL+?) and About.
- An Image menu in place of Tools: rotations, flips, auto-rotation, keep transformation, invert colours and enhance. The right-click menu has it too.
- Two fingers spread or pinched on a touchpad or touch screen zoom.
- Pages, thumbnails, library covers, previews and the lens stay sharp on a screen scaled above 100 per cent.
- Library: "Open containing folder" in the books' menu.
- A tool bar button for continuous mode.

### Changes

- Shorter preference labels, such as "Arrow key step" and "Reopen the last book read".
- "Remember recently opened files" is a check box.
- Menus: "Save page as...", "Next book", "Next folder", "Rotate 90° clockwise". Comments moved to File.
- The Shortcuts tab groups the keys as the menus do.
- Preferences: "Sort pages inside an archive by" names what the old "Sort archives by" sorted.
- Archive editor: Import comes first and Apply last.
- The library's watch list says folder, not directory.

### Faster

- Lossy WebP pages decode in half the time ([bug 160](https://sourceforge.net/p/mcomix/bugs/160/)).
- A continuous strip scales only the page that comes into view, not every page at each boundary.
- PDF reader processes are kept to a sixteenth of the memory, about 130 MB each.

### Windows

- Closing a window no longer crashes MComix.
- Leaving fullscreen from a maximized window no longer crashes MComix.
- Renaming or replacing a page of a folder of images no longer fails while its thumbnail is read.
- A page fitted to the height, or scrolled to its bottom, is no longer one title bar off.
- An open book no longer keeps its archive locked once it is unpacked.
- Each page of an archive is dated by its own date, not the archive's.
- A PNG turned by its Exif data is shown turned.
- The package can hand books to an MComix already running.

### Fixes

- Zips that also store names in a Unicode Path field open again.
- An archive that cannot be read says so in the status bar, and is named in the log.
- A preference changed after the settings folder was removed is still saved.
- A keybindings file with a typo is kept as keybindings.conf.broken, not overwritten ([bug 155](https://sourceforge.net/p/mcomix/bugs/155/)).
- A library database MComix cannot read is kept as library.db.broken, and MComix starts ([forum topic 768ea634](https://sourceforge.net/p/mcomix/discussion/1199430/thread/768ea634/)).
- Walking from loose pictures into a folder with only archives opens its first archive ([bug 83](https://sourceforge.net/p/mcomix/bugs/83/)).
- A folder that holds archives and no images opens its first archive.
- A folder chosen in the Open dialog opens as that folder.
- Going back into the previous book shows the bottom of its last page ([bug 70](https://sourceforge.net/p/mcomix/bugs/70/)).
- Going back into a book in double page mode shows its last page when one of the last two is wide ([bug 95](https://sourceforge.net/p/mcomix/bugs/95/)).
- The lens no longer stays up after another button is pressed ([bug 70](https://sourceforge.net/p/mcomix/bugs/70/)).
- Refresh on a book whose file was deleted opens the next file in its folder ([bug 70](https://sourceforge.net/p/mcomix/bugs/70/)).
- The file chooser previews a folder by its first picture ([bug 70](https://sourceforge.net/p/mcomix/bugs/70/)).
- "Escape key closes program" is gone: bind Escape to Quit in the shortcuts. A setting that was on carries over ([bug 70](https://sourceforge.net/p/mcomix/bugs/70/)).
- The shortcut editor takes the arrow keys and Tab ([support request 27](https://sourceforge.net/p/mcomix/support-requests/27/)).
- The status bar keeps its height for file names in other scripts ([bug 148](https://sourceforge.net/p/mcomix/bugs/148/)).
- The status bar's fields no longer move at every page turn, their text is centred, and the lines between them show in the dark scheme.
- Two pages' values in the status bar are joined by " · ".
- The application icons are square ([bug 159](https://sourceforge.net/p/mcomix/bugs/159/)).
- The window has its icon without share/icons installed.
- The thumbnail bar is no longer white below its pages in the light scheme.
- A page picked out for deletion is outlined in red.
- Delete works on GLib 2.80 to 2.83.
- Pressing Next book while MComix asks whether to save no longer closes the book before the answer.
- Turning down a permanent delete keeps the book open on its page.
- When several books could not be deleted, the message counts them.
- A book written back over its archive keeps its marks, turns, bookmarks and chosen cover.
- A page taken out before a save no longer leaves its bookmark or cover to another page.
- A book moved with "Move to" keeps the turns of its pages and its library cover.
- A picture named "banner" is no longer taken for the cover ([feature request 65](https://sourceforge.net/p/mcomix/feature-requests/65/)).
- The right-click menu of a window with no book no longer offers "Move to" and "Open with".
- The thumbnail bar shows bookmarks that "Relocate..." moved to the open book.
- A drag from a library cover outside the selection takes that book.
- A collection dragged in the library is the one under the pointer.
- Dragging a library book with a one-pixel cover no longer raises an error.
- A scroll bar dragged right after a page was drawn no longer springs back.
- A continuous strip with a page turned by Exif, or turned on its side in a wide window, no longer stops at its first page.
- Zooming a continuous strip as it moves on keeps the place being read.
- A folder read with its folders is reopened, and listed among the recent files, as the folder.
- The preference tabs no longer spread their sections down the window.
- Go to page opens large enough for its preview, with Cancel before Go.
- Properties shows permissions as -rw-r--r--, not 0o644.

# MComix 26.09
## Release date: 2026-09-26

The first release of this fork on GitHub. Its earlier releases, since MComix 3.2: [4.0.1](https://github.com/twwn/mcomix/blob/main/ChangeLog.md#mcomix-401) and [4.0.0](https://github.com/twwn/mcomix/blob/main/ChangeLog.md#mcomix-400).

### New

- Thumbnails, file chooser previews and library covers follow the page's Exif orientation.
- The file chooser's preview shows a picture's size and a book's page count and archive type.
- A sideways scroll pans across a wide page before turning it.
- All picked-out pages can be put back at once: Edit menu, page menu or Escape.
- The thumbnail bar outlines picked-out pages and the page marked for swapping.
- Library: "Clean up" in the covers' menu removes books whose files are gone.
- RAR books split into volumes (name.part1.rar, name.part2.rar, ...) open as one book, from any volume.
- `-o FILE` writes the log to a file.

### Faster

- JPEG thumbnails are decoded by Pillow.
- Dragging books onto a collection is one database write, not one per book.
- The library draws its "finished" tick once, not for every cover.
- The dynamic background reads each page once.

### Windows

- Smaller packages: no second copy of MuPDF, and MComix.exe alone.
- PDFs open, and the on-screen display draws.
- Toolbar icons and GTK's own translations are included.
- MComix starts in a display language Python has no code for.
- libunrar is no longer loaded from the directory MComix starts in.
- The file choosers open in your home folder, not the settings folder of before 2023.
- The Chocolatey package is `mcomix-gtk`.

### Fixes

- Changes not yet written are no longer lost, or written back, when turning past the last page or deleting the open book.
- A save that fails at its last step no longer deletes the archive.
- Saving through a symbolic link saves the book it points to.
- Bookmarks and the last page read keep their picture when an archive is sorted anew.
- A bookmark another MComix window added in the same second is kept.
- Names that are not UTF-8 no longer show as mojibake or stop a book opening: ZIPs without the UTF-8 flag, tarballs, PDF paths, DOS archivers' names and comments, "Move to" folders.
- Split RAR books no longer list pages twice (libunrar) or lose those after the first volume (unrar).
- Empty files in solid archives are extracted by unrar and 7z.
- The library asks no password for encrypted books.
- One damaged book no longer stops a batch from being added.
- Duplicating a collection, "Remove from this collection" and dropping books on "Recent" no longer lose or hide books.
- Book sizes are given in fitting units, not always MiB.
- Thumbnails are shared properly with other programs: found both ways, written atomically, stored upright.
- Small thumbnails are no longer blown up into a blur.
- Colour profiles are kept in JPEG thumbnails and in pages Pillow reads.
- Pictures with an unreadable colour profile, or larger than Pillow opens, are read.
- Inverting colours works on pictures with transparency.
- Opening several books from a file manager starts one MComix, not one each.
- `mcomix --slideshow <book>` starts the slideshow.
- Opening a missing file no longer leaves the window claiming a book.
- A settings or keybindings file of the wrong shape no longer stops MComix from starting.
- Clearing MComix' Recent menu no longer wipes other programs' recent files, and a recent book that cannot be opened leaves the menu.
- An empty XDG variable no longer puts MComix' files in the directory it was started from.
- Colour schemes work with libadwaita 1.5 and 1.8, and picked-out pages are outlined with libadwaita.
- Animated pages and the Add books chooser work on PyGObject 3.46 and GTK 4.14.
- The magnifying lens follows page turns and leaves with the pointer.
- A key pressed just after a page turn scrolls the new page.
- Turning back in double page mode shows the same pairs as forward.
- A click that raises the window no longer turns the page.
- "Never" store recent files, set before 2012, no longer becomes "always".
- Lithuanian, translated since 2017, can be picked in the preferences.

### Project

- Versions are numbered by year and month, from 26.09.
- The documentation is in `docs/`, one page per task: install, reading, editing, library, troubleshooting, development, releasing.
- A pushed release tag builds, tests and publishes the release on GitHub, with SHA256 checksums and signed build provenance.
- Issue forms, a pull request template, a security policy and a contributing guide.

# MComix 4.0.1
## Release date: 2026-09-20

### New

- Pages can be renamed while reading: from the page menu, the archive editor, or with F2.
- A name another page already holds is reported, with a swap or a replace offered.
- In a folder of images the file is renamed at once; in an archive, with the other changes.
- Two pages side by side swap by dragging one onto the other, or with Ctrl+Shift and a click.
- The archive editor renames comment files too.
- The archive editor says which changes it offers to write.
- The page menu copies the page it was opened over.
- The page menu and the archive editor's menus open from the keyboard.
- Deleting a file with bookmarks offers to remove them, from the window and from the library.
- Unwritten changes are offered again when the book closes.
- The archive editor asks about its unapplied work before its book is closed.
- Counts in messages and watch-list scans use each language's plural forms.

### Fixes

- MComix did not start when the comment extensions held a bracket.
- MobiPocket books opened without pages.
- Closing the library's Add books dialog crashed MComix.
- A page name with a superscript digit stopped the book opening.
- A comment file not in the machine's own encoding could not be read.
- The external unzip and unrar programs lost non-ASCII page names.
- Closed dialogs, library windows and archive editors stayed in memory for the whole session.
- Each library window left a style rule behind, slowing every later style lookup.
- A book deleted from the window stayed in the library.
- A bookmark did not follow its book when the book was moved.
- Recent files kept offering books that were moved or deleted.
- The library filter read "%" as "every book".
- A book added under a filter was left out if only its path matched.
- A collection could be named with spaces alone.
- Watch-list scans added books in no particular order.
- A failed watch-list scan was reported nowhere.
- Pages side by side could be laid out wider than their room.
- Smart scrolling answered with the page it had left, or kept a stale row.
- A redraw while a page loaded lost where the page was to open.
- The dynamic background counted a group of shades in pieces.
- Letter shortcuts did nothing with Caps Lock on.
- Shift+F10 did not open the library's popup menus.
- A click on a sidebar thumbnail did not turn to that page.
- A slider in the enhancement dialog undid Ctrl+I.
- The slideshow button changed size.
- The status bar showed separators for empty fields.
- The Comments dialog showed an empty frame when there was no comment.
- The file chooser offered image formats that have no extension or are turned off.
- A page that could not be saved was reported only in the log.
- A book the library could not delete from disk was reported only in the log.
- A save that ran out of room reported the failure twice, once as a traceback.
- Thumbnails of files named by a relative path were filed where no other program looks.
- Open with changed MComix' own working directory.
- 18 labels in 8 languages named something else than what they label.
- The Hebrew interface read as two voices.
- Error messages have their "reason: detail" shape back.

# MComix 4.0.0
## Release date: 2026-09-13

### New

- MComix runs on GTK 4.
- It follows the desktop's light or dark theme, fully where libadwaita is installed.
- A Theme preference picks light, dark, or pitch black for OLED screens.
- Pages can be taken out while reading: "Delete page", or pick them out with Ctrl and a click.
- A removal can be undone.
- The archive editor can undo and redo.
- The archive editor can write a book back in the format it was opened in.
- Saved archives carry a ComicInfo.xml and keep every file the original held.
- The right-click menu saves the page under the pointer.
- The right-click menu moves the open file to another folder.
- Properties shows the series, issue, title and writer from an archive's ComicInfo.xml.
- A middle click opens a recent file, a bookmark or a library cover in a new window.
- The mouse's thumb buttons turn back a page and show the OSD panel.
- Picking a language offers to restart MComix in it.
- Each "Do not ask again" answer can be taken back on its own.
- The bookmark keys can be changed in the Shortcuts tab, like every other key.
- Preferences are saved as they change, without undoing another window's.
- Double page mode allows up to 100 pixels between the pages, not 2.
- The library shows its progress while scanning.
- The library is much faster when large.
- All 24 translations are complete and usable from the keyboard.

### Fixes

- The bookmarks menu was shuffled after another window saved.
- A new page cache size applied only after closing the book.
- MComix instances quitting at once could truncate each other's preferences and keybindings.
- One bad line in keybindings.conf silenced a shortcut.
- An interrupted library upgrade could leave the library unopenable or empty.
- Next and previous directory crashed at the root of the file system.
- PDF pages past 9999 opened the wrong page.
- Encrypted RAR files did not open through the UnRAR library.
- A multi-volume RAR with a volume missing kept the UnRAR library retrying forever.
- The library lost covers and "finished" marks when its threads used the database at once.
- A solid archive that failed partway never showed the rest of its pages.
- The About dialog named 3 of the 7 formats MComix reads.
- A turned JPEG page of a PDF was compressed again.
- On Windows and with Python 3.14, PDF pages were turned upright with auto rotation off.
- MobiPocket books opened without pages on Windows, and on Linux where gdk-pixbuf offers a format without a file extension.
- The library's Add books dialog opened on the filter before the one used last.

### Removed

- GTK 3 support.
- The "Use archive thumbnail as application icon" option.
- Restoring the window's position, which GTK 4 does not allow.

### Requirements

- Python 3.12, GTK 4, PyGObject 3.46, pycairo 1.25 and Pillow 10.1, or newer.
- Optional: libadwaita, chardet, and PyMuPDF 1.24.7 or newer.
- Upgrading from 3.x: the library is upgraded in place, and MComix 3.2 still opens it.
- The preferences are converted; the old file is kept as `preferences.conf.v0`.
- Before returning to 3.2, copy that file back, or 3.2 shows a black background.
- Keybindings and bookmarks carry over unchanged.

# MComix 3.2.0
## Release date: 2026-08-20

### Bug fixes

- Adapt keybinding handling to changed API of Gtk.accelerator_parse in newer versions of Gtk. This fixes broken keybindings.
- The pytest package needed for running MComix' unit tests is now installed when installing the `dev` dependency group.

### Features

- MComix now respects the XDG Thumbnail Directory specification (again), and will store thumbnails relative to XDG_CACHE_HOME instead of relative to the home directory on UNIX systems. Nothing changes on Windows. Note: Existing thumbnails in the former cache directory ($HOME/.thumbnails) are not moved automatically by this update.
- Added new sort order option (GLib order) that uses GTK collate keys when computing file order.

# MComix 3.1.1
## Release date: 2025-09-06

### Bug fixes

- Added official mime types for CBZ/CBR comic books to desktop metadata file.

- Fix "context has already been set" error in Python 3.13.

# MComix 3.1.0
## Release date: 2024-01-21

### Features

- Image colors can be negated in the Image Enhancement dialog.
  Furthermore, enhancements now apply to most UI elements, such as sidebar thumbnails, magnified lens image and library covers.
- "Fit to size" has been generalised. Bounds can now be set independently for width and height, and different bounds can be applied to wide pages and other pages.

### Bug Fixes

- Fixed regression from 2.0.0 in Library collection list.
  The bug prevented drag-and-dropping books from the main book area into a collection.
- Added official MIME types for CBZ/CBR files to list of supported archive formats.
- Fixed a bug that caused the "Recent" pseudo-collection in the Library to be displayed with the wrong localized name in some cases.
- Fixed error when re-opening an archive in double-page mode, thanks to a patch by Spencer Berger.
- Improved robustness to invalid UTF-8.
- Fixed copy/paste error in application metadata XML file (thanks to Emfox Zhou)
- The library search field now considers not only the book name, but also its full path, as the tooltip already stated.

# MComix 3.0.0
## Release date: 2023-09-16

### Breaking Changes

- MComix no longer uses the now obsolete setup.py-based installation and packaging. Instead, it is based on pyproject.toml with setuptools as build backend (since MComix already had a dependency on it anyway).
- Due to this change, application meta files (such as mcomix.desktop) that usually go into /usr/share are no longer copied automatically by the installation process, since the Python ecosystem is moving away from packaging files outside of the Python package itself.
- Source archives will be distributed in .tar.gz format only, since this is what the Python packaging specifications mandate.
- When the package is installed, simply run "mcomix".
  `mcomixstarter.py` is no longer needed.
- Refer to the installation documentation at https://sourceforge.net/p/mcomix/wiki/Installation/ for more information.
- The Windows all-in-one ZIP package is now called simply mcomix-win64-\<version\>.zip.
- Former `README` and `ChangeLog` have been converted to Markdown format and are now called `README.md` and `ChangeLog.md`.
- On Win32, the MComix user folder, formerly in `%HOMEPATH%/MComix`, has been moved to `%APPDATA%/MComix` to be more in line with regular Windows directory conventions. The old directory will be automatically migrated on startup.

### Bug fixes

- Fix regression from version 2.0.0 that triggered the wrong hotkey functionality when the SHIFT modifier was involved on Windows (for example, SHIFT+Space only triggered Space)
- MComix should now be properly selectable as default application on Windows in the "Open with..." shell dialog.
- Fixed broken thumbnail generation using the Python PDF extraction manager on Windows.
- Fixed bug in Python PDF extraction that prevented rotated PDF images being displayed without rotation.
- Fixed regression from version 2.2.0 that broke archive password handling.
- MComix previously didn't remember to restore the "maximized" window state when restarting.
- Fixed window not being restored at correct position after restarting when runnig on Windows.

### Features

- MComix automatically switches to a dark theme if Windows color settings are set to "Dark".
- MComix now has a Windows MSI installer. Users no longer have to manually extract the ZIP archive and move around files.

# MComix 2.3.0
## Release date: 2023-08-26

### Bug fixes

- Updated the bundled UnRAR64.dll in the Win32 All-In-One package to the latest version. Old versions may or may not be affected by a remote code execution vulnerability recently fixed in WinRAR 6.23.
- Restored Python 3.7 compatibility in native PDF extractor.
- Added missing pdf_native submodule to source distribution.

### Features

- MComix now offers a high-resolution application icon.

# MComix 2.2.1
## Release date: 2023-07-12

### Bug fixes

- Added missing vendor package to source distribution.

# MComix 2.2.0
## Release date: 2023-07-11

### Bug fixes

- Fixed incorrect PDF transformations on systems using a recent version of MuPDF.
- Fixed incompatibility with Pillow 10.0.0 due to bug in version check.

### Features

- MComix can now use the PyMuPDF Python package to provide PDF reading capabilities, with improved extraction/decoding speed.
- Added support for MobiPocket (AZW3) format books. Archives with DRM are not supported.
- The OSD now shows the current page and the total number of pages.
- The tabs of the Preferences dialog are scrollable so all dialog tabs can be properly used on smaller screens.
- Updated the simplified Chinese translation.

# MComix 2.1.1
## Release date: 2023-05-15

### Bug fixes

- 7z.dll is again bundled with Windows all-in-one package.
- Improved quality and speed of the magnifying lens.
- Added new de facto IEC prefixes.
- Window size should be remembered correctly again when restarting the application.
- Replaced usage of deprecated GTK threading/timer functionality.
- Fixed GLib application name. This improves integration with Gnome.

# MComix 2.1.0
## Release date: 2022-12-17

### Bug fixes

- Fixed byte/unicode error in library search text field.
- Fixed DPI detection for PDFs which cannot be decoded using UTF-8.
- Fixed magnifying lens errors when image was rotated.
- Fixed another byte/unicode error in file chooser dialog.
- 7z archives with encrypted header could not be extracted on Windows, as MComix did not properly parse that the archive needed password input.

### Features

- Added option to customize space between pages in double-page mode.
- Added options to open first file/archive when going backwards to previous archive/directory.
- The "Fit to same size" option now results in more aggressively distorted images to make them fit, if necessary. The old, more conservative behaviour is available via the "Prefer same size" option.

# MComix 2.0.2
## Release date: 2022-05-20

### Bug fixes

- Fixed bytes/unicode error in library 'Add collection' dialog.
- Fixed missing localization and image resources after calling "setup.py install"
- Fixed bytes/unicode error in unrar executable extraction handler.
- Fixed one more instance of incorrect color conversion from preferences.

# MComix 2.0.1
## Release date: 2022-03-09

### Bug fixes

- Fixed conversion of unexpected color values from stored preferences.
- Fixed error trying to display page file size within archives where members have not been extracted yet.
- Fixed bytes/unicode error in the library 'Add Book' dialog.
- Fixed endless password popup when library fails to genrate thumbnail for password-protected archive.
- Handle error when thumbnail metadata Thumb::MTime is a floating point number.
- Fixed alphanumeric sort for names with mismatched text/number patterns.
- Fixed unicode/bytes error in "Save as" dialog, as well as errors when saving double-page images.
- Reduced declared minimum PyGObject version to 3.36.0 as well as PyCairo to 1.16.0.
- Fixed minimum Pillow requirement in code not matching setup.py.

# MComix 2.0.0
## Release date: 2022-01-29

### Breaking changes

- MComix now requires Python 3.7 or newer, as well as GTK+ 3, PyGObject, and PyCairo. Minimum Pillow version has been increased to 6.0.0.
- MComix no longer depends on the setuptools module. Optional dependencies on czipfile and subprocess32 have been removed, since they are no longer supported or necessary for Python 3.

### Known issues

- The MComix window will not remember its last position on Windows. Code that works on Linux causes the window to fly off the screen for some reason.

### Features

- Animated image formats are now supported. Previously, MComix would only display the first frame.
- Supported image formats are now a combination of formats supported by GDK/Pixbuf and Pillow formats.

### Translation

- Added Lithuanian translation
- Updated Swedish and Korean translation

# MComix 1.2.1
## Release date: 2016-02-12

### Environment/Locale/Translation:

- Fixed a bug that made it impossible to open a book with MComix directly if the path contains spaces (Windows only)
- Updated libraries for the Windows distribution: UnRAR DLL

# MComix 1.2
## Release date: 30.01.2016

### Gui/Main

- If metadata-based rotation is enabled, PNG files will be automatically rotated as well.
- Double page mode respects Exif rotation now.
- Some transformation issues have been fixed. In double page mode, all transformations are applied to the union of both pages. Also, reflection is performed first, followed by rotation.
- Some OSD issues have been fixed.
- When flipping pages, the content of the viewport does not appear somewhere else first anymore.
- The default scaling quality is now "Bilinear".

### Gui/Thumbnailer

- The thumbnailer now displays page numbers in a reasonable color appropriate for the respective background color.
- The thumbnailer uses the same size for all thumbnails now. If thumbnails need to be rescaled, it is done using linear interpolation.
- When using the keyboard, the thumbnailer now tries to keep the currently selected page in the upper half of its area.
- The size of the thumbnailer is calculated more reasonably now.
- Fixed a bug that could lead to crashes if the thumbnailer uses a dynamic background color.
- The "missing image" icon appears in its original size in the thumbnailer.
- Fix race condition that could lead to thumbnails being rendered with different sizes.
- Added a workaround for a bug in gdk-pixbuf that could prevent thumbnails of animated GIF images from being rendered properly. For details, see https://bugzilla.gnome.org/show_bug.cgi?id=735422
- Re-enabled double buffering for the thumbnailer.

### Gui/Library

- Some encoding issues with the library have been fixed.
- The cover display in the library has been fixed.
- The book area uses a tighter layout.
- Various other issues with the library have been fixed.

### Gui/EditArchive

- Applying changes in the "Edit archive" dialog could raise an exception under certain circumstances. This has been fixed.
- Fixed a bug that prevented MComix from shutting down properly if an archive with no images in it has been opened or the "Edit archive" dialog has been used.
- Some issues with displaying thumbnails in the "Edit archive" dialog have been fixed.

### Gui/WM

- Fullscreen handling has been improved.
- The Preferences dialog is not modal anymore.
- When clicking on the thumbnailer while the main window is unfocused, the window should be focused only without switching to another page. This has been fixed so it works properly now.
- Modal dialogs do not immediately hide the mouse cursor in the main area anymore.
- Fix various minor window manager interaction issues.
- The default window width is now 640 pixels.

### Gui/Misc

- You can select the text in the Properties dialog now.
- The "Continue reading" dialog defaults to "Yes" now.
- Dialogs refresh their respective contents whenever you switch to another page or book.
- The password dialog now displays the path of the archive.
- Overall widget handling has been fixed and improved. This also eliminates some GTK warnings.
- Fixed a lot of issues with empty directories and empty archives.
- File name filters and supported formats handling have been improved.
- Various other issues with the Preferences dialog and the Properties dialog have been fixed.
- Recently opened PDF files are now listed in the "Recent Files" menu.

### Environment/Locale/Translations

- The list of supported image formats is now determined dynamically, depending on the underlying libraries. This might implicitly add support for image formats such as WebP.
- Due to a bug, PIL (or Pillow) was preferred over GdkPixbuf on Windows in earlier versions. Now, GdkPixbuf will be preferred on Windows as well.
- MComix uses czipfile when available to speed up extraction of encrypted zip files.
- Zombie processes will be removed if possible.
- Some issues related to child processes have been fixed. Unnecessary console windows should not appear anymore.
- File descriptors will be properly closed when possible. This fixes an issue especially on Windows where files used to stay "locked".
- Searching for external tools (e.g. MuPDF) is performed more properly now.
- Temporary directories will be created only when necessary and will be deleted as soon as the corresponding book has been closed.
- The shebangs now ask for python2 instead of just python so we do not accidentally run Python 3.
- comicthumb has been rewritten to make it consistent with MComix.
- Some locale issues have been fixed.
- The French translation has been updated.
- The Russian translation has been updated (by Ulyanich Michael).
- The Korean translation has been updated (by Gyeongmin Bak).
- Fixed PDF support with newer versions of MuPDF (1.7 and 1.8).
- Better support for using the 7z executable: encrypted files are now supported (including encrypted header support, and for all supported formats: 7z, RAR and ZIP).
- Fixed an issue with unrar.dll that could lead to crashes if 7z is also present.
- Improved detection of available RAR extractors. (unrar-free is currently incompatible with MComix and will be ignored.)
- Fixed support for LHA archives (they were always marked as empty).
- Fixed support for tar.xz archives (they were always marked as empty).
- Updated libraries for the Windows distribution: Pillow 3.1.0 and UnRAR 5.30
- On Windows, MComix normally appears to be frozen on startup while fontconfig is updating the font cache. As a workaround, a window will be displayed.
- Fix MComix not starting when 'auto load last file' is on and the last attempt at opening a file was an invalid path
- The Windows icon file mcomix.ico has been updated.

### Misc

- The MIME database has been updated.
- The Py2Exe workaround has been removed.
- A Wine-based helper script allows building Windows versions of MComix in Wine.
- Huge code refactoring, cleanups and documentation updates
- Various minor bug fixes and improvements
- New code and examples for testing, improved logging
- New version numbering scheme in compliance with PEP440
- ChangeLog updated for MComix 1.01

# MComix 1.01
## Release date: 31.01.2015

- Keyboard shortcuts can now be edited from MComix' preference dialog in a new tab "Shortcuts". (by Valentin Gologuzov) Please not that the arrow keys, Backspace and Escape cannot be bound to actions right now, unless you're manually editing the config file.
- During database upgrade, MComix did not consider that books in the "Last read" database might no longer exist, leading to program crash.
  This has been fixed.
- Adding a collection with a numeric name to the library made the library unusable. This has been fixed.
- Fixed win32 builds missing the 'calendar' module.
- Fixed bookmarks not being displayed in the Ubuntu Unity global menu.
- Fixed 'Continue reading' not working when files are opened from the command line (by Boris Bogar).
- Improved page extraction and caching algorithm, leading to much better responsiveness, especially for viewing large archives. (by Benoit Pierre)
- MComix will now always hide the mouse cursor after a period of inactivity, even when not in fullscreen mode. (by Benoit Pierre)
- The ALT+Left and ALT+Right keys will now either advance one page, or go back one page, depending on the user being in manga mode.
- CTRL plus mouse wheel will now zoom in/out one level.
- Manual zooming will now use a logarithmic scale instead of a linear spline.
- The library will now use natural sorting for "Sort by name" and "Sort by path" instead of alphanumeric sorting, bringing it in line with most other sorting done by MComix.
- Adding a book to a collection with the same book already existing in another collection did not immediately show the book in the library main view when the new collection was already selected.
- MComix can now use the '7z' executable to read .tar.xz and .tar.lzma archives.
- ZIP archives using BZIP2 compression will now fall back to external unzip/7z instead of failing (by Awad Mackie).
- MComix can now read PDF files using tools provided by mupdf, namely mutool and mudraw. (by Benoit Pierre)
- Double page mode will not implicitly resize images anymore.
- The smart scrolling algorithm has been improved.
- Some issues with the magnifying glass have been fixed.
- Some new variables have been introduced that you can use when running external commands. See the documentation for details:
  https://sourceforge.net/p/mcomix/wiki/External_Commands
- MComix will now use the current GTK theme's icons for Next/Previous buttons.
- Added AppData meta information for software repositories.
- Updated traditional Chinese translation (by Wayne Su).

# MComix 1.00
## Release date: 26.04.2013

- When "Store information about recently opened files" is enabled in the preferences dialog, all opened books will automatically be added to the library and moved into the collection "Recent". In addition, the last read page will be stored and recalled the next time the book is opened again.
- Fixed several malfunctions that could occur if no SQLite library was installed.
- Fixed a bug that prevented MComix from showing the first page of an archive nested in other archives.
- If both scrollbars were shown, it was impossible to scroll all the way down using the scrolling keys. This has been fixed.
- When a directory was opened using the File->Open dialog, MComix did not sort files within the directory, ignoring the user's preferences.
- "File->Refresh" did not restore the currently viewed page in archives.
- Deleting a file in the library without closing the same file in the main window before no longer causes an exception.
- The two images in double-page mode will now scale separately again.
  (by Valentin Gologuzov)
- "Fit to size" mode no longer scales up small images unless "Stretch small images" is enabled as well.
- If "Store information about recently opened files" is disabled, MComix will no longer remember the last browsed directory in the File->Open dialog.
- Deleting a large amout of books from the library should be much faster now.
- MComix now starts in RTL mode when a RTL language has been manually selected in the preference dialog.
- Added an option to run arbitrary external commands on the currently opened file or archive. Commands can be edited from the "File->Open with" menu entry. The first item in this list can be accessed with the '1' key, the second using '2', and so on, up to '9' for command nine.

  The first argument to each command must be the absolute path to an executable, or an executable found in PATH, or an executable found in the specified working directory.
- Added an option to automatically rotate images if their height exceeds their width (or width exceeds height), located in the menu bar under Tools -> Transform image -> Auto-rotate image.
- Added a new preference option to control sorting of files within archives. Natural sort order is the default ordering, which sorts numbers in file names based on their natural order (e.g. 1, 2, .., 10), while literal order will use standard C sorting (e.g. 1, 23, 4).
- "Reset zoom" is now bound to CTRL-0 and KeyPad0 by default. Previously, CTRL-0 and CTRL-KeyPad0 were used.
- Using the Shift key with one of the next page / previous page keybindings will advance or go back by 10 pages instead of only one.
- Added thumbnailer file for Gnome3 integration. Please note that comicthumb is unmaintained and not installed by MComix' setup routine by default.
- MComix will no longer complain that the PIL library is missing when a user has Pillow (a PIL fork) installed.
- Updated traditional Chinese translation (by Wayne Su).
- Updated Hebrew translation (by Isratine Citizen).
- Updated Japanese translation (by Toshiharu Kudoh).
- Updated Spanish translation (by Carlos Feliu).
- Updated simplified Chinese translation (by Zach Cheung).
- Updated French translation (by Frédéric Chateaux).
- Updated Italian translation (by Giovanni Scafora).

# MComix 0.99
## Release date: 14.07.2012

- Fixed "Go to page" dialog's thumbnail not scaling depending on dialog size.
- Using the mouse wheel to scroll left now correctly advances to the next page in manga mode, instead of going back one page. Scrolling right has also been fixed.
- Multiple open instances of MComix no longer overwrite each others' bookmarks when closed.
- Fixed exception when trying to pack an archive using the archive editor.
- Fixed a bug that prevented using the "Next archive"/"Previous archive" buttons when an empty archive was loaded (by Gabriel Falcone).
- "Smart scrolling" now also works with the mouse wheel. In smart scrolling mode, MComix tries to follow the natural reading flow of a comic book by not only scrolling up or down, but also sideways.
  Please not that smart scrolling does not work in "Fit to width" or "Best fit mode", as there is no need to scroll sideways in these modes.
- Zoom is now enabled in all fit modes (best fit, fit to width, fit to height).
- Added new zoom mode 'Fit to size'. This mode always stretches an image to a given height or width. By default, a height of 1800px is set.
  This can be changed in the preferences dialog.
- Most confirmation dialogs can now be permanently disabled by activating the "Do not ask again" checkbox in each dialog. This action can be undone by clicking on "Clear dialog choices" in the preferences dialog.
- Added new preference option for switching between different resizing algorithms (higher quality usually means longer page loading times).
- Added "Scan now" button to library watch list dialog to trigger immediate update. Also added an option to scan directories recursively.
  Automatically scanning for new books every time the library is opened can now be disabled in the watch list dialog.
- The watch list feature no longer tries to add archive formats that aren't currently supported, i.e. no .7z archives when 7z isn't installed or found.
- Added an option to quit the program when the ESC key is pressed. When disabled, ESC only exits fullscreen mode. ESC now also closes the library.
- Added a new menu item to minimize the MComix window, bound to "N" by default.
- Updated traditional Chinese translation (by Wayne Su).
- Updated Italian translation (by Giovanni Scafora).
- Added Hebrew translation (by Isratine Citizen).

# MComix 0.98
## Release date: 09.04.2012

- Fixed a bug that occasionally caused MComix to display wrong images after deleting an image from a directory.
- Fixed a bug that caused MComix to jump back up after scrolling down when an archive was still being loaded.
- Fixed NumLock being enabled breaking other keybindings containing Shift, Alt or Ctrl (e.g. smart scrolling with space).
- The last-read-page module now falls back to pysqlite2 if sqlite3 isn't available.
- The library can now scan directories for new files every time it is started, and automatically add new books. Watched directories can be edited with the "Watch list" button in the library main window.
- Added "Date added" to library sort criteriae. This might be slightly inaccurate for older library entries, as only the day, not the time of the moment a book was added used to be stored in the library database.
- Improved performance for library book area and thumbnail side bar by only loading thumbnails when they become visible, e.g. triggered by the user scrolling around. The "Delay thumbnail generation" option has thus been removed.
- Greatly improved performance for browsing directories with many images.
- Updated Japanese translation (by Toshiharu Kudoh).
- Updated French translation (by Frédéric Chateaux).

# MComix 0.97.1
## Release date: 18.02.2012

- Corrected libunrar regression. (thanks to Giovanni Scafora for pointing this out)

# MComix 0.97
## Release date: 17.02.2012

- Fixed segmentation fault on x64 platforms when trying to extract RAR archives with libunrar.
- The lens now uses the original pixbuf when preparing the magnified image instead of the already scaled pixbuf that is shown in MComix' display area. In addition, fixed zero division error when trying to use the lens on images with width greatly exceeding height.
- If 'Auto load last opened file' was enabled in the preferences, MComix would try to load an invalid path if no file was opened when MComix was last closed.
- Menu item hotkeys can now be changed by hovering over a menu item with the mouse and pressing the desired key, or key combination.
  (by Juha Sahakangas and Alan Horkan)
- All other hotkeys (such as keys for scrolling or zooming) can now be customized by editing keybindings.conf in MComix' configuration directory, i.e. ~/.config/mcomix on Linux or %HOMEPATH%/MComix on Windows. MComix must not be running while editing the file, or changes will be overwritten once the program exits.
- Removed error nag box that would pop up after program shutdown on Windows occasionally.
- The order in which files are loaded and displayed can now be customized in the "Advanced" tab of the preferences dialog. Files can be sorted either by name, file size, or by last-modified date. This change does not affect ordering of files inside archives.
  (by C Nelson)
- MComix can now automatically remember the last read page in archive files. When an archive is opened, the last read page will be loaded if "Store information about recently opened files" is set to "File names and last read page" (see "Behaviour" tab of the preferences window).
- Updated Italian translation (by Giovanni Scafora).

# MComix 0.96
## Release date: 24.12.2011

- Opening a RAR archive with 7z would destroy the archive, leaving only a 0-byte file. This has been fixed.
- Fixed MComix opening files in other directories after scrolling past the first page, even when "Automatically open next directory" was disabled.
- Fixed a bug that would hang MComix when trying to open a password-protected RAR archive.
- MComix no longer restores the last opened file when it was terminated abnormally.
- Files opened outside of archives are now naturally sorted (e.g. 1.jpg, 2.jpg, 10.jpg instead of 1.jpg, 10.jpg, 2.jpg). Before, only images within archives were naturally sorted.
- The preference option "Show only one page where appropriate" has been split up to allow controlling whether certain pages should be displayed as single page in double page mode (title pages/wide pages/none).
- "Delete" is now bound to "DEL" instead of "F8" for consistency with most other desktop applications.
- Updated traditional Chinese translation (by Wayne Su).

# MComix 0.95
## Release date: 05.11.2011

- mcomix/mcomixstarter.py has been moved out of the mcomix package into the root directory of the mcomix distribution.

  Note for packagers: Please do not directly symlink a file in /usr/bin to mcomix/run.py! Use the wrapper generated by 'setup.py install' instead, or a script similar to mcomixstarter.py.
- Fixed library freezing up when displaying large amounts of books.
  In addition, changes to cover size and sort order weren't kept across program restarts.
- Fixed "Copy to clipboard" doing nothing on Win32.
- Fixed freezing on password-protected 7zip archives. Please not that such files currently aren't supported and will always appear empty in MComix.
- The All-in-one package on Win32 should now use the native Windows theme.
- Fix MComix crashing on startup when opening a file in a directory that contains names Python cannot directly convert to Unicode strings.
  (by Joseph Seaton)
- Selecting "Japanese" from the language dropdown box in the preferences dialog reverted the language to English.
- Added support for reading archives in archives.
  (by David Pineau)
- Reduced minumum slideshow scrolling delay. With small values here and in scrolling distance (e.g. 0.05s, 1px), MComix can simulate "smooth" scrolling.
- The "Dynamic background color" option now uses a color that should be closer to a page's actual edge color.
- Removed preference options for 'Use double page mode by default' and 'Use manga mode by default'. The last used settings will be remembered instead.
- The OSD is now used more frequently for displaying error messages that would only appear in the status bar or in the console before.
  In addition, the OSD can now be triggered with mouse button 4, as well as with the TAB key.
- Updated French translation. (by Frédéric Chateaux)

# MComix 0.94
## Release date: 27.09.2011

- Fixed MComix opening archives in sibling directories even when "Automatically open next archive" was disabled.
- Fixed recursively adding directories to the library not working consistently on Win32.
- Fixed the first command line argument to MComix being ignored on Win32, breaking "Open with..." functionality.
- The library window has been slighly reorganized. All collection-related functionality can now be accessed via the right-click popup on the collection panel to the left. Similiarily, "Add books" is now on the main book panel popup. Additionally, CTRL-SHIFT-A has been set as shortcut for this action.
- Library covers will now be cached after being loaded. This will avoid frequent reloading when switching between collections, or when filtering books.
- The magnifying lens can no longer become partially invisible when moving around near window edges, and should no longer flicker.
- MComix automatically switching to next/previous directories can now be controlled with a new preference option.
- Updated French translation. (by Frédéric Chateaux)

# MComix 0.93
## Release date: 27.08.2011

- Removing a book from the library while its thumbnail wasn't loaded yet would result in a segmentation fault. This issue has been fixed.
- Fixed sorting in the bookmark edit dialog not working as expected. The buttons "Sort ascending" and "Sort descending" have been removed, as they did the same as clicking on the "Name" header of the bookmarks table. Double-clicking a bookmark will open it.
- Fixed a bug that made it impossible to show toolbar/menu controls in fullscreen mode if "Automatically hide all toolbars in fullscreen" was enabled.
- Fixed exception related to calculation of dynamic background colors.
  (by Nephiel)
- Library collection names did not accept non-ASCII characters. This has been fixed.
- Added support for LHA/LZH archives, using either 'lha' or '7z' as extractors. Please not that the '7z' executable on Windows does not support printing Unicode characters at all, so extracting an archive with non-ASCII filenames will always fail.
- By selecting a folder instead of a file in the library's "Add book" dialog, all archives within the selected directory will be added to the library recursively.
- Doing the same in the normal "Open" dialog will open all files within the directory.
- MComix will now ask for confirmation when creating a new bookmark in an archive that was already bookmarked before. This allows the user to either create a new bookmark, or replace the old one with the current page.
- ALT+Left mouse button and ALT+Right now advance one page, while ALT+Right mouse button/ALT+Left go back one page.
- When on the last page, advancing to the next page will load files from the next sibling directory - holding CTRL is no longer necessary.
- Added a new option to invert the smart scrolling direction. Instead of going left/right, then top/bottom, MComix will scroll top/bottom, then left/right.
- Settings in the Enhance dialog can now be remembered using the "Save" button.
- The option "Stretch small images" now increases an image's base size when using manual zoom mode.
- Information shown in the status bar can now be enabled/disabled separately by right-clicking on the status bar and toggling the respective check box.
- By pressing TAB, an OSD-like panel will be displayed, showing the current page and file.
- MComix can now use Chardet (http://chardet.feedparser.org) for guessing filename encodings in archives, if installed. If file names are too short, the detection will still be hit-and-miss.

# MComix 0.92
## Release date: 27.05.2011

- Fixed a bug that made MComix save preview thumbnails to disk even if this behaviour was disabled in the preferences window.
- Fixed a bug in the the archive editor that prevented it from actually saving the modified archive on Win32.
- Added limited support for password-protected ZIP and RAR archives.
  For ZIP archives, Python >= 2.6 is required. For RAR archives, only extraction with libunrar/unrar.dll is supported.
- Added a combobox to the library dialog to enable sorting of books based on file name, full path, or file size.
- If a library collection has sub-collections, the books from these sub-collections will be shown as well when the collection is opened.
- The "Bookmarks" menu can be accessed via the normal menu bar again.
  "Clear bookmarks" has been removed in favour of using the "Edit bookmarks" dialog.
  (by Alan Horkan)
- Several usability improvements were done to the Enhance, Edit and Library dialogs.
  (by Alan Horkan)
- If applications for extracting RAR or 7Z archives aren't found on start-up, MComix will no longer allow selecting the corresponding file types in the "Open" dialog.
  (suggested by Alan Horkan)
- The "Copy" menu item will now copy the current file name to the clipboard, in addition to the currently opened page as bitmap.
- The currently opened file or archive can now be deleted using File -> Delete, or by pressing F8.
- Added an option to use the first page of an archive as application icon instead of the standard MComix icon. (inspired by Alexandr Domrachev)
- Added an option to manually change the user interface language used by MComix. Changes to the language require an application restart to take effect.
- Added the following new command line switches:
  -m                  Manga mode -s                  Slideshow -d                  Double-page mode -b, -w, -h          Fit best/width/height, respectively.
  (suggested by Anonymous on the Comix tracker, adapted by Alan Horkan)
  -W\[all|warn|error\]  Set log level (default is 'warn')
- The following preference items have been removed:
  "Automated crash recovery": No longer necessary.
  "Show page numbers": Enabled by default.
  "Avoid unintentional page flips": Enabled by default.
  "Stretch small images": Now in Menu->View->Stretch small images.
  "Default zoom mode": Last setting is remembered instead.
- Updated Japanese translation. (by Keita Haga)
- Updated French translation. (by Joseph M. Sleiman)

# MComix 0.91
## Release date: 24.04.2011

- Fixed excessive memory consumption due to cached pixmaps not being properly evicted.
- Fixed certain wait conditions that prevented MComix from exiting on Win32.
- Fixed "Remove from the library" deleting the actual book instead of its library thumbnail.
- The "Go to page" dialog now shows thumbnails when they are available, not only after all thumbnails have been loaded. Additionally, some usability improvements have been done to the dialog, such as instantly updating the thumbnail when editing the page box, and setting focus to the page box when the dialog is opened.
- When passing more than one file to MComix at startup, only those files will be opened. This differs from the traditional behavior, where MComix would only consider the first file and open all remaining files in the same directory.
  If the passed files are archives, MComix will only open these archives when "Automatically open next archive" is enabled. If only a single file is passed, MComix will keep opening all files in that directory.
- When the first/last file of a directory is open, pressing CTRL and advancing to the previous/next page (e.g. by pressing CTRL+Space), files in the previous/next sibling directory will be opened.
  Note that this feature is disabled by intent when MComix has been opened with a list of more than one file.

  This feature is also available via CTRL+N/CTRL+P, or the menu bar.
- Speed up thumbnail generation by parallelizing load tasks.
  (inspired by David Zaragoza, who originally suggested to use processes instead of threads)
- Library cover generation is now parallelized as well.
- New option to delay loading of thumbnails. This way, thumbnails will only be generated when they are actually needed, i.e. the thumbnail sidebar is open or "Go to page" is used.
- Minor options have been moved into a new tab in the preferences dialog.
- MComix' configuration files are now stored in ~/.config/mcomix instead of in ~/.local/share/mcomix, as originally intended.
- Added the toolbar show/hide menu to the right-click popup. Previously, if the menu bar had been disabled using the normal menu, there was no way to get it back.
- The menu bar can now also be shown/hidden using CTRL+M.
  (by Alan Horkan)
- MComix could not switch back to windowed mode when started in fullscreen mode on Win32.
- The MComix window will no longer close instantly after starting up when reporting an error due to unsatisfied dependencies on Win32.
- Fixed the settings dialog window no longer opening when it has been closed with the X icon on the dialog before.
- Fix "Automatically open next archive" with empty archives.
- Fixed magnifiying lens being broken when the page was rotated in any way.
- Fixed setup.py failing when no X session was started.
- Required Python version is now 2.5 or newer.
- Updated Swedish translation. (by Martin Karlsson)
- Updated Russian translation. (by Евгений Лежнин)

# MComix 0.90.3
## Release date: 13.03.2011

 MComix now uses a slightly different directory structure than before.
  The 'src' folder is now 'mcomix' to provide a correct package name.
  'mcomix.py' is now 'mcomixstarter.py' to avoid confusing Python by having a module with the same name as the package around.
  Translations and images required by the GUI are now sub-packages of 'mcomix'.

  A setuptools-based setup.py replaces `install.py`. This should help for uniform installs across different operating systems.
- Several strings have been reworked to ease localization.
- Added ability to apply current changes in the edit archive window.
- Various usability fixes on Win32, including Unicode filenames, loading speed, recently opened files not being displayed, temporary directories not being deleted, crashing due to missing icons, MIME type file filters in the "Open" dialog not working, thumbnails being regenerated unnecessarily, and others.
- Magnifying lens is now hotkeyed to 'L', while 'G' is Go to page. (by Nephiel)
- Right-click menu is now more suitable for fullscreen reading, adding several menu items previously only available via normal menu. (by Nephiel)
- Additional RAR handler using libunrar.so/unrar.dll.

  Added archive handler using Rarlab's libunrar library for extracting files. Apart from being faster for sequential extractions than calling unrar for each single file, this library supports Unicode filenames natively and thus allows Windows users to read most RAR files.
  Libunrar can be obtained from http://www.rarlab.com/rar_add.htm and can be placed either in usual system directories such as /usr/lib or C:\Windows\system32, or directly in MComix' root directory.
- Fixed rar/unrar failing regularly on Win32 when the archive contains files not matching the current locale.
- Go to Page is now enabled even when the archive is still loading. (by Nephiel)
- Added support for the 7zip archive format. As with rar/unrar, this requires the "7z" executable being installed and on PATH.
- When pressing CTRL while being in double page mode, stepping forwards and backwards will now always only advance/go back one image instead of possibly two.
- Graceful shutdown on SIGTERM. (by Marco Nicolini)
- Switching pages while in slideshow mode now resets the slideshow timer.
  (by Anonymous)
- When opening an archive in double page mode, the first page (i.e. the cover) is displayed as single page.
- The currently opened file can now be extracted from archives using the 'Save as...' menu item.
- Fixed thumbnail size preference not being respected, and scaling of book covers in the library dialog being broken.
- Files in the library can now be opened without closing the library window using the right-click popup menu.
- Reordered various menu items.
- A possible deadlock that could occur when opening archive files has been fixed.
- Updated German translation.

# MComix 0.90 Initial Release
## Release date: 15.08.2010

- Changed the mechanism of page flipping.
- Added preferences to allow changing scrolling amount with arrow keys and mouse scroll button.
- Added auto scrolling functionality.
- Changed automatic background color selection algorithm to random sampling instead of only edge sampling.
- Fixed non-recognition of pbm, pgm, and ppm images in archives.
- Added save and quit functionality.
- Added crash recovery.
- Added bookmark sorting.
- Added changed focus page protection option.
- Added refresh button and capability.
- Added color preference and selection for thumbnail bar background color.
- Fixed lens not magnifying the enhanced image.
- Added file deletion to the Library right-click option window.
- Added recursive book adding in the Library (if you select more than one folder in the book selection window.
- Split each file to only contain one class per file (except labels.py).
- Fixed file name ampersand encoding error.
- Added page selector with page preview.
- Added preference regarding the number of keys pressed needed to flip the page.
- Added next archive and previous archive buttons.
- Added copy (CTRL+C) functionality which allows copying of the current image.
- Added thumbnail cacheing and threading.
- Added threaded page cacheing and cacheing preferences.
- Added the preference to turn on/off page number display.

# Comix is forked and becomes MComix

# Comix 4.0.5

- Added a Ukrainian translation by Олександр Заяц.
- Added a Galician translation by Roxerio Roxo Carrillo.
- The German translation updated for Comix 4 by Chris Leick.
- Added support for BMP images in archives. Thanks to Nathaniel Moseley.
- The status bar now displays the filename of the viewed image files also in archives.
- Fixed a bug that caused the wrong background colour to be used with the dynamic background colour preference on some systems. Thanks to Nathaniel Moseley.
- Fixed a bug that could cause the thumbnail maintenance dialog to crash.
- Fixed a bug that caused the zoom scale in manual zoom mode to be wrong when using double page mode.


# Comix 4.0.4

- Applied a workaround for a bug that caused the "Open" dialog to crash when trying to open a file when the file type filter had been reset to blank. This bug seems to only appear on some systems, probably depending on the installed GTK+ version.
- Fixed a bug that caused the error message for unfulfilled dependencies to not be printed properly.
- The rar/unrar program is now invoked in such a way as to keep broken or incomplete files extracted from RAR archives, since Comix might be able to display parts of these files anyway.

# Comix 4.0.3

- Hungarian translation updated by Ernő Drabik.
- French translation updated by Benoît H.
- Added a feature to automatically rotate images according to their EXIF tags.
- Fixed a bug that caused drag-n-drop actions from KDE applications to not work properly.
- Fixed some bugs that caused problems with non-UTF-8 filename encodings.
- Fixed a bug that caused the manual zoom mode to not work as expected when set as the default mode.
- Comix now accepts directories as command-line arguments.
- Added command-line arguments to start Comix in fullscreen mode and to display the library on startup.
- Comix preferences and data now reside in the $XDG_CONFIG_HOME and $XDG_DATA_HOME directories instead of in ~/.comix/.
- Some minor interface enhancements.

# Comix 4.0.2

- Brazilian Portuguese translation updated by Marcelo Góes.
- Traditional Chinese translation updated by Wayne Su.
- Catalan translation updated by Carles Escrig Royo.
- Internal filenames in archives created by the archive editing dialog no longer contain temporary filename cruft.

# Comix 4.0.1

- Croatian translation updated by Adrian C.
- Polish translation updated by Darek Jakoniuk.
- Russian translation updated by Артем Смирнов.
- Simplified Chinese translation updated by Xie Yanbo.
- Re-added the "flip pages when scrolling off the page" preference from previous Comix versions. Thanks to Mamoru Tasaka.
- Added a portability module for handling home directories in a more portable way. Thanks to Oddegamra.

# Comix 4.0.0

- Comix has been completely rewritten from scratch. On the surface things look quite a bit like they used to, but the internal workings are entirely new. There are too many changes for them all to be mentioned here, but a couple of highlights are a much more functional library and a new archive editing dialog. The work on this new version of Comix has been going on in rather sporadic phases for almost two years, and during that time I have received help from lots of different people. Now, I must admit, I can no longer remember them all. So instead of trying to list as many as I can here, I will instead simply say thank you to everyone who have contributed fixes, patches, suggestions or encouraging words. Thanks!

# Comix 3.6.5

- Applied security fix patches to handle unsecure tempfile creation and character escaping in filenames. Thanks to Mamoru Tasaka and others for the patches.
- Added a Korean translation by 김민기.
- Added a Persian translation by Maryam Sanaat.
- Added a Indonesian translation by Andhika Padmawan.
- Added a Czech translation by Jan Nekvasil.

# Comix 3.6.4

- Added a Russian translation by Artyom Smirnov.
- Added a Croatian translation by Adrian C.
- Fixed a bug in the thumbnailer, comicthumb, failing to create thumbnails for Zip and tar archives.
- Some minor changes.


# Comix 3.6.3

- Added a Hungarian translation by Ernő Drabik.
- Added a patch by Abdullah Hamed that fixes so that the arrow keys can be used to flip pages also when not in fit-to-screen mode when the corresponding preference is set. Just like was possible only with the scroll wheel before.
- Fixed a bug with opening certain Zip files. Thanks to Steve Juranich for the fix.
- Fixed a bug concerning %'s in filenames.

# Comix 3.6.2

- Added Japanese translation by Mamoru Tasaka.

# Comix 3.6.1

- Updated Brazilian Portuguese and Dutch translations.

# Comix 3.6

- Added an "Adjust colour" dialog that lets you specify values for brightness, contrast, saturation and sharpness.
- Improved the behaviour of the "Save window position and size" and "Default fullscreen" preferences.
- Changed the "Save window position and size" preference to on by default.
- Changed the menus a bit.
- Improved autocontrast (slightly heavier contrast change).
- Changed the UI of the properties dialog a bit to better suit low resolution screens.
- Improved handling of Zip files containing files with filenames of an unknown character encoding.
- Added extra error message to `install.py` that is displayed when trying to install into a non-existing directory.
- Added a --no-balloon option to `install.py` that tells the Nautilus thumbnailer to not imprint balloon images on thumbnails by default.
- Fixed a bug that could cause Comix to scale images to the wrong dimensions on a dual-screen setup. Thanks to Vegard Eriksen for this fix.
- Fixed a bug that caused icons to not be loaded when starting Comix through a symbolic link not located in the same directory as the `comix` executable.
- Fixed a bug that could cause an error message when going back to a previous archive by flipping backwards in double page mode and directly switching to single page mode afterwards.
- Fixed a bug that caused Comix to treat empty files as tar archives.
Thanks to Christoph Wolk for this fix.
- Fixed a bug in comicthumb with thumbnailing rar archives, plus some cleanup. (Christoph Wolk)

# Comix 3.5.1

- Fixed a bug that caused the mode of all images to be reported as "unknown" instead of RGB/CMYK etc.
- Fixed a bug that could cause an error when trying to quit Comix under certain circumstances (i.e. when there is no ~/.comix/menu_thumbnails/ directory present).

# Comix 3.5

- Added a bunch of new icons, including a new "logo".
- The magnifying lens code has been polished a bit. It is now substantially faster so the lens should appear less choppy.
- Added horizontal and vertical lossless JPEG flip commands.
- Added a JPEG desaturation command.
- Added support for SVG, PCX, PNM, PBM, PGM, PPM, Targa and Sun raster image files.
- Rearranged the toolbar a bit and added tooltips to it.
- When a directory is given as a command line parameter, Comix now recursively searches for cbr, cbz and cbt files as well as image files.
- Changed `install.py` so that it aborts installation if the required dependencies are not found.
- Fixed a bug that caused the space key to not scroll down when in double page mode and manga mode and the window is wider than the pages.
- Applied a workaround for a bug(?) in WindowMaker that caused problems when using the "fullscreen as default" preference.
- Fixed a memory leak in the magnifying lens code.
- Some internal and some minor changes.

# Comix 3.4

- Added more image data to the properties dialog.
- Added a "delete image" command that can remove single images from Comix.
It is currently not possible to remove image files within archives.
- Added lossless JPEG rotation commands. It is currently not possible to rotate image files within archives. The `jpegtran` program (part of the jpeg library) must be present for this to work. Comix can still run as normal without `jpegtran`, but then without the new JPEG rotation capabilities.
- Changed the buttons in the toolbar.
- Improved the space key smart scrolling mode so that it automatically performs all the sideways scrolling as well.
- Added a preference to set the magnitude of the space key scroll in percentages of either the window size or the page size.
- Added a Traditional Chinese translation by Hsin-Lin Cheng.
- Comments are now displayed using a monospaced font.
- Comments can now be dragged around with the mouse just like an image.
- Directories can now be given as command line parameters as well as files. If a directory is given it will be recursed into and the first image file found will be loaded.
- Improved cover guessing of comicthumb and the library a bit.
- Handling of files that have filenames encoded with the wrong character encoding is now more sturdy.

 - Fixed a bug that could cause outdated thumbnails to be left in the ~/.comix/menu_thumbnails/ directory when running multiple instances of Comix at the same time.

 - Applied a workaround for a bug(?) in WindowMaker that caused the "Open dialog" to be invisible while in fullscreen mode when using WindowMaker.
 The same problem applies to the library window, but there is no workaround for that in place currently.

 - Fixed a bug that could cause no images to be displayed when turning double page mode off, then on again and flipping to the next couple of pages in that order.
- Some minor changes.

# Comix 3.3

- Added a slideshow feature.
- Added RGB colour histogram to the properties dialog. More data will be added in future versions.
- Added a Catalan translation by Carles Escrig.
- Rewrote `install.py` from scratch.
- Fixed a bug that caused compressed tar archives to be presented as plain tar archives.
- Fixed a bug that could cause invalid page numbers in bookmarks when re-adding an already present bookmark.
- Some minor changes.

# Comix 3.2.1

- Added support for the `rar` program in addition to `unrar` to handle RAR (.cbr) files.
- Updated Polish translation by Kamil Leduchowski.
- Some minor changes.

# Comix 3.2

- Changed PyGTK requirement to version 2.8 or higher.
- Added a "Fit width mode" and a "Fit height mode" that automatically scales images to fit the width or height of the window.
- Default filenames for extracted images are changed to `<archive_name>_<page>.<ext>` from `<page>.<ext>`.
- Moved the manga mode setting from the preferences dialog to the menus.
- Redesigned the library interface a bit. The background colour is now fixed and does not change with the background colour of the main window.
Default thumbnail size is now 128x128 px, and thumbnails have a border to make them more clearly separated.
- Added Greek translation by Paul Chatzidimitriou.
- Xie Yanbo updated the Simplified Chinese translation.
- Changed the menu icons for "Open library..." and "Add to library". The icons are taken from the Silk Icons set at www.famfamfam.com.
- Broken images are now correctly handled by the thumbnail sidebar.
- The workaround against a problem with unrar applied in version 3.1.3 has been removed again. It created some new problems with archives that have multiple files with the same filename in different subdirectories.
- Fixed a bug so that translations and extra icons are always available when running Comix from the source directory, no matter what directory is the current working directory.
- Fixed a bug in the "Go to page dialog" that caused the page to not be changed when manually typing in a new page number and pressing Enter.
- Some minor changes.

# Comix 3.1.3

- Added Polish translation by Kamil Leduchowski.
- Updated French translation by Achraf Cherti.

# Comix 3.1.2

- Fixed a bug which caused ALL files to be added to the library when adding in recursive mode instead of just archives. Also, only files with cbz, cbr or cbt as filename extension will now be added in recursive mode to avoid adding cruft files with the same magic numbers as the archives.

# Comix 3.1.1

- Added automatic dependency checking to `install.py`.
- Added error messages and graceful exit from Comix in the case of missing dependencies.
- Applied a workaround for a bug(?) in unrar that caused problems with some RAR archives containing directories with invalid filename encodings.
Thanks to François Ingelrest.
- Updated French translation by Achraf Cherti.
- Changed the "Use stored thumbnails for images in archives" preference to off by default.
- Changed the "Go to the next archive in directory after last page" preference to on by default.

# Comix 3.1

- Created a new convert dialog that is built from the standard GTK+ save dialog. It now supports saving in different directories etc.
- Added an "Extract image" menu item that lets you extract individual images from the archive.
- Added support for recursive adding of archives to the library.
- Added a Frech translation by Achraf Cherti.
- Fixed a bug which rendered the magnifying lens and the ability to drag images around with the mouse useless in some situations, and with some certain versions (7.0?) of X.org.
- Pressing enter in the "Go to page" dialog entry now has the same effect as pressing OK.
- Applied a workaround for a bug(?) in certain builds of PIL that made Comix crash when it tried to draw page numbers on thumbnails. Now Comix simply ignores the page numbers if this problem occurs and imforms the user that a different version of PIL is required, instead of crashing.

# Comix 3.0.1

- Added a Dutch translation by Arthur Nieuwland.

# Comix 3.0

- Major cleanup of the entire code base.
- Completely redesigned the properties dialog.
- Comix now stores a list of the 10 last viewed files. It also updates the ~/.recently-used file as is proposed by the freedesktop.org standard.
Thanks to Jose M. daLuz.
- Added an "Add to library" menu item.
- Redesigned the library window slightly.
- Added an Italian translation by Raimondo Giammanco.
- The Nautilus thumbnailer, comicthumb, has been updated by Christoph Wolk to support subarchives among other things.
- Added a preference to set the size of the magnifying lens. Thanks to Jose M. daLuz.
- Added a scalable svg icon.
- Improved handling of files without read permission.
- Fixed a bug which caused the recommended name for a converted directory of images to be the same as one of the image files plus filename extension instead of the name of the directory plus filename extension. Thanks to Manuel Quiñones.
- Fixed a bug with the magnifying lens which could appear when using it in double page mode and manga mode, possibly showing the images as if not in manga mode.
- Fixed a bug which caused unnecessary reloading of files from disk when resizing images that is already in memory in double page mode.
- Fixed a bug which could cause the wrong image to be displayed when continuously flipping forward really fast in cache mode.
- Some minor fixes.

# Comix 2.9

- Added a comic book library feature to Comix. Comic book archives can be added to the library through a dialog or by drag and drop. The comic books appear as covers in the library window where they can be browsed or opened. They can be easily filtered by typing in regular expressions.
- When dropping multiple files on the Comix main window, the first file gets opened now instead of none.
- The convert dialog now saves the last used archive type.
- Fixed a memory leak when creating new thumbnails from files.
- Some minor fixes.

# Comix 2.8

- MIME types for cbz, cbr and cbt archives are now registered by default.
Use the --no-mime flag for `install.py` to skip it.
- Added a thumbnailer (by Christoph Wolk) that lets file managers create thumbnails for cbz, cbr and cbt archives. Currently it is only supported by Nautilus and does not affect other file managers. It is installed if the --no-mime flag is not given to `install.py`. Nautilus has to be restarted before the thumbnailer is activated.
- Added a "Hide all" menu item which hides menubar, toolbar, statusbar, scrollbars and thumbnails at once.
- Added an option to only display a single image in double page mode if that image consists of two pages. An image is assumed to consist of two pages if it's width is greater than it's height.
- Filename is now displayed as well as directory name when viewing images in a directory in single page mode.
- Changed max zoom to 1000% to prevent X server resource drains.
- F11 can now be used to toggle fullscreen mode.
- Fixed a bug which caused the cursor to be invisible when dragging around an image in fullscreen mode.
- Fixed a bug which removed the drag and drop functionality.
- Fixed a bug which could cause the scroll wheel to stop working when displaying the magnifying lens by pressing the middle mouse button, holding down the right mouse button and letting go the middle mouse button again.
- Fixed a bug which could cause the chess board pattern background for small transparent images to be zoomed in or out when changing size.
- Fixed a bug which could cause changes of saturation in small images to not be updated when changing it and changing it back again.
- Fixed a bug which could cause the images to be scaled incorrectly when the "Use smart scaling in double page mode" preference was set.
- Fixed a bug which caused the thumb selection not to be updated when moving from page two to page one in double page mode.
- Some minor fixes.

# Comix 2.7

- Improved image quality through dithering in 16 bits per pixel. Thanks to John Ellis, the author of GQview, for helping me with this.
- Added previews of files in the "Open" dialog. Stored thumbnails are used when they exist, otherwise previews are created directly from the files.
Previews of archives are also available, but only when thumbnails have already been stored for that archive.
- The cursor is now only being hidden when it has been idle for two seconds instead of always.
- Changed "Hide cursor in fullscreen mode" to on by default.
- Added chess board pattern as background for transparent images.
- Added file filters to the "Open" dialog.
- Saturation adjustment now affects the magnifying lens also.
- Added Brazilian Portuguese translation by Marcelo Góes.
- Added German translation by Christoph Wolk.
- Added a "comix.xml" file which can be installed to register cbz, cbr and cbt mime types. Because of inconsistency on some systems, mime types are not registered by default. Follow the instructions in the mime README file to install. Thanks to Cristoph Wolk for this contribution.
- Changed permissions of temporary folders to octal 700 to preserve the users privacy.
- Added page number information to thumbnails generated for archives. This information will displayed for previews of archives if available.
- Fixed a bug which caused the image width and height information embedded in thumbnails to be put in the wrong namespace of the PNG tEXt chunks.
- Fixed possible wrong permissions of thumbnail folders on some systems.
Permissions should now always be 700.
- Fixed a bug which caused the magnifying lens to display the wrong page in manga mode (thanks Christoph Wolk).
- Fixed a bug which could cause Comix to crash when trying to view a very small image scaled down so that it contained no pixels at all.
- Some minor fixes.

# Comix 2.6

- Comix now conforms to the thumbnail managing standard as proposed by freedesktop.org. Thumbnails for plain image files can be read and written to ~/.thumbnails where they are shared with other applications conforming to the same standard. Thumbnails for images in archives can also be stored, but due to limitations in the standard they are stored in ~/.comix for private use by Comix only.
- Improved handling of corrupt and missing files. Comix now simply displays a "file missing" image instead of terminating.
- Added a menu entry for the lens toggle action.
- Some minor fixes.

# Comix 2.5

- Added a mouse controlled "magnification lens" that can be used to zoom in on parts of the images. It will appear while holding the middle mouse button. Pressing 'z' can also toggle it on or off.
- Added the ability to set the size of the thumbnails.
- Improved the look of the bookmark handling features. Small thumbnails will now be displayed for the bookmarks.
- Fixed a bug which caused one of the two images in double page mode to remain displayed even after using the "Close" command.
- Fixed a bug which caused the "Use smart scaling in double page mode" preference to misbehave with rotated images.
- Fixed a bug which caused the convert dialog to not automatically fill in a new filename for files with non-UTF8 filenames.
- Some minor fixes.

# Comix 2.4.1

- Improved cache handling slightly.
- FIxed a bug which could cause Comix to crash when starting with the "Save window position and size for future sessions" option turned on.
- Fixed a bug which caused only one thumbnail to remain selected when clicking on the first of the two selected thumbnails in double page mode.
- Fixed a bug which caused Comix to always go to the first page when reloading thumbnails in double page mode due to switching the "Show page numbers on thumbnails" on or off.

# Comix 2.4

- Added full support for internationalization (i18n). Apart from English, Comix is now translated to Swedish, Simplified Chinese and Spanish.
- Added an option to let Comix automatically adjust the contrast of the images so that the darkest pixel is completely black and the lightest pixel is completely white.
- Added an option to space key "smart scrolling" feature as if in double page mode even when in single page mode.
- Added thin borders around the thumbnails so that they should be more easily distinguished.
- Added accelerators for more menu items.
- Fixed a bug which caused the wrong image to be displayed when viewing the third last and the second last pages in double page mode, exiting double page mode and flipping forward one page.
- Fixed a bug which caused Comix to display no warning when trying to create a file in a directory where it does not have permission to do so.

# Comix 2.3

- Comix now depends on the Python Imaging Library (http://www.pythonware.com/products/pil/) to handle some image manipulations.
- Added the ability to rotate and mirror images.
- Added an option to set the contrast of the images.
- Added an option to show the page numbers in the upper left corner of each thumbnail.
- Cleaned up the preferences dialog a bit.
- The arrow keys now flips pages in fit-to-screen mode.
- Added an option to go to the same directory as last time when opening the "Open" dialog, instead of always going to a preset directory.
- Fixed a bug which caused comments to not be displayed until after all thumbnails had been loaded when using the "Always view comments when opening a new file" option.
- Fixed a bug which caused comment files in a directory, had their extensions been added to the comment extensions list while the directory was loaded, to not be opened correctly until the directory had been reloaded.
- Fixed a bug which caused the scrollbars to not align themselves automatically when switching between viewing comments and viewing images.
- Fixed a bug which caused the "Fit width", "Fit height" and "Best fit" commands to scale incorrectly when viewing thumbnails.
- Fixed a bug which could cause the wrong image to be displayed if switching from one page to another and back again really quickly.
- Some minor fixes.

# Comix 2.2.1

- Fixed a bug which caused underscores in bookmark names to be shown as underlines for the next character.
- Fixed a bug which caused Comix to crash when trying to close the program while loading thumbnails for an archive/directory that was opened while loading thumbnails for the same archive/directory.
- Fixed a bug which caused some events (e.g. switching fullscreen on/off), invoked while loading thumbnails, to be delayed until all the thumbnails had been loaded if they were invoked more than once during this loading.
There are still some issues with events that in themself initiate the loading of thumbnails (e.g. open new file) being delayed if invoked multiple times during the loading. This should, however, not be a problem in most cases.
- Fixed a bug which caused some thumbnails to not be displayed in whole when using certain GTK themes.
- Fixed a bug which caused the selected thumbnails to not be updated properly when switching between single page and double page mode.
- Fixed a bug which caused the thumbnail scrollbar to not update it's length when resizing the main window.
- Made the automatic scrolling of the thumbnail pane more consequent in double page mode.

# Comix 2.2

- Added a thumbnail browser.
- Added a "smart scrolling" option for the space key.
- The number pad on the keyboard can now be used to align the image(s).
'1' takes you to the lower left corner, '2' takes you to the middle of the bottom, '3' takes you to the lower right corner and so on for all nine digits.
- Added an option to automatically open the last viewed page when Comix is started.
- The zoom in and zoom out commands now zoom straight on, preserving the alignment of the viewed image(s).
- Fixed a bug which caused images to be scaled slighty wrong during specific window size/image size combinations.
- Fixed a bug which caused the wrong image to be displayed when jumping two pages forward with the cache option turned on in single page mode.

# Comix 2.1

- Made the dialogs more GNOME HIG compliant.
- Added an option to let the scroll wheel scroll horizontally when at the top or bottom of the page.
- Added an option to let the scroll wheel flip pages when scrolling "off the page".
- Added an option to use smart scaling when in double page mode and fit-to-screen mode. The smart scaling feature makes the images scale independently so that no space is wasted. The largest of the images is scaled as before, but the smallest in now scaled up to fill any extra space.
- Added an option to set the toolbar to show either icons, text or both.
- The image can now be dragged around with the middle mouse button as well.
- If adding a bookmark for an archive/directory that is already bookmarked, Comix now updates the page number of that bookmark instead of adding a new one.
- Added tooltips for the preferences dialog.
- Removed the zoom entry in the preferences dialog.
- Made the cleanup of files in /tmp a bit more sturdy.
- Fixed a bug which caused the scrollbars to not align themselves automatically when opening a new archive/folder.
- Fixed a bug which caused changes to fullscreen, fit-to-screen mode etc.
that were made while the preferences dialog was open to be reverted when the dialog was closed.
- Fixed a bug which caused some images to appear twice if they were packed in an archive containing multiple subfolders.
- Fixed a bug which caused some strange behaviour when (un)hiding the menubar after a bookmark had been added/removed.
- Some minor fixes.

# Comix 2.0

- The text in the comments is now selectable.
- Some minor (mainly cosmetic) changes.

# Comix 2.0b

- Comix 2.0b has a major speed advantage over previous versions.
I rewrote some of the code, mainly the parts concerning the caching of images. Page flipping with the cache option turned off is now about twice as fast as before (not counting the time it takes to scale the image(s) since this is highly dependant on the image scaling quality being used). Forward page flipping with the cache option turned on now seems almost instantaneous (again not counting the possible delay to scale the image(s)). Backwards flipping with the cache option turned on is no longer suffering any speed penalty, it is just as fast as normal flipping without any cache would be. The only occasion when things will be slower with the cache option turned on is when doing irregular flipping, as from page 1 to page 7 to page 3 etc., and even then things will seem to be as fast as normal though some extra work is done "under the hood".
Using cache is strongly recommended from now on.
- Added a bookmarks manager that lets you add or remove single bookmarks.
- Added support for image/x-icon, image/x-xpixmap and image/x-xbitmap image formats.
- Changed the text entry field for the default path to a button which brings up a nice standard folder selection dialog.
- The "Flip position of pages in double page mode" option, now called "Manga mode", automatically aligns the scrollbars to the upper-right corner of the window when flipping to a new page.
- The "Hide menubar etc. in fullscreen" option now also affects the scrollbars.
- Fixed a bug which caused temporary files to be overwritten when viewing two archives in two different Comix sessions at the same time.
- Fixed a bug which caused the separators in the menus to disappear after a while.
- Fixed a bug that caused the wrong page to be displayed when flipping backwards one step in double page mode, switching to one page mode, switching back to double page mode again and then flipping forward one step, all with the cache option set.
- Lots of minor fixes.

# Comix 1.6

- The next page can now be flipped to by pressing the left mouse button on the main window. Images can still be moved around by clicking and dragging before you release the button again.
- The "Hide cursor" option now only affect fullscreen.
- Comix now sorts files by the standard set up by the LC_COLLATE environmental variable.
- Added a new dialog to display an error message if the convert utility is used in some way to alter a file which the user does not have appropriate permissions to.
- Fixed a bug with the wrong filename sometimes being shown in the properties dialog when viewing plain image files.
- Fixed a bug with strange things happening when opening the preferences window in windowed mode and closing it in fullscreen mode and vice versa.
- Fixed a bug with the "Hide menubar etc. in fullscreen" option not always working as expected.
- Some minor fixes.

# Comix 1.5

- Added support for forward/back buttons on mice that have them.
Thanks to Stephen Jones for this feature.
- New option to set which filename extensions should be treated as comment files.
- New option to automatically hide menubar etc. when entering fullscreen mode.
- Improved the look of the properties dialog.
- Fixed problems with parsing certain comment files.
- Some minor fixes.

# Comix 1.4

- Added support for embedded archive comments in the form of .txt or .nfo files.
- The convert utility now creates exact copies of the directory structure in the source archive/directory, including correct filenames.
- The zoom in and zoom out commands now zoom 15% relative to the current size instead of 20% relative to the original size.
- Changed default image scaling quality to "Tiles" from "Hyper".
- Some minor fixes.

# Comix 1.3.1

- Fixed a bug with old cached images sometimes being shown when a new archive/directory had been opened.

# Comix 1.3

- The viewed page(s) can now be dragged around by pressing the mouse button and moving the cursor.
- New option to cache the next page for faster forward page flipping.
Continuous backwards flipping will be slower with this option. Slightly more RAM will be used as well.
- Comix now handles manipulation of already loaded images (resizing, changing scaling technique, etc.) more efficiently due to less disk IO.
- Fixed a bug that caused saved options to not be loaded when the program is restarted.

# Comix 1.2

- Drag and drop support.
- Changed the `install.py` script slightly.
- Added new error messages for the statusbar when trying to open non-valid files etc.

# Comix 1.1.2

- Applied a workaround for a bug(?) in newer versions of PyGTK, which made the OK button in the file selection dialog return the wrong value, rendering it useless. Thanks to neota for this solution.

# Comix 1.1.1

- The "file" dependancy is no longer needed. All mime type checks are now done internally.
- Fixed an error in the .desktop file.
- The `install.py` script now uses "update-desktop-database" to update the menus properly.
- Some minor fixes.

# Comix 1.1

- Support for nestled archives, i.e. archives in archives.
- The `install.py` script now includes a "--installdir" option to let the user choose the install directory, e.g. /usr instead of /usr/local.
- Comix now includes a manpage.
- Some minor fixes.

# Comix 1.0.2

- Added support for filenames encoded with various international character encodings.
- Some minor fixes.

# Comix 1.0.1

- Fixed a bug with the background colour option not working as expected on certain systems.

# Comix 1.0

- Added an archive convert feature. Archives and directories can be converted to Zip, tar, tar.gz or tar.bz2.
- More changes toward a hopefully more user-friendly GUI.

# Comix 0.9

- A number of efforts has been made to make Comix more GNOME HIG compliant.
- Added optional menubar, toolbar and statusbar.
- Added an option to hide the mouse cursor.
- The space key now works in fit to screen mode as well.
- Fixed a bug with certain hotkeys not working before the right-click menu had been shown the first time.
- Fixed a bug with archive names sometimes being displayed incorrectly in the bookmarks menu.
- Some minor fixes.

# Comix 0.8

- Comix now handles zip, tar, tar.gz and tar.bz2 archives internally. The unzip and tar programs are no longer needed.
- New option to let you go to the next archive when flipping past the last page in the current archive, and vice versa for the first page.
- Fixed a bug with small images sometimes being stretched to fit the screen although the corresponding option was not set.
- Fixed a bug with exiting fullscreen mode with the escape key.
- Supported image formats are now "only" JPEG, PNG, TIFF, GIF and BMP.
There were problems with other files being reported as image files though they were not.
- Some minor fixes.

# Comix 0.7

- Added a new "bookmark" feature.
- Now reads any image format supported by gtk.gdk.Pixbuf (that means most formats).
- Fixed a bug with capital letters not working as hotkeys.
- Some minor fixes.

# Comix 0.6

- Added a new option to hide the scrollbars even when not in fit to screen mode.
- Pressing space now scrolls the page to show the next part of it, if pressed at the bottom of the page it flips to the next page.
- Dialogs should now look better and use buttons with stock icons.
- Scrolling could be a bit faulty due to different dimensions of the scrollbars in different themes. That problem is now fixed.
- `Fit width', `Fit height' and `Fit to screen' commands should now be exact.

# Comix 0.5.2

- The makefile in 0.5.1 could in some cases change the permissions of the folders Comix were installed in to 0755. To solve this vulnerability Comix 0.5.2 uses a python script `install.py` to install the program instead.

Usage of the 0.5.1 makefile is not recommended!

# Comix 0.5.1

- Fixed a problem with the makefile. Destination directories will now be created if they do not already exist.

# Comix 0.5

- Fixed a bug with the background colour option not working.
- Added a colour picking dialog instead of the old entry box for the background colour.
- Added a new more user-friendly file chooser dialog.
- Added `Fit width', `Fit height' and `Fit to screen' commands to the right-click menu.
- Added new option to save zooming values to future sessions.
- The right-click menu and the preferences window now looks better and should hopefully be more user friendly.
- Changed some hotkeys and their effect.
- PyGTK requirement is now 2.6+.

# Comix 0.4

- Comix now supports image zooming and window scrolling as well as the old fit-to-screen-mode.
- Comix now includes a makefile, a .desktop file and an icon for an easy installation and desktop integration.

# Comix 0.3

- New option to save window position and size to future sessions.
- New option to set a default path to open when selecting a new file with the `Open file' command.
- Comix now supports page scrolling with the mouse wheel.
- Fixed a bug with trying to view `File info' when viewing the last page in double page mode.
- Fixed a bug with the number of pages always reported as zero in the go-to-page-window.
- Some minor fixes.

# Comix 0.2.1

- Fixed a bug with opening archives with 3+ files with the same name.

# Comix 0.2

- Now uses the shutil module to move and delete files instead of calling the `rm` and `mv` programs.
- Now uses gtk.gdk.pixbuf_get_file_info() to check image file types and the `file' program to check filetypes for ZIP/RAR archives.
Filename extensions should no longer matter for Comix.
- Now supports tar, tar.gz and tar.bz2 archives.
- New menu option `File info' brings up a window and displays various information about the file being viewed.
- New option to flip the pages viewed in double page mode.
- New option to reverse the reading order (start with the last page).
- New option to set the saturation of the images displayed.
- Some minor fixes.
- New dependencies are `file` and `tar` (should be installed on most systems as default).
