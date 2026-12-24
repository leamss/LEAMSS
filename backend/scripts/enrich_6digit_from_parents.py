#!/usr/bin/env python3
"""
Enrich 6-digit AU occupations in MongoDB occupation_master with data from their
4-digit ANZSCO parent unit groups.

Australia (ANZSCO) ABS/JSA labour market, age profile, education distribution,
and cutoff points are surveyed and published at the 4-digit unit group level.
This script persists these fields onto all 6-digit child occupations so they
display both on the live Atlas page and in the Admin Console.
"""

import os
import sys
from pathlib import Path
from pymongo import MongoClient

# Setup paths
BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "leamss")


def run_enrichment():
    client = MongoClient(MONGO_URL)
    db = client[DB_NAME]

    all_au = list(db["occupation_master"].find({"country_code": "AU"}))
    print(f"Total AU documents in occupation_master: {len(all_au)}")

    # 4-digit parent lookup
    parents = {str(d.get("code", "")).strip(): d for d in all_au if len(str(d.get("code", "")).strip()) == 4}
    # Also load from anzsco_4digit_master
    for u in db["anzsco_4digit_master"].find():
        p_code = str(u.get("code", "")).strip()
        if p_code and p_code not in parents:
            parents[p_code] = u

    print(f"Loaded {len(parents)} unique 4-digit parent unit groups")

    six_digits = [d for d in all_au if len(str(d.get("code", "")).strip()) == 6]
    print(f"Found {len(six_digits)} 6-digit occupations to process")

    updated_count = 0

    for doc in six_digits:
        code = str(doc.get("code", "")).strip()
        parent_code = code[:4]
        parent = parents.get(parent_code)
        if not parent:
            continue

        updates = {}

        # 1. age_profile
        if not doc.get("age_profile") and parent.get("age_profile"):
            updates["age_profile"] = parent["age_profile"]

        # 2. education_distribution
        if not doc.get("education_distribution") and parent.get("education_distribution"):
            updates["education_distribution"] = parent["education_distribution"]

        # 3. abs_data
        abs_d = dict(doc.get("abs_data") or {})
        p_abs = dict(parent.get("abs_data") or {})
        abs_changed = False
        for k, v in p_abs.items():
            if (abs_d.get(k) is None or abs_d.get(k) == "") and v is not None:
                abs_d[k] = v
                abs_changed = True
        if abs_changed or "_parent_inherited" not in abs_d:
            abs_d["_parent_inherited"] = True
            abs_d["_anzsco_4digit_source"] = parent_code
            updates["abs_data"] = abs_d

        # 4. abs_labour_market
        alm = dict(doc.get("abs_labour_market") or {})
        p_alm = dict(parent.get("abs_labour_market") or {})
        alm_changed = False
        for k, v in p_alm.items():
            if (alm.get(k) is None or alm.get(k) == "") and v is not None:
                alm[k] = v
                alm_changed = True
        if alm_changed:
            updates["abs_labour_market"] = alm

        # 5. jsa_data
        jsa = dict(doc.get("jsa_data") or {})
        p_jsa = dict(parent.get("jsa_data") or {})
        jsa_changed = False
        for k, v in p_jsa.items():
            if (jsa.get(k) is None or jsa.get(k) == "") and v is not None:
                jsa[k] = v
                jsa_changed = True
        if jsa_changed:
            updates["jsa_data"] = jsa

        # 6. min_invitation_points
        if not doc.get("min_invitation_points") and parent.get("min_invitation_points"):
            updates["min_invitation_points"] = parent["min_invitation_points"]
        elif doc.get("min_invitation_points") and parent.get("min_invitation_points"):
            pts = dict(doc["min_invitation_points"])
            p_pts = dict(parent["min_invitation_points"])
            pts_changed = False
            for pk in ("subclass_189", "subclass_190", "subclass_491", "as_of_program_year", "notes"):
                if pts.get(pk) is None and p_pts.get(pk) is not None:
                    pts[pk] = p_pts[pk]
                    pts_changed = True
            if pts_changed:
                updates["min_invitation_points"] = pts

        # 7. industries_ranked
        if not doc.get("industries_ranked") and parent.get("industries_ranked"):
            updates["industries_ranked"] = parent["industries_ranked"]

        # 8. state_distribution
        if not doc.get("state_distribution") and parent.get("state_distribution"):
            updates["state_distribution"] = parent["state_distribution"]

        # 9. state_territory_eligibility
        if not doc.get("state_territory_eligibility") and parent.get("state_territory_eligibility"):
            updates["state_territory_eligibility"] = parent["state_territory_eligibility"]

        # 10. typical_tasks / tasks
        if not doc.get("typical_tasks") and not doc.get("tasks"):
            p_tasks = parent.get("typical_tasks") or parent.get("tasks") or []
            if p_tasks:
                updates["typical_tasks"] = p_tasks
                updates["tasks"] = p_tasks

        # 11. custom_qa / FAQs
        if not doc.get("custom_qa") and parent.get("custom_qa"):
            updates["custom_qa"] = parent["custom_qa"]

        if updates:
            db["occupation_master"].update_one(
                {"_id": doc["_id"]},
                {"$set": updates}
            )
            updated_count += 1

    print(f"Successfully enriched {updated_count} out of {len(six_digits)} 6-digit AU occupations!")


if __name__ == "__main__":
    run_enrichment()
