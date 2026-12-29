# my-folio in Home Assistant

This copy is separate from one on a Pi or laptop. Nothing syncs between them.

## Install

1. In Home Assistant, open **Settings**, then **Apps**, then **Install app**.
2. In the ⋮ menu, choose **Repositories** and add `https://github.com/amiablealex/my-folio`.
3. Find **my-folio** in the list and choose **Install**. The first build takes a few minutes.

Then follow [the app's own page](../addon/DOCS.md), which Home Assistant also shows.

## Move your data here

In the old copy, download a backup under **Settings**. In this one, choose
**Restore from a backup** on the first screen, and give it that file and the password
it had.

## Make a new version available

Set the same number in `my_folio/version.py` and `addon/config.yaml`, push, then
push its tag. Home Assistant downloads the code by that tag, so the update can't be
installed until the tag is on GitHub.
