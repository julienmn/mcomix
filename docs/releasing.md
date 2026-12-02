# Releasing

Versions are year and month: `26.10` for October 2026. A second release that month is `26.10.1`.

## Steps

1. Give the release its section in `ChangeLog.md`: a `# MComix <version>` heading, a `## Release date:` line below it. Each entry on one line, however long: the release notes keep every line break.
2. Set `VERSION` in `mcomix/constants.py`, and the version and month in the first line of the man page, `share/man/man1/mcomix.1.gz` (unpack, edit, pack with `gzip -9n`).
3. Regenerate the translation files, as in [Development](development.md#translations). The template's header carries the version.
4. Add the release to `share/metainfo/mcomix.metainfo.xml`, with its release page as `<url type="details">`, which software centres link to for what changed.
5. Commit as "MComix 26.10", tag the commit, push both:

```bash
git tag -a 26.10 -m "Version 26.10"
git push origin main 26.10
```

The tag starts the release workflow. The rest is automatic.

## The release workflow

`.github/workflows/release.yml`, on a version tag:

1. Checks that the tag is `VERSION` in `mcomix/constants.py`.
2. Builds the source archive on Linux, the Windows zip and MSI installer in MSYS2, and the [Flatpak](#flatpak) bundle for x86_64 and aarch64, each on a runner of its architecture.
3. Starts the built `MComix.exe` on a PDF and on a missing book; any error fails the run.
   Installs the MSI over the newest published release's, which it has to replace, starts the installed MComix on the PDF, and uninstalls it.
4. Publishes the GitHub release: the five files, `sbom-win64-<version>.spdx.json`, a `SHA256SUMS` file, and the release's `ChangeLog.md` section as its notes.
   A Flatpak that failed to build is left out with a warning; the release goes out without it.
5. Attests each file's build provenance: `gh attestation verify <file> --repo twwn/mcomix` proves it was built there, from the tag.
   Both attestations go out with the release too, as `mcomix-<version>.sigstore.json` and `sbom-win64-<version>.sigstore.json`: `gh attestation verify <file> --repo twwn/mcomix --bundle mcomix-<version>.sigstore.json` checks a file against the bundle.
   The SPDX file lists what the Windows packages carry - the MSYS2 packages whose files are in the bundle, UnRAR.dll and 7-Zip, with versions and licences - and is attested as their SBOM (`--predicate-type https://spdx.dev/Document/v2.3`).
6. Runs `.github/workflows/publish.yml`: the [packages](#packages).
7. Uploads the sdist and wheel to [PyPI](#pypi), once it is set up.

- To release a tag again, after moving it: push it again (`git push -f origin 26.10`), or run the workflow from the Actions tab, from the tag ("Use workflow from", Tags).
  A draft release is replaced. A published one is not: delete it by hand first, keeping the tag.
- A changed section in `ChangeLog.md` changes the published notes too: `.github/workflows/release-notes.yml` runs on every push to `main` that changes the file, and replaces each release's notes that no longer match its section.
  `tools/release_notes.py` prints a section as the notes: without the release date, with a line counting each section's entries, and with Faster, Windows and Fixes folded away.
- The build takes everything at its newest: MSYS2's packages, 7-Zip's newest release, the newest non-beta UnRAR.dll from RARLAB's site. The run's summary lists versions and sizes.
- Without a tag it makes a test build: every Monday, for a push to `main` or a pull request that changes the build, and by hand from a branch.
  Its files stay with the run for two weeks. A failed Monday build means something the build takes has changed.

## Packages

`publish.yml` runs after the release workflow, for a release published by hand, and by hand, given the tag.
Each package has a [GitHub environment](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments) of its own, which holds its secret.
Only that package's job can read it. Without the secret the job is skipped with a notice.

Environment | Secret | For
------------|--------|----
`chocolatey` | `CHOCOLATEY_API_KEY` | An API key of the Chocolatey account `win32/mcomix.nuspec` names as its owner.
`winget` | `WINGET_TOKEN` | A classic token with the `public_repo` scope, of the account whose fork of [microsoft/winget-pkgs](https://github.com/microsoft/winget-pkgs) opens the pull request.

### Setting up the environments

Once, in the repository's Settings, Environments, for each of the two:

1. New environment, named as in the table.
2. Deployment branches and tags: Selected branches and tags. Add the tag rule `[0-9][0-9].[0-9][0-9]*`, and nothing else.
   A run by hand then has to start from the tag ("Use workflow from", Tags).
3. Optional: Required reviewers, yourself. Each run then waits for your approval before it can read the secret.
4. Environment secrets: add the secret.

Never add these secrets as repository secrets: every workflow could read them.

### Chocolatey

1. Sign in at [community.chocolatey.org](https://community.chocolatey.org/account/Register), as the owner the nuspec names.
2. Account: copy the API key. It can push every package of the account: keep it in the environment only.
3. A new key, after a leak or a change of hands: Account, Regenerate. Then replace the secret.

The job pushes `mcomix-gtk`. Packages are moderated, so the version appears some time later. (`mcomix` there is the original MComix 3.)

### winget

1. Make a separate GitHub account for the bot, with two-factor authentication. A classic token reaches every public repository its account can write to: this account can write to its fork alone.
2. Fork [microsoft/winget-pkgs](https://github.com/microsoft/winget-pkgs) to it.
3. Under that account: Settings, Developer settings, Tokens (classic). Scope `public_repo` only, with an expiry date. Fine-grained tokens cannot open a pull request on another owner's repository.
4. Store it as `WINGET_TOKEN` in the `winget` environment. Set the repository variable `WINGET_FORK_USER` to the bot's name.
5. Submit the first version by hand: winget only updates a package it has. Use `komac new` or `wingetcreate new`, under the identifier in the repository variable `WINGET_IDENTIFIER` (`twwn.MComix` where it is not set). `MComix.MComix` is the original MComix 3.

The job then opens a pull request with each new version. Renew the token before it expires.

### PyPI

The release workflow's `pypi` job uploads `mcomix-<version>.tar.gz` and the wheel with [trusted publishing](https://docs.pypi.org/trusted-publishers/): PyPI accepts the job's short-lived OpenID Connect token, and no secret is stored anywhere.
It runs only where the repository variable `PYPI_PUBLISH` is `true`.

1. Register at [pypi.org](https://pypi.org/account/register/), with two-factor authentication.
2. Your account, Publishing, Add a new pending publisher, GitHub: project `mcomix`, owner `twwn`, repository `mcomix`, workflow `release.yml`, environment `pypi`.
3. In the repository's Settings, Environments: create `pypi`, set up as [the others](#setting-up-the-environments), without a secret.
4. Set the repository variable `PYPI_PUBLISH` to `true`.

The first upload creates the project.
- Every build, a test build too, checks both files with `twine check --strict`, and that the wheel carries every file Git has under `mcomix/`.
- PyPI never takes a file twice. A release made again from a moved tag fails at this job; PyPI keeps the first files.
- PyPI spells the version as Python's packaging does: 26.09 becomes 26.9.

### Flatpak

The release workflow builds the Flatpak, `io.github.twwn.mcomix`, from `flatpak/io.github.twwn.mcomix.yml`, and attaches `mcomix-<version>.flatpak` and `mcomix-<version>-aarch64.flatpak` to the release.
The run's summary has what Flathub's linter, `flatpak-builder-lint`, says of the manifest and the build; it never fails the build.

- Flathub lists an app once its submission is accepted: [Flathub's guide](https://docs.flathub.org/docs/for-app-authors/submission) has the steps, [its requirements](https://docs.flathub.org/docs/for-app-authors/requirements) the rules the manifest must meet.
- After that, no secret is needed. Flathub's own checker reads the `x-checker-data` of the manifest's MComix source every two hours, and opens the pull request for a new tag on [flathub/io.github.twwn.mcomix](https://github.com/flathub/io.github.twwn.mcomix). Merging it publishes the update.
- The name stays MComix; only the id tells it from Flathub's `net.sourceforge.mcomix`, the original MComix 3.
- `.github/workflows/flatpak-updates.yml` runs that checker over the other modules every Monday: 7-Zip, unrar, DjVuLibre, jxrlib, Pillow, chardet, pybind11 and PyMuPDF.
  A newer release goes to the branch `flatpak-updates`, one commit on `main`, and from there to a pull request. The run's summary lists it; the run never fails for it.
  It needs the environment `flatpak-updates`, created as [above](#setting-up-the-environments), with the branch `main` in place of the tag rule.
  Without a secret there, the workflow's own token pushes the branch and starts the release workflow's test build on it.
  That token opens the pull request only once Settings, Actions, General allows GitHub Actions to create pull requests. Until then a notice links the branch, to open the pull request by hand.
  With the secret `FLATPAK_UPDATES_TOKEN`, a fine-grained token for this repository alone with Contents and Pull requests, read and write, the pull request is that token's, and its checks run as on any other.
  An unrar beta, which RARLAB's page links as often as not, is left out until its release is there.
  The checker rewrites the whole manifest in its own style; `flatpak/keep_manifest_format.py` keeps only its new values.

## Building by hand

The same steps, without GitHub Actions.

### Source archive

On Linux, [set up for development](development.md#set-up), then:

```bash
python3 tools/source_archive.py
```

This writes `dist/mcomix-<version>.tar.xz`: the sdist, compressed with xz, named with the version as the tag spells it. Not on Windows: files in the archive would get executable permission bits.

### Windows packages

Build in [MSYS2](https://www.msys2.org/)'s UCRT64 environment, the one MSYS2 builds PyMuPDF for (with CLANG64). The packages, updated with `pacman -Syuu` before each release:

- `mingw-w64-ucrt-x86_64-gtk4`
- `mingw-w64-ucrt-x86_64-adwaita-icon-theme`
- `mingw-w64-ucrt-x86_64-jxrlib`
- `mingw-w64-ucrt-x86_64-libadwaita`
- `mingw-w64-ucrt-x86_64-libjxl`
- `mingw-w64-ucrt-x86_64-python`
- `mingw-w64-ucrt-x86_64-python-gobject`
- `mingw-w64-ucrt-x86_64-python-pefile`
- `mingw-w64-ucrt-x86_64-python-pillow`
- `mingw-w64-ucrt-x86_64-python-pip`
- `mingw-w64-ucrt-x86_64-python-pymupdf`
- `mingw-w64-ucrt-x86_64-pyinstaller`

`win32/build_pyinstaller.py` and `.github/workflows/release.yml` name the same list; `test/test_wiki.py` checks that all three agree.

The build copies these archive programs from `../mcomix-other`, beside the checkout. A folder that is not there is left out.

Folder | Files | From
-------|-------|-----
`7z` | `7z.exe`, `7z.dll`, `License.txt` | [7-Zip](https://www.7-zip.org/download.html)
`unrar` | `UnRAR64.dll`, `license.txt` | [RARLAB](https://www.rarlab.com/rar_add.htm)

`win32/fetch_7zip.ps1 -Destination ../mcomix-other/7z` fetches the newest 7-Zip release from [its GitHub releases](https://github.com/ip7z/7zip/releases), as the release workflow does, checks it against the SHA-256 GitHub gives, and prints its version.

`win32/fetch_unrar.ps1 -Destination ../mcomix-other/unrar` fetches the newest UnRAR.dll that is not a beta, as the release workflow does, and prints its version.

`JxrDecApp.exe`, which shows the pictures a KFX book keeps in JPEG XR, comes from MSYS2's jxrlib with its two DLLs, and goes beside `MComix.exe`; its licence is `win32/jxrlib-license.txt`, since the package carries none.

`jpegtran.exe`, which turns a JPEG page's file without loss, comes from MSYS2's libjpeg-turbo with `libjpeg-8.dll`, and goes beside `MComix.exe` too: a program MComix starts does not find the copy in `_internal`.

There is no `mutool`: PyMuPDF carries its own MuPDF, and a second one would add 47 MB.

In a UCRT64 shell in the checkout, build `dist/MComix`, `dist/mcomix-win64-<version>.zip` and its SBOM, `dist/sbom-win64-<version>.spdx.json`:

```bash
python win32/build_pyinstaller.py
```

Check that every DLL a file of the bundle imports, the image loaders' included, is in the bundle or is one of Windows' own; it names each one that is not:

```bash
python win32/check_imports.py dist/MComix
```

Then, with the [WiX Toolset](https://wixtoolset.org/docs/wix3/) version 3 on the `PATH`, build `dist/mcomix-win64-<version>.msi`:

```bash
python win32/build_msi.py
```

It also writes the installer's SHA-256 to `win32/tools/checksum.sha256` and the version to `win32/tools/release.txt`, for the Chocolatey package.

### Flatpak bundle

With [flatpak-builder](https://docs.flatpak.org/en/latest/flatpak-builder.html) and Flathub set up for the user:

```bash
flatpak-builder --user --install-deps-from=flathub --force-clean --repo=repo build-dir flatpak/io.github.twwn.mcomix.yml
flatpak build-bundle repo dist/mcomix-<version>.flatpak io.github.twwn.mcomix --runtime-repo=https://flathub.org/repo/flathub.flatpakrepo
```

### GitHub release

Draft a release from the tag, named `MComix <version>`, with the release's section of `ChangeLog.md` as its notes.
Attach `mcomix-<version>.tar.xz`, `mcomix-win64-<version>.zip`, `mcomix-win64-<version>.msi`, `mcomix-<version>.flatpak` and, built on a 64-bit ARM machine, `mcomix-<version>-aarch64.flatpak`.
The Chocolatey package downloads the MSI from exactly that release, under exactly that name.

### Chocolatey package

The package does not carry MComix: it downloads the MSI installer from the GitHub release and checks it against `win32/tools/checksum.sha256`.

- Publish the release first.
- Pack the checksum and release files the build of that same installer wrote. They are not kept in Git, since they describe one build.
- `release.txt` exists because Chocolatey reads a version as a number, and turns 26.09 into 26.9.0.

With the [Chocolatey CLI](https://chocolatey.org/install), in the checkout:

```bash
choco pack win32/mcomix.nuspec --version <version> --out dist
choco push dist/mcomix-gtk.<version>.nupkg --source https://push.chocolatey.org/
```

- `choco pack` may add a third number, as `mcomix-gtk.26.10.0.nupkg`: push the file it names.
- Pushing needs the owner's API key, set once with `choco apikey`.

## After a release

Close the release's milestone and open one for the next, so an issue can say which version a bug occurs in, or was fixed in.
