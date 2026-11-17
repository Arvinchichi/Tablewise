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
  // index.html ships the overlay hidden; mirror that so "wait until it opens" means something.
  document.getElementById('layer').hidden = true;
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

function clickByText(root, text) {
  const target = collect(root, (node) => node.tagName === 'BUTTON' && (node.textContent || '').trim() === text)[0];
  if (!target) return false;
  target.dispatch('click');
  return true;
}

const tick = (ms) => new Promise((resolve) => setTimeout(resolve, ms || 0));

(async function main() {
  const failures = [];
  const checks = [
    { role: 'manager', email: 'manager@demo.test', route: 'today', must: ['Needs you now', 'Table timeline', 'Today bookings', 'Handled today'] },
    { role: 'manager', email: 'manager@demo.test', route: 'bookings', must: ['Every booking'] },
    { role: 'manager', email: 'manager@demo.test', route: 'insight', must: ['No-show rate', 'Where bookings come from', 'How a guest is marked', 'Bookings per day'] },
    { role: 'manager', email: 'manager@demo.test', route: 'settings', must: ['Opening hours', 'Booking rules', 'Dining tables', 'Waiting list'] },
    { role: 'manager', email: 'manager@demo.test', route: 'brief', must: ['PRE-SHIFT BRIEF'] },
    { role: 'customer', email: 'customer@demo.test', route: 'discover', must: ['Next table'] },
    { role: 'customer', email: 'customer@demo.test', route: 'venue/1', must: ['Jade & Juniper', 'Sitting'] },
    { role: 'customer', email: 'customer@demo.test', route: 'mine', must: ['Upcoming', 'Your record'] }
  ];

  for (const check of checks) {
    const user = await login(check.email);
    const sandbox = buildRuntime();
    const document = sandbox.document;
    sandbox.location._h = '#/' + check.route;
    sandbox.window.TW.state.user = user;
    try {
      const view = await sandbox.window.TW.render();
      // Views kick off follow-up requests after the first paint; give them a moment.
      let text = document.getElementById('view').textContent;
      for (let tries = 0; tries < 40 && text.length < 400; tries++) {
        await tick(50);
        text = document.getElementById('view').textContent;
      }
      for (const expected of check.must) {
        if (!text.includes(expected)) failures.push(check.role + '/' + check.route + ': missing text ' + JSON.stringify(expected));
      }
      if (check.route.startsWith('venue/')) {
        // D15: choosing a slot and a table must open a confirmation step, never book.
        const node = document.getElementById('view');
        const sittings = collect(node, (item) => item.tagName === 'BUTTON' && /^\d+ min$/.test((item.textContent || '').trim()));
        if (sittings.length < 2) failures.push('venue: no sitting-length chips (' + sittings.length + ' found)');
        const chip = collect(node, (item) => item.tagName === 'BUTTON' && (item.className || '').includes('slot-chip'))[0];
        if (!chip) {
          failures.push('venue: no time chip to pick');
        } else {
          chip.dispatch('click');
          await tick(50);
          if (!clickByText(node, 'Check availability')) failures.push('venue: no Check availability button');
          let cards = [];
          for (let tries = 0; tries < 40 && !cards.length; tries++) {
            await tick(50);
            cards = collect(node, (item) => (item.className || '').includes('table-card'));
          }
          if (!cards.length) {
            const status = document.getElementById('status').textContent;
            failures.push('venue: availability returned no table cards (status: ' + status + ') tail: '
              + node.textContent.slice(-240).replace(/\s+/g, ' '));
          } else {
            const before = (await raw('/api/reservations', { headers: { Cookie: cookie } }).then((r) => r.json())).total;
            cards[0].dispatch('click');
            for (let tries = 0; tries < 40 && document.getElementById('layer').hidden; tries++) await tick(25);
            const sheet = document.getElementById('layer').textContent;
            if (!sheet.includes('Confirm booking')) failures.push('venue: table card did not open a confirmation step');
            const after = (await raw('/api/reservations', { headers: { Cookie: cookie } }).then((r) => r.json())).total;
            if (after !== before) failures.push('venue: opening the confirmation step already created a booking');
            else console.log('ok   venue/confirm step (no booking written)');
          }
        }
      }
      if (check.route === 'today') {
        const blocks = collect(document.getElementById('view'), (node) => (node.className || '').includes('tl-block'));
        if (!blocks.length) failures.push('today: timeline rendered no booking blocks');
      }
      if (check.route === 'insight') {
        // A line chart without ticks is the bug this check exists for.
        const ticks = collect(document.getElementById('view'), (node) => (node.className || '').includes('chart-tick'));
        if (ticks.length < 4) failures.push('insight: chart has ' + ticks.length + ' axis ticks, expected a labelled grid');
        const slices = collect(document.getElementById('view'), (node) => (node.className || '').includes('slice'));
        if (!slices.length) failures.push('insight: no pie slices for booking sources');
      }
      if (check.route === 'settings') {
        const periods = collect(document.getElementById('view'), (node) => (node.className || '').includes('period'));
        if (periods.length < 14) failures.push('settings: only ' + periods.length + ' service periods listed, expected two per weekday');
        const removes = collect(document.getElementById('view'), (node) => node.tagName === 'BUTTON' && (node.textContent || '').trim() === 'Remove');
        if (!removes.length) failures.push('settings: service periods cannot be removed');
      }
      if (check.route === 'bookings') {
        // Opening a booking is the path every outcome goes through; render it for real.
        if (!clickByText(document.getElementById('view'), 'Details')) {
          failures.push('bookings: no Details button to open');
        } else {
          for (let tries = 0; tries < 40 && document.getElementById('layer').hidden; tries++) await tick(25);
          const sheet = document.getElementById('layer').textContent;
          if (!sheet.includes('Record an outcome')) failures.push('bookings: detail drawer did not open');
          if (!sheet.includes('Confirmation')) failures.push('bookings: drawer has no confirmation control');
          else console.log('ok   bookings/detail drawer (' + sheet.length + ' chars)');
        }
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
