# Account Switching Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an "Account" row to the `ts` results that shows the current Tailscale account; Enter switches to the other account. CLI errors are shown instead of swallowed.

**Architecture:** The pure logic (parsing `tailscale switch --list --json`, picking labels and targets, error text) goes in a new module `tailscale_cli.py` with no ulauncher imports, so it can be unit-tested. `main.py` keeps all ulauncher wiring: it fetches accounts alongside nodes in the existing cache, renders the row, and handles the new Enter actions.

**Tech Stack:** Python 3.10, ULauncher extension API v2, stdlib `unittest` (run with `python3 -m unittest`).

**Spec:** `docs/superpowers/specs/2026-12-04-account-switch-design.md`

## Global Constraints

- UI text stays in English.
- Row order: Status, Account, nodes. The Account row's fuzzy keyword is `account`.
- Row name: `Account: <label>`, where label = `nickname`, falling back to `account`. Description: `<tailnet> · Enter to switch to <other label>`.
- Hide the Account row when fewer than 2 accounts exist, when no account is `selected`, or when `switch --list` fails.
- A permission error suggests `sudo tailscale set --operator=$USER`.
- `tailscale_cli.py` must not import ulauncher.
- Commit only after the user OKs it (user rule). Commit messages follow the repo style (`feat:` / `fix:`) with no attribution lines.

## Review Focus

1. Two accounts where one has an empty `nickname` → the label falls back to `account` and is never blank. (Task 1 test.)
2. The CLI exits non-zero with empty stderr → the error row still says which command failed. (Task 1 test.)
3. A hostname equal to another row's keyword (e.g. a node named `account` or `status`) → fuzzy sort must not crash comparing `ExtensionResultItem`s. (Task 1 test on `fuzzyfinder`.)
4. Logged out: `switch --list` returns accounts but none `selected` → the row is hidden and there is no crash. (Task 1 test on `selected_account`.)
5. Switching while Tailscale is down → the switch runs, the cache is cleared, and the node list re-renders with no stale nodes. (Task 3 manual check.)

---

### Task 1: Pure helpers in `tailscale_cli.py`

**Files:**
- Create: `tailscale_cli.py`
- Modify: `fuzzyfinder.py:146-149` (sort key)
- Test: `tests/__init__.py` (empty), `tests/test_tailscale_cli.py`, `tests/test_fuzzyfinder.py`

**Interfaces:**
- Produces:
  - `class TailscaleAccount(TypedDict): id: str; nickname: str; tailnet: str; account: str; selected: bool`
  - `parse_accounts(raw: str) -> list[TailscaleAccount]` — returns `[]` for invalid JSON, a non-list, or items missing `id`
  - `account_label(acc: TailscaleAccount) -> str`
  - `selected_account(accounts: list[TailscaleAccount]) -> TailscaleAccount | None`
  - `switch_targets(accounts: list[TailscaleAccount]) -> list[TailscaleAccount]` — non-selected accounts, in input order
  - `cli_error_message(command: str, stderr: str) -> str`

- [ ] **Step 1: Write the failing tests** in `tests/test_tailscale_cli.py` (`unittest.TestCase`):
  - `test_parse_accounts_valid`: a 2-item JSON array → 2 dicts with the same fields
  - `test_parse_accounts_invalid`: `"not json"`, `"{}"` and `"null"` each → `[]`
  - `test_label_prefers_nickname`: `{"nickname": "work", "account": "a@x"}` → `"work"`
  - `test_label_falls_back_to_account`: `nickname=""` → `"a@x"`
  - `test_selected_account`: returns the item with `selected=True`; with none selected → `None`
  - `test_switch_targets`: 3 accounts with the 2nd selected → `[1st, 3rd]`
  - `test_error_with_stderr`: `cli_error_message("tailscale switch", "boom\n")` → `"tailscale switch failed: boom"`
  - `test_error_empty_stderr`: `("tailscale up", "")` → `"tailscale up failed"`
  - `test_error_permission_hint`: stderr containing `Access denied` (match case-insensitively; also match `permission denied`) → the message ends with `" — try: sudo tailscale set --operator=$USER"`

  And in `tests/test_fuzzyfinder.py`:
  - `test_tied_unorderable_items_do_not_crash`: two `object()` items with accessor `lambda _: "status"`, query `"st"` → returns 2 items with no `TypeError`

- [ ] **Step 2: Run the tests and confirm they fail**
  Run: `python3 -m unittest discover -s tests -t . -v`
  Expected: ImportError for `tailscale_cli`, and `TypeError` in the fuzzyfinder test.

- [ ] **Step 3: Implement `tailscale_cli.py`** with the signatures above. In `fuzzyfinder.py`, sort with `key=lambda x: x[:3]` (sort_results branch) so ties never compare the items themselves.

- [ ] **Step 4: Run the tests and confirm they pass**
  Run: `python3 -m unittest discover -s tests -t . -v`
  Expected: all OK.

- [ ] **Step 5: Commit** (after the user OKs it)
  `git add tailscale_cli.py fuzzyfinder.py tests && git commit -m "feat: add tailscale account parsing helpers"`

---

### Task 2: Show CLI errors and invalidate cache (existing toggle)

**Files:**
- Modify: `main.py` (`handle_toggle_action`, `render`, the cache fields)

**Interfaces:**
- Consumes: `cli_error_message` (Task 1)
- Produces (on `TailscaleExtension`):
  - `run_cli(args: list[str]) -> str | None` — runs `subprocess.run(args, capture_output=True, text=True, timeout=15)`. Returns `None` on success, otherwise `cli_error_message(" ".join(args), stderr)`. `TimeoutExpired` and `FileNotFoundError` produce messages too.
  - `invalidate_cache() -> None` — sets `_cache_timestamp = 0`
  - `render(query: str | None, error: str | None = None)` — when `error` is set, return a single row (icon `images/offline.png`, name `"Error"`, description = error, `on_enter=DoNothingAction()`)

- [ ] **Step 1: Implement.** `handle_toggle_action` calls `run_cli(["tailscale", "down" | "up"])`, then `invalidate_cache()`, then `check_online()`, then `render(query, error)`. Keep the existing `time.sleep(1)` only on success.
- [ ] **Step 2: Verify the unit tests still pass:** `python3 -m unittest discover -s tests -t . -v` → OK.
- [ ] **Step 3: Manual check** with `./dev.sh`. As a user without operator rights (or after `sudo tailscale set --operator=`), Enter on Status shows an Error row with the operator hint. With rights, the toggle works and the node online flags update right away.
- [ ] **Step 4: Commit** (after the user OKs it): `git commit -am "fix: surface tailscale CLI errors and refresh cache after toggle"`

---

### Task 3: Account row and switching

**Files:**
- Modify: `main.py`

**Interfaces:**
- Consumes: `parse_accounts`, `account_label`, `selected_account`, `switch_targets` (Task 1); `run_cli`, `invalidate_cache`, `render(query, error)` (Task 2)
- Produces:
  - `TailscaleExtension._cache_accounts: list[TailscaleAccount]`, refreshed in `list_nodes()` under the same 10 s cache, from `tailscale switch --list --json`. Any failure → `[]`.
  - `handle_switch_action(account_id: str, query: str | None)`
  - `render_account_picker(query: str | None)`
  - Custom action payloads: `{"action": "switch", "id": <id>, "query": q}` and `{"action": "pick_account", "query": q}`

- [ ] **Step 1: Implement the row in `render`**, inserted after Status. Show it only when `selected_account(...)` is set and `len(switch_targets(...)) >= 1`. With exactly 1 target, Enter → `switch` payload for it, and the description uses its label. With 2 or more targets, Enter → `pick_account`, and the description is `<tailnet> · Enter to choose account`. Icon `images/tailscale.png`, keyword `account`. All custom actions use `keep_app_open=True`.
- [ ] **Step 2: Implement `render_account_picker`**: one row per switch target (name = label, description = tailnet), Enter → `switch` payload.
- [ ] **Step 3: Implement `handle_switch_action`**: `run_cli(["tailscale", "switch", account_id])`, then `invalidate_cache()`, then `check_online()`, then `render(query, error)`. Route both new actions in `ItemEnterEventListener.on_event`.
- [ ] **Step 4: Verify the unit tests still pass:** `python3 -m unittest discover -s tests -t . -v` → OK.
- [ ] **Step 5: Manual check** with `./dev.sh`:
  - `ts` → Status, `Account: <current>`, nodes
  - Enter on Account → the row now shows the other account, and the nodes are the other tailnet's (no 10 s lag)
  - Enter again → back to the original account
  - `ts acc` → the Account row matches
  - Review Focus 5: run `tailscale down`, then switch → the switch succeeds or shows an Error row; either way there is no crash
- [ ] **Step 6: Commit** (after the user OKs it): `git commit -am "feat: switch tailscale account from ulauncher"`
