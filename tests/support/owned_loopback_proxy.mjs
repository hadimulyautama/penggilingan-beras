// Fixture reverse proxy; real TCP hop. Not the production image/edge proxy.
import http from "node:http";
const port=Number(process.env.FIXTURE_PROXY_PORT),target=Number(process.env.FIXTURE_APP_PORT);
if(![port,target].every(x=>Number.isInteger(x)&&x>=1024&&x<=65535)) throw new Error("Invalid owned ports");
const server=http.createServer((req,res)=>{
  const headers={...req.headers,"x-forwarded-proto":"http","x-forwarded-for":"127.0.0.1"};
  const up=http.request({hostname:"127.0.0.1",port:target,path:req.url,method:req.method,headers},r=>{res.writeHead(r.statusCode,r.headers);r.pipe(res);});
  up.on("error",()=>{res.writeHead(502,{"content-type":"text/plain"});res.end("Fixture upstream unavailable");});req.pipe(up);
});
server.listen(port,"127.0.0.1");
for(const sig of ["SIGTERM","SIGINT"])process.on(sig,()=>{server.close(()=>process.exit(0));setTimeout(()=>process.exit(1),3000).unref();});
