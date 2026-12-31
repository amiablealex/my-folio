# my-folio

A small, private net worth and money tracker for one household. It runs on a
Raspberry Pi at home, on one Windows laptop or inside Home Assistant, keeps everything encrypted, and
has no accounts, tracking or syncing.

- Balances are entered by hand once a month. There are no bank logins.
- Each person has their own login and their own encrypted database. Nobody
  else on the server can open it, including whoever runs the Pi.
- Flask, SQLite (SQLCipher), plain CSS and a little JavaScript. No build step.

**Status: 0.14.** Everything works, in all three places.

- [Installing and updating on a Pi](DEPLOY.md)
- [Installing on Windows, and making a release](docs/windows.md)
- [Installing in Home Assistant](docs/home-assistant.md)
- [How the data is protected, and where that stops](docs/security.md)
- [Changes](CHANGELOG.md)

## Try it with made-up figures

```sh
docker compose -f compose.dev.yaml up --build
```

Open http://localhost:8331 and choose **Open the demo**. Edits to the code show
after a refresh. Stopping it forgets everything.

## Tests

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
ruff check . && pytest
```

## Where things are

| Path | What it does |
| --- | --- |
| `my_folio/vault.py` | Passwords, recovery codes and each person's data key |
| `my_folio/sessions.py` | Who is signed in, locking when idle, slowing down guesses |
| `my_folio/db.py`, `migrations/` | Opening and updating the encrypted database |
| `my_folio/backups.py` | Making, checking, thinning and reading backups |
| `my_folio/money.py` | Every calculation, as plain tested functions |
| `my_folio/book.py` | One person's balances, carried forward and added up |
| `my_folio/household.py` | Shared bills: their own encrypted file, the split, who owes whom and the activity list |
| `my_folio/budget/sums.py` | The budget, bank pots and renewals, worked out for a year |
| `my_folio/investments/sums.py` | The ISA mix, rebalancing and the ISA allowance |
| `my_folio/investments/fees.py` | Platform and fund charges, and the ready-made charging plans |
| `my_folio/savings/sums.py` | Savings interest, and 0% cards matched by savings |
| `my_folio/desktop/`, `windows/` | The Windows program: its window, updates and installer |
| `my_folio/home_assistant.py`, `addon/` | The Home Assistant app |
| `my_folio/models.py`, `defaults.py` | Tables, and what a new login starts with |
| `my_folio/web.py` | Undo, and helpers for pages that save as you type |
| `my_folio/auth`, `main`, `checkin`, `budget`, `investments`, `savings`, `strategy`, `setup`, `settings` | Pages |

After changing `models.py`: `PYTHONPATH=. python scripts/new_migration.py 0010 "what changed"`

MIT licence. The Instrument Sans font is under the SIL Open Font License.
