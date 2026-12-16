# Failure map: other Jennys

**What it does.** Two Jennys of the same user, paired once with a code, talk directly
over Tailscale: questions (`peer_ask`), requests to act, and the line (the user's
own words passed to the other Jenny). Messages wait in an outbox until the other side
acknowledges them.

**Where the state lives.** The pairing secret is in `<runtime root>/peers/` (never
in the logs); the outbox, the last error and the last time each Jenny was reached are
in `state.sqlite`. The report says when messages are waiting and why.

**Names in the logs.** `jenny.peers.link`, `jenny.peers.questions`,
`jenny.peers.acting`, `jenny.peers.line`, `jenny.channels.ws_remote`.

| Symptom | Look for | Likely cause | Tell the user |
|---|---|---|---|
| Questions are not answered | report: `N message(s) waiting for <name>` with the last error | The other phone is off, Tailscale is down on either side, or the other Jenny is not running | Check that both phones are on Tailscale; messages leave by themselves when it comes back |
| Pairing fails | `peers: wrong pairing code`, `pairing not confirmed by the other Jenny` | Expired or mistyped code | Start the pairing again |
| Refused proof | `peers: failed proof from <name>` | The pair secret differs (one side re-paired) | Unpair on both and pair again |
| A request was refused | `peers: <name> asked something, refused` | That Jenny is not allowed to ask or act here | It is a setting on this phone (Other Jennys) |
| A request was done only in part | `moderator: STOP` in the `peer:<id>:act` run | The moderator stopped an action it did not find in the request (see `moderator.md`) | What was stopped; there is no Allow button, and no Unlock button either: nobody is in front on that phone |
| An answer arrived but is not shown | `peers: an answer from <name> arrived with nowhere to show it` | The question expired or its chat is gone | Ask again |

Jenny's logs never travel to another Jenny: `debug` refuses in a turn for another Jenny.
