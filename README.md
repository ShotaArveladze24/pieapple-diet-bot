# PieappleDietBot

Personal Telegram bot: manage your meal plan with SQLite-backed storage, import a weekly plan
from a PDF, and ask the bot about your meals (today's dish, recipe, substitutions,
nutrition). URL import and Google Calendar sync are disabled.

The bot only responds to authorized Telegram accounts (`OWNER_TELEGRAM_ID` /
`EXTRA_TELEGRAM_IDS` in `.env`, and behind Pineapple Hub everyone its Admin menu gives
access to Pieapple Diet, picked up within a minute) — everyone else is silently ignored.

**Every person has their own plan.** Meals, days off, the To Do list and ticked groceries
belong to the Telegram user who made them, in the bot and in the web app alike. The recipe
library is shared: when a plan contains a dish someone already has (matched by its name in
any language), its stored ingredients, instructions, nutrition and link are filled in, so it
needs no new Scan. Data from before this change belongs to `OWNER_TELEGRAM_ID`.

**No Anthropic API key is used anywhere.** PDF plan upload and recipe Scan (`/scan`,
`/scan_week`, `/scan_all`, `/edit_recipe`'s Scan button) write a request file instead of
calling Claude over the network; a separately scheduled Claude Code run (billed to a
Claude Pro subscription, not metered API usage) picks it up and writes back a response
file. See [ai_queue/SPEC.md](ai_queue/SPEC.md) for the mechanism and step 7 below for
how it's scheduled on the Pi.

See [CONFIGURATION.md](CONFIGURATION.md) for the full list of configuration parameters.

## 1. Prerequisites

- Python 3.11+
- A Telegram bot registered in [@BotFather](https://t.me/BotFather) as `@PieappleDietBot`
  (the token was already issued — see step 2)
- No Anthropic API key needed. No Google Calendar access is required for the current bot.

## 2. Install

```bash
python -m venv .venv
.venv\Scripts\activate      # Windows
pip install -r requirements.txt
```

## 3. Configure `.env`

Copy `.env.example` to `.env` and fill in:

- `TELEGRAM_BOT_TOKEN` — from BotFather.
- `OWNER_TELEGRAM_ID` — your numeric Telegram user id. If you don't know it, leave it
  blank, run the bot (step 6), send it `/start`, and it will reply with your id. Put
  that id in `.env` and restart the bot.

## 4. AI queue / Google Calendar support

PDF upload and recipe Scan queue a request under `data/ai_queue/requests/` and reply
right away instead of blocking — the bot checks `data/ai_queue/responses/` every
minute and messages you when the result is in (see step 7 for scheduling the
consumer that fulfills these). URL import and Google Calendar sync remain disabled —
use the manual recipe commands instead:

- `/addrecipe`
- `/replace_recipe`
- `/recipes`
- `/recipe_details <id>`
- `/today`
- `/tomorrow`
- `/week`

## 5. Run

```bash
python bot.py
```

The bot polls Telegram for updates; keep this process running while you want to use it.

## 6. Using the bot

- Send a PDF (weekly plan or single recipe) — the bot queues it for extraction and
  messages you a summary of the parsed plan once the AI queue consumer (step 7) has
  processed it.
- `/today` — today's breakfast/lunch/dinner, with buttons for recipe details,
  substitution, and nutrition info.
- `/week` — the full week's plan with recipe links.
- Just type what you ate (e.g. "ho mangiato una pizza invece della pasta") — the bot
  matches it against today's plan and logs whether you stayed on plan.
- `/report` — adherence summary for the current week.
- `/scan <id>`, `/scan_week`, `/scan_all` — queue recipe(s) for Scan (missing links,
  translations, nutrition); the bot messages you as each one finishes.

## 7. Deploying on a Raspberry Pi 5 (always-on)

The bot is lightweight (Telegram polling + SQLite, no network calls of its own) — a Pi 5
with 8GB RAM is comfortably more than enough. Moving to the Pi just makes it always-on
instead of only running while your PC does. The Pi also runs a second, independent
scheduled job — the AI queue consumer — which is what actually calls Claude (via the
Claude Code CLI under a Claude Pro subscription, not a metered API key).

1. **Raspberry Pi OS**: use the 64-bit version. Confirm Python 3.11+ is available
   (`python3 --version`); if needed: `sudo apt update && sudo apt install python3-venv python3-pip`.
   Also install the Claude Code CLI and log it in (`claude login`) under the account
   holding the Claude Pro subscription — the AI queue consumer runs as that CLI.

2. **Set the timezone** (separate from the `TIMEZONE` env var, which only affects how
   Calendar events display their time) — the bot uses the Pi's system clock for "today"
   in day-off/next-Monday/week logic:
   ```bash
   sudo raspi-config   # Localisation Options > Timezone
   ```

3. **Get the code onto the Pi**:
   ```bash
   git clone https://github.com/ShotaArveladze24/pieapple-diet-bot.git /home/ciccunitt/Webapp_PNC/pieapple-diet-bot
   ```
   Then copy over your **secrets**, which are gitignored and never in the repo — from
   your PC: `.env`, `client_secret.json`, `token.json`, and `data/pieapple.db` (your
   existing plan data) if you want to keep it:
   ```powershell
   # from Windows PowerShell, run in this project folder
   scp .env client_secret.json token.json ciccunitt@<pi-ip-address>:/home/ciccunitt/Webapp_PNC/pieapple-diet-bot/
   scp data/pieapple.db ciccunitt@<pi-ip-address>:/home/ciccunitt/Webapp_PNC/pieapple-diet-bot/data/
   ```
   To update the bot later, `git pull` on the Pi instead of re-copying everything.

4. **Install dependencies on the Pi**:
   ```bash
   cd /home/ciccunitt/Webapp_PNC/pieapple-diet-bot
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   chmod +x deploy/run_ai_consumer.sh
   ```

5. **Test it manually first**:
   ```bash
   .venv/bin/python bot.py
   ```
   Confirm it starts without errors, then Ctrl+C. Also do a manual dry run of the
   consumer once `claude` is logged in: `./deploy/run_ai_consumer.sh` (with nothing
   queued yet, it should just report 0 requests processed).

6. **Install the bot as a service of the Pi user** so it starts on boot, restarts if it
   crashes, and can be restarted without a password (also from the Pineapple Hub Admin
   menu):
   ```bash
   bash deploy/install-bot.sh
   systemctl --user status pieapple-diet-bot   # confirm it's running
   journalctl --user -u pieapple-diet-bot -f   # follow logs
   ```
   It needs `loginctl enable-linger $USER` once, so user services start at boot. If the old
   system service `pieappledietbot` (deploy/pieappledietbot.service) is still running, the
   script says so: only one copy of the bot may run, so turn the old one off with
   `sudo systemctl disable --now pieappledietbot` and run the script again.

7. **Install the AI queue consumer timer**, which runs `deploy/run_ai_consumer.sh`
   every minute — this is the process that actually does the Claude work (PDF
   extraction, recipe Scan), reading `ai_queue/CONSUMER_PROMPT.md` and
   `ai_queue/SPEC.md`. Edit `User=`/`WorkingDirectory=`/`ExecStart=` in
   `deploy/pieapple-ai-consumer.service` the same way as above if needed:
   ```bash
   sudo cp deploy/pieapple-ai-consumer.service deploy/pieapple-ai-consumer.timer /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now pieapple-ai-consumer.timer
   systemctl list-timers pieapple-ai-consumer.timer   # confirm it's scheduled
   journalctl -u pieapple-ai-consumer -f              # follow consumer runs
   ```

## 8. Web app

The pages are in English, Italian or Spanish (`web/i18n.py`, `web/locales/`): the language the person chose in the hub,
else the browser's. The bot stays in English; recipe content keeps its own language setting.

A mobile-first web app that shares the bot's database, so everything done in Telegram shows
up on the web and the other way round. On the Pi it runs behind **Pineapple Hub** (in the
[mini-pineapple](https://github.com/ShotaArveladze24/mini-pineapple) repo, `docs/PLATFORM.md`),
which gives all the apps one address and one login by Telegram ID, and a 🔀 Apps button to
switch app.

**Everything the bot does**, from the web:

| Bot | Web |
|---|---|
| `/today`, `/tomorrow`, `/week`, `/agenda` | Plan (day and week) |
| `/replace_recipe`, `/reschedule`, `/remove`, `/dayoff`, `/dayon` | Plan → Change this meal / day off |
| `/clear_past`, `/clear_future` | More → Plan tools |
| Sending a PDF plan | More → Plan tools → Import a weekly plan |
| `/scan`, `/scan_week`, `/scan_all`, `/scan_ingredienti_IT` | Recipe → Scan, More → Plan tools → Scan recipes |
| `/clean_titles` | More → Plan tools |
| `/all_ingredients_IT` | More → Italian ingredients |
| `/recipes`, `/recipe_details`, `/addrecipe`, `/edit_recipe`, `/add_link` | Recipes |
| `/report`, the "did you stick to the plan?" questions | Diet (day) and More → Adherence |
| `/todo`, `/todo_add`, `/prep` | To do |
| `/grocery`, `/grocery_tick` | Groceries |
| `/upload_photo` | More → Meal photos |
| `/language`, `/link_sources` | More → Settings |

Scans and PDF extraction use the same AI queue as the bot: the web app writes the request,
the bot applies the result and messages you on Telegram.

**Only on the web — the diet regime and tracking** (personal: each person sees their own):
- **Regime**: name, start date, target weight and pace, daily targets (energy, protein,
  carbohydrates, fat, water), rules to remember and foods to avoid. Targets can be suggested
  from sex, year of birth, height, weight and activity (Mifflin-St Jeor; a rough guide, not
  medical advice).
- **Day**: the planned meals with their nutrition, one tap to log each one (ate it /
  something else / skipped), food eaten outside the plan, water, weight, and the totals
  against the targets. Meals without nutrition data can be given their values.
- **Body**: weight, waist and body fat with a chart and the progress to the target.
- **Progress**: week by week, the meals on plan, average energy and weight change.

**To Do list and groceries** (also in the bot as `/todo`, `/todo_add`, `/prep`, `/grocery`,
`/grocery_tick`):
- Tasks have a due date, due time, notes and an optional Telegram reminder (the bot checks
  every minute and messages you once when a task is due; a date without a time is due at 08:00).
- Meal-prep ideas (defrost, soak, marinate, dough, rest overnight) are suggested by keyword
  from the next three days of meals. Nothing is created until you accept one; a dismissed
  idea does not come back.
- The grocery list covers every planned meal of the week except days off. Identical
  ingredients are merged by name and each quantity is listed (`400 g + 200 g`). Meals whose
  recipe has no ingredient list yet are named at the bottom: run a Scan.

**Install on the Pi** (next to the bot, same `.env` and `data/pieapple.db`):

```
bash deploy/install-web.sh
```

It runs the app as a service of the Pi user (`pieapple-diet-web`, no sudo needed) on
`127.0.0.1:8001`. Pineapple Hub registers it on its first start and writes `HUB_SECRET`
into this `.env`; from then on the app accepts only requests coming through the hub.
Logs: `journalctl --user -u pieapple-diet-web -f`.

**Without the hub** (remove `HUB_SECRET` from `.env`) the app signs in with Telegram Login,
which needs a public HTTPS address (e.g. Tailscale Funnel) set in @BotFather with
`/setdomain`, and lets in only `OWNER_TELEGRAM_ID` / `EXTRA_TELEGRAM_IDS`. Set
`WEB_SESSION_SECRET` in `.env` (see `.env.example`).

**Tests:** `pip install -r requirements-dev.txt && python -m pytest`.

## Notes

- `.env`, `client_secret.json`, `token.json` and the SQLite database are all gitignored
  — never commit them, and transfer them to the Pi over a secure channel (`scp`, not
  email/chat).
- `data/ai_queue/` (requests/responses/log) is also gitignored — it's runtime state,
  not something to version.
