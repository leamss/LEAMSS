"""Unique Case Code Generator.
Safely generates non-colliding case codes (e.g. LEAMSS-2026-0014) by inspecting
existing case numbers in MongoDB and iterating until an unused code is guaranteed.
"""
import logging
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)


async def generate_unique_case_code(cases_col, year: Optional[int] = None) -> str:
    """Generate the next unique case code, e.g. LEAMSS-2026-0014, safely handling collisions."""
    if year is None:
        year = datetime.now(timezone.utc).year

    prefix = f"LEAMSS-{year}-"
    cursor = cases_col.find(
        {"case_id": {"$regex": f"^{prefix}\\d+"}},
        {"_id": 0, "case_id": 1}
    )
    highest_num = 0
    async for doc in cursor:
        cid = doc.get("case_id") or ""
        if cid.startswith(prefix):
            try:
                num_part = int(cid[len(prefix):])
                if num_part > highest_num:
                    highest_num = num_part
            except (ValueError, TypeError):
                pass

    total_count = await cases_col.count_documents({})
    candidate_num = max(highest_num + 1, total_count + 1)

    while True:
        candidate_code = f"LEAMSS-{year}-{candidate_num:04d}"
        existing = await cases_col.find_one(
            {"$or": [{"case_id": candidate_code}, {"case_number": candidate_code}]},
            {"_id": 1}
        )
        if not existing:
            logger.info("Generated unique case code %s (highest_num=%d, total_count=%d)", candidate_code, highest_num, total_count)
            return candidate_code
        candidate_num += 1
