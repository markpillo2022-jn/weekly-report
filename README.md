# FB Ads Team Dashboard

Public view-only page: https://markpillo2022-jn.github.io/weekly-report/

- `index.html` shows `data.json`, checks for new numbers every 10 minutes and has a Refresh button.
- `.github/workflows/refresh.yml` runs every hour: `scripts/fetch_data.py` reads the ClickUp client directory and onboarding list, pulls Meta numbers for each client account, and `tools/build_data.py` writes `data.json`.
- All account details live in `config.json`: managers, ClickUp ids, client accounts, the $140 cost per lead target, typed-in numbers for accounts Meta blocks, and the onboarding status picks.
- Secrets (Settings > Secrets and variables > Actions): `META_ACCESS_TOKEN` (read only, about 60 days) and `CLICKUP_TOKEN`.
- To pull new numbers now: open the page with `#owner` once, then use the "Pull new numbers from Meta" link (Actions > Refresh dashboard > Run workflow).

## Fresh Fuel ROAS dashboard

Public view-only page: https://markpillo2022-jn.github.io/weekly-report/fresh-fuel/

- `fresh-fuel/index.html` shows `fresh-fuel/data.json`, checks for new numbers every 10 minutes and has a Refresh button.
- The same hourly workflow runs `fresh-fuel/scripts/fetch_meta.py` (read only Meta insights with `META_ACCESS_TOKEN`), which writes `fresh-fuel/data.json` through `fresh-fuel/tools/build_data.py`.
- Clients, ad account ids, currencies, time zones and ROAS / cost per lead targets live in `fresh-fuel/config.json`.
- To pull new numbers now: open https://markpillo2022-jn.github.io/weekly-report/fresh-fuel/#owner once, then use the "Pull new numbers from Meta" link.
