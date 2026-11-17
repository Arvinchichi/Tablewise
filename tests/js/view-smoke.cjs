/* Renders every view against the real API inside a tiny fake DOM.
   Catches the class of bug that unit tests miss: a view that throws while building.
   Usage: BASE=http://127.0.0.1:PORT node tests/js/view-smoke.cjs          */
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const { createDocument } = require('./dom.cjs');

const ROOT = path.resolve(__dirname, '..', '..');
const BASE = process.env.BASE || 'http://127.0.0.1:8123';
let cookie = '';

async function raw(pathname, options = {}) {
  const response = await fetch(BASE + pathname, options);
  const cookies = response.headers.getSetCookie ? response.headers.getSetCookie() : [];
  if (cookies.length) cookie = cookies[0].split(';')[0];
  return response;
}

async function login(email) {
  const response = await raw('/api/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'TableWise' },
    body: JSON.stringify({ email, password: 'Demo12345!' })
  });
  if (!response.ok) throw new Error('login failed for ' + email + ': ' + response.status);
  return (await response.json()).user;
}

function buildRuntime() {
  const document = createDocument();
  ['nav', 'account', 'view', 'status', 'layer'].forEach((id) => document.getElementById(id));
  const listeners = {};
  const location = { _h: '' };
  Object.defineProperty(location, 'hash', {
    get() { return location._h; },
    set(value) {
      location._h = value;
      (listeners.hashchange || []).forEach((fn) => fn());
    }
  });
  const sandbox = {
    document,
    location,
    fetch: (pathname, options) => raw(pathname, {
      ...options,
      headers: { ...((options && options.headers) || {}), Cookie: cookie }
    }),
    addEventListener: (type, handler) => { (listeners[type] = listeners[type] || []).push(handler); },
    setTimeout,
    clearTimeout,
    console,
    queueMicrotask
  };
  sandbox.window = sandbox;
  vm.createContext(sandbox);
  for (const file of ['core.js', 'manager.js', 'customer.js']) {
    vm.runInContext(fs.readFileSync(path.join(ROOT, 'static', file), 'utf8'), sandbox, { filename: file });
  }
  return sandbox;
}

function collect(node, predicate, out = []) {
  if (!node || !node.children) return out;
  for (const child of node.children) {
    if (predicate(child)) out.push(child);
    collect(child, predicate, out);
  }
  return out;
}

(async function main() {
  const failures = [];
  const checks = [
    { role: 'manager', email: 'manager@demo.test', route: 'today', must: ['Needs you now', 'Table timeline', 'Today bookings'] },
    { role: 'manager', email: 'manager@demo.test', route: 'bookings', must: ['Every booking'] },
    { role: 'manager', email: 'manager@demo.test', route: 'insight', must: ['How a guest is marked'] },
    { role: 'manager', email: 'manager@demo.test', route: 'settings', must: ['Dining tables', 'Waiting list'] },
    { role: 'manager', email: 'manager@demo.test', route: 'brief', must: ['PRE-SHIFT BRIEF'] },
    { role: 'customer', email: 'customer@demo.test', route: 'discover', must: [] },
    { role: 'customer', email: 'customer@demo.test', route: 'mine', must: [] }
  ];

  for (const check of checks) {
    const user = await login(check.email);
    const sandbox = buildRuntime();
    const document = sandbox.document;
    sandbox.location._h = '#/' + check.route;
    sandbox.window.TW.state.user = user;
    try {
      const view = await sandbox.window.TW.render();
      const text = document.getElementById('view').textContent;
      for (const expected of check.must) {
        if (!text.includes(expected)) failures.push(check.role + '/' + check.route + ': missing text ' + JSON.stringify(expected));
      }
      if (check.route === 'today') {
        const blocks = collect(document.getElementById('view'), (node) => (node.className || '').includes('tl-block'));
        if (!blocks.length) failures.push('today: timeline rendered no booking blocks');
      }
      if (!text.trim()) failures.push(check.role + '/' + check.route + ': rendered an empty view');
      console.log('ok   ' + check.role + '/' + check.route + ' (' + text.length + ' chars)');
      if (process.env.VERBOSE) console.log('--- ' + check.route + ' ---\n' + text.replace(/\s+/g, ' ').slice(0, 900));
    } catch (error) {
      failures.push(check.role + '/' + check.route + ': threw ' + (error && error.stack ? error.stack.split('\n')[0] : error));
    }
  }

  if (failures.length) {
    console.error('\nFAILURES:');
    failures.forEach((line) => console.error(' - ' + line));
    process.exit(1);
  }
  console.log('\nview smoke: all views rendered');
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
