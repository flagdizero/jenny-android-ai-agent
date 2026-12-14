# Failure map: mail (apps that read a mailbox)

**What it does.** An app with a `mail` secret reads the user's mailboxes over IMAP
through `ctx.mail`; Jenny reaches it like any other app, with `use_app`. The
connection is opened for one call and closed at its end. Reading never marks a
message as read.

**Where the state lives.** The mailboxes (address, server, port, user, password) are
items of the app's `mail` secret, in the app's keyring outside the workspace, one file
per app. The user adds and removes them in the app's own screen; the app list of the
home says which mailboxes an app has, never a password. There is no log line of a mail call: what
went wrong is the text of the `use_app` answer.

**Names in the logs.** `jenny.apps.functions`: a function that runs by itself
(`every`) and fails leaves `functions of <app> failed to run: <error>`, with the same
error text as below. A call Jenny made is not logged: read the error it returned.

| Symptom | Look for | Likely cause | Tell the user |
|---|---|---|---|
| "No mailbox" | `missing_mailbox: this app has no mailbox yet` | The user never added one, or Jenny was restored on a new phone (mailboxes are in no backup) | Open the app and add the mailbox there; never ask for the password in chat |
| Login refused | `mail_login: the server refused the login for <label>` | Password changed or mistyped; the provider wants an app password (two-step login); IMAP turned off on the provider's side | Open the app and enter the mailbox again with the password; if it is right, check the provider's IMAP and app-password settings |
| Server not reached | `the mail server did not answer in time`, or `mail server:` with a network error | No connection, wrong server name or port, the provider is down | Say since when; check the server name and port in the app |
| Adding a mailbox fails at once | the app shows `busy` | More than 5 mailboxes tried in a minute for that app | Wait a minute and try again |
| Certificate refused | `SSLCertVerificationError` in the error | The server's certificate does not match its name (a wrong host, a self-signed server) | The server name is probably not the provider's IMAP host; Jenny will not connect without a valid certificate |
| `blocked address` | `blocked address: ...` | The server name resolves to the phone itself or to a link-local address | An app cannot reach that address; use the provider's public IMAP host |
| "Unknown mailbox" | `unknown mailbox '<x>': this app has <labels>` | The app has several mailboxes and the call named none, or a wrong one | Not a fault: call again with one of the listed labels |
| Stops halfway through a long job | `at most N mail commands per run` | One call asked the server too many things | Ask for less at a time (a smaller `limit`, one folder) |
| A message comes cut | `truncated: true` in the result | It is over 256 KB or 20,000 characters of text | Say it is cut; attachments are listed and not downloaded |
| A folder is missing | the `folders` answer | Folders the server marks as not selectable are left out | Use the names `folders` gives, as they are |

A mail app cannot wake Jenny or leave her a line to read (`say`, `tell`), and cannot
call any other server: these are rules, not faults. After reading the mail, a turn or
a helper is marked as having read outside content (`mail:<app>`): what it then wants
to send out passes the moderator, as after a web page.
