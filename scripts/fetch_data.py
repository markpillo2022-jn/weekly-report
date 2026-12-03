#!/usr/bin/env python3
"""Pull fresh numbers from ClickUp and Meta, then build data.json for the dashboard.

Everything account-specific lives in config.json. Tokens come ONLY from environment
variables (GitHub Actions secrets) and are never written to disk or printed:
  META_ACCESS_TOKEN   Meta token that can read every client ad account (read only)
  CLICKUP_TOKEN       ClickUp personal API token (read only use)

Steps:
  1. ClickUp client directory, one list per ads manager (active + Facebook status green).
  2. Meta campaign insights for every linked ad account: lifetime and last 30 days by day.
  3. ClickUp onboarding tasks and comments for the onboarding box.
  4. tools/build_data.py turns those answers into data.json (same rules as before).
If the ClickUp directory can't be read, nothing is written and the last numbers stay up.
"""
import json, os, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = json.load(open(os.path.join(ROOT, "config.json")))
META_API = os.environ.get("META_API_VERSION", "v24.0")
META_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()
CU_TOKEN = os.environ.get("CLICKUP_TOKEN", "").strip()
LEAD_TYPES = ["lead", "onsite_conversion.lead_grouped", "offsite_conversion.fb_pixel_lead"]


def http_json(url, headers, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=90) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            try:
                body = json.loads(body).get("error", body)
                if isinstance(body, dict):
                    body = body.get("message", body)
            except Exception:
                pass
            if e.code in (429, 500, 502, 503) and i < tries - 1:
                time.sleep(5 * (i + 1))
                continue
            raise RuntimeError(f"{e.code} {body}")
        except urllib.error.URLError as e:
            if i < tries - 1:
                time.sleep(5)
                continue
            raise RuntimeError(str(e))


# ---------------- ClickUp ----------------
def cu(path, params=None):
    q = ("?" + urllib.parse.urlencode(params, doseq=True)) if params else ""
    return http_json(f"https://api.clickup.com/api/v2/{path}{q}", {"Authorization": CU_TOKEN})


def cu_tasks(list_id, params):
    tasks, page = [], 0
    while True:
        a = cu(f"list/{list_id}/task", {**params, "page": page})
        tasks += a.get("tasks", [])
        if a.get("last_page", True) or not a.get("tasks"):
            return tasks
        page += 1


def flat(t):
    """Same shape the old connector answers had: status as a plain string."""
    t = dict(t)
    if isinstance(t.get("status"), dict):
        t["status"] = t["status"].get("status", "")
    return t


# ---------------- Meta ----------------
def meta(path, params):
    url = f"https://graph.facebook.com/{META_API}/{path}?" + urllib.parse.urlencode(params)
    rows = []
    while url:
        body = http_json(url, {"Authorization": f"Bearer {META_TOKEN}"})
        rows += body.get("data", [])
        url = body.get("paging", {}).get("next")
    return rows


def leads(row):
    found = {a["action_type"]: float(a["value"]) for a in row.get("actions") or []}
    for n in LEAD_TYPES:
        if n in found:
            return found[n]
    return 0.0


def meta_campaigns(act, extra):
    params = {"level": "campaign", "fields": "campaign_id,campaign_name,spend,actions", "limit": "500",
              "use_unified_attribution_setting": "true",
              "filtering": json.dumps([{"field": "campaign.name", "operator": "CONTAIN", "value": "JN"},
                                       {"field": "campaign.name", "operator": "CONTAIN", "value": "Conversion"},
                                       {"field": "spend", "operator": "GREATER_THAN", "value": "0"}]), **extra}
    return {"ad_entities": [{"id": r.get("campaign_id"), "name": r.get("campaign_name", ""), "date_start": r.get("date_start"),
                             "amount_spent": r.get("spend", "0"), "lead": leads(r)} for r in meta(f"act_{act}/insights", params)]}


def save(raw, name, obj):
    with open(os.path.join(raw, name), "w") as f:
        json.dump(obj, f)


def main():
    missing = [n for n, v in (("META_ACCESS_TOKEN", META_TOKEN), ("CLICKUP_TOKEN", CU_TOKEN)) if not v]
    if missing:
        sys.exit("Missing secret(s): " + ", ".join(missing) + ". Add them under Settings > Secrets and variables > Actions.")
    c = CFG["clickup"]
    raw = tempfile.mkdtemp(prefix="raw_")

    # 1. Client directory per manager (a failure here stops the run; the last numbers stay up)
    for m in CFG["managers"]:
        cf = [{"field_id": c["facebook_status_field_id"], "operator": "=", "value": c["facebook_status_green_option"]},
              {"field_id": c["ads_specialist_field_id"], "operator": "ANY", "value": [m["clickup_user_id"]]}]
        sts = c["directory_status"] if isinstance(c["directory_status"], list) else [c["directory_status"]]
        tasks = cu_tasks(c["directory_list_id"], {"statuses[]": sts, "custom_fields": json.dumps(cf)})
        save(raw, f"dir_{m['key']}.json", {"tasks": [flat(t) for t in tasks]})
        print(f"ClickUp {m['label']}: {len(tasks)} clients")

    # 2. Meta numbers for every linked account on the lists
    amap = {str(a["task_id"]): a for a in CFG["accounts"]}
    ids = set()
    for m in CFG["managers"]:
        for t in json.load(open(os.path.join(raw, f"dir_{m['key']}.json")))["tasks"]:
            mid = (amap.get(str(t["id"])) or {}).get("meta_account_id")
            if mid:
                ids.add(mid)
    ok = 0
    for mid in sorted(ids):
        for name, extra in ((f"life_{mid}.json", {"date_preset": "maximum"}),
                            (f"d30_{mid}.json", {"date_preset": "last_30d", "time_increment": "1"})):
            try:
                save(raw, name, meta_campaigns(mid, extra))
            except Exception as e:
                print(f"Meta {mid}: {e}")
                save(raw, name, {"error": str(e)})
        if "error" not in json.load(open(os.path.join(raw, f"life_{mid}.json"))):
            ok += 1
    print(f"Meta: {ok} of {len(ids)} accounts read")
    if ids and ok == 0:
        sys.exit("No Meta account could be read (token expired or missing access?). Last numbers stay up.")

    # 3. Typed-in numbers and onboarding status picks from config.json
    save(raw, "manual.json", CFG.get("manual_numbers", []))
    save(raw, "ob_status.json", [{"id": k, **v} for k, v in CFG.get("onboarding_status", {}).items()])

    # 4. Onboarding box (failures never stop the ads numbers)
    try:
        tasks = [flat(t) for t in cu_tasks(c["onboarding_list_id"], {"assignees[]": c["onboarding_user_id"],
                                                                     "include_closed": "false", "subtasks": "false"})]
        save(raw, "ob_tasks.json", {"tasks": tasks})
        for t in tasks:
            if str(t.get("status", "")).lower() in ("complete", "cancel services", "cancelled"):
                continue
            save(raw, f"ob_task_{t['id']}.json", t)
            try:
                save(raw, f"ob_comments_{t['id']}.json", cu(f"task/{t['id']}/comment"))
            except Exception as e:
                save(raw, f"ob_comments_{t['id']}.json", {"error": str(e)})
    except Exception as e:
        print(f"Onboarding: {e}")
        save(raw, "ob_tasks.json", {"error": str(e)})

    subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build_data.py"), raw, os.path.join(ROOT, "data.json")], check=True)


if __name__ == "__main__":
    main()
