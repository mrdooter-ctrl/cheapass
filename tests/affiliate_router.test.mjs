// HT-05: deep-link test suite for the build-time affiliate router.
// Run: node --test tests/
// Covers: Discount Electronics via CJ, Blackview via Awin (&ued= encoding), Amazon tag (incl. amzn.to).
// All publisher ids below are fakes. Real ids live only in ~/.config/cheapass-engine/affiliates.env.

import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { loadRouterConfig, routeAffiliateUrl } from '../scripts/affiliate_router.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const cfg = loadRouterConfig();
const FAKE = {
  CJ_DOMAIN: 'www.anrdoezrs.net',
  CJ_PID: '1111111',
  CJ_DISCOUNTELECTRONICS_LINK_ID: '2222222',
  AWIN_AFF_ID: '3333333',
};
const AMAZON_TAG = 'cheapass00-20';

// ---------- shipped config ----------

test('config: approved programmes are mapped with their ids, publisher ids are not in the repo', () => {
  const de = cfg.routes.cj_merchants.merchants['discountelectronics.com'];
  assert.equal(de.advertiser_id, '15351716');
  assert.equal(de.link_id_env, 'CJ_DISCOUNTELECTRONICS_LINK_ID');
  assert.equal(cfg.routes.awin.merchants['blackview.hk'], '90283');
  assert.equal(cfg.routes.amazon.tag, AMAZON_TAG);
  const raw = fs.readFileSync(path.join(ROOT, 'config', 'affiliate-router.json'), 'utf8');
  for (const key of ['CJ_PID', 'AWIN_AFF_ID', 'SOVRN_KEY']) {
    assert.ok(!new RegExp(`"${key}"\\s*:`).test(raw), `${key} must be an env name, never a value key`);
  }
});

// ---------- Discount Electronics via CJ ----------

test('CJ: Discount Electronics deep link has the exact CJ shape and a fully encoded target', () => {
  const r = routeAffiliateUrl(
    'https://discountelectronics.com/refurbished-computers/micro?page=2&utm_source=x#grid',
    'fix_refurb_de_micro',
    cfg,
    FAKE
  );
  assert.equal(r.network, 'cj');
  assert.equal(r.route, 'route2b_cj_merchant');
  assert.equal(
    r.url,
    'https://www.anrdoezrs.net/click-1111111-2222222?url=https%3A%2F%2Fdiscountelectronics.com%2Frefurbished-computers%2Fmicro%3Fpage%3D2&sid=fix_refurb_de_micro'
  );
  const u = new URL(r.url);
  assert.equal(u.searchParams.get('url'), 'https://discountelectronics.com/refurbished-computers/micro?page=2');
  assert.equal(u.searchParams.get('sid'), 'fix_refurb_de_micro');
  assert.equal([...u.searchParams.keys()].join(','), 'url,sid', 'target query must not leak into the CJ query');
});

test('CJ: www. host matches, look-alike hosts do not', () => {
  assert.equal(routeAffiliateUrl('https://www.discountelectronics.com/x/', 's', cfg, FAKE).network, 'cj');
  for (const bad of ['https://discountelectronics.com.evil.example/x', 'https://notdiscountelectronics.com/x']) {
    assert.equal(routeAffiliateUrl(bad, 's', cfg, FAKE).network, 'raw', bad);
  }
});

test('CJ: missing ids fall back to the clean store URL, never a broken link', () => {
  for (const drop of ['CJ_DOMAIN', 'CJ_PID', 'CJ_DISCOUNTELECTRONICS_LINK_ID']) {
    const env = { ...FAKE };
    delete env[drop];
    const r = routeAffiliateUrl('https://discountelectronics.com/refurbished-computers/micro?utm_medium=y', 's', cfg, env);
    assert.equal(r.url, 'https://discountelectronics.com/refurbished-computers/micro', drop);
    assert.equal(r.network, 'cj_raw', drop);
  }
  const off = structuredClone(cfg);
  off.routes.cj_merchants.enabled = false;
  assert.equal(routeAffiliateUrl('https://discountelectronics.com/x', 's', off, FAKE).network, 'cj_raw');
});

test('CJ: sub id with odd characters is encoded, empty sub id leaves an empty sid', () => {
  const r = routeAffiliateUrl('https://discountelectronics.com/x', 'a b&c', cfg, FAKE);
  assert.ok(r.url.endsWith('&sid=a%20b%26c'), r.url);
  const e = routeAffiliateUrl('https://discountelectronics.com/x', undefined, cfg, FAKE);
  assert.ok(!/undefined|null/.test(e.url), e.url);
});

// ---------- Blackview via Awin ----------

test('Awin: Blackview deep link encodes the full target in &ued= and keeps MID 90283', () => {
  const r = routeAffiliateUrl(
    'https://store.blackview.hk/en-us/products/mp80-price?variant=42&utm_campaign=z',
    'fix_ram_bv_mp80',
    cfg,
    FAKE
  );
  assert.equal(r.network, 'awin');
  assert.equal(
    r.url,
    'https://www.awin1.com/cread.php?awinmid=90283&awinaffid=3333333&clickref=fix_ram_bv_mp80&ued=https%3A%2F%2Fstore.blackview.hk%2Fen-us%2Fproducts%2Fmp80-price%3Fvariant%3D42'
  );
  const u = new URL(r.url);
  assert.equal(u.searchParams.get('ued'), 'https://store.blackview.hk/en-us/products/mp80-price?variant=42');
  assert.equal([...u.searchParams.keys()].join(','), 'awinmid,awinaffid,clickref,ued');
  const ued = r.url.split('&ued=')[1];
  assert.ok(!/[?&=#/:]/.test(ued), `ued must be fully percent-encoded: ${ued}`);
});

test('Awin: collection page and bare domain route; look-alikes do not', () => {
  assert.equal(routeAffiliateUrl('https://store.blackview.hk/en-us/collections/mini-pc', 's', cfg, FAKE).network, 'awin');
  assert.equal(routeAffiliateUrl('https://blackview.hk/', 's', cfg, FAKE).network, 'awin');
  for (const bad of ['https://blackview.hk.evil.example/', 'https://fakeblackview.hk/']) {
    assert.equal(routeAffiliateUrl(bad, 's', cfg, FAKE).network, 'raw', bad);
  }
});

test('Awin: no AWIN_AFF_ID falls back to the clean store URL', () => {
  const env = { ...FAKE };
  delete env.AWIN_AFF_ID;
  const r = routeAffiliateUrl('https://store.blackview.hk/en-us/collections/mini-pc?utm_source=a', 's', cfg, env);
  assert.equal(r.url, 'https://store.blackview.hk/en-us/collections/mini-pc');
  assert.equal(r.network, 'raw');
});

test('Awin: unmapped (unapproved) brands are never wrapped', () => {
  for (const raw of ['https://www.gmktec.com/products/x', 'https://www.bee-link.com/x', 'https://www.ugreen.com/x']) {
    assert.equal(routeAffiliateUrl(raw, 's', cfg, FAKE).network, 'raw', raw);
  }
});

// ---------- Amazon ----------

test('Amazon: amzn.to short link gets cheapass00-20 and keeps its path', () => {
  const r = routeAffiliateUrl('https://amzn.to/3abcXYZ', 'fix_thermal_001', cfg, {});
  const u = new URL(r.url);
  assert.equal(u.hostname, 'amzn.to');
  assert.equal(u.pathname, '/3abcXYZ');
  assert.equal(u.searchParams.get('tag'), AMAZON_TAG);
  assert.equal(u.searchParams.get('ascsubtag'), 'fix_thermal_001');
});

test('Amazon: a foreign tag is replaced, never doubled', () => {
  for (const raw of [
    'https://www.amazon.com/dp/B0TEST1234?tag=someoneelse-20',
    'https://amzn.to/3abcXYZ?tag=someoneelse-20',
    'https://www.amazon.com/s?k=ddr4+sodimm&tag=x-20&ref=sr',
  ]) {
    const u = new URL(routeAffiliateUrl(raw, 'x', cfg, {}).url);
    assert.deepEqual(u.searchParams.getAll('tag'), [AMAZON_TAG], raw);
    assert.equal(u.searchParams.get('ref'), null, raw);
  }
});

test('Amazon: search URLs keep the query words', () => {
  const r = routeAffiliateUrl('https://www.amazon.com/s?k=DDR5+SODIMM+32GB', 'fix_ram_001', cfg, {});
  assert.equal(new URL(r.url).searchParams.get('k'), 'DDR5 SODIMM 32GB');
});

// ---------- built pages (guard) ----------

function builtHtml() {
  const out = [];
  for (const dir of ['fix', 'deals', 'q', 'guides', 'bio', 'print-gear']) {
    const d = path.join(ROOT, dir);
    if (!fs.existsSync(d)) continue;
    for (const f of fs.readdirSync(d)) if (f.endsWith('.html')) out.push(path.join(d, f));
  }
  return out;
}

test('built pages: every Amazon link carries tag=cheapass00-20', () => {
  for (const f of builtHtml()) {
    const html = fs.readFileSync(f, 'utf8');
    for (const m of html.matchAll(/href="(https:\/\/(?:www\.|smile\.|m\.)?(?:amazon\.com|amzn\.to)[^"]*)"/g)) {
      const u = new URL(m[1].replace(/&amp;/g, '&'));
      assert.equal(u.searchParams.get('tag'), AMAZON_TAG, `${path.relative(ROOT, f)}: ${m[1]}`);
    }
  }
});
