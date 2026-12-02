#!/usr/bin/env node
/**
 * Build-time 5-Way Affiliate URL Router (deterministic static wrapping; zero client-side JS hijackers).
 *
 * Route 1 - Amazon Direct:        amazon.com  -> tag=cheapass00-20 + ascsubtag={SUB_ID}
 * Route 2 - Woot via CJ:          woot.com    -> https://{CJ_DOMAIN}/click-{PID}-{LINK_ID}?url={ENC_URL}&sid={SUB_ID}
 * Route 2b - CJ merchants:        mapped domains (e.g. discountelectronics.com) -> same CJ deep-link shape,
 *            per-merchant LINK_ID from env. Missing ids -> clean canonical URL (network cj_raw).
 * Route 3 - Walmart via Impact:   walmart.com -> https://{IMP_DOMAIN}/c/{ACCT_ID}/{AD_ID}/{CAMP_ID}?u={ENC_URL}&subId1={SUB_ID}
 *            Fallback while Impact is disabled: Sovrn (if enabled) else clean canonical URL.
 * Route 4 - Awin (allowlist):     mapped domains -> https://www.awin1.com/cread.php?awinmid={MID}&awinaffid={AFF_ID}&clickref={SUB_ID}&ued={ENC_URL}
 * Route 5 - Sovrn fallback:       all other retail domains -> https://sovrn.co?key={SOVRN_KEY}&u={ENC_URL}&cuid={SUB_ID}
 *
 * Secrets (CJ/Impact/Awin/Sovrn ids) are read from process.env, merged with
 * ~/.config/cheapass-engine/affiliates.env (chmod 600, gitignored) when present. Never printed.
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DEFAULT_CONFIG_PATH = path.resolve(__dirname, '..', 'config', 'affiliate-router.json');
const AFFILIATES_ENV_PATH = path.join(os.homedir(), '.config', 'cheapass-engine', 'affiliates.env');

export function loadRouterConfig(configPath = DEFAULT_CONFIG_PATH) {
  return JSON.parse(fs.readFileSync(configPath, 'utf8'));
}

export function loadAffiliateEnv(envPath = AFFILIATES_ENV_PATH, base = process.env) {
  const merged = { ...base };
  try {
    for (const line of fs.readFileSync(envPath, 'utf8').split(/\r?\n/)) {
      const m = line.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$/);
      if (m && m[2] && merged[m[1]] === undefined) merged[m[1]] = m[2].replace(/^['"]|['"]$/g, '');
    }
  } catch {
    /* no affiliates.env yet: fine */
  }
  return merged;
}

export function formatSubId(channel, placement, dealId) {
  const clean = (s) =>
    String(s ?? '')
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '_')
      .replace(/^_+|_+$/g, '') || 'na';
  return `${clean(channel)}_${clean(placement)}_${clean(dealId)}`;
}

export function canonicalizeUrl(rawUrl, stripParams = []) {
  if (typeof rawUrl !== 'string' || !rawUrl.trim()) {
    throw new TypeError('affiliate_router: url must be a non-empty string');
  }
  const parsed = new URL(rawUrl.trim());
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new TypeError(`affiliate_router: only http(s) URLs are allowed, got ${parsed.protocol}`);
  }
  const stripSet = new Set(stripParams.map((p) => p.toLowerCase()));
  for (const key of [...parsed.searchParams.keys()]) {
    if (stripSet.has(key.toLowerCase()) || key.toLowerCase().startsWith('utm_')) {
      parsed.searchParams.delete(key);
    }
  }
  parsed.hash = '';
  return parsed.toString();
}

function hostMatches(hostname, patterns = []) {
  const host = hostname.toLowerCase();
  return patterns.some((pattern) => {
    const p = pattern.toLowerCase();
    if (p.startsWith('*.')) {
      const root = p.slice(2);
      return host === root || host.endsWith(`.${root}`);
    }
    return host === p;
  });
}

function sovrnRoute(cleanUrl, subId, sovrn, env, route) {
  const key = env[sovrn.key_env || 'SOVRN_KEY'];
  if (sovrn.enabled && key) {
    return {
      url: `https://sovrn.co?key=${encodeURIComponent(key)}&u=${encodeURIComponent(cleanUrl)}&cuid=${encodeURIComponent(subId)}`,
      network: 'sovrn',
      route,
      sub_id: subId,
    };
  }
  return null;
}

export function routeAffiliateUrl(rawUrl, subId, config = loadRouterConfig(), env = loadAffiliateEnv()) {
  subId = subId == null ? '' : String(subId);
  const cleanUrl = canonicalizeUrl(rawUrl, config.strip_params || []);
  const u = new URL(cleanUrl);
  const host = u.hostname.toLowerCase();
  const routes = config.routes || {};
  const encUrl = encodeURIComponent(cleanUrl);
  const encSubId = encodeURIComponent(subId);

  // Route 1: Amazon
  if (hostMatches(host, routes.amazon?.domains || ['amazon.com', 'www.amazon.com'])) {
    if (!routes.amazon?.enabled) {
      return { url: cleanUrl, network: 'raw', route: 'route1_amazon_disabled', sub_id: subId };
    }
    u.searchParams.set('tag', routes.amazon.tag || 'cheapass00-20');
    if (subId) u.searchParams.set('ascsubtag', subId);
    return { url: u.toString(), network: 'amazon', route: 'route1_amazon_direct', sub_id: subId };
  }

  // Route 2: Woot via CJ
  if (hostMatches(host, routes.woot_cj?.domains || ['woot.com', '*.woot.com'])) {
    const r = routes.woot_cj || {};
    const domain = env[r.cj_domain_env || 'CJ_DOMAIN'];
    const pid = env[r.pid_env || 'CJ_PID'];
    const linkId = env[r.link_id_env || 'CJ_WOOT_LINK_ID'];
    if (r.enabled && domain && pid && linkId) {
      return {
        url: `https://${domain}/click-${pid}-${linkId}?url=${encUrl}&sid=${encSubId}`,
        network: 'woot_cj',
        route: 'route2_woot_cj',
        sub_id: subId,
      };
    }
    return { url: cleanUrl, network: 'woot_raw', route: 'route2_woot_pending_cj', sub_id: subId };
  }

  // Route 2b: other approved CJ advertisers (domain allowlist -> per-merchant link id env)
  const cjm = routes.cj_merchants || {};
  const cjDomain = Object.keys(cjm.merchants || {}).find((d) => hostMatches(host, [d, `*.${d}`]));
  if (cjDomain) {
    const m = cjm.merchants[cjDomain] || {};
    const domain = env[cjm.cj_domain_env || 'CJ_DOMAIN'];
    const pid = env[cjm.pid_env || 'CJ_PID'];
    const linkId = m.link_id_env ? env[m.link_id_env] : undefined;
    if (cjm.enabled && domain && pid && linkId) {
      return {
        url: `https://${domain}/click-${encodeURIComponent(pid)}-${encodeURIComponent(linkId)}?url=${encUrl}&sid=${encSubId}`,
        network: 'cj',
        route: 'route2b_cj_merchant',
        sub_id: subId,
      };
    }
    return { url: cleanUrl, network: 'cj_raw', route: 'route2b_cj_pending_ids', sub_id: subId };
  }

  // Route 3: Walmart via Impact (fallback: Sovrn if enabled, else clean canonical URL)
  if (hostMatches(host, routes.walmart_impact?.domains || ['walmart.com', 'www.walmart.com'])) {
    const r = routes.walmart_impact || {};
    const domain = env[r.imp_domain_env || 'IMPACT_DOMAIN'];
    const acct = env[r.acct_env || 'IMPACT_ACCT'];
    const ad = env[r.ad_env || 'IMPACT_AD'];
    const camp = env[r.camp_env || 'IMPACT_CAMP'];
    if (r.enabled && domain && acct && ad && camp) {
      return {
        url: `https://${domain}/c/${acct}/${ad}/${camp}?u=${encUrl}&subId1=${encSubId}`,
        network: 'walmart_impact',
        route: 'route3_walmart_impact',
        sub_id: subId,
      };
    }
    const viaSovrn = sovrnRoute(cleanUrl, subId, routes.sovrn || {}, env, 'route3_walmart_sovrn_fallback');
    if (viaSovrn) return viaSovrn;
    return { url: cleanUrl, network: 'walmart_raw', route: 'route3_walmart_pending_impact', sub_id: subId };
  }

  // Route 4: Awin select merchants (domain allowlist -> merchant id)
  const awin = routes.awin || {};
  const awinMids = awin.merchants || {};
  const awinDomain = Object.keys(awinMids).find((d) => hostMatches(host, [d, `*.${d}`]));
  if (awin.enabled && awinDomain) {
    const affId = env[awin.aff_id_env || 'AWIN_AFF_ID'];
    const mid = awinMids[awinDomain];
    if (affId && mid) {
      return {
        url: `https://www.awin1.com/cread.php?awinmid=${encodeURIComponent(mid)}&awinaffid=${encodeURIComponent(affId)}&clickref=${encSubId}&ued=${encUrl}`,
        network: 'awin',
        route: 'route4_awin',
        sub_id: subId,
      };
    }
  }

  // Route 5: Sovrn fallback
  const viaSovrn = sovrnRoute(cleanUrl, subId, routes.sovrn || {}, env, 'route5_sovrn_fallback');
  if (viaSovrn) return viaSovrn;
  return { url: cleanUrl, network: 'raw', route: 'route5_raw_fallback', sub_id: subId };
}

function runSelfTest() {
  const cfg = loadRouterConfig();
  assert.equal(formatSubId('ig', 'bio', '042'), 'ig_bio_042');
  assert.equal(
    canonicalizeUrl('https://www.amazon.com/dp/B0D9?tag=old-20&utm_source=x#top', cfg.strip_params),
    'https://www.amazon.com/dp/B0D9'
  );

  // Config as shipped: only Amazon is live.
  assert.equal(cfg.routes.amazon.enabled, true);
  assert.equal(cfg.routes.woot_cj.enabled, false);
  assert.equal(cfg.routes.walmart_impact.enabled, false);
  assert.equal(cfg.routes.awin.enabled, true);
  assert.deepEqual(Object.keys(cfg.routes.awin.merchants), ['blackview.hk']);
  assert.equal(cfg.routes.cj_merchants.enabled, true);
  assert.equal(cfg.routes.sovrn.enabled, false);

  const amz = routeAffiliateUrl('https://www.amazon.com/dp/B0D9?ref=abc&tag=other-20', 'fix_zigbee_003', cfg, {});
  assert.equal(amz.network, 'amazon');
  assert.ok(amz.url.includes('tag=cheapass00-20'));
  assert.ok(amz.url.includes('ascsubtag=fix_zigbee_003'));

  const wootOff = routeAffiliateUrl('https://computers.woot.com/offers/test-1?utm_campaign=x', 'wootsub_promo_042', cfg, {});
  assert.equal(wootOff.url, 'https://computers.woot.com/offers/test-1');

  // Walmart disabled + Sovrn disabled -> clean canonical URL.
  const wmOff = routeAffiliateUrl('https://www.walmart.com/ip/12345?irgwc=1&utm_source=x', 'ig_bio_042', cfg, {});
  assert.equal(wmOff.url, 'https://www.walmart.com/ip/12345');
  assert.equal(wmOff.route, 'route3_walmart_pending_impact');

  const liveCfg = structuredClone(cfg);
  liveCfg.routes.woot_cj.enabled = true;
  liveCfg.routes.walmart_impact.enabled = true;
  liveCfg.routes.awin.enabled = true;
  liveCfg.routes.awin.merchants = { 'ugreen.com': '12345' };
  liveCfg.routes.sovrn.enabled = true;
  const fakeEnv = {
    CJ_DOMAIN: 'www.anrdoezrs.net',
    CJ_PID: '111',
    CJ_WOOT_LINK_ID: '222',
    IMPACT_DOMAIN: 'goto.walmart.com',
    IMPACT_ACCT: '333',
    IMPACT_AD: '444',
    IMPACT_CAMP: '555',
    AWIN_AFF_ID: '999',
    SOVRN_KEY: 'abckey',
  };

  const wootOn = routeAffiliateUrl('https://computers.woot.com/offers/test-1', 'wootsheet_row_042', liveCfg, fakeEnv);
  assert.equal(
    wootOn.url,
    'https://www.anrdoezrs.net/click-111-222?url=https%3A%2F%2Fcomputers.woot.com%2Foffers%2Ftest-1&sid=wootsheet_row_042'
  );

  const wmOn = routeAffiliateUrl('https://www.walmart.com/ip/12345?irgwc=1', 'ig_bio_042', liveCfg, fakeEnv);
  assert.equal(
    wmOn.url,
    'https://goto.walmart.com/c/333/444/555?u=https%3A%2F%2Fwww.walmart.com%2Fip%2F12345&subId1=ig_bio_042'
  );

  // Walmart disabled but Sovrn enabled -> Sovrn fallback.
  const wmSovrnCfg = structuredClone(liveCfg);
  wmSovrnCfg.routes.walmart_impact.enabled = false;
  const wmSovrn = routeAffiliateUrl('https://www.walmart.com/ip/12345', 'ig_bio_042', wmSovrnCfg, fakeEnv);
  assert.equal(wmSovrn.route, 'route3_walmart_sovrn_fallback');
  assert.equal(
    wmSovrn.url,
    'https://sovrn.co?key=abckey&u=https%3A%2F%2Fwww.walmart.com%2Fip%2F12345&cuid=ig_bio_042'
  );

  // Domain coverage (Dec 1): smile./m. Amazon and amzn.to short links get the tag; any *.walmart.com host is Walmart.
  for (const raw of ['https://smile.amazon.com/dp/B0D9', 'https://m.amazon.com/dp/B0D9?ref_=x', 'https://amzn.to/3abcXYZ']) {
    const r = routeAffiliateUrl(raw, 'fix_zigbee_003', cfg, {});
    assert.equal(r.network, 'amazon', raw);
    assert.equal(new URL(r.url).searchParams.get('tag'), 'cheapass00-20', raw);
    assert.equal(new URL(r.url).searchParams.get('ascsubtag'), 'fix_zigbee_003', raw);
  }
  assert.equal(routeAffiliateUrl('https://amazon.com.evil.example/dp/B0D9', 'x', cfg, {}).network, 'raw');
  for (const raw of ['https://walmart.com/ip/1', 'https://www.walmart.com/ip/1', 'https://grocery.walmart.com/ip/1']) {
    assert.equal(routeAffiliateUrl(raw, 'ig_bio_042', cfg, {}).route, 'route3_walmart_pending_impact', raw);
  }
  assert.equal(routeAffiliateUrl('https://notwalmart.com/ip/1', 'x', cfg, {}).route, 'route5_raw_fallback');
  assert.equal(routeAffiliateUrl('https://grocery.walmart.com/ip/1', 'ig_bio_042', liveCfg, fakeEnv).route, 'route3_walmart_impact');

  // Bad input is refused, never routed.
  for (const bad of ['', '   ', null, undefined, 'mailto:deals@dudcheck.com', 'javascript:alert(1)', 'JavaScript:void(0)', 'data:text/html,x', 'ftp://amazon.com/x', 'not a url']) {
    assert.throws(() => routeAffiliateUrl(bad, 'x', cfg, {}), TypeError, String(bad));
  }

  // Missing subId: link still tagged, no empty ascsubtag/sid/subId1, sub_id is ''.
  for (const missing of [undefined, null, '']) {
    const r = routeAffiliateUrl('https://www.amazon.com/dp/B0D9', missing, cfg, {});
    assert.equal(r.url, 'https://www.amazon.com/dp/B0D9?tag=cheapass00-20');
    assert.equal(r.sub_id, '');
  }
  for (const [raw, net] of [['https://computers.woot.com/offers/t', 'woot_cj'], ['https://www.walmart.com/ip/1', 'walmart_impact'],
    ['https://www.ugreen.com/p/x', 'awin'], ['https://www.newegg.com/p/x', 'sovrn']]) {
    const r = routeAffiliateUrl(raw, undefined, liveCfg, fakeEnv);
    assert.equal(r.network, net, raw);
    assert.ok(!/undefined|null/.test(r.url), r.url);
  }

  const awinOn = routeAffiliateUrl('https://www.ugreen.com/products/x?utm_medium=s', 'fix_nas_007', liveCfg, fakeEnv);
  assert.equal(
    awinOn.url,
    'https://www.awin1.com/cread.php?awinmid=12345&awinaffid=999&clickref=fix_nas_007&ued=https%3A%2F%2Fwww.ugreen.com%2Fproducts%2Fx'
  );

  const sovrnOn = routeAffiliateUrl('https://www.newegg.com/p/N82E168?utm_medium=social', 'wootsub_promo_099', liveCfg, fakeEnv);
  assert.equal(
    sovrnOn.url,
    'https://sovrn.co?key=abckey&u=https%3A%2F%2Fwww.newegg.com%2Fp%2FN82E168&cuid=wootsub_promo_099'
  );

  console.log('AFFILIATE_ROUTER_TESTS_PASS routes=6 sub_ids=5 walmart_fallback=ok domains=ok bad_input=ok missing_subid=ok');
}

if (process.argv.includes('--test')) {
  runSelfTest();
} else if (process.argv[1] && path.resolve(process.argv[1]) === __filename) {
  const args = process.argv.slice(2);
  if (args[0] === '--batch') {
    const payload = JSON.parse(fs.readFileSync(0, 'utf8'));
    const cfgPath = args[1] || DEFAULT_CONFIG_PATH;
    const cfg = loadRouterConfig(cfgPath);
    const env = loadAffiliateEnv();
    const out = payload.map((item) => ({
      id: item.id,
      ...routeAffiliateUrl(item.url, item.sub_id, cfg, env),
    }));
    process.stdout.write(JSON.stringify(out));
  } else {
    console.log('Usage: affiliate_router.js --test | --batch [config_path]');
  }
}
