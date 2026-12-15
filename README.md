# NIGHTWATCH

Lightweight Steam free-to-keep monitoring with SQLite persistence and Discord webhook embeds. Runtime dependencies are Python's standard library only, which avoids compiled ARM-specific packages.

## What the detector can establish

The monitor requests Steam's public storefront `/search/` page with the specials, game-category, and free-price filters (`maxprice=free`), paginates the returned HTML result cards, and checks 100%-discount candidates with `api/appdetails`. The result cards supply app IDs and discount candidates. App details provide the app name, price overview (`initial`, `final`, `discount_percent`), free flag, release date, and header artwork when available. Steam's `/search/results/` route currently returns search suggestions (`desc` and `items`) for the tested empty query, not the paginated search cards; NIGHTWATCH treats that unexpected shape as an error. `featuredcategories` has only a small featured subset and is not complete enough to be the sole discovery source.

Steam does not expose a documented, authoritative “claim permanently” field for every promotion. NIGHTWATCH sends only when app details confirm a positive original price, a zero final price, and 100% discount, and the listing does not indicate a free weekend. Explicit free-weekend signals are excluded; missing/ambiguous pricing is UNKNOWN and is not announced. Storefront data may still fail to label a promotion correctly, so announcements should be checked on the Steam page before claiming it. Search results are region-filtered and may be capped or change without notice; completeness cannot be guaranteed. The configured region is AE (UAE) by default.

The search page and appdetails APIs are public Steam Store endpoints, not documented compatibility contracts. This program makes one paginated discovery pass, currently capped at 40 pages of 50 cards, then sequential app detail requests capped at 60 per scan, with 1 second between search pages and 1.5 seconds between detail requests. Reaching the page cap is logged because coverage may be incomplete; a later scan can pick up candidates beyond the detail cap. Transient network/5xx/429 failures use bounded exponential retries.

## Requirements and installation (Debian 13 ARMv7)

Use Python 3.10 or newer; Debian 13 ships a newer Python. The code uses only the standard library and SQLite shipped with Python. From the Debian PRoot shell:

```sh
cd ~/nightwatch
python3 --version
python3 -c 'import sqlite3, urllib.request, platform; print(platform.machine(), sqlite3.sqlite_version)'
cp .env.example .env
chmod 600 .env
nano .env
```

Set `DISCORD_WEBHOOK_URL` in `.env`, or export it in the shell. Keep `.env` private; it is ignored by Git. No actual webhook URL belongs in source or logs. No `pip install` is needed.

## Discord setup

In Discord, open the target channel's **Edit Channel → Integrations → Webhooks**, create a webhook, and copy its URL directly to `.env`. Treat the URL like a password. Use `python3 main.py --test-discord` to send a clearly labeled test embed. Rotate/delete the webhook in Discord if it is exposed.

## Commands

```sh
python3 main.py                 # continuous monitoring
python3 main.py --test          # one dry scan; no Discord messages
python3 main.py --scan-once     # one scan, sends new eligible offers
python3 main.py --test-discord # send a test embed
python3 main.py --status        # print persisted counts
```

`--test` still records observations in SQLite so the same offer won't count as new on the next scan. Set `APPDETAILS_LIMIT` or `APPDETAILS_DELAY` in `.env` to tune request volume. `POLL_INTERVAL` is in seconds (minimum 60).

## Running continuously in Termux PRoot

Android may suspend or kill background apps, and a PRoot child is not a durable service. Disable battery optimization for Termux in Android settings, allow background activity/autostart if the device offers those controls, keep the phone powered and cool, and use Termux:Boot for startup after reboot. A wakelock prevents CPU sleep but cannot override all vendor task-killing behavior.

For a simple foreground run, keep the SSH/Termux session open:

```sh
cd ~/nightwatch && python3 main.py
```

For boot startup, install Termux:Boot from the same source as Termux, create `~/.termux/boot/`, copy `termux-boot-nightwatch.sh` there, and edit `NIGHTWATCH_DIR` to the actual path visible inside the Debian PRoot. The example assumes Termux's `proot-distro` command can log in as `debian` and the project is at `/root/nightwatch` inside that distro. Make it executable with `chmod 700 ~/.termux/boot/termux-boot-nightwatch.sh`. The script takes a Termux wakelock and restarts the app after an exit; NIGHTWATCH itself also prevents a second simultaneous instance with a file lock. Confirm the path and command manually in Termux before relying on boot startup.

## Data and troubleshooting

SQLite is created automatically at `data/nightwatch.db`, with WAL journaling, full synchronous commits, and a persistent history. An offer key uses app ID, original price, and Steam discount expiry when supplied. Repeat scans of the same offer do not notify again; if Steam supplies no expiry, identical repeated offers cannot always be distinguished from a later campaign. Logs rotate at 1 MB with three backups under `logs/`.

- `UNKNOWN`: Steam did not provide enough reliable price evidence; no message is sent.
- No candidates: verify `STEAM_REGION`, then inspect Steam specials in that region; search filters and endpoint behavior can change.
- Steam failures: check network access from Debian PRoot and retry later; the service backs off after scan errors.
- Discord failures: check webhook validity and channel permissions. Logs report status/error types but never print the webhook URL.
- Database trouble: stop the process before copying `data/nightwatch.db`; preserve the database and any `-wal`/`-shm` files together. Do not delete it to “fix” history.

By default, each successful scan with no new confirmed offer sends a Discord heartbeat embed (up to 96 per day at the default 15-minute interval). Set `NOTIFY_EMPTY_SCANS=false` in `.env` to turn these off. New qualifying offers include an `@everyone` mention; Discord will only notify everyone if the webhook/channel has permission to mention `@everyone`.

## Development checks

Run the local suite with `python3 -m unittest discover -s tests -v`. It covers classification boundaries and SQLite persistence/deduplication. Live Steam access and Discord delivery are deliberately separate manual checks (`--test` and `--test-discord`) and require network access/configuration.
