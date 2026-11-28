#!/usr/bin/env node
/**
 * Build-time 4-Way Affiliate URL Router (deterministic static wrapping; zero client-side JS hijackers).
 *
 * Route 1 - Amazon Direct (LIVE):     amazon.com -> tag=cheapass00-20 + ascsubtag={SUB_ID}
 * Route 2 - Woot Direct (CJ):         woot.com   -> https://{CJ_DOMAIN}/click-{PID}-{LINK_ID}?url={ENC_URL}&sid={SUB_ID}
 * Route 3 - Walmart Direct (Impact):  walmart.com -> https://{IMP_DOMAIN}/c/{ACCT}/{AD}/{CAMP}?u={ENC_URL}&subId1={SUB_ID}
 * Route 4 - Fallback (Sovrn):         other retail domains -> https://sovrn.co?key={SOVRN_KEY}&u={ENC_URL}&cuid={SUB_ID}
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DEFAULT_CONFIG_PATH = path.resolve(__dirname, '..', 'config', 'affiliate-router.json');

export function loadRouterConfig(configPath = DEFAULT_CONFIG_PATH) {
  return JSON.parse(fs.readFileSync(configPath, 'utf8'));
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
  const parsed = new URL(rawUrl);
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

export function routeAffiliateUrl(rawUrl, subId, config = loadRouterConfig(), env = process.env) {
  const cleanUrl = canonicalizeUrl(rawUrl, config.strip_params || []);
  const u = new URL(cleanUrl);
  const host = u.hostname.toLowerCase();
  const routes = config.routes || {};
  const encUrl = encodeURIComponent(cleanUrl);
  const encSubId = encodeURIComponent(subId);

  if (hostMatches(host, routes.amazon?.domains || ['amazon.com', 'www.amazon.com'])) {
    if (!routes.amazon?.enabled) {
      return { url: cleanUrl, network: 'raw', route: 'route1_amazon_disabled', sub_id: subId };
    }
    u.searchParams.set('tag', routes.amazon.tag || 'cheapass00-20');
    if (subId) u.searchParams.set('ascsubtag', subId);
    return { url: u.toString(), network: 'amazon', route: 'route1_amazon_direct', sub_id: subId };
  }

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
    return { url: cleanUrl, network: 'walmart_raw', route: 'route3_walmart_pending_impact', sub_id: subId };
  }

  const sovrn = routes.sovrn || {};
  const sovrnKey = env[sovrn.key_env || 'SOVRN_KEY'];
  if (sovrn.enabled && sovrnKey) {
    return {
      url: `https://sovrn.co?key=${encodeURIComponent(sovrnKey)}&u=${encUrl}&cuid=${encSubId}`,
      network: 'sovrn',
      route: 'route4_sovrn_fallback',
      sub_id: subId,
    };
  }
  return { url: cleanUrl, network: 'raw', route: 'route4_raw_fallback', sub_id: subId };
}

function runSelfTest() {
  const cfg = loadRouterConfig();
  assert.equal(formatSubId('ig', 'bio', '042'), 'ig_bio_042');
  assert.equal(
    canonicalizeUrl('https://www.amazon.com/dp/B0D9?tag=old-20&utm_source=x#top', cfg.strip_params),
    'https://www.amazon.com/dp/B0D9'
  );

  const amz = routeAffiliateUrl('https://www.amazon.com/dp/B0D9?ref=abc&tag=other-20', 'fix_zigbee_003', cfg, {});
  assert.equal(amz.network, 'amazon');
  assert.ok(amz.url.includes('tag=cheapass00-20'));
  assert.ok(amz.url.includes('ascsubtag=fix_zigbee_003'));

  const wootOff = routeAffiliateUrl('https://computers.woot.com/offers/test-1?utm_campaign=x', 'wootsub_promo_042', cfg, {});
  assert.equal(wootOff.url, 'https://computers.woot.com/offers/test-1');

  const liveCfg = structuredClone(cfg);
  liveCfg.routes.woot_cj.enabled = true;
  liveCfg.routes.walmart_impact.enabled = true;
  liveCfg.routes.sovrn.enabled = true;
  const fakeEnv = {
    CJ_DOMAIN: 'www.anrdoezrs.net',
    CJ_PID: '111',
    CJ_WOOT_LINK_ID: '222',
    IMPACT_DOMAIN: 'goto.walmart.com',
    IMPACT_ACCT: '333',
    IMPACT_AD: '444',
    IMPACT_CAMP: '555',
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

  const sovrnOn = routeAffiliateUrl('https://www.newegg.com/p/N82E168?utm_medium=social', 'wootsub_promo_099', liveCfg, fakeEnv);
  assert.equal(
    sovrnOn.url,
    'https://sovrn.co?key=abckey&u=https%3A%2F%2Fwww.newegg.com%2Fp%2FN82E168&cuid=wootsub_promo_099'
  );

  console.log('AFFILIATE_ROUTER_TESTS_PASS routes=4 sub_ids=4');
}

if (process.argv.includes('--test')) {
  runSelfTest();
} else if (process.argv[1] && path.resolve(process.argv[1]) === __filename) {
  const args = process.argv.slice(2);
  if (args[0] === '--batch') {
    const payload = JSON.parse(fs.readFileSync(0, 'utf8'));
    const cfgPath = args[1] || DEFAULT_CONFIG_PATH;
    const cfg = loadRouterConfig(cfgPath);
    const out = payload.map((item) => ({
      id: item.id,
      ...routeAffiliateUrl(item.url, item.sub_id, cfg),
    }));
    process.stdout.write(JSON.stringify(out));
  } else {
    console.log('Usage: affiliate_router.js --test | --batch [config_path]');
  }
}
