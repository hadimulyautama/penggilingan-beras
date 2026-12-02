"""One read snapshot for one catalogue call, never a writer or shared cache.

The original inventory/permission readers remain authoritative. Reusing their
results only avoids recalculating the same SKU/owner and location for every
candidate. The snapshot is removed before the caller can submit a transfer.
"""
from functools import wraps

_KEY='transfer_catalog_read_snapshot'
_MISSING=object()


def katalog_read(fn):
    @wraps(fn)
    async def wrapped(db,*args,**kwargs):
        previous=db.info.get(_KEY,_MISSING)
        db.info[_KEY]={}
        try:return await fn(db,*args,**kwargs)
        finally:
            if previous is _MISSING:db.info.pop(_KEY,None)
            else:db.info[_KEY]=previous
    return wrapped


async def once(db,key,read):
    snapshot=db.info.get(_KEY)
    if snapshot is None or db.new or db.dirty or db.deleted:return await read()
    if key not in snapshot:snapshot[key]=await read()
    return snapshot[key]


async def many(db,key,statement):
    async def load():return list((await db.scalars(statement)).all())
    return await once(db,key,load)
