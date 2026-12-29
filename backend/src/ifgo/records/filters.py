"""浏览索引的只读条件，不逐份读谱。在独立线程中按日期和文件名稳定分页。"""

import re
from datetime import date


def result_kind(value: str) -> str:
    result = value.strip().upper()
    if result.startswith(("B+", "W+")):
        return result[0]
    return "draw" if result in {"0", "DRAW", "JIGO"} else "unknown"


def day(value: str) -> str:
    match = re.fullmatch(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", value.strip())
    if match is None:
        return ""
    try:
        return date(*map(int, match.groups())).isoformat()
    except ValueError:
        return ""


def matching(rows, jobs, *, player="", since="", until="", size=0, winner="", analysis=""):
    needle = player.strip().casefold()
    result = []
    for row in rows:
        if size and size != row["size"]:
            continue
        if needle and not any(needle in row[side].casefold() for side in ("black", "white")):
            continue
        if winner and winner != result_kind(row["result"]):
            continue
        stamp = day(row["date"])
        if (since or until) and (
            not stamp or (since and stamp < since) or (until and stamp > until)
        ):
            continue
        current = jobs.get((row["file"], row["record_version"]))
        if current == "done" and not row["analyzed"]:
            current = None
        status = current or ("done" if row["analyzed"] else "none")
        if analysis and status != analysis:
            continue
        result.append((stamp, row["file"], {**row, "analysis_status": status}))
    result.sort(key=lambda item: item[:2], reverse=True)
    return [item[-1] for item in result]
