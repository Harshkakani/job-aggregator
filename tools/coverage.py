"""Print coverage tables from the live Sheet, for PROGRESS.md: python -m tools.coverage"""
import os
from collections import Counter

from dotenv import load_dotenv

from sheets import SheetStore


def table(head, rows):
    print("| " + " | ".join(head) + " |\n|" + "---|" * len(head))
    for row in rows:
        print("| " + " | ".join(str(x) for x in row) + " |")
    print()


def main():
    load_dotenv()
    store = SheetStore(os.environ["GOOGLE_SHEET_ID"])
    store.ensure_tabs()
    jobs, companies, attention = store.read_jobs(), store.read_table("Companies"), store.read_table("Needs Attention")
    active = [c for c in companies if str(c["Active (Y/N)"]).upper() != "N"]
    is_open = [j for j in jobs if j["Status"] == "Open"]
    print(f"{len(jobs)} jobs ({len(is_open)} open); {len(companies)} sources listed, {len(active)} active\n")
    table(["Job category", "Open jobs"], Counter(j["Category"] for j in is_open).most_common())
    ats_jobs = Counter(a for j in is_open for a in str(j["ATS"]).split(", "))
    names = Counter(c["Detected ATS"] for c in active)
    table(["System", "Sources", "Open jobs"], [(k, names.get("unknown" if k == "generic" else k, 0) + (names.get("generic", 0) if k == "generic" else 0), ats_jobs.get(k, 0))
                                              for k in sorted(set(ats_jobs) | set(names) - {"unknown"}, key=lambda k: -ats_jobs.get(k, 0))])
    ok, some = Counter(), Counter()
    for c in active:
        ok[c["Category"]] += str(c["Last status"]).startswith("OK")
        some[c["Category"]] += bool(c["Jobs found"])
    table(["Company group", "Active", "Read OK", "With matching jobs"], [(k, n, ok[k], some[k]) for k, n in Counter(c["Category"] for c in active).most_common()])
    table(["Check Manually", "Sources"], Counter(r["What happened"] for r in store.read_table("Check Manually")).most_common())
    table(["Failure reason", "Sources"], Counter(str(a["Reason"]).split(" - ")[0][:60] for a in attention if a["Type"] == "Failed").most_common(12))


if __name__ == "__main__":
    main()
