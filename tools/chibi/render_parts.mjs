// Renders every part of an SVG parts sheet to its own transparent PNG, for the chibi rig (development only).
//
//   node tools/chibi/render_parts.mjs tools/chibi/placeholder/parts.svg tools/chibi/placeholder/parts 4
//   node tools/chibi/render_parts.mjs tools/chibi/fx/fx.svg tools/chibi/fx/parts 4
//
// A part is a <g id="..."> that is a direct child of the <svg> (groups inside <defs> are shared drawings).
// Each PNG is the whole frame (the SVG's size times the scale), so every part stays where it was drawn.
// Needs Node and Playwright with Chromium. Only the placeholder and the effects are drawn this way; a hero
// pack's parts come from an image editor as PNGs, so making a pack needs only Python and Pillow.

import { readFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const [svgPath, outDir, scaleArg] = process.argv.slice(2);
if (!svgPath || !outDir) {
  console.error('usage: node render_parts.mjs <parts.svg> <out dir> [scale]');
  process.exit(2);
}
const scale = Number(scaleArg || 4);
const svg = readFileSync(svgPath, 'utf8');
mkdirSync(outDir, { recursive: true });

const browser = await chromium.launch();
try {
  const page = await browser.newPage({ deviceScaleFactor: scale });
  await page.setContent(`<!doctype html><html><body style="margin:0;background:transparent">${svg}</body></html>`);
  const info = await page.evaluate(() => {
    const root = document.querySelector('svg');
    const box = root.viewBox.baseVal;
    const ids = [...root.children].filter(el => el.tagName === 'g' && el.id).map(el => el.id);
    return { ids, width: box.width, height: box.height };
  });
  await page.setViewportSize({ width: info.width, height: info.height });
  for (const id of info.ids) {
    await page.evaluate(show => {
      for (const el of document.querySelector('svg').children) {
        if (el.tagName === 'g' && el.id) el.style.display = el.id === show ? '' : 'none';
      }
    }, id);
    await page.screenshot({
      path: join(outDir, `${id}.png`), omitBackground: true,
      clip: { x: 0, y: 0, width: info.width, height: info.height },
    });
    console.log(`${id}.png`);
  }
} finally {
  await browser.close();
}
