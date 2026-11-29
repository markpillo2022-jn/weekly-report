#!/usr/bin/env python3
"""Pull fresh Meta numbers for every Fresh Fuel client and rebuild fresh-fuel/data.json.

Read only: this only reads insights and campaign status, it never changes anything in Meta.
Clients, ad account ids, currencies, time zones and targets live in fresh-fuel/config.json.
The token comes only from the META_ACCESS_TOKEN environment variable (a GitHub Actions secret)
and is never written to disk or printed.

For each client it saves the same answers fresh-fuel/tools/build_data.py reads:
  d30 / d14 / d7  campaigns with spend in the last 30 / 14 / 7 days
  life            lifetime numbers + status for the campaigns in d30
  acct / mtd      whole account, lifetime and month to date
If no account can be read, nothing is written and the last numbers stay up.
"""
import json, os, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request

FF = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # fresh-fuel/
CFG = json.load(open(os.path.join(FF, "config.json")))
META_API = os.environ.get("META_API_VERSION", CFG.get("meta_api_version", "v24.0"))
TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()
LEAD_TYPES = ["lead", "onsite_conversion.lead_grouped", "offsite_conversion.fb_pixel_lead"]
VALUE_TYPES = ["omni_purchase", "purchase", "offsite_conversion.fb_pixel_purchase"]


def http_json(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {TOKEN}"})
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            try:
                body = json.loads(body).get("error", {}).get("message", body)
            except Exception:
                pass
            if e.code in (429, 500, 502, 503) and i < tries - 1:
                time.sleep(10 * (i + 1))
                continue
            raise RuntimeError(f"{e.code} {body}")
        except urllib.error.URLError as e:
            if i < tries - 1:
                time.sleep(5)
                continue
            raise RuntimeError(str(e))


def get(path, params):
    url = f"https://graph.facebook.com/{META_API}/{path}?" + urllib.parse.urlencode(params)
    rows = []
    while url:
        body = http_json(url)
        rows += body.get("data", [])
        url = body.get("paging", {}).get("next")
    return rows


def pick(lst, names):
    found = {a.get("action_type"): float(a.get("value") or 0) for a in lst or []}
    for n in names:
        if n in found:
            return found[n]
    return 0.0


def entity(r, id_key):
    return {"id": r.get(id_key), "name": r.get("campaign_name", ""), "amount_spent": r.get("spend", "0"),
            "omni_purchase_values": pick(r.get("action_values"), VALUE_TYPES), "lead": pick(r.get("actions"), LEAD_TYPES)}


def insights(act, level, preset, extra=None):
    params = {"level": level, "date_preset": preset, "limit": "500", "use_unified_attribution_setting": "true",
              "fields": ("campaign_id,campaign_name," if level == "campaign" else "account_id,") + "spend,actions,action_values"}
    params.update(extra or {})
    return [entity(r, "campaign_id" if level == "campaign" else "account_id") for r in get(f"act_{act}/insights", params)]


def campaigns(act, preset):
    rows = insights(act, "campaign", preset, {"filtering": json.dumps([{"field": "spend", "operator": "GREATER_THAN", "value": "0"}])})
    return [r for r in rows if float(r["amount_spent"] or 0) > 0]


def save(raw, name, obj):
    with open(os.path.join(raw, name), "w") as f:
        json.dump(obj, f)


def main():
    if not TOKEN:
        sys.exit("Missing secret META_ACCESS_TOKEN. Add it under Settings > Secrets and variables > Actions.")
    raw = tempfile.mkdtemp(prefix="ff_raw_")
    ok = 0
    for c in CFG["clients"]:
        act = c["act"]
        try:
            d30 = campaigns(act, "last_30d")
            d14 = campaigns(act, "last_14d")
            d7 = campaigns(act, "last_7d")
            ids = [e["id"] for e in d30]
            life = []
            for i in range(0, len(ids), 50):
                chunk = ids[i:i + 50]
                life += insights(act, "campaign", "maximum",
                                 {"filtering": json.dumps([{"field": "campaign.id", "operator": "IN", "value": chunk}])})
            status = {}
            for i in range(0, len(ids), 50):
                rows = get(f"act_{act}/campaigns", {"fields": "id,effective_status", "limit": "100",
                                                    "filtering": json.dumps([{"field": "id", "operator": "IN", "value": ids[i:i + 50]}])})
                status.update({r["id"]: r.get("effective_status") for r in rows})
            for e in life:
                e["effective_status"] = status.get(e["id"])
            acct = insights(act, "account", "maximum")
            mtd = insights(act, "account", "this_month")
        except Exception as e:
            print(f"{c['label']}: Meta could not be read ({e})")
            save(raw, f"d30_{act}.json", {"error": str(e)})
            continue
        for name, obj in (("d30", d30), ("d14", d14), ("d7", d7), ("life", life), ("acct", acct), ("mtd", mtd)):
            save(raw, f"{name}_{act}.json", {"ad_entities": obj})
        ok += 1
        print(f"{c['label']}: {len(d30)} campaigns with spend in the last 30 days")
    print(f"Meta: {ok} of {len(CFG['clients'])} accounts read")
    if ok == 0:
        sys.exit("No Meta account could be read (token expired or missing access?). Last numbers stay up.")
    subprocess.run([sys.executable, os.path.join(FF, "tools", "build_data.py"), raw, os.path.join(FF, "data.json")], check=True)


if __name__ == "__main__":
    main()
