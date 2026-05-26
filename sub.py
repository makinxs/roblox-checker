import sys
import re
import requests
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

OUTPUT_FILE = "subs.txt"
CHECK_FILE  = "subs_check.txt"
CONCURRENCY = 30

FILL_ORDER = "abcdefghijklmnopqrstuvwxyz0123456789"

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept":     "application/json",
}


# ── variant generation ─────────────────────────────────────────────────────────

def generate_subs(base: str) -> list[tuple[str, int, str]]:
    """
    For every position in `base`, try replacing it with each char in FILL_ORDER.
    Skip the replacement if it's identical to the original character.
    Returns list of (candidate, position, original_char).
    """
    base = base.lower()
    results = []
    for i, orig in enumerate(base):
        for ch in FILL_ORDER:
            if ch == orig:
                continue
            candidate = base[:i] + ch + base[i+1:]
            results.append((candidate, i, orig))
    return results


# ── network ────────────────────────────────────────────────────────────────────

def check_username(username: str) -> tuple[str, str]:
    url    = "https://auth.roblox.com/v1/usernames/validate"
    params = {"birthday": "2000-01-01", "context": "Signup", "username": username}
    for attempt in range(2):
        try:
            resp = requests.get(url, params=params, headers=HEADERS, timeout=5)
            if resp.status_code == 200:
                code = resp.json().get("code", -1)
                if code == 0:   return username, "available"
                elif code == 1: return username, "taken"
                else:           return username, "invalid"
            elif resp.status_code == 429:
                time.sleep(3 * (attempt + 1))
            else:
                return username, "error"
        except requests.exceptions.Timeout:
            return username, "timeout"
        except Exception:
            time.sleep(0.5)
    return username, "error"


# ── logging ────────────────────────────────────────────────────────────────────

def log_available(username: str, base: str, pos: int, orig: str) -> None:
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    new_char  = username[pos]
    with open(OUTPUT_FILE, "a") as f:
        f.write(f"[{timestamp}] {username:<12} (base: {base}  pos {pos}: '{orig}'→'{new_char}')\n")


def log_unverified(username: str, reason: str) -> None:
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(CHECK_FILE, "a") as f:
        f.write(f"[{timestamp}] {username}  ({reason})\n")


# ── run ────────────────────────────────────────────────────────────────────────

def run_base(base: str) -> None:
    if not (3 <= len(base) <= 20):
        print(f"  '{base}' is not a valid length (3-20 chars) — skipping.")
        return

    variants = generate_subs(base)
    total    = len(variants)

    print(f"\n  Base: '{base}'  →  {total} substitution variants to check")
    print(f"  ({len(base)} positions × up to 35 chars each)")
    print(f"  {'-'*52}")

    checked  = 0
    found    = 0
    timeouts = 0

    with ThreadPoolExecutor(max_workers=CONCURRENCY) as executor:
        futures = {
            executor.submit(check_username, candidate): (candidate, pos, orig)
            for candidate, pos, orig in variants
        }
        for future in as_completed(futures):
            candidate, pos, orig = futures[future]
            username, status = future.result()
            checked += 1

            if status == "available":
                found += 1
                log_available(username, base, pos, orig)
                new_char = username[pos]
                print(f"  + {username:<12} AVAILABLE  pos {pos}: '{orig}'→'{new_char}'  ({checked}/{total})")
            elif status in ("timeout", "error"):
                timeouts += 1
                log_unverified(username, status)
                print(f"  ? {username:<12} [{status}] — saved to {CHECK_FILE}")
            else:
                print(f"  . {username:<12} {status}  ({checked}/{total})", end="\r")

    print(f"\n  Done '{base}' — checked: {checked}  found: {found}  unverified: {timeouts}")


def main(bases: list[str]) -> None:
    print("=" * 56)
    print("  Roblox Single-Char Substitution Checker")
    print(f"  Substitution order: a-z then 0-9")
    print(f"  Output:     {OUTPUT_FILE}")
    print(f"  Unverified: {CHECK_FILE}")
    print("=" * 56)

    for base in bases:
        run_base(base)

    print("\n  All done.")


# ── retry mode ─────────────────────────────────────────────────────────────────

def retry_mode() -> None:
    print("=" * 56)
    print(f"  Retry Mode — re-checking {CHECK_FILE}")
    print("=" * 56)

    try:
        with open(CHECK_FILE) as f:
            lines = f.readlines()
    except FileNotFoundError:
        print(f"  {CHECK_FILE} not found — nothing to retry.")
        return

    username_re = re.compile(r"\]\s+(\w+)\s+\(")
    usernames = [m.group(1) for line in lines if (m := username_re.search(line))]

    if not usernames:
        print("  No usernames found to retry.")
        return

    print(f"  Found {len(usernames)} unverified username(s) — retrying...\n")

    still_unverified    = []
    confirmed_available = []
    confirmed_taken     = []

    with ThreadPoolExecutor(max_workers=min(CONCURRENCY, len(usernames))) as executor:
        futures = {executor.submit(check_username, u): u for u in usernames}
        for future in as_completed(futures):
            username, status = future.result()
            if status == "available":
                confirmed_available.append(username)
                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                with open(OUTPUT_FILE, "a") as f:
                    f.write(f"[{timestamp}] {username:<12} (from retry)\n")
                print(f"  + {username:<12} AVAILABLE — added to {OUTPUT_FILE}")
            elif status in ("taken", "invalid"):
                confirmed_taken.append(username)
                print(f"  - {username:<12} {status}")
            else:
                still_unverified.append(username)
                print(f"  ? {username:<12} still erroring — keeping in {CHECK_FILE}")

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(CHECK_FILE, "w") as f:
        for u in still_unverified:
            f.write(f"[{timestamp}] {u}  (retry-failed)\n")

    print()
    print("=" * 56)
    print(f"  Available:      {len(confirmed_available)} — added to {OUTPUT_FILE}")
    print(f"  Taken/invalid:  {len(confirmed_taken)} — removed")
    print(f"  Still erroring: {len(still_unverified)} — kept in {CHECK_FILE}")
    print("=" * 56)


# ── entry ──────────────────────────────────────────────────────────────────────

def usage() -> None:
    print("Usage:")
    print("  python3 checker_subs.py <username> [username2] ...")
    print("  python3 checker_subs.py --retry")
    print()
    print("Examples:")
    print("  python3 checker_subs.py mu7aw")
    print("  python3 checker_subs.py mu7aw xr2ab do1kz")
    print("  python3 checker_subs.py --retry")
    print()
    print("How it works:")
    print("  For each position in the username, every a-z/0-9 char is tried")
    print("  while the rest of the name stays the same.")
    print("  'mu7aw' (5 chars) → 5 × 35 = 175 variants checked.")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        usage()
    elif "--retry" in args:
        try:
            retry_mode()
        except KeyboardInterrupt:
            print("\nStopped.")
    else:
        try:
            main(args)
        except KeyboardInterrupt:
            print("\nStopped.")
