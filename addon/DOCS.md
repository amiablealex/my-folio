# my-folio

1. Choose **Start**, then turn on **Show in sidebar**.
2. Open **my-folio** in the sidebar and make a login.

It has its own password. Being signed in to Home Assistant isn't enough to open it,
and nobody can reset it for you, so keep the password and recovery code on paper
or in a password manager.

## Try it with made-up figures

Under **Configuration**, turn on **demo**, save and restart. The demo is kept in
memory and forgotten when the app stops. Your own data isn't touched. Turn it off
again to go back to it.

## Use HTTPS

If you open Home Assistant at an address starting with `http://`, others on your
network could read what you type. my-folio warns you when that is so. Tailscale or
Nabu Casa both give Home Assistant an `https://` address.

## Backups

- Home Assistant's own backups include my-folio, still encrypted. The app stops for
  a moment while each is made, which signs you out.
- You can also download a backup in my-folio, under **Settings**.
- **Uninstalling the app deletes its data.** Download a backup first.
