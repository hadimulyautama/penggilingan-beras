"""Inside owned driver container: HTTP timer excludes process and parsing cost."""
import asyncio
import hashlib
import json
import sys
import time
import re
import httpx

# Parser is supplied from the already tested native adapter, not product code.
from adapters import Business

def validate(config):
    owner=config['owner']
    assert re.fullmatch(r'g1-serial-[a-f0-9]{12}',owner)
    assert re.fullmatch(re.escape(owner)+r'-leg-[0-9]+-[ab]',config['target'])
    assert config['count'] in (1,8,20,29)
    assert (config['count'],config['warmups']) in {(1,1),(8,8),(20,4),(20,20),(29,4)}
    assert len(config['caps'])==2 and all(len(x)>=8 for x in config['caps'])
    return config

async def run(config):
    validate(config)
    client=httpx.AsyncClient(base_url='http://'+config['target']+':8000',
        cookies=config['cookies'],timeout=25,trust_env=False,follow_redirects=False)
    last=config.get('last_body_mono',0)
    async with client:
        for index in range(config['count']):
            await asyncio.sleep(max(0,last+2.2-time.monotonic()))
            assert time.monotonic()<config['deadline_mono'],'DEADLINE'
            start=time.perf_counter()
            async with asyncio.timeout(min(25,config['deadline_mono']-time.monotonic())):
                async with client.stream('GET','/barang-masuk?status=diterima&batas=20',
                    headers={'X-Barang-Masuk-Cari':'1'}) as response:
                    headers_ms=(time.perf_counter()-start)*1000
                    body=await response.aread()
                    elapsed=(time.perf_counter()-start)*1000
            last=time.monotonic()
            assert response.status_code==200
            assert response.headers['content-type'].split(';')[0]=='text/html'
            assert 0<len(body)<=8*1024*1024
            parser=Business();parser.feed(body.decode('utf-8',errors='strict'));parser.close()
            assert parser.ready and parser.roots=={'results','names','count'}
            business=json.dumps(parser.events,sort_keys=True,ensure_ascii=True)
            for cap in config['caps']:business=business.replace(cap,'[SOURCE_CAP]')
            assert response.headers['x-sql-count'].isdigit()
            assert response.headers['server-timing']
            print('SERIAL_ROW='+json.dumps(dict(index=index,measured=index>=config['warmups'],
                http_ms=elapsed,headers_ms=headers_ms,last_body_mono=last,
                bytes=len(body),raw_body_sha256=hashlib.sha256(body).hexdigest(),
                business_sha256=hashlib.sha256(business.encode()).hexdigest(),
                sql_count=int(response.headers['x-sql-count']),
                server_timing=response.headers['server-timing'])),flush=True)

if __name__=='__main__':
    asyncio.run(run(json.load(sys.stdin)))
