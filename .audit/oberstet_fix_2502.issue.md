Issue:    crossbario/crossbar#2502
Title:    Opening handshake: one authentication attempt per connection, and a login timeout
URL:      https://github.com/crossbario/crossbar/issues/2502
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-26T12:47:29Z
Comments: 0
Frozen:   2026-12-26T13:03:06Z by `just new-branch`
SHA-256:  b445648256e792d9ce567379367f29950522604d1d4e21f7fe971ebe7048c7a9 (of everything below the line)

---

The WAMP opening handshake should be stricter, in the router and in the proxy worker:

- A client gets one attempt to authenticate per connection: one `HELLO`, and one `AUTHENTICATE` for a `CHALLENGE`. Any other message is answered with `ABORT` (`wamp.error.protocol_violation`).
- After an `ABORT` the connection is closed, and dropped if the client does not close it within 5 seconds. Results of an authenticator which arrive later are discarded.
- A connection is dropped if the client has not joined a realm in time. This is a new option `login_timeout` (in ms) of WebSocket and RawSocket transports, with a default of 30 seconds, and `0` disables it.

After `GOODBYE`, a client can still join again on the same connection to a router.

**This changes behaviour:** a client which wants to try again after a failed login has to connect again.

Checklist

- [ ] router and proxy worker
- [ ] option `login_timeout`, with config check and docs
- [ ] tests
- [ ] changelog

_Note: This issue was drafted with AI assistance (Claude Code)._


---

## Comments at freeze (0)

