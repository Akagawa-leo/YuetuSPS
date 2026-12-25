'use strict';
const http = require('http'), fs = require('fs'), path = require('path'), { fileURLToPath } = require('url');
const root = __dirname;
const types = { '.html':'text/html; charset=utf-8', '.js':'text/javascript; charset=utf-8', '.json':'application/json; charset=utf-8', '.csv':'text/csv; charset=utf-8', '.png':'image/png', '.md':'text/markdown; charset=utf-8' };
if (require.main === module) {
  const port = Number(process.env.PORT || process.argv[2] || 8080);
  if (!Number.isInteger(port) || port < 1024 || port > 65535) throw Error('Use a TCP port from 1024–65535.');
  const server = http.createServer((req,res) => {
    try {
      if (req.method !== 'GET' && req.method !== 'HEAD') { res.writeHead(405); res.end(); return; }
      const decoded = decodeURIComponent(new URL(req.url, 'http://localhost').pathname);
      const name = decoded === '/' ? '/CrackLab.html' : decoded;
      const file = path.resolve(root, '.' + name);
      if (!file.startsWith(root + path.sep) || path.basename(file).startsWith('.')) { res.writeHead(404); res.end('Not found'); return; }
      const stat = fs.statSync(file); if (!stat.isFile()) { res.writeHead(404); res.end('Not found'); return; }
      res.writeHead(200, {'Content-Type':types[path.extname(file)] || 'application/octet-stream','Content-Length':stat.size,'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}); if(req.method==='HEAD')res.end();else fs.createReadStream(file).pipe(res);
    } catch { res.writeHead(404); res.end('Not found'); }
  });
  server.on('error', e => { console.error(e.message); process.exitCode = 1; });
  server.listen(port, '127.0.0.1', () => console.log(`http://127.0.0.1:${port}/CrackLab.html`));
}
module.exports = { root };
