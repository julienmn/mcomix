#!/usr/bin/env python3
"""Print a release's ChangeLog.md section as its GitHub release notes.

    python3 tools/release_notes.py ChangeLog.md 26.12

The section is the text under "# MComix <version>", up to the next
release's heading; nothing is printed when there is none.  Three
changes make a long section easier to read on GitHub:

- the "## Release date" line goes, since GitHub shows the date;
- a line on top counts the entries of each section;
- the sections readers can pass over, the speed-ups, the Windows
  changes and the fixes (FOLDED), are folded into <details>, with their
  count in the line that opens them.  What is new and what has changed
  stays open.

ChangeLog.md itself stays as it is written.  The release workflow and
release-notes.yml both publish what this prints.
"""

import re
import sys

FOLDED = ('Faster', 'Windows', 'Fixes')


def section(changelog: str, version: str) -> str:
    """The text under "# MComix <version>", or '' if there is none."""
    found = re.search(rf'^# MComix {re.escape(version)}\n(.*?)(?=^# MComix |\Z)',
                      changelog, re.M | re.S)
    return found.group(1) if found else ''


def notes(changelog: str, version: str) -> str:
    """The release notes of that version, or '' if it has no section."""
    text = section(changelog, version)
    if not text.strip():
        return ''
    head, *parts = re.split(r'^### (.+)\n', text, flags=re.M)
    lines = [line for line in head.strip().splitlines()
             if not line.startswith('## Release date')]
    counts = []
    for title, body in zip(parts[::2], parts[1::2]):
        body = body.strip()
        entries = sum(line.startswith('- ') for line in body.splitlines())
        counts.append(f'{title} {entries}')
        if title in FOLDED:
            lines += ['<details>',
                      f'<summary><strong>{title}</strong> ({entries})</summary>',
                      '', body, '', '</details>', '']
        else:
            lines += [f'### {title}', '', body, '']
    if counts:
        lines = [' · '.join(counts), ''] + lines
    return '\n'.join(lines).strip() + '\n'


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        return 2
    with open(argv[1], encoding='utf-8') as changelog:
        text = notes(changelog.read(), argv[2])
    # As UTF-8 with bare newlines whatever the console's encoding, which
    # on Windows is the locale's (cp1252 writes "·" as one byte).
    sys.stdout.buffer.write(text.encode('utf-8'))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
