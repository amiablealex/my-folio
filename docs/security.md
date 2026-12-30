# How the data is protected

## What protects it

| Risk | Protection |
| --- | --- |
| Someone takes the Pi, its SD card or a backup | Each person's database is encrypted with SQLCipher. Its key is random, and stored only in locked form: once under the password, once under the recovery code (scrypt, 64 MB per guess, then AES-256-GCM). |
| Someone else on the home network | The port listens on the Pi only. Visitors come through Tailscale Serve, over HTTPS, from devices on your tailnet. |
| Someone in the house with their own login | Separate databases with separate keys. There is no admin who can open or reset another person's data. |
| Guessing the password | Five tries, then a wait of 30 seconds that doubles up to 15 minutes. At least 12 characters. |
| An unlocked phone or laptop | Locks after 15 idle minutes (5 to 60), and after 12 hours regardless. Amounts can be hidden. |
| A malicious web page open in the same browser | Forms carry a one-off token, cookies are SameSite=Strict, and the page allows no outside or inline scripts. |
| A flaw in the app being used to reach the rest of the Pi | The container runs as an ordinary user with a read-only filesystem and no extra privileges. |
| A failed update or a mistake | A checked backup before every update and every restore. |

On a Pi, the app makes no outgoing connections.

## Shared bills

- They are in an encrypted file of their own, with its own random key. Each of the
  two people keeps a copy of that key inside their own encrypted database, so
  neither needs the other's password and neither can open anything else.
- The invite code carries the key in locked form. It works once, for 24 hours, and
  is held in memory only.
- **Stop sharing** locks the file with a new key. The other person's copy of the key
  can't open it again. A backup they made earlier still opens,
  showing the bills as they were then.
- Don't put passwords or bank details in the notes: both of you can read them.

## On Windows

- The server answers only the my-folio window. Other programs, web pages and other
  people signed in to the laptop are turned away, and nothing on the Wi-Fi can
  reach it. It stops when the window closes.
- Data and backups are in `%LOCALAPPDATA%\my-folio`, which OneDrive doesn't sync.
- The window keeps nothing on the disk, and is set to go nowhere but my-folio.
- **One outgoing connection:** when it opens, it asks GitHub for the latest version.
  Nothing about you is sent, though GitHub sees your internet address, as any site
  does. Turn it off in Settings, under Updates.
- An update is installed only if it matches the checksum GitHub lists for it. That
  protects the download, not the GitHub account: whoever controls the repository
  controls the updates. Keep two-step sign-in on for that account.
- The installer isn't signed, so Windows warns about it the first time.
- Turn on **Device encryption** in Windows, under Privacy & security.

## In Home Assistant

- Being signed in to Home Assistant doesn't open my-folio. It has its own password.
- It answers Home Assistant only, and offers no port to the network.
- If Home Assistant is opened over plain `http://`, what you type can be read by others
  on the network. my-folio warns you on its sign-in page.
- Any other app or person with full control of Home Assistant could read your data
  while you are signed in.

## Where that stops

- **While you are signed in**, your key is in the memory of the Pi or laptop. Anyone
  with full control of it at that moment could read it. Keep the Pi updated and SSH on keys.
- **Lose both the password and the recovery code** and the data is gone. That is
  the price of nobody else being able to open it.
- **Old backups open with old passwords.** After a leaked password, change it and
  delete the backups made before.
- **Names of logins** and file dates are not encrypted. Nothing else is readable.
- **A device with malware** can see whatever you can see on it.

## Worth doing on the Pi

- Turn on two-step sign-in for the account you use with Tailscale.
- In Tailscale's access controls, consider letting only your own devices reach
  the Pi on port 443. Leave Pi-hole's DNS (port 53) as it is.
- Remove old devices from the tailnet.
