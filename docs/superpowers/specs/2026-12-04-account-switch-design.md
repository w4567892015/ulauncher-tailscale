# Account switching — design

## Why
The user switches between a work and a personal Tailscale account (two tailnets) and wants to do it from ULauncher instead of a terminal. Being able to see which tailnet is active is part of the value.

## Goals
- Add an "Account" row to the `ts` results that shows the current account. Pressing Enter opens a list of accounts to pick from.
- After a switch, the node list reflects the new tailnet right away.
- When `switch`, `up` or `down` fails, show the error instead of swallowing it.

## Non-goals
- Logging in, adding, removing or renaming accounts.
- A separate keyword for accounts.

## Approaches
- **A (chosen):** an Account row in `ts` below Status. Enter switches to the other account directly. With more than 2 accounts, Enter shows a list to pick from. Two keystrokes, and the current tailnet is always visible. It costs one result slot.
- B: a separate keyword (`tsa`) that lists accounts. Leaves `ts` untouched, but there is an extra keyword to remember and the current account is not visible.
- C: a "Switch to X" row for each account, found by fuzzy search. For only two accounts it is no better than A, and it adds noise to node searches.

## Design
- **Data:** `tailscale switch --list --json` returns `[{id, nickname, tailnet, account, selected}]`. It is fetched and cached together with the nodes (same 10 s cache).
- **Row** (order: Status, Account, nodes):
  - name: `Account: <label>`, where label = `nickname`, falling back to `account`
  - description: `<tailnet> · Enter to choose account`
  - fuzzy keyword: `account`
- **Enter:** always renders a picker listing every account. *(Changed 2026-12-04 at the user's request; it used to switch directly when there were exactly 2.)*
  - current account: `✓ <label>`, description `<tailnet> · current`; Enter goes back to the main list
  - other accounts: `<label>`, description `<tailnet>`; Enter runs `tailscale switch <id>`
  - with no other accounts, the picker falls back to the main list
- **After a switch:** invalidate the node/account cache, re-check online state, re-render with the same query.
- **Hidden when:** only one account is logged in, or `switch --list` fails (e.g. an older Tailscale without the command). *(Builder's call: no point spending a slot on it otherwise.)*
- **Errors:** if `switch`/`up`/`down` exits non-zero, render a single error row with the command's stderr. When the error is about permissions, the row also suggests `sudo tailscale set --operator=$USER`. This applies to the existing toggle too.
- UI text stays in English, to match the existing rows.

## Constraints
- `tailscale switch` is marked alpha upstream and may change. The parsing is kept in one function.
- Same permission requirements as `up`/`down`.

## Left to the builder
- Exact error text, and whether to add a subprocess timeout.
- Testing: the repo has no test setup. Pure parsing/selection logic can be unit-tested; the rest is verified manually with `dev.sh`.
