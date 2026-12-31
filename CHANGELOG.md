# Changes

## 0.14.0

- Tap a bill anywhere to open its card. Its details are at the top, then a line for
  each financial year: the price, when it was due and when it was paid.
- The same kind of card opens for income, categories, pots, accounts and holdings,
  so the pages themselves are lists to read rather than forms.
- Renewals goes by financial year, with arrows. Whatever is dealt with this year is
  under Done, and is waiting again on next year's page.
- **Mark as paid** and **Renew** open a small form of their own with only what is
  needed, and adding a bill works the same way. Tapping a bill's name opens its card.
- Paying a bill asks for the day it was paid, which can be corrected later. If
  several bills went by before you started recording, they can be marked together.
- A bill that has gone by is shown in red, with **Mark as paid** and **Not needed**.
- Household regulars show what each bill comes to a month, whoever splits it, next
  to its full price.
- A payment made well before its next date now counts for the year it was made in.
  Those already recorded are moved once, when this version first opens your data.
- On a phone, Shared is a plain list with a column for each person, and how you split
  things is behind **How we split**. Tablets and narrow windows get the phone layout.
- Prices can be planned a year beyond the page you are on.
- Bank pots names as many bills on the chart as fit. The rest show when pointed at.

## 0.13.0

- One way to record a payment, on Renewals and Shared. **Mark as paid** asks who
  paid, how much, and when it's next due. What is likely is filled in, and nothing
  changes until you save.
- A yearly bill is due once in every financial year, so its date can no longer jump
  over a year that hasn't been paid. A bill can also be marked as not due this year.
- Renewals and Shared put what needs doing first. Paid and settled bills are quiet,
  and the coloured labels are gone.
- One panel for each bill, opened by its name: this and next year's price, the day
  and month it renews, whether it's shared, the split and earlier payments.
- Monthly is for the plan. For a shared bill it shows the full price, your part of
  it, and what that is a month. A bill that is shared or has a date is a link to
  Shared or Renewals, where it can be changed.

## 0.12.0

- The Shared page has two lists. The flat amount counts towards **Household
  regulars** only. **Extras** are bills either of you might pay.
- Extras record who paid each time. Press a name when a bill is paid. Next time it
  starts blank again, and earlier payments are kept with the bill.
- A split for each extra, such as 60% and 40%, or the usual one.
- Who owes whom: a total, with the bills that make it up below it. Tick each one
  when it's paid back, or all of them at once.
- A small bar shows how every shared bill is split. A part stays pale until that
  person has paid it.
- Your own Monthly counts your part of an extra, whoever paid it.
- Bills the other person paid direct become extras when you update.

## 0.11.0

- Shared bills. Add one other person in Setup, then press the two-person button
  beside a bill in Monthly. Both of you see the same bill, with who pays it, when
  it renews and who is looking after it.
- Two ways to split: a flat amount they pay you each month, or a share of each
  bill. Monthly and Bank pots count only what comes out of your own money.
- The other person makes their own login with a one-time code. They get the whole
  app for their own finances, and nothing but the shared bills is seen by both.
- A list of who changed what on the shared bills.
- "Invite someone" has moved from Settings to Household, in Setup.
- Backups include the shared bills.

## 0.10.0

- Renewals is now one checklist: Overdue, Soon, Later and Done. Tick a bill when
  it's renewed, and untick it if that was a mistake. Typing a price no longer
  ticks anything.
- Ticking a yearly bill moves it on a year. Ticking a contract asks for its new
  end date.
- Each new price shows the financial year it counts in on Monthly.
- Coming up, on Net worth, now shows anything overdue in red.

## 0.9.0

- Fees now lists every fund inside its account, with its own charge and its share
  of the platform's. "Biggest first" puts every cost in one list.
- A new layout for phones: smaller text, tighter rows, tabs across the top, the
  month and Finish always in view on the check-in, and lists in Setup that start
  folded. Laptops look the same as before.
- Fixed: amounts in boxes had turned bold and moved out of line in 0.8.0.

## 0.8.0

- A short guide: three first steps that tick themselves off, and one line on what
  each page is for. New logins start with it, and it stays in the menu.
- my-folio as a Home Assistant app, opened from its sidebar and still locked with
  your own password. See addon/DOCS.md.
- On Windows, "Check now" no longer says GitHub can't be reached when there is
  simply nothing newer.

## 0.7.0

- my-folio for Windows 11: installs without an administrator, opens in its own
  window, and backs up, locks and stops when the window closes. Only that window
  can reach it. See docs/windows.md.
- On Windows, it offers new versions when it opens, and installs them itself.
- Clearer advice on keeping passwords, recovery codes and backups safe, and when
  a backup was last downloaded.
- If something fails, names and amounts are left out of the log.

## 0.6.1

- Renaming a charging plan now changes its name in the account list straight
  away. A new plan starts with the name of the account's provider.
- The ISA mix on Investments hides when the filters leave out every ISA.

## 0.6.0

- Fees: what each account costs a year, from its platform, its funds and roughly
  what dealing costs. Pick a charging plan for each account from the main UK
  platforms, checked in December 2026, then change it or make your own.
- Countries: what each holding is in, typed or filled in from a kind of tracker
  or another holding, and added up on the Investments overview.
- Setup: the list of countries and regions.

## 0.5.0

- Savings: a rate for each account, a maturity date and the rate after it for
  fixed ones, and the interest building up over the financial year. A new rate
  counts from the month it is typed.
- 0% cards: when each deal ends, the total owed against the savings you tick,
  and what those savings earn a year.
- Coming up, on Net worth, also shows fixed rates maturing and 0% deals ending.
- Setup: which page each account type also shows on.

## 0.4.0

- Investments: everything invested, across accounts and providers, split by
  provider, type, account, holding, kind, category or strategy, with filters.
- Holdings: a kind, a category and a monthly payment for each.
- Rebalance: targets for the ISA holdings you choose, and the monthly payments
  that would bring them closest over a number of months, without selling.
- ISA allowance on Net worth: paid in, to come and left. Paid in goes up by your
  monthly payments until you type a new figure.
- Setup: which account types are ISAs, which asset classes are investments, and
  a list of investment categories.
- On a phone, Strategy, Setup and Settings are now under More.

## 0.3.0

The budget, for each financial year from April to March.

- Monthly: income and what is taken off it, then each category, as a waterfall
  down to what's unallocated. Items are monthly or yearly, and a need, want or
  saving. A price carries on into later years until you change it there.
- Bank pots: group categories into the pots you really have and link each to its
  account. Shows how much of the balance is for yearly bills, for spending this
  year, and left over from last year.
- Renewals: everything with a date, last year's price beside this year's.
- Coming up, on Net worth: renewals in the next 300 days.

## 0.2.1

Easier account setup.

- Units, such as BTC and EUR, are a list in Setup, and each account or holding
  picks one under "Held in". Pounds need no unit and no price. Anything entered
  as GBP in 0.2 becomes ordinary pounds.
- Two crypto types: a wallet is one coin and has no holdings to set up, and an
  exchange has holdings. A wallet from 0.2 whose one holding has the same name is
  changed to the new type.
- A provider is optional, for a home.
- Prices keep more than two decimal places, so exchange rates are exact.
- Fixed: uploading a backup over 64 KB could be refused as too large.

## 0.2.0

Accounts, the monthly check-in and strategy.

- Setup: accounts, holdings, providers, account types, asset classes and tax
  statuses, all editable. What is true of a type, such as its tax or whether it
  is a debt, is set once.
- Check-in: any month, saved as you type, finished when you say. Boxes take small
  sums, blanks keep last month's figure, and a figure far from last month's is
  flagged. Finished months can still be corrected, with a list of corrections.
- Sell or swap a holding without losing its history. Crypto and shares can be
  entered as a quantity with a price for each month.
- All months in one table.
- Strategy: labels with a description, timeframe, rule and target. Two to start
  from, and you can add, copy, rename or delete them.
- Net worth: tick accounts in and out, and split by strategy, asset class, type,
  provider or tax.
- Undo after anything that removes or finishes something.

## 0.1.0

The foundation.

- A separate login and encrypted database for each person, with a recovery code.
- Locks when idle. Slows down password guessing.
- Backups after changes, on demand, and before updates and restores. Download,
  restore, or move a login to another machine.
- Invite codes for a second person.
- Net worth page: covered total, chart by financial year or all time, accounts,
  and where it sits. Amounts can be hidden.
- A demo copy with made-up figures.
