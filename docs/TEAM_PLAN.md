# Team commit order

Use the shared GitHub repository. Each student uses their own account and commits files or changes that reflect their contribution. If work was shared, credit the contributors in the relevant commit or pull request. Pull the latest main branch before starting each handoff.

| Order | Owner | Files |
|---|---|---|
| 1 | Omar Ibrahim | `server/protocols/`, `client/js/protocols/`, `tests/test_protocols.py`, `tests/js_codec_check.mjs`. |
| 2 | Ahmed Atef | `server/auth.py`, `server/database.py`, `server/http_api.py`, and the account and group changes in `tests/test_server.py`. |
| 3 | Omar Kamal | `client/index.html`, `client/dashboard.html`, `client/css/`, `client/js/app.js`, `client/js/api.js`, `client/js/connection.js`, `client/js/dashboard.js`, `server/metrics.py`, `bench/`, and the generated benchmark results. The codec folders are already in step 1. |
| 4 | Yasser Moussa | `server/__init__.py`, `server/main.py`, `server/context.py`, `server/chat_hub.py`, `server/ws_handler.py`, `requirements.txt`, `start.bat`, `.gitignore`, and the test package marker in tests/__init__.py and the transport changes in `tests/test_server.py`. |
| 5 | Team | Finish `README.md` and `docs/`, including the design PDF and its source. Assign each edit to its actual author. Verify the final repo from a fresh clone and give Hana Aly access. |

For files shared by multiple students, include each student’s changes in their own commit. For example, Ahmed can commit the account and group tests first and Yasser can add the transport tests later. This order builds up the components before the server and client are integrated. Run `python -m unittest -v` once all components and tests have landed. Every member should be ready to locate their code and explain how it works in the oral defense.

