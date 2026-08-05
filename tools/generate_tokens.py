from __future__ import annotations

import secrets


for name in (
    "MASTER_TOKEN",
    "NODE_TOKEN",
    "VIEWER_TOKEN",
    "ADMIN_TOKEN",
):
    print(f"{name}={secrets.token_urlsafe(48)}")
