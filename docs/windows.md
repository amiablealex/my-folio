# my-folio on Windows 11

## Installing

1. Open <https://github.com/amiablealex/my-folio/releases/latest> and download
   **my-folio-setup.exe**.
2. Open it. If Windows says it protected your PC, choose **More info**, then **Run
   anyway**. It says this because the installer isn't signed.
3. Make your login. **Write the password and the recovery code on paper, or save
   them in a password manager.** Nobody can reset them for you.

If Windows blocks it with no way past, **Smart App Control** is on. See Windows
Security, App & browser control.

## Using it

Open **my-folio** from the Start menu. Close the window when you're done: that backs
up, locks your data and stops the program.

When there's a new version, choose **Update**. It downloads, closes, and opens again
by itself. You can turn off looking for updates in Settings.

## Keeping your data safe

- Your data is only on this laptop. If the laptop is lost or breaks, so is your data,
  unless you have a copy. Now and then, use **Settings, Backups, Download** and save
  the file to a USB stick.
- Turn on **Device encryption** in Windows Settings, under Privacy & security.

To move to another laptop: install my-folio there, choose **Restore from a backup**,
and use the password you had when the backup was made.

Uninstalling leaves your data and backups in `%LOCALAPPDATA%\my-folio`.

## Making a release

1. Change `my_folio/version.py` and `CHANGELOG.md`, commit and push.
2. Tag it. The tag must match `version.py`:

   ```sh
   git tag v0.7.0
   git push origin v0.7.0
   ```

3. GitHub tests it on Windows, builds the installer and makes a **pre-release**, which
   takes a few minutes. Progress is under **Actions**.
4. Install that and try it.
5. On the release's page, choose **Edit**, untick **Set as a pre-release**, tick **Set
   as the latest release**, and save. Only now is it offered to people as an update.

To build it by hand on Windows, follow the steps in `.github/workflows/windows.yml`.
