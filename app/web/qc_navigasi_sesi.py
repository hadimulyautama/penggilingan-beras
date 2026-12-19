"""Pinjam sesi baca lencana hanya selama render detail QC Sosoh.

Tidak menyimpan keputusan izin atau hasil kueri. Sesi milik pemanggil,
aktor dan task harus sama; konteks anak tidak boleh meminjamnya.
"""
import asyncio
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass
class _Lingkup:
    db: object
    user: object
    actor: tuple
    task: object
    active: bool = True


_lingkup = ContextVar('qc_detail_navigation_read_session', default=None)


def _actor(user):
    return (type(user), getattr(user, 'id', None), getattr(user, 'role', None),
            getattr(user, 'default_warehouse_id', None))


@contextmanager
def pinjam(db, user):
    state = _Lingkup(db, user, _actor(user), asyncio.current_task())
    token = _lingkup.set(state)
    try:
        yield
    finally:
        state.active = False
        _lingkup.reset(token)


@asynccontextmanager
async def baca_gudang(user, factory):
    state = _lingkup.get()
    if (state is not None and state.active and state.user is user
            and state.actor == _actor(user)
            and state.task is asyncio.current_task()
            and not any(getattr(state.db, n, ()) for n in ('new', 'dirty', 'deleted'))):
        yield state.db
    else:
        async with factory() as db:
            yield db


def untuk_detail(request):
    import os
    from app.web.portal.scope import is_customer_read
    return (request.method == 'GET'
            and request.url.path.startswith('/riwayat-qc/beras-hasil-sosoh/')
            and not is_customer_read(request)
            and os.environ.get('PADIFLOW_QC_DETAIL_NAV_SESSION', '1') == '1')
