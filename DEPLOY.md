# Installing on a Raspberry Pi

You need 64-bit Raspberry Pi OS, Docker with Compose, and Tailscale signed in on
the Pi and on each phone or laptop that will use the app.

## 1. Make the data folders

Both live outside this repository, so real data can't be committed by accident.

```sh
mkdir -p ~/my-folio-data ~/my-folio-backups
chmod 700 ~/my-folio-data ~/my-folio-backups
```

If you can, put `my-folio-backups` on a USB stick rather than the SD card.

## 2. Settings

From this folder:

```sh
cp .env.example .env
sed -i "s|/home/YOU|$HOME|; s|^FOLIO_UID=.*|FOLIO_UID=$(id -u)|; s|^FOLIO_GID=.*|FOLIO_GID=$(id -g)|" .env
cat .env
```

## 3. Start it

```sh
docker compose up -d --build
docker compose ps        # should say "healthy" within a minute
```

Nothing outside the Pi can reach it yet.

## 4. Open it to your own devices

```sh
sudo tailscale serve --bg --https=443 localhost:8330
tailscale serve status   # shows the address
```

The first time, Tailscale may give you a link to turn on HTTPS. Its certificates
are listed in a public log, so the Pi's name and your tailnet's name become
public. Your data and the app do not. Rename the Pi first if its name gives
something away.

Use `serve`, never `funnel`: Funnel would put the app on the internet.

Open the address straight away and make your login: until someone does, the
first visitor can. Save the recovery code somewhere other than the Pi.

On a phone, use **Add to Home Screen** from the browser's share menu.

## Updating

```sh
docker compose up -d --build
```

This signs everyone out. The database is backed up and updated at the next
sign-in. If the update fails, the data is put back as it was.

### Going back to an older version

Older code won't open newer data, so put back the backup made before the update.
Check out the older code, then:

```sh
docker compose down
docker compose build
docker compose run --rm my-folio flask backups
docker compose run --rm my-folio flask restore "YOUR NAME" THE-BACKUP_update.zip
docker compose up -d
```

## Backups

One is made when you sign out, or when the app locks, if anything has changed.
The newest 30 are kept, then the last of each month.

An SD card can fail and take these with it, so now and then use **Settings,
Backups, Download** and keep the file somewhere else. It is encrypted, and opens
with the password you had when it was made.

To start again on another machine: install as above, open the app, choose
**Restore from a backup**, and give it the file and that password.

## Removing it

```sh
sudo tailscale serve --https=443 off
docker compose down
```

The data and backup folders stay until you delete them.
