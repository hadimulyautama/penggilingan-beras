"""Real HTTP + WebKit on owned loopback, same PG execution namespace."""
import asyncio,socket
from contextlib import asynccontextmanager
from urllib.parse import urlsplit
from playwright.async_api import async_playwright
from tests.profil_browser import mesin,konteks

@asynccontextmanager
async def browser(client,width):
    import uvicorn
    from app.main import app
    sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(128)
    base=f'http://127.0.0.1:{sock.getsockname()[1]}'
    # The owning test already started the real writer. Do not start scheduler/providers.
    server=uvicorn.Server(uvicorn.Config(app,lifespan='off',log_level='error',timeout_graceful_shutdown=2))
    task=asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(100):
            if server.started:break
            if task.done():await task
            await asyncio.sleep(.02)
        assert server.started
        async with async_playwright() as pw:
            b=await mesin(pw).launch()
            try:
                page=await b.new_page(**konteks(pw,width,1000));page.fixture_base=base
                errors=[];page.on('pageerror',lambda e:errors.append(e.stack or str(e)))
                await page.context.add_cookies([dict(name=c.name,value=c.value,url=base) for c in client.cookies.jar])
                async def isolated(route):
                    if urlsplit(route.request.url).netloc==urlsplit(base).netloc:await route.continue_()
                    else:await route.abort()
                await page.route('**/*',isolated)
                yield page
                assert not errors,errors
            finally:await b.close()
    finally:
        server.should_exit=True
        await asyncio.wait_for(task,8)
        sock.close()
