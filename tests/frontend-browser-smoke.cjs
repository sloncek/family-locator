const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const root = path.resolve(__dirname, '..');
const frontend = path.join(root, 'custom_components', 'family_locator', 'frontend');

async function run() {
  const server = http.createServer((req, res) => {
    const rel = req.url.split('?')[0];
    if (rel === '/') {
      res.setHeader('Content-Type', 'text/html');
      res.end(`<!doctype html><html><head><link rel="stylesheet" href="/maplibre-gl.css"></head><body>
        <div id="a" style="width:500px;height:300px"></div><div id="b" style="width:500px;height:300px"></div>
        <script type="module">
          const ml = await import('/maplibre-gl.mjs');
          const common = { center: [0, 0], zoom: 1, style: { version: 8, sources: {}, layers: [] } };
          window.maps = [new ml.default({ ...common, container: 'a' }), new ml.default({ ...common, container: 'b' })];
          window.mapReady = true;
        </script></body></html>`);
      return;
    }
    const file = rel === '/maplibre-gl.css'
      ? path.join(frontend, 'maplibre-gl.css')
      : rel === '/maplibre-gl.mjs'
        ? path.join(frontend, 'maplibre-gl.mjs')
        : rel === '/maplibre-gl-shared.mjs'
          ? path.join(frontend, 'maplibre-gl-shared.mjs')
          : rel === '/maplibre-gl-worker.mjs'
            ? path.join(frontend, 'maplibre-gl-worker.mjs')
            : null;
    if (!file) {
      res.writeHead(404);
      res.end();
      return;
    }
    res.setHeader('Content-Type', file.endsWith('.css') ? 'text/css' : 'text/javascript');
    fs.createReadStream(file).pipe(res);
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const port = server.address().port;
  const browser = await chromium.launch({
    headless: true,
    args: ['--enable-webgl', '--use-gl=swiftshader'],
  });
  const page = await browser.newPage();
  const external = [];
  page.on('request', (req) => {
    if (!req.url().startsWith(`http://127.0.0.1:${port}/`)) external.push(req.url());
  });
  await page.goto(`http://127.0.0.1:${port}/`);
  await page.waitForFunction(() => window.mapReady === true, null, { timeout: 30000 });
  if (external.length) throw new Error(`external requests: ${external.join(', ')}`);
  await browser.close();
  await new Promise((resolve) => server.close(resolve));
  console.log('Browser smoke passed: local MapLibre modules loaded for two maps.');
}

run().catch((err) => { console.error(err); process.exit(1); });
