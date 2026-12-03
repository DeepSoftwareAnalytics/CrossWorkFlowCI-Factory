"""Eligibility of the Git interval (wrong, right], independent of CI outcomes."""

MAX_FILES = 30
MERGE_FILE_LIMIT = 8
POLICY = f"linear-{MAX_FILES}-merge-{MERGE_FILE_LIMIT}"
OLD_RANGE_REASON = "unrelated or oversized diff"


def file_reason(files, has_merge):
    if not 1 <= files <= MAX_FILES:
        return "commit range changes zero or more than 30 files"
    if has_merge and files > MERGE_FILE_LIMIT:
        return "commit range exceeds merge file limit"
    return None


def compare_reason(compare, fetch_page):
    if compare["status"] != "ahead":
        return "wrong commit is not an ancestor"
    files = len(compare["files"])
    reason = file_reason(files, False)
    if reason or files <= MERGE_FILE_LIMIT:
        return reason
    commits = compare["commits"]
    total = compare["total_commits"]
    if total < 1:
        raise ValueError("missing compared commits")
    if len(commits) != total:
        commits = []
        for page in range(1, (total + 99) // 100 + 1):
            commits.extend(fetch_page(page)["commits"])
        if len({c["sha"] for c in commits}) != total:
            raise ValueError("incomplete comparison history")
    if any(not c.get("parents") for c in commits):
        raise ValueError("missing compared commit parents")
    return file_reason(files, any(len(c["parents"]) > 1 for c in commits))
