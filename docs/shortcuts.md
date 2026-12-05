# Keyboard and mouse

- Menu items show their keys. The tables list every default binding, also of functions without a menu item.
- Every key can be changed: see the last section.
- `KeyPad` is the numeric keypad: `KeyPadHome` is its Home key.
- `BackMouse` and `ForwardMouse` are the mouse's thumb buttons.
- `BackKey` and `ForwardKey` are the Back and Forward keys some keyboards have.
- Two fingers spread apart or pinched together on a touchpad or a touch screen zoom in or out.

## Opening files and moving from page to page

Function | Binding
---------|--------
Open file | CTRL+O
Open library | CTRL+L
Search the library's covers, shown while no book is open | CTRL+F
Close file | CTRL+W
Next page | PageDown, KeyPadPageDown, LeftMouse
Previous page | PageUp, KeyPadPageUp, Backspace, BackMouse, ALT+RightMouse
Page to the right | ALT+Right, ALT+KeyPadRight
Page to the left | ALT+Left, ALT+KeyPadLeft
Forward ten pages | SHIFT+PageDown, SHIFT+KeyPadPageDown, SHIFT+LeftMouse
Back ten pages | SHIFT+PageUp, SHIFT+KeyPadPageUp, SHIFT+Backspace, SHIFT+RightMouse
Ten pages to the right | SHIFT+ALT+Right, SHIFT+ALT+KeyPadRight
Ten pages to the left | SHIFT+ALT+Left, SHIFT+ALT+KeyPadLeft
Forward only one page (in double page mode) | CTRL+PageDown, CTRL+KeyPadPageDown
Go back only one page (in double page mode) | CTRL+PageUp, CTRL+KeyPadPageUp, CTRL+Backspace
One page to the right (in double page mode) | CTRL+Right, CTRL+KeyPadRight
One page to the left (in double page mode) | CTRL+Left, CTRL+KeyPadLeft
First page | Home, KeyPadHome
Last page | End, KeyPadEnd
Go to page | G
Back to the page a jump left | CTRL+[, BackKey
Forward again to the page Back left | CTRL+], ForwardKey
Next book | CTRL+SHIFT+N
Previous book | CTRL+SHIFT+P
Books in library order | CTRL+SHIFT+L
Next folder | CTRL+N
Previous folder | CTRL+P

In manga mode the page to the right is the previous one, the page to the left the next. PageDown and PageUp always go forward and back.

A plain LeftMouse turns no page where "Flip pages with a left click" is off, under Navigation in the preferences. A double LeftMouse then enters or leaves fullscreen.

## Reading and scrolling

Function | Binding
---------|--------
Scroll down | Down, KeyPadDown
Scroll up | Up, KeyPadUp
Scroll left | Left, KeyPadLeft, MouseWheelLeft
Scroll right | Right, KeyPadRight, MouseWheelRight
Scroll by dragging the page | LeftMouse
Smart scroll down | Space, MouseWheelDown
Smart scroll up | SHIFT+Space, MouseWheelUp
Inverse direction of smart scrolling | X
Align the page to a corner, an edge or the centre | KeyPad1 to KeyPad9, as the keys lie
Show magnifying lens | L, MiddleMouse
Show OSD panel | TAB, ForwardMouse

- The wheel scrolls smartly only with "Use smart scrolling" on; otherwise by a fixed number of pixels.
- Two pages side by side that scroll down only: smart scrolling reads the first to its bottom, then the second from its top. The wheel waits there as it does before a page turn. A wide page shown alone in double page mode is read the same way.
- Tilted, or swiped sideways on a touchpad, it scrolls across a wide page and turns it at the side, like the arrow keys.

## The view

Function | Binding
---------|--------
Toggle fullscreen mode | F, F11
Leave fullscreen mode | Escape
Toggle double page mode | D
Toggle manga mode | M
Toggle continuous mode | V
Toggle slideshow mode | CTRL+S
Pause or resume an animated page | P
Play an animated page faster | ]
Play an animated page slower | [
Best fit mode | B
Fit width mode | W
Fit height mode | H
Fit size mode | S
Manual zoom mode | A
Stretch small images | Y
Crop borders | O
Zoom in | Plus, KeyPadAdd, Equal, CTRL+Plus, CTRL+Equal, CTRL+KeyPadAdd, CTRL+MouseWheelUp
Zoom out | Minus, KeyPadSubtract, CTRL+Minus, CTRL+KeyPadSubtract, CTRL+MouseWheelDown
Reset zoom | CTRL+0, KeyPad0, CTRL+KeyPad0
Rotate 90 degrees clockwise | R
Rotate 90 degrees anticlockwise | SHIFT+R
Keep transformation between pages | K
Invert image colours | CTRL+I
Show/hide menubar | CTRL+M
Show/hide thumbnails | F9
Hide/show all UI elements | I

To quit with Escape, give it to Quit in the editor below. While pages are picked out, Escape first puts them all back, whatever it is bound to.

## Other functions

Function | Binding
---------|--------
Preferences | F12
Manual | F1
Keyboard shortcuts | CTRL+?
Archive comments | C
Properties | ALT+Return, ALT+KeyPadEnter
Enhance image | E
Save currently opened image | CTRL+SHIFT+S
Reload currently opened directory or archive | CTRL+SHIFT+R, F5
Pick a page out, or put it back | CTRL+LeftMouse
Mark a page to swap, or swap it with the marked one | CTRL+SHIFT+LeftMouse
Swap two pages side by side | CTRL+SHIFT+LeftMouse dragged onto the other page
Delete the page or the file | Delete, KeyPadDelete
Delete the file permanently | SHIFT+Delete, SHIFT+KeyPadDelete
Rename page | F2
Rename archive | SHIFT+F2
Edit archive | CTRL+E
Undo | CTRL+Z
Redo | CTRL+Y, CTRL+SHIFT+Z
Copy the page, or both pages in double page mode | CTRL+C
Add bookmark | CTRL+D
Edit bookmarks | CTRL+B
Open the page's menu | RightMouse, Menu, SHIFT+F10
Minimize window | N
Quit program | CTRL+Q
Save and quit | CTRL+SHIFT+Q
Execute first, second, ... external command (see [External commands](external-commands.md)) | 1 to 9

- Delete removes the pages picked out with CTRL+LeftMouse; with none picked out, it asks before moving the file to the trash.
- SHIFT+Delete, or "File → Delete permanently", asks before deleting the file permanently, without the trash; pages picked out are removed as Delete removes them.
- Where the trash would refuse the file, Delete asks to delete it permanently instead. GLib keeps no trash on a folder bind-mounted from another partition, or on a tmpfs such as /tmp. In the Flatpak the desktop moves the file to the trash, so a refusal shows only once Delete has tried, with the same offer.
- No key until given one: Rotate 180°, Flip horizontally, Flip vertically, Never autorotate, the two rotations under "Autorotate by width" and the two under "Autorotate by height", Toolbar, Statusbar, Scrollbars, Title page alone, Open containing folder, Make pages smaller without loss, Shrink oversized pages, Repack as ZIP, Random page, Random archive in the folder and Shuffle books.

## Changing keys

- The preferences' Shortcuts tab lists every function by group, with a column per key.
- Click a key and press the new combination. Backspace or Delete clears it; Escape keeps it. With SHIFT, CTRL or ALT, these keys are bound like any other.
- A combination belongs to one function only: giving it to one takes it off any other.
- The bindings live as JSON in `keybindings.conf`, in MComix' [settings folder](troubleshooting.md#settings-and-data). MComix rewrites it on every change and on quitting, so edit it by hand only while MComix is closed.
- A file MComix cannot read is renamed `keybindings.conf.broken`, and the default keys are used.
