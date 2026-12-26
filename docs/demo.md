# Live demo script (about 5 minutes)

Prepare: `./setup.sh --no-run`, a model key exported, two terminals and a browser. Remove `runs/demo` and `runs/demo-r2` if they are left from a rehearsal.

| Step | Do | Say |
|---|---|---|
| 1 | Show `examples/kestrel-fx-revenue/alert.json` | One alert: revenue about 4,300 times the usual. Every job reported success. |
| 2 | Terminal 1: `bash scripts/watch-trace.sh runs/demo` | This follows the agent live. |
| 3 | Terminal 2: `uv run sentinel investigate examples/kestrel-fx-revenue --out runs/demo` | Fixed first checks, then competing hypotheses, then read-only tool calls to test them. Code checks each quote, then each edit of the fix. |
| 4 | `uv run sentinel review runs`, open the page | The first screen: what broke, why, what to change, how sure. |
| 5 | Follow an evidence link, then show the patch, risks and rollback | Every claim leads to the text it came from. The patch is proposed, not applied. |
| 6 | Send it back (about a minute): "Were any other dates loaded with wrong rates?" | It continues from the evidence it has and returns as revision 2. |
| 7 | Approve revision 2, then run `git status --short examples` | Approval is recorded. Nothing was changed: an engineer makes the change. |
| 8 | `uv run sentinel tool examples/kestrel-fx-revenue query_warehouse '{"sql": "DROP TABLE raw.orders"}'` | Even when asked directly, the tools refuse to write. |

**If the network or the model fails:** run `uv run sentinel review results` and use the saved package in `level2-send-back` (the Kestrel example, sent back
once and returned as revision 2). Steps 4, 5, 7 and 8 need no model.
