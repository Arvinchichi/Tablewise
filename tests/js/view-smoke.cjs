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

async function settle(predicate, tries = 80) {
  for (let attempt = 0; attempt < tries; attempt++) {
    if (predicate()) return true;
    await tick(25);
  }
  return predicate();
}

function hasClass(node, name) {
  return (node.className || '').split(/\s+/).includes(name);
}

function skeletons(root) {
  return collect(root, (node) => hasClass(node, 'skeleton'));
}

/* Makes "while the data is in flight" visible: without it the local server answers
   before the next turn of the event loop and a blanked page cannot be observed. */
function slowFetch(sandbox, ms) {
  const real = sandbox.fetch;
  sandbox.fetch = async (pathname, options) => {
    await tick(ms);
    return real(pathname, options);
  };
}

/* A click on a control that only changes data on the same page must update that
   part of the page, not tear the page down and paint a skeleton over it. These
   checks look at the DOM the way a diner does: while the request is in flight the
   page they were reading has to stay on screen, and the control they used has to
   survive. */
async function inPlaceChecks(failures) {
  const manager = await login('manager@demo.test');

  /* 1. Manager ledger: changing a filter keeps the filters and the rows on screen. */
  {
    const sandbox = buildRuntime();
    const document = sandbox.document;
    sandbox.location._h = '#/bookings';
    sandbox.window.TW.state.user = manager;
    await sandbox.window.TW.render();
    const view = document.getElementById('view');
    const ledger = () => collect(view, (node) => hasClass(node, 'table-wrap'))[0];
    await settle(() => ledger() && ledger().textContent.includes('Cancelled'));
    const select = collect(view, (node) => node.id === 'filter-status')[0];
    if (!select) {
      failures.push('bookings: no status filter to change');
    } else if (!ledger()) {
      failures.push('bookings: ledger never rendered');
    } else {
      select.value = 'attended';
      select.dispatch('change');
      if (skeletons(view).length) failures.push('bookings: filtering blanked the ledger and showed a skeleton');
      if (collect(view, (node) => node.id === 'filter-status')[0] !== select) {
        failures.push('bookings: filtering rebuilt the filter controls, so the select loses focus');
      }
      const updated = await settle(() => ledger() && !ledger().textContent.includes('Cancelled'));
      if (!updated) failures.push('bookings: filtering never replaced the rows');
      else console.log('ok   bookings/filter updates in place');
    }
  }

  /* 2. Manager today: a refresh after an action keeps the page painted. */
  {
    const sandbox = buildRuntime();
    const document = sandbox.document;
    sandbox.location._h = '#/today';
    sandbox.window.TW.state.user = manager;
    await sandbox.window.TW.render();
    const view = document.getElementById('view');
    await settle(() => view.textContent.includes('Needs you now'));
    const before = view.textContent.length;
    if (typeof sandbox.window.TW.refresh !== 'function') {
      failures.push('core: TW.refresh (in-place re-render) is missing');
    } else {
      const pending = sandbox.window.TW.refresh();
      const during = view.textContent.length;
      if (during < before * 0.9) failures.push('today: refreshing blanked the page while the data was in flight');
      if (skeletons(view).length) failures.push('today: refreshing painted a skeleton over a rendered page');
      await pending;
      if (view.textContent.length < before * 0.9) failures.push('today: refresh left the page with less than it had');
      else console.log('ok   today/refresh keeps the page painted (' + before + ' chars)');
    }
  }

  /* 3. Diner venue page: party, date and sitting are inputs to the slot list, not a
     reason to throw the booking panel away. */
  {
    const customer = await login('customer@demo.test');
    const sandbox = buildRuntime();
    const document = sandbox.document;
    sandbox.location._h = '#/venue/1';
    sandbox.window.TW.state.user = customer;
    await sandbox.window.TW.render();
    const view = document.getElementById('view');
    const chips = () => collect(view, (node) => hasClass(node, 'slot-chip'));
    const labels = () => chips().map((node) => (node.children[0] ? node.children[0].textContent : '')).join(' ');
    const sittings = () => collect(view, (node) => node.tagName === 'BUTTON' && /^\d+ min$/.test((node.textContent || '').trim()));
    await settle(() => chips().length > 0);
    const longer = sittings().filter((node) => (node.textContent || '').trim() === '120 min')[0];
    if (!longer) {
      failures.push('venue: no 120 minute sitting to switch to');
    } else {
      const before = labels();
      longer.dispatch('click');
      if (skeletons(view).length) failures.push('venue: changing the sitting blanked the booking panel');
      if (!collect(view, (node) => node === longer).length) failures.push('venue: changing the sitting rebuilt the sitting chips');
      const resized = await settle(() => labels() !== before);
      if (!resized) failures.push('venue: a longer sitting did not change the available times');
      else if (!chips().length) failures.push('venue: a longer sitting left no times at all');
      else console.log('ok   venue/sitting updates in place (' + before + ' -> ' + labels() + ')');
    }

    /* 4. Picking a time is a pressed-state change, not a repaint of every chip. */
    const first = chips()[0];
    if (!first) {
      failures.push('venue: no time chip to pick');
    } else {
      first.dispatch('click');
      if (chips()[0] !== first) failures.push('venue: picking a time repainted every chip instead of the pressed state');
      else if (first.getAttribute('aria-pressed') !== 'true') failures.push('venue: the picked time is not marked pressed');
      else console.log('ok   venue/pick flips the pressed state only');
    }
  }

  /* 5. A date can move without the booking panel being rebuilt: the closed-day
     panel offers "try another date" chips, and the picker that shows the date has
     to follow them instead of keeping the day the guest just left. */
  {
    const customer = await login('customer@demo.test');
    const sandbox = buildRuntime();
    const document = sandbox.document;
    const stamp = (date) => date.getFullYear() + '-' + String(date.getMonth() + 1).padStart(2, '0')
      + '-' + String(date.getDate()).padStart(2, '0');
    const monday = new Date();
    monday.setDate(monday.getDate() + 1);
    while (monday.getDay() !== 1) monday.setDate(monday.getDate() + 1);   // Sora is closed on Mondays
    const closedDay = stamp(monday);
    sandbox.location._h = '#/venue/3?date=' + closedDay;
    sandbox.window.TW.state.user = customer;
    await sandbox.window.TW.render();
    const view = document.getElementById('view');
    /* Re-read the field every time: the panel may have been rebuilt, and an id
       lookup then resolves to a new input. */
    const fieldValue = () => {
      const node = document.getElementById('venue-date');
      return node ? node.value : null;
    };
    const otherDates = () => collect(view, (node) => node.getAttribute && node.getAttribute('aria-label') === 'Try another date')[0];
    await settle(() => Boolean(otherDates()));
    if (!otherDates()) {
      failures.push('venue: a closed day offered no other dates to try');
    } else {
      const before = fieldValue();
      const chip = otherDates().children[0];
      const label = (chip.textContent || '').trim();
      chip.dispatch('click');
      const moved = await settle(() => fieldValue() !== before);
      if (moved) console.log('ok   venue/trying another date moves the date field (' + before + ' -> ' + fieldValue() + ')');
      else failures.push('venue: trying "' + label + '" left the date field on ' + fieldValue());
    }
  }

  /* 6. Diner search: typing must not wipe the cards that are already there. */
  {
    const customer = await login('customer@demo.test');
    const sandbox = buildRuntime();
    slowFetch(sandbox, 120);
    const document = sandbox.document;
    sandbox.location._h = '#/discover';
    sandbox.window.TW.state.user = customer;
    await sandbox.window.TW.render();
    const view = document.getElementById('view');
    const cards = () => collect(view, (node) => hasClass(node, 'venue-card'));
    await settle(() => cards().length > 0, 160);
    const search = collect(view, (node) => node.id === 'find-search')[0];
    if (!search) {
      failures.push('discover: no search box');
    } else if (!cards().length) {
      failures.push('discover: no restaurant cards to start from');
    } else {
      search.value = 'jade';
      search.dispatch('input');
      await tick(300);   // the input is debounced by 250 ms
      if (skeletons(view).length) failures.push('discover: searching blanked the results and showed a skeleton');
      if (!cards().length) failures.push('discover: searching wiped the results before the new ones arrived');
      const narrowed = await settle(() => cards().length === 1, 160);
      if (!narrowed) {
        failures.push('discover: searching never replaced the cards (' + cards().length + ' left)');
      } else {
        console.log('ok   discover/search swaps only the cards');
      }
    }
  }
}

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
        const venueDate = document.getElementById('venue-date');
        if (!venueDate || venueDate.dataset.picker !== 'date') failures.push('venue: date field is not the English picker');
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
        for (const id of ['insight-from', 'insight-to']) {
          const field = document.getElementById(id);
          if (!field || field.dataset.picker !== 'date') failures.push('insight: ' + id + ' is not the English picker');
        }
        // Buttons inside <label> nominate the first button as the labelled control;
        // browsers can then mirror hover onto it (e.g. 7 days stays lit).
        const presets = collect(document.getElementById('view'), (node) => node.tagName === 'BUTTON' && (node.className || '').includes('preset'));
        if (presets.length !== 4) failures.push('insight: expected 4 quick-range presets, found ' + presets.length);
        else {
          let node = presets[0].parentNode;
          let inLabel = false;
          while (node) {
            if (node.tagName === 'LABEL') { inLabel = true; break; }
            node = node.parentNode;
          }
          if (inLabel) failures.push('insight: quick-range buttons are wrapped in a <label>');
        }
      }
      if (check.route === 'settings') {
        const periods = collect(document.getElementById('view'), (node) => (node.className || '').includes('period'));
        if (periods.length < 14) failures.push('settings: only ' + periods.length + ' service periods listed, expected two per weekday');
        const removes = collect(document.getElementById('view'), (node) => node.tagName === 'BUTTON' && (node.textContent || '').trim() === 'Remove');
        if (!removes.length) failures.push('settings: service periods cannot be removed');
      }
      if (check.route === 'mine') {
        /* Search the rendered tree: getElementById() in the fake DOM fabricates a
           node for a missing id, so "the element is not null" proves nothing. */
        const view = document.getElementById('view');
        const dateField = collect(view, (node) => node.id === 'mine-date')[0];
        if (!dateField) failures.push('mine: no date filter');
        else if (dateField.dataset.picker !== 'date') failures.push('mine: date field is not the English picker');
        if (!collect(view, (node) => node.id === 'mine-search').length) failures.push('mine: no restaurant search');
      }
      if (check.route === 'bookings') {
        const dateField = document.getElementById('filter-date');
        if (!dateField) failures.push('bookings: no date filter');
        else if (dateField.dataset.picker !== 'date') failures.push('bookings: date field is not the English picker');
        const guestFlags = collect(document.getElementById('view'), (node) => (node.className || '').includes('guest-badges'));
        if (!guestFlags.length) failures.push('bookings: guest history badges are not grouped for wrapping');
        /* Opening a booking is the path every outcome goes through; render it for real.
           The ledger is grouped by day and lists the soonest booking first, which is
           often a cancelled booking or one that has already started - neither renders
           the confirmation control, by design. Open an open, future booking on purpose
           so the check does not depend on the wall clock or on seed ordering. Only a
           booking that can still be acted on carries "Cancel booking". */
        const openRow = collect(document.getElementById('view'), (node) => node.tagName === 'TR'
          && (node.textContent || '').includes('Cancel booking'))[0];
        const details = openRow && collect(openRow, (node) => node.tagName === 'BUTTON'
          && (node.textContent || '').trim() === 'Details')[0];
        if (!details) {
          failures.push('bookings: no open future booking with a Details button');
        } else {
          details.dispatch('click');
          for (let tries = 0; tries < 40 && document.getElementById('layer').hidden; tries++) await tick(25);
          const sheet = document.getElementById('layer').textContent;
          if (!sheet.includes('Record an outcome')) failures.push('bookings: detail drawer did not open');
          if (!sheet.includes('Confirmation')) failures.push('bookings: an open future booking has no confirmation control');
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

  await inPlaceChecks(failures);

  if (failures.length) {
    console.error('\nFAILURES:');
    failures.forEach((line) => console.error(' - ' + line));
    process.exit(1);
  }
  console.log('\nview smoke: all views rendered, same-page clicks update in place');
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
