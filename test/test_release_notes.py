"""tools/release_notes.py: a ChangeLog.md section as GitHub release notes."""

import os
import subprocess
import sys

from test import MComixTest
from tools import release_notes

CHANGELOG = '''\
# MComix 2.0
## Release date: 2026-12-01

### New

- A new thing.
- Another.

### Faster

- Opens sooner.

### Fixes

- A fault of 1.0.
- Another fault.
- A third.

# MComix 1.0
## Release date: 2026-11-01

- Only fixes.
'''


class ReleaseNotesTest(MComixTest):

    def test_what_is_new_stays_open_and_the_rest_is_folded(self) -> None:
        self.assertEqual(release_notes.notes(CHANGELOG, '2.0'), '''\
New 2 · Faster 1 · Fixes 3

### New

- A new thing.
- Another.

<details>
<summary><strong>Faster</strong> (1)</summary>

- Opens sooner.

</details>

<details>
<summary><strong>Fixes</strong> (3)</summary>

- A fault of 1.0.
- Another fault.
- A third.

</details>
''')

    def test_a_section_without_headings_is_left_as_it_is(self) -> None:
        self.assertEqual(release_notes.notes(CHANGELOG, '1.0'),
                         '- Only fixes.\n')

    def test_a_version_without_a_section_has_no_notes(self) -> None:
        self.assertEqual(release_notes.notes(CHANGELOG, '3.0'), '')
        # Not a prefix of another version's heading either.
        self.assertEqual(release_notes.notes(CHANGELOG, '2'), '')

    def test_every_released_section_keeps_all_its_entries(self) -> None:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        script = os.path.join(root, 'tools', 'release_notes.py')
        changelog = os.path.join(root, 'ChangeLog.md')
        with open(changelog, encoding='utf-8') as text:
            written = text.read()
        for version in ('26.09', '26.12'):
            # Under Windows' console encoding too, the notes come out
            # as UTF-8.
            printed = subprocess.run(
                [sys.executable, script, changelog, version],
                capture_output=True, check=True, encoding='utf-8',
                env={**os.environ, 'PYTHONIOENCODING': 'cp1252'}).stdout
            entries = [line for line in
                       release_notes.section(written, version).splitlines()
                       if line.startswith('- ')]
            self.assertTrue(entries, version)
            self.assertEqual(
                [line for line in printed.splitlines()
                 if line.startswith('- ')], entries, version)
            self.assertEqual(printed.count('<details>'),
                             printed.count('</details>'), version)
