# Team plan: who owns what, and how to put it on GitHub

## Why this matters
The course gives a **zero** to any member with no or unusually few commits, and **each member must explain their part** in the oral defense. So every member should:
1. **Own** one area below: read its files, understand them, and be ready to answer about them.
2. **Commit those files to GitHub from their own account.**

## Who owns what

| Member | Area | Files they commit |
|---|---|---|
| Yasser Moussa | Network & transport | `server/__init__.py`, `server/main.py`, `server/ws_handler.py`, `server/chat_hub.py`, `server/context.py`, `start.bat`, `requirements.txt` |
| Omar Ibrahim | Application-layer protocols | `server/protocols/` (all 4 files), `client/js/protocols/` (all 3 files), `tests/test_protocols.py`, `tests/js_codec_check.mjs` |
| Ahmed Atef | Accounts, database, groups | `server/database.py`, `server/auth.py`, `server/http_api.py`, `tests/__init__.py`, `tests/test_server.py` |
| Omar Kamal | Phone app, dashboard, performance | `client/index.html`, `client/css/`, `client/js/app.js`, `client/js/api.js`, `client/js/connection.js`, `client/dashboard.html`, `client/js/dashboard.js`, `server/metrics.py`, `bench/` |
| Everyone | Documents | `README.md`, `docs/`, `.gitignore`: split edits so each member commits some |

## Putting it on GitHub (step by step)

**Repository (already created, private):** https://github.com/YasserMousaa/csen503-relay-chat

**Yasser (once):** on the repository page: **Settings** → **Collaborators** → **Add people** → add the other 3 members' GitHub usernames (and later the TA, so they can see the private repository).

**Every member (on their own laptop):**
1. Install Git (git-scm.com) and log in to GitHub when asked.
2. Clone the repository: on its GitHub page press the green **Code** button → copy the link → in a terminal:
   ```
   git clone https://github.com/YasserMousaa/csen503-relay-chat.git
   cd csen503-relay-chat
   ```
3. Copy **only your files** (table above) from the shared project folder into the cloned folder, keeping the same sub-folders.
4. Commit and push:
   ```
   git add <your files>
   git commit -m "Add <short description of your part>"
   git pull --rebase
   git push
   ```
5. Prefer several small commits (e.g. one per file, or one per improvement) over one huge commit.

**Tip:** after everyone has pushed, one member clones the repo fresh and runs `python -m unittest -v` to make sure nothing is missing.
