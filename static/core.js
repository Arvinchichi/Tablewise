/* TableWise core: HTTP, DOM helpers, feedback, time, overlay, routing.
   Every module talks to the API through TW.api so the request header and error
   handling stay in one place. */
(function () {
  'use strict';

  const state = { user: null, route: '' };
  const views = { customer: {}, manager: {} };
  const navs = { customer: [], manager: [] };
  const $ = (id) => document.getElementById(id);

  /* ---------------------------------------------------------------- http */

  async function api(path, data, method) {
    const verb = method || (data ? 'POST' : 'GET');
    const options = { method: verb, headers: {} };
    if (verb !== 'GET') {
      options.headers['X-Requested-With'] = 'TableWise';
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(data || {});
    }
    let response;
    try {
      response = await fetch('/api/' + path, options);
    } catch (network) {
      throw new Error('Cannot reach the server. Check that it is still running.');
    }
    const payload = await response.json().catch(() => ({ error: 'Unexpected response from the server' }));
    if (!response.ok) {
      const error = new Error(payload.error || 'Request failed');
      error.status = response.status;
      error.payload = payload;
      throw error;
    }
    return payload;
  }

  /* ----------------------------------------------------------------- dom */

  function el(tag, text, cls, attrs) {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = text;
    if (cls) node.className = cls;
    if (attrs) for (const key in attrs) node.setAttribute(key, attrs[key]);
    return node;
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
    return node;
  }

  /* Replace a region in one step: the reader never sees it empty. */
  function swap(host, source) {
    while (host.firstChild) host.removeChild(host.firstChild);
    while (source.firstChild) host.appendChild(source.firstChild);
    return host;
  }

  /* Mark a region busy only if the wait is long enough to notice. A local request
     that answers in 10 ms must leave the pixels alone; a slow one gets a quiet dim
     instead of a skeleton that blanks the region. */
  function busyLater(node, delayMs) {
    let finished = false;
    const timer = setTimeout(() => {
      if (!finished) node.classList.add('is-busy');
    }, delayMs === undefined ? 140 : delayMs);
    return function finish() {
      finished = true;
      clearTimeout(timer);
      node.classList.remove('is-busy');
    };
  }

  function append(parent, ...children) {
    for (const child of children) if (child) parent.append(child);
    return parent;
  }

  function badge(text, kind) {
    return el('span', text, 'badge' + (kind ? ' badge-' + kind : ''));
  }

  function button(text, cls, onClick) {
    const node = el('button', text, cls || '');
    node.type = 'button';
    if (onClick) node.addEventListener('click', onClick);
    return node;
  }

  function field(labelText, input, hint) {
    const wrap = el('label', null, 'field');
    append(wrap, el('span', labelText, 'field-label'), input);
    if (hint) wrap.append(el('span', hint, 'field-hint'));
    return wrap;
  }

  /* ------------------------------------------------------------ feedback */

  let statusTimer = null;

  function notify(message, kind) {
    const node = $('status');
    node.textContent = message || '';
    node.className = 'status' + (kind ? ' status-' + kind : '');
    clearTimeout(statusTimer);
    if (message && kind !== 'error') statusTimer = setTimeout(() => { node.textContent = ''; }, 4000);
  }

  function fieldError(input, message) {
    const id = (input.id || input.name || 'field') + '-error';
    let node = document.getElementById(id);
    if (!message) {
      if (node) node.remove();
      input.removeAttribute('aria-invalid');
      input.removeAttribute('aria-describedby');
      return;
    }
    if (!node) {
      node = el('p', null, 'field-error', { id: id, role: 'alert' });
      (input.closest('.field') || input.parentNode).append(node);
    }
    node.textContent = message;
    input.setAttribute('aria-invalid', 'true');
    input.setAttribute('aria-describedby', id);
  }

  function errorsOf(error) {
    notify(error.message || 'Something went wrong', 'error');
    return error;
  }

  function skeleton(lines) {
    const wrap = el('div', null, 'skeleton', { 'aria-hidden': 'true' });
    for (let i = 0; i < (lines || 3); i++) wrap.append(el('div', null, 'skeleton-line'));
    return wrap;
  }

  function emptyState(title, detail, action) {
    const wrap = el('div', null, 'empty');
    append(wrap, el('h3', title), el('p', detail, 'muted'), action || null);
    return wrap;
  }

  /* ---------------------------------------------------------------- time */

  const two = (n) => String(n).padStart(2, '0');

  function asDate(iso) {
    return new Date(iso.length === 16 ? iso + ':00Z' : iso + 'Z');
  }

  function clock(iso) {
    const d = asDate(iso);
    return two(d.getHours()) + ':' + two(d.getMinutes());
  }

  function sameDay(a, b) {
    return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
  }

  function dayLabel(iso) {
    const when = asDate(iso);
    const today = new Date();
    const tomorrow = new Date(today.getTime() + 86400000);
    const yesterday = new Date(today.getTime() - 86400000);
    if (sameDay(when, today)) return 'Today';
    if (sameDay(when, tomorrow)) return 'Tomorrow';
    if (sameDay(when, yesterday)) return 'Yesterday';
    return when.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });
  }

  function stamp(iso) {
    return dayLabel(iso) + ' · ' + clock(iso);
  }

  function delay(iso) {
    const minutes = Math.round((asDate(iso).getTime() - Date.now()) / 60000);
    const size = Math.abs(minutes);
    const text = size >= 60 ? Math.floor(size / 60) + 'h ' + two(size % 60) + 'm' : size + ' min';
    return minutes >= 0 ? 'in ' + text : text + ' ago';
  }

  function isoLocal(date) {
    return date.getFullYear() + '-' + two(date.getMonth() + 1) + '-' + two(date.getDate());
  }

  /* ------------------------------------------------------- date/time pickers */
  /* Native date/time widgets follow the browser UI language, not the page
     language, so a Chinese Windows install turns every filter Chinese. These
     English popovers replace the native picker while keeping the same input
     value contract (`YYYY-MM-DD` / `HH:MM` + a bubbling change event). */

  const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June',
    'July', 'August', 'September', 'October', 'November', 'December'];
  const WEEKDAY_SHORT = ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su'];
  let activePicker = null;

  function parseDay(value) {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value || '');
    if (!match) return null;
    const year = Number(match[1]), month = Number(match[2]), day = Number(match[3]);
    const date = new Date(year, month - 1, day, 12);
    if (date.getFullYear() !== year || date.getMonth() !== month - 1 || date.getDate() !== day) return null;
    return date;
  }

  function closePicker() {
    if (!activePicker) return;
    const picker = activePicker;
    activePicker = null;
    picker.node.remove();
    picker.input.setAttribute('aria-expanded', 'false');
    document.removeEventListener('pointerdown', picker.onOutside, true);
    document.removeEventListener('keydown', picker.onKey, true);
    window.removeEventListener('scroll', picker.onScroll, true);
    window.removeEventListener('resize', picker.onScroll, true);
  }

  function placePicker(input, node) {
    const rect = input.getBoundingClientRect();
    const width = node.offsetWidth || 280;
    const height = node.offsetHeight || 320;
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
    let top = rect.bottom + 6;
    if (top + height > window.innerHeight - 8) top = Math.max(8, rect.top - height - 6);
    node.style.left = left + 'px';
    node.style.top = top + 'px';
  }

  function mountPicker(input, node) {
    closePicker();
    document.body.append(node);
    input.setAttribute('aria-expanded', 'true');
    placePicker(input, node);
    const onOutside = (event) => {
      if (!node.contains(event.target) && event.target !== input) closePicker();
    };
    const onKey = (event) => {
      if (event.key === 'Escape') { event.preventDefault(); closePicker(); }
    };
    const onScroll = () => closePicker();
    activePicker = {input, node, onOutside, onKey, onScroll};
    setTimeout(() => {
      if (!activePicker || activePicker.node !== node) return;
      document.addEventListener('pointerdown', onOutside, true);
      document.addEventListener('keydown', onKey, true);
      window.addEventListener('scroll', onScroll, true);
      window.addEventListener('resize', onScroll, true);
    }, 0);
  }

  function emitChange(input) {
    input.dispatchEvent(new Event('change', {bubbles: true}));
  }

  function openDatePicker(input) {
    if (activePicker && activePicker.input === input) { closePicker(); return; }
    closePicker();
    const node = el('div', null, 'picker date-picker', {role: 'dialog', 'aria-label': 'Choose date'});
    const head = el('div', null, 'picker-head');
    const title = el('strong', null, 'picker-title');
    const previous = button('‹', 'picker-nav', () => {
      view = new Date(view.getFullYear(), view.getMonth() - 1, 1, 12);
      paint();
    });
    previous.setAttribute('aria-label', 'Previous month');
    const next = button('›', 'picker-nav', () => {
      view = new Date(view.getFullYear(), view.getMonth() + 1, 1, 12);
      paint();
    });
    next.setAttribute('aria-label', 'Next month');
    head.append(previous, title, next);
    const weekdays = el('div', null, 'picker-weekdays');
    WEEKDAY_SHORT.forEach((label) => weekdays.append(el('span', label)));
    const grid = el('div', null, 'picker-grid', {role: 'grid'});
    const actions = el('div', null, 'picker-actions');
    const today = button('Today', 'btn btn-small btn-quiet', () => setDay(new Date()));
    const clearAction = button('Clear', 'btn btn-small btn-quiet', () => {
      input.value = '';
      input.removeAttribute('title');
      input.title = 'Choose a date';
      emitChange(input);
      closePicker();
    });
    actions.append(today, clearAction);
    node.append(head, weekdays, grid, actions);

    let selected = parseDay(input.value);
    let view = selected || new Date();
    view = new Date(view.getFullYear(), view.getMonth(), 1, 12);

    function setDay(date) {
      const iso = isoLocal(date);
      if ((input.min && iso < input.min) || (input.max && iso > input.max)) return;
      input.value = iso;
      input.title = 'Choose a date';
      emitChange(input);
      closePicker();
    }

    function paint() {
      title.textContent = MONTH_NAMES[view.getMonth()] + ' ' + view.getFullYear();
      clear(grid);
      const lead = (new Date(view.getFullYear(), view.getMonth(), 1, 12).getDay() + 6) % 7;
      for (let blank = 0; blank < lead; blank++) grid.append(el('span', '', 'picker-day is-empty'));
      const total = new Date(view.getFullYear(), view.getMonth() + 1, 0, 12).getDate();
      const todayDate = new Date();
      for (let day = 1; day <= total; day++) {
        const date = new Date(view.getFullYear(), view.getMonth(), day, 12);
        const iso = isoLocal(date);
        const classes = ['picker-day'];
        if (selected && sameDay(date, selected)) classes.push('is-selected');
        if (sameDay(date, todayDate)) classes.push('is-today');
        const cell = button(String(day), classes.join(' '), () => setDay(date));
        if ((input.min && iso < input.min) || (input.max && iso > input.max)) cell.disabled = true;
        grid.append(cell);
      }
    }

    paint();
    mountPicker(input, node);
    const focusDay = grid.querySelector('.is-selected') || grid.querySelector('.is-today') || grid.querySelector('.picker-day:not(.is-empty)');
    if (focusDay) focusDay.focus({preventScroll: true});
  }

  function parseTime(value) {
    const match = /^(\d{1,2}):(\d{2})$/.exec(value || '');
    if (!match) return {hour: '18', minute: '00'};
    const hour = Number(match[1]), minute = Number(match[2]);
    if (hour > 23 || minute > 59) return {hour: '18', minute: '00'};
    return {hour: two(hour), minute: match[2]};
  }

  function openTimePicker(input) {
    if (activePicker && activePicker.input === input) { closePicker(); return; }
    closePicker();
    const node = el('div', null, 'picker time-picker', {role: 'dialog', 'aria-label': 'Choose time'});
    node.append(el('strong', 'Choose time', 'picker-title'));
    const parsed = parseTime(input.value);
    const row = el('div', null, 'time-row');
    const hourSelect = timeSelect('Hour', 23, parsed.hour);
    const minuteSelect = timeSelect('Minute', 59, parsed.minute);
    row.append(hourSelect.label, minuteSelect.label);
    const actions = el('div', null, 'picker-actions');
    const now = button('Now', 'btn btn-small btn-quiet', () => {
      const current = new Date();
      hourSelect.select.value = two(current.getHours());
      minuteSelect.select.value = two(current.getMinutes());
    });
    const clearAction = button('Clear', 'btn btn-small btn-quiet', () => {
      input.value = '';
      input.removeAttribute('title');
      input.title = 'Choose a time';
      emitChange(input);
      closePicker();
    });
    const done = button('Done', 'btn btn-small btn-primary', () => {
      input.value = hourSelect.select.value + ':' + minuteSelect.select.value;
      input.title = 'Choose a time';
      emitChange(input);
      closePicker();
    });
    const left = el('div', null, 'actions');
    left.append(now, clearAction);
    actions.append(left, done);
    node.append(row, actions);
    mountPicker(input, node);
    hourSelect.select.focus({preventScroll: true});
  }

  function timeSelect(labelText, max, value) {
    const label = el('label', null, 'time-col');
    const select = el('select', null, 'picker-select', {'aria-label': labelText});
    for (let number = 0; number <= max; number++) {
      const option = el('option', two(number));
      option.value = two(number);
      select.append(option);
    }
    select.value = value;
    label.append(el('span', labelText), select);
    return {label, select};
  }

  function attachDatePicker(input) {
    if (input.dataset.picker === 'date') return;
    input.dataset.picker = 'date';
    input.type = 'text';
    input.readOnly = true;
    input.placeholder = 'YYYY-MM-DD';
    input.autocomplete = 'off';
    input.classList.add('picker-input');
    input.setAttribute('aria-haspopup', 'dialog');
    input.setAttribute('aria-expanded', 'false');
    input.setAttribute('title', 'Choose a date');
    input.addEventListener('click', () => openDatePicker(input));
    input.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ' || event.key === 'ArrowDown') {
        event.preventDefault();
        openDatePicker(input);
      }
    });
  }

  function attachTimePicker(input) {
    if (input.dataset.picker === 'time') return;
    input.dataset.picker = 'time';
    input.type = 'text';
    input.readOnly = true;
    input.placeholder = 'HH:MM';
    input.autocomplete = 'off';
    input.classList.add('picker-input');
    input.setAttribute('aria-haspopup', 'dialog');
    input.setAttribute('aria-expanded', 'false');
    input.setAttribute('title', 'Choose a time');
    input.addEventListener('click', () => openTimePicker(input));
    input.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ' || event.key === 'ArrowDown') {
        event.preventDefault();
        openTimePicker(input);
      }
    });
  }

  /* ------------------------------------------------------------- overlay */

  let lastFocus = null;

  function closeLayer() {
    closePicker();
    const layer = $('layer');
    layer.hidden = true;
    layer.onclick = null;
    clear(layer);
    if (lastFocus && lastFocus.focus) lastFocus.focus();
    lastFocus = null;
  }

  function openLayer(node, options) {
    closePicker();
    const layer = $('layer');
    lastFocus = document.activeElement;
    clear(layer);
    const sheet = el('div', null, 'sheet' + (options && options.wide ? ' sheet-wide' : ''), {
      role: 'dialog', 'aria-modal': 'true', tabindex: '-1'
    });
    sheet.append(node);
    layer.append(sheet);
    layer.hidden = false;
    layer.onclick = (event) => { if (event.target === layer) closeLayer(); };
    sheet.focus();
    return sheet;
  }

  function drawer(title, body, options) {
    const card = el('div', null, 'drawer');
    const head = el('div', null, 'drawer-head');
    head.append(el('h2', title), button('Close', 'btn btn-ghost', closeLayer));
    append(card, head, body);
    return openLayer(card, options);
  }

  function confirmDialog(message, confirmLabel, danger) {
    return new Promise((resolve) => {
      const card = el('div', null, 'dialog');
      card.append(el('h2', 'Please confirm'), el('p', message, 'muted'));
      const actions = el('div', null, 'dialog-actions');
      const cancel = button('Keep it', 'btn btn-quiet', () => { closeLayer(); resolve(false); });
      const ok = button(confirmLabel || 'Confirm', 'btn ' + (danger ? 'btn-danger' : 'btn-primary'), () => { closeLayer(); resolve(true); });
      append(actions, cancel, ok);
      card.append(actions);
      openLayer(card);
      ok.focus();
    });
  }

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !$('layer').hidden) closeLayer();
  });

  /* ------------------------------------------------------------- routing */

  function routeOf() {
    return location.hash.replace(/^#\/?/, '').split('?')[0];
  }

  function go(hash) {
    const target = hash.startsWith('#') ? hash : '#/' + hash;
    if (location.hash === target) render();
    else location.hash = target;
  }

  function renderNav(items, active) {
    const nav = clear($('nav'));
    for (const item of items) {
      const link = el('a', item.label, 'nav-link');
      link.href = '#/' + item.route;
      const matches = item.route === active || (item.match || []).includes(active);
      if (matches) link.setAttribute('aria-current', 'page');
      nav.append(link);
    }
  }

  function renderLogin() {
    clear($('nav'));
    clear($('account'));
    const view = clear($('view'));
    const card = el('section', null, 'panel login');
    card.append(el('p', 'RESERVATIONS, THOUGHTFULLY DONE', 'eyebrow'));
    card.append(el('h1', 'A seat for every occasion.'));
    card.append(el('p', 'Sign in to book a table, or to run your restaurant.', 'muted'));
    const form = el('form', null, 'stack');
    const email = el('input', null, null, { id: 'email', type: 'email', value: 'customer@demo.test', autocomplete: 'username', required: 'required' });
    const pass = el('input', null, null, { id: 'password', type: 'password', value: 'Demo12345!', autocomplete: 'current-password', required: 'required' });
    form.append(field('Email', email), field('Password', pass));
    const submit = el('button', 'Sign in', 'btn btn-primary');
    submit.type = 'submit';
    form.append(submit);
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      submit.disabled = true;
      try {
        const result = await api('login', { email: email.value, password: pass.value });
        await boot(result.user);
        notify('Signed in as ' + result.user.name, 'ok');
      } catch (error) {
        fieldError(pass, error.message);
        submit.disabled = false;
      }
    });
    card.append(form);
    const demo = el('details', null, 'demo');
    demo.append(el('summary', 'Demo accounts'));
    const list = el('ul', null, 'demo-list');
    [['Customer', 'customer@demo.test'], ['Manager · Jade & Juniper', 'manager@demo.test, manager2@demo.test'], ['Manager · Ember Kitchen', 'manager3@demo.test'], ['Second customer', 'other@demo.test']].forEach(([role, who]) => {
      const item = el('li');
      item.append(el('strong', role + ': '), document.createTextNode(who));
      list.append(item);
    });
    demo.append(list, el('p', 'Password for every demo account: Demo12345!', 'muted'));
    card.append(demo);
    view.append(card);
  }

  let renderSeq = 0;

  async function render(options) {
    closePicker();
    const soft = !!(options && options.soft);
    const user = state.user;
    if (!user) return renderLogin();
    const role = user.role;
    const items = navs[role] || [];
    const route = routeOf() || (items[0] && items[0].route) || '';
    state.route = route;
    const [name, ...params] = route.split('/');
    const view = $('view');
    const renderer = (views[role] || {})[name];
    if (!renderer) {
      renderNav(items, name);
      clear(view).append(emptyState('Nothing here', 'That page does not exist. Use the navigation above.'));
      return;
    }
    /* Only the last render may paint: two quick clicks must not let the older
       response win. */
    const seq = ++renderSeq;

    if (!soft) {
      renderNav(items, name);
      renderAccount(user);
      clear(view).append(skeleton(4));
      try {
        await renderer(view, params);
      } catch (error) {
        if (seq !== renderSeq) return;
        clear(view).append(emptyState('Could not load this page', error.message || 'Please try again.',
          button('Try again', 'btn btn-primary', () => render())));
      }
      if (seq === renderSeq) document.title = 'TableWise · ' + (name || 'home');
      return;
    }

    /* Soft: the reader keeps the page they are on. The next one is built off-screen
       and swapped in once, so there is no blank frame, no skeleton, and no scroll
       jump. Errors leave the old page alone instead of replacing it with an error. */
    const stage = document.createElement('div');
    try {
      await renderer(stage, params);
    } catch (error) {
      if (seq === renderSeq) notify(error.message || 'Could not refresh this page', 'error');
      return;
    }
    if (seq !== renderSeq || !stage.firstChild) return;   // a newer render won, or the view declined
    const scrollY = typeof window.scrollY === 'number' ? window.scrollY : 0;
    view.setAttribute('aria-busy', 'true');
    swap(view, stage);
    view.removeAttribute('aria-busy');
    if (scrollY) window.scrollTo(0, scrollY);
    document.title = 'TableWise · ' + (name || 'home');
  }

  function refresh() {
    return render({ soft: true });
  }

  function renderAccount(user) {
    const account = clear($('account'));
    account.append(el('span', user.name + (user.restaurant_name ? ' · ' + user.restaurant_name : ''), 'account-who'));
    account.append(button('Sign out', 'btn btn-quiet', async () => {
      try { await api('logout', {}); } catch (error) { /* ignore */ }
      await boot(null);
    }));
  }

  async function boot(user) {
    state.user = user;
    if (!user) {
      notify('');
      return renderLogin();
    }
    const items = navs[user.role] || [];
    const name = routeOf().split('/')[0];
    const known = items.some((item) => item.route === name) || !!(views[user.role] || {})[name];
    if (!known) {
      const fallback = (items[0] && items[0].route) || '';
      if (location.hash !== '#/' + fallback) {
        location.hash = '#/' + fallback;
        return; // hashchange performs the first render
      }
    }
    return render();
  }

  window.addEventListener('hashchange', render);

  window.TW = {
    api, el, button, badge, clear, swap, append, field, notify, fieldError, errorsOf,
    skeleton, emptyState, busyLater, clock, dayLabel, stamp, delay, asDate, isoLocal, sameDay,
    attachDatePicker, attachTimePicker, closePicker,
    drawer, closeLayer, confirmDialog, go, render, refresh, boot, state, views, navs, $
  };
})();
