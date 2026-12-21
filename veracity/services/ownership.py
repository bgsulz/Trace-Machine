"""Let whoever checked an image delete it later, without accounts.

The browser that ran a check gets a key for that one report and keeps it in
its local history. Report pages never include the key, so having a link is not
enough to delete someone's image.
"""

import hashlib
import hmac

from flask import current_app

from .openai_verify_service import is_owner


def delete_key(analysis_id: str) -> str:
    secret = str(current_app.config["SECRET_KEY"]).encode()
    return hmac.new(secret, f"delete:{analysis_id}".encode(), hashlib.sha256).hexdigest()


def may_delete(analysis_id: str, key: str | None) -> bool:
    if key and hmac.compare_digest(key.encode(), delete_key(analysis_id).encode()):
        return True
    return is_owner(analysis_id)
