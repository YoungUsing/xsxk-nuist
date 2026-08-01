# Third-Party Notices

## airline233/Nuist-xsxk

- Source: <https://github.com/airline233/Nuist-xsxk>
- Copyright: Copyright 2025-2026 airline233
- License: Apache License 2.0; see [`LICENSES/Apache-2.0.txt`](LICENSES/Apache-2.0.txt)
- Affected files: `legacy_app/vpnlogin.py` and `legacy_app/school_websocket.py`

`legacy_app/vpnlogin.py` derives from the upstream VPN SSO client. It has been modified for
this project's transport abstraction, type annotations, error handling, and
packaging.

`legacy_app/school_websocket.py` derives from the upstream WebSocket connection scheme and
result-handling flow. It has been rewritten and extended for explicit lifecycle
management, direct/WebVPN transport switching, structured callbacks, defensive
message parsing, logging, and automated tests.

The upstream work was first incorporated from the repository history beginning
at commit `28674a45644afc077ed80c438a947182ab74f44c`. No endorsement by the
upstream author is implied.
