const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const source = fs.readFileSync(path.join(__dirname, '../sau_web/browser_helper/background.js'), 'utf8');
async function readCookies(cookies, sender = {url: 'http://127.0.0.1:8765/settings', tab: {id: 7}}) {
  let listener;
  const chrome = {
    runtime: {onMessage: {addListener: value => listener = value}},
    cookies: {
      getAllCookieStores: async () => [{id: '0', tabIds: [7]}],
      getAll: async query => {assert.equal(query.storeId, '0'); return cookies;},
    },
  };
  vm.runInNewContext(source, {chrome, URL, Date, Set});
  return new Promise(resolve => listener({type: 'SAU_READ_QQMUSIC_COOKIES'}, sender, resolve));
}
const cookie = (name, extra = {}) => ({name, value: 'test-secret', domain: '.y.qq.com', path: '/', secure: true, session: true, ...extra});

test('exports QQ, WeChat, and modern music credentials but no other QQ sessions', async () => {
  const names = ['uin', 'qqmusic_uin', 'qqmusic_key', 'qm_keyst', 'wxuin', 'wxqqmusic_key', 'musicid', 'musickey', 'login_type', 'fqm_pvqid'];
  const response = await readCookies([
    ...names.map(name => cookie(name)),
    cookie('p_skey'), cookie('uin', {domain: '.qzone.qq.com'}),
    cookie('musickey', {domain: '.y.qq.com.evil.test'}),
    cookie('qqmusic_key', {session: false, expirationDate: 1}),
    cookie('uin', {partitionKey: {topLevelSite: 'https://example.com'}}),
  ]);
  assert.equal(response.ok, true);
  assert.deepEqual(Array.from(response.cookies, c => c.name).sort(), names.sort());
});

test('refuses to read cookies for unrelated origins', async () => {
  const response = await readCookies([cookie('musickey')], {url: 'https://example.com/settings', tab: {id: 7}});
  assert.equal(response.ok, false);
  assert.equal(response.cookies, undefined);
});
