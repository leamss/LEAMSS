"""Seed JSA Industry Data Feb 2026 into industry_master collection."""
import sys, os, asyncio, json
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from core.database import db

async def seed_industries():
    json_path = Path(__file__).resolve().parent / "seeded_industries.json"
    if json_path.is_file():
        print(f"Loading official JSA ANZSIC industries from {json_path}...")
        with open(json_path, "r", encoding="utf-8") as f:
            items = json.load(f)
        
        upserted = 0
        for it in items:
            await db["industry_master"].update_one(
                {"industry_name": it["industry_name"]},
                {"$set": it},
                upsert=True,
            )
            upserted += 1
        print(f"Successfully seeded {upserted} ANZSIC industries into industry_master.")
        return

    # Fallback to excel workbook parser if available
    candidates = [
        BACKEND_DIR / "storage" / "jsa_imports" / "0bb94f52-196d-4059-990e-d277030a9fc1__industry_data_-_february_2026.xlsx",
        BACKEND_DIR / "data" / "industry_data_feb_2026.xlsx",
        BACKEND_DIR / "data" / "industry_data_-_february_2026.xlsx",
    ]
    excel_path = None
    for p in candidates:
        if p.is_file():
            excel_path = p
            break

    if not excel_path:
        print("Neither seeded_industries.json nor industry excel workbook found.")
        return

    from parsers.jsa.industry_data import parse_workbook
    print(f"Reading industry data from {excel_path}...")
    with open(excel_path, "rb") as f:
        items = list(parse_workbook(f))

    upserted = 0
    for it in items:
        emp = it.get("employed_count") or 100000
        it["quarterly_time_series"] = [{"headcount": emp, "vacancies": round(emp * 0.022)}]
        med_w = it.get("median_weekly_earnings_aud") or 1600
        it["median_weekly_earnings"] = [{}, {"median_weekly_earnings": med_w}]
        it["top_occupations"] = [{"occupation_name": o["title"]} for o in (it.get("top_employing_occupations") or [])]
        await db["industry_master"].update_one(
            {"industry_name": it["industry_name"]},
            {"$set": it},
            upsert=True,
        )
        upserted += 1

    print(f"Successfully seeded {upserted} ANZSIC industries into industry_master.")

if __name__ == "__main__":
    asyncio.run(seed_industries())
