"""Eligibility of the Git interval (wrong, right], independent of CI outcomes."""

MAX_FILES = 25
MERGE_FILE_LIMIT = 8
MIN_TOTAL_CHANGES = 3
MAX_TOTAL_CHANGES = 1200
MAX_COMMITS_DEFAULT = 4
MAX_COMMITS_STREAK = 6
POLICY = f"linear-{MAX_FILES}-merge-{MERGE_FILE_LIMIT}-commits-{MAX_COMMITS_DEFAULT}-changes-{MAX_TOTAL_CHANGES}"
OLD_RANGE_REASON = "unrelated or oversized diff"


def file_reason(files, has_merge, *, total_changes=None, total_commits=None, max_commits=MAX_COMMITS_DEFAULT):
    if not 1 <= files <= MAX_FILES:
        return f"commit range changes zero or more than {MAX_FILES} files"
    if has_merge and files > MERGE_FILE_LIMIT:
        return "commit range exceeds merge file limit"
    if total_commits is not None and not 1 <= total_commits <= max_commits:
        return f"commit range exceeds {max_commits} commits"
    if total_changes is not None and not MIN_TOTAL_CHANGES <= total_changes <= MAX_TOTAL_CHANGES:
        return f"commit range total line changes outside [{MIN_TOTAL_CHANGES}, {MAX_TOTAL_CHANGES}]"
    return None


def compare_reason(compare, fetch_page, *, max_commits=MAX_COMMITS_DEFAULT):
    if compare["status"] != "ahead":
        return "wrong commit is not an ancestor"
    files_list = compare["files"]
    files = len(files_list)
    total_changes = sum(int(f.get("changes", int(f.get("additions", 0)) + int(f.get("deletions", 0)))) for f in files_list)
    total = compare["total_commits"]
    if total < 1:
        raise ValueError("missing compared commits")
    reason = file_reason(files, False, total_changes=total_changes, total_commits=total, max_commits=max_commits)
    if reason or files <= MERGE_FILE_LIMIT:
        return reason
    commits = compare["commits"]
    if len(commits) != total:
        commits = []
        for page in range(1, (total + 99) // 100 + 1):
            commits.extend(fetch_page(page)["commits"])
        if len({c["sha"] for c in commits}) != total:
            raise ValueError("incomplete comparison history")
    if any(not c.get("parents") for c in commits):
        raise ValueError("missing compared commit parents")
    return file_reason(files, any(len(c["parents"]) > 1 for c in commits),
                       total_changes=total_changes, total_commits=total, max_commits=max_commits)
