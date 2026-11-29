"""Conditional process reads; never a cache of customer HTML or permission.

Only skip the expensive composer after the normal session, scope and resource
checks. A primary WAL position plus transaction snapshot is conservative:
unrelated writes can cause an extra read, never hide a committed change.
"""
import hashlib
import hmac
import json
from sqlalchemy import text
from app.database import SessionLocal
from .security import key


async def penanda(request, reader):
    from hmu_tampilan import CAP_ASET
    async with SessionLocal() as db:
        if db.get_bind().dialect.name != 'postgresql':
            return None
        value = await db.scalar(text("""SELECT CASE WHEN pg_is_in_recovery() THEN NULL
            ELSE current_database() || ':' || pg_postmaster_start_time()::text || ':' ||
            pg_current_wal_insert_lsn()::text || ':' || txid_current_snapshot()::text END"""))
    if value is None:
        return None
    # Tabs share the same four authorized panels. Everything else in the URL
    # remains part of the token, along with the account, owner and release.
    query = sorted((k, v) for k, v in request.query_params.multi_items() if k != 'tab_detail')
    payload = json.dumps([CAP_ASET, reader.account_id, reader.pelanggan_id,
                          request.url.path, query, value], separators=(',', ':')).encode()
    return '"pp-' + hmac.new(key(), payload, hashlib.sha256).hexdigest() + '"'


def headers(tag):
    return {'Cache-Control': 'no-store, private', 'Vary': 'Cookie',
            'X-Robots-Tag': 'noindex, nofollow', 'ETag': tag}
