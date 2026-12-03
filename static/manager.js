/* Manager workspace: the shift in one screen, the booking ledger, and the insight page.
   Written against the contract in docs/ux-revision-plan.md (D3-D14, D21, D22). */
(function () {
  'use strict';

  const { el, button, badge, clear, append } = TW;
  const state = { date: null, ledgerDate: '', limit: 200, scope: 'all', status: '', table: '', insight: { mode: 'days', days: 30, from: '', to: '' } };
  const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

  TW.navs.manager = [
    { route: 'today', label: 'Today' },
    { route: 'bookings', label: 'Bookings' },
    { route: 'insight', label: 'Insight' },
    { route: 'settings', label: 'Settings' }
  ];

  /* ------------------------------------------------------------- helpers */

  function fail(error) {
    TW.notify(error.message || 'Something went wrong', 'error');
  }

  function guestsLabel(count) {
    return count + (count === 1 ? ' guest' : ' guests');
  }

  function guestBadges(guest) {
    const out = [];
    if (guest.flagged) out.push(badge('Needs confirmation', 'warn'));
    if (guest.visits === 0) out.push(badge('First visit'));
    else out.push(badge('Regular', 'accent'));
    if (guest.completed) out.push(badge(guest.no_shows + ' of ' + guest.completed + ' no-show'));
    return out;
  }

  function statusBadge(status) {
    const labels = { booked: 'Booked', attended: 'Attended', no_show: 'No-show', cancelled: 'Cancelled' };
    return badge(labels[status] || status, status === 'no_show' ? 'no_show' : status);
  }

  /** The only legal outcome buttons for a booking, decided by the clock (D8). */
  function allowedActions(reservation) {
    if (reservation.status !== 'booked') return [];
    const now = Date.now();
    const start = TW.asDate(reservation.start_at).getTime();
    const end = TW.asDate(reservation.end_at).getTime();
    if (now < start) return [{ label: 'Cancel booking', status: 'cancelled', danger: true, confirm: 'Cancel this booking? The guest loses the table.' }];
    if (now < end) return [{ label: 'Seated', status: 'attended' }];
    return [
      { label: 'Seated', status: 'attended' },
      { label: 'No-show', status: 'no_show', danger: true, confirm: 'Record a no-show? This changes the guest history for this venue.' }
    ];
  }

  async function setOutcome(id, action) {
    try {
      if (action.confirm && !(await TW.confirmDialog(action.confirm, action.label, true))) return;
      await TW.api('status', { id: id, status: action.status });
      TW.closeLayer();
      TW.notify('Booking updated', 'ok');
      TW.refresh();
    } catch (error) {
      fail(error);
    }
  }

  /** Record that the guest was called and the time is settled. Not a payment. */
  async function setConfirmed(id, value) {
    try {
      await TW.api('reservations/' + id, { confirmed: value }, 'PATCH');
      TW.closeLayer();
      TW.notify(value ? 'Marked confirmed' : 'Confirmation removed', 'ok');
      TW.refresh();
    } catch (error) {
      fail(error);
    }
  }

  function doneLabel(row) {
    if (row.status === 'attended') return 'Seated';
    if (row.status === 'no_show') return 'No-show';
    if (row.status === 'cancelled') return 'Cancelled';
    return row.confirmed_at ? 'Confirmed ' + TW.clock(row.confirmed_at) : 'Handled';
  }

  function actionButtons(reservation, compact) {
    const group = el('div', null, 'actions', { role: 'group', 'aria-label': 'Booking actions for ' + TW.stamp(reservation.start_at) });
    const actions = allowedActions(reservation);
    if (!actions.length) group.append(el('span', 'Final', 'muted'));
    for (const action of actions) {
      group.append(button(action.label, 'btn btn-small ' + (action.danger ? 'btn-danger' : 'btn-primary'), () => setOutcome(reservation.id, action)));
    }
    if (!compact) group.append(button('Details', 'btn btn-small btn-quiet', () => openBooking(reservation.id)));
    return group;
  }

  /* -------------------------------------------------------------- drawer */

  async function openBooking(id) {
    let data;
    try {
      data = await TW.api('reservations/' + id);
    } catch (error) {
      return fail(error);
    }
    const booking = data.reservation;
    const body = el('div', null, 'detail');

    const guestLine = el('div', null, 'detail-guest');
    guestLine.append(el('h3', booking.guest.name));
    append(guestLine, ...guestBadges(booking.guest));
    body.append(guestLine);
    body.append(el('p', 'Seen here ' + booking.guest.visits + ' time(s). Sample: ' + booking.guest.completed + ' completed bookings at this venue.', 'muted'));

    const facts = el('dl', null, 'facts');
    [['When', TW.stamp(booking.start_at) + ' – ' + TW.clock(booking.end_at)],
     ['Table', booking.label + ' · ' + booking.capacity + ' seats'],
     ['Party', guestsLabel(booking.party_size)],
     ['Source', booking.source],
     ['Confirmed', booking.confirmed ? TW.stamp(booking.confirmed_at) : 'Not yet'],
     ['Note', booking.note || 'No note']].forEach(([key, value]) => {
      facts.append(el('dt', key), el('dd', value));
    });
    body.append(facts);

    if (booking.attendance && booking.attendance.length) {
      body.append(el('h3', 'Recorded'));
      const list = el('ul', null, 'plain');
      booking.attendance.forEach((row) => list.append(el('li', row.outcome + ' at ' + TW.stamp(row.recorded_at))));
      body.append(list);
    }

    if (booking.status === 'booked' && TW.asDate(booking.start_at).getTime() > Date.now()) {
      body.append(el('h3', 'Confirmation'));
      body.append(el('p', booking.confirmed
        ? 'The guest was called and the time is settled. A reschedule clears this.'
        : 'Not confirmed yet. A call now is cheaper than an empty table later.', 'muted'));
      const confirmRow = el('div', null, 'actions');
      confirmRow.append(button(booking.confirmed ? 'Undo confirmation' : 'Mark confirmed',
        'btn ' + (booking.confirmed ? 'btn-quiet' : 'btn-primary'), () => setConfirmed(booking.id, !booking.confirmed)));
      body.append(confirmRow);
    }

    const actions = allowedActions(booking);
    const group = el('div', null, 'actions');
    actions.forEach((action) => group.append(button(action.label, 'btn ' + (action.danger ? 'btn-danger' : 'btn-primary'), () => setOutcome(booking.id, action))));
    if (!actions.length) group.append(el('p', 'This booking is final.', 'muted'));
    body.append(el('h3', 'Record an outcome'), group, el('p', 'Outcomes can be recorded once the booking starts; a no-show only after it ends.', 'muted'));

    TW.drawer(booking.guest.name + ' · ' + TW.clock(booking.start_at), body);
  }

  /* --------------------------------------------------------------- today */

  function kpi(label, value, hint) {
    const box = el('div', null, 'kpi');
    box.append(el('span', label, 'kpi-label'), el('strong', String(value), 'kpi-value'));
    if (hint) box.append(el('span', hint, 'kpi-hint'));
    return box;
  }

  function actionRow(item) {
    const row = el('li', null, 'todo');
    const text = el('div', null, 'todo-text');
    text.append(el('p', item.fact, 'todo-fact'), el('p', item.advice, 'todo-advice'));
    row.append(text);
    const kind = el('span', item.kind === 'late' ? 'Late' : item.kind === 'unresolved' ? 'Unrecorded' : item.kind === 'imminent' ? 'Soon' : item.kind === 'flagged' ? 'Confirm' : 'Prepare', 'badge badge-' + (item.kind === 'late' || item.kind === 'unresolved' ? 'warn' : 'accent'));
    row.prepend(kind);
    const go = item.action.status === 'open'
      ? button('Open booking', 'btn btn-small btn-quiet', () => openBooking(item.reservation_id))
      : item.action.status === 'confirmed'
        ? button(item.action.label, 'btn btn-small btn-primary', () => setConfirmed(item.reservation_id, true))
        : button(item.action.label, 'btn btn-small btn-primary', async () => {
          if (item.action.status === 'menu') return openBooking(item.reservation_id);
          await setOutcome(item.reservation_id, { label: item.action.label, status: item.action.status });
        });
    const buttons = el('div', null, 'actions');
    buttons.append(go);
    if (item.action.status === 'confirmed') {
      buttons.append(button('Details', 'btn btn-small btn-quiet', () => openBooking(item.reservation_id)));
    }
    row.append(buttons);
    return row;
  }

  function timelineBlock(day, bookings, tables, periods, tight, offsetMin) {
    if (!periods.length) {
      return TW.emptyState('Closed today', 'No service periods are configured for this weekday.');
    }
    const open = Math.min.apply(null, periods.map((p) => p.open_min));
    const close = Math.max.apply(null, periods.map((p) => p.close_min));
    const span = close - open;
    const percent = (minutes) => Math.max(0, Math.min(100, ((minutes - open) / span) * 100));

    const wrap = el('div', null, 'timeline');
    const head = el('div', null, 'tl-head');
    head.append(el('div', 'Table', 'tl-name'));
    const scale = el('div', null, 'tl-scale');
    for (let minutes = Math.ceil(open / 60) * 60; minutes <= close; minutes += 60) {
      const tick = el('span', (Math.floor(minutes / 60) + ':00').replace(/^(\d):/, '0$1:'), 'tl-tick');
      tick.style.left = percent(minutes) + '%';
      scale.append(tick);
    }
    head.append(scale);
    wrap.append(head);

    const tightIds = new Set();
    tight.forEach((pair) => { tightIds.add(pair[0]); tightIds.add(pair[1]); });

    tables.filter((t) => t.active).forEach((table) => {
      const row = el('div', null, 'tl-row');
      row.append(el('div', table.label + ' · ' + table.capacity, 'tl-name'));
      const track = el('div', null, 'tl-track');
      const own = bookings.filter((b) => b.table_id === table.id);
      if (!own.length) track.append(el('span', 'Free', 'tl-free'));
      own.forEach((booking) => {
        const start = minutesOf(booking.start_at, offsetMin);
        const end = minutesOf(booking.end_at, offsetMin);
        const outside = start < open || end > close;
        const left = percent(start);
        const width = Math.max(1.2, percent(end) - left);
        const block = el('button', null, 'tl-block tl-' + booking.status + (tightIds.has(booking.id) ? ' tl-tight' : '') + (outside ? ' tl-outside' : ''));
        block.type = 'button';
        block.style.left = left + '%';
        block.style.width = width + '%';
        block.title = booking.guest.name + ' · ' + guestsLabel(booking.party_size) + ' · ' + TW.clock(booking.start_at) + '–' + TW.clock(booking.end_at) + (outside ? ' · outside service hours' : '');
        block.append(el('span', booking.start_local + ' ' + booking.guest.name));
        block.addEventListener('click', () => openBooking(booking.id));
        track.append(block);
      });
      row.append(track);
      wrap.append(row);
    });

    const note = el('p', null, 'muted');
    note.textContent = 'Bars are placed on the venue clock. A striped bar has less than 15 minutes before the next party.';
    wrap.append(note);
    return wrap;
  }

  function minutesOf(iso, offsetMin) {
    const date = TW.asDate(iso);
    return date.getUTCHours() * 60 + date.getUTCMinutes() + (offsetMin || 0);
  }

  async function today(view) {
    let dash, todos, plan, waitlist;
    try {
      [dash, todos, plan, waitlist] = await Promise.all([
        TW.api('dashboard'),
        TW.api('actions'),
        TW.api('timeline' + (state.date ? '?date=' + state.date : '')),
        TW.api('waitlist')
      ]);
    } catch (error) {
      return fail(error);
    }
    clear(view);

    const header = el('div', null, 'section-head');
    const title = el('div');
    title.append(el('p', 'SERVICE DESK', 'eyebrow'), el('h2', dash.restaurant.name));
    title.append(el('p', 'Today is ' + dash.today.date + ' · ' + dash.managers.join(', ') + ' on duty', 'muted'));
    header.append(title);
    header.append(button('Print brief', 'btn btn-quiet', () => TW.go('brief')));
    view.append(header);

    const strip = el('div', null, 'kpis');
    append(strip,
      kpi('Today bookings', dash.today.bookings, dash.today.remaining_bookings + ' still to come'),
      kpi('Guests today', dash.today.guests, dash.today.remaining_guests + ' still to come'),
      kpi('Seats now', dash.today.seats_used + ' / ' + dash.today.seats_total, Math.round((dash.today.seats_used / (dash.today.seats_total || 1)) * 100) + '% of the room'),
      kpi('Needs attention', dash.today.pending, waitlist.requests.length + ' on the waiting list'));
    view.append(strip);

    const todoPanel = el('section', null, 'panel');
    const todoHead = el('div', null, 'section-head');
    const todoTitle = el('div');
    todoTitle.append(el('h3', 'Needs you now' + (todos.actions.length ? ' · ' + todos.actions.length : '')));
    todoTitle.append(el('p', 'Late guests, sittings whose outcome is unrecorded, and bookings that need a call.', 'muted'));
    todoHead.append(todoTitle);
    todoPanel.append(todoHead);
    if (!todos.actions.length) {
      todoPanel.append(TW.emptyState('Nothing waiting', 'Every booking today is confirmed or recorded, and nobody is late.'));
    } else {
      const list = el('ul', null, 'todos');
      todos.actions.forEach((item) => list.append(actionRow(item)));
      todoPanel.append(list);
    }
    if (todos.done.length) {
      const folded = el('details', null, 'done');
      folded.append(el('summary', 'Handled today · ' + todos.done.length));
      const list = el('ul', null, 'plain done-list');
      todos.done.forEach((row) => {
        const item = el('li');
        item.append(el('span', TW.clock(row.start_at) + ' · ' + row.guest + ' · ' + row.table, 'done-what'));
        item.append(el('span', doneLabel(row), 'done-state'));
        list.append(item);
      });
      folded.append(list);
      todoPanel.append(folded);
    }
    view.append(todoPanel);

    const planPanel = el('section', null, 'panel');
    const planHead = el('div', null, 'section-head');
    const planTitle = el('div');
    const planDate = el('p', plan.date, 'muted');
    planTitle.append(el('h3', 'Table timeline'), planDate);
    planHead.append(planTitle);
    /* One day at a time: the arrows ask for that day's rows and swap only the
       timeline, so the rest of the shift stays exactly where it is. */
    const timelineHost = el('div', null, 'timeline-host');
    const tightNote = el('p', null, 'muted');
    let shown = plan.date;
    const nav = el('div', null, 'actions');
    nav.append(button('\u2039', 'btn btn-small btn-quiet', () => moveDay(-1)));
    nav.append(button('Today', 'btn btn-small btn-quiet', () => { state.date = null; paintTimeline(null); }));
    nav.append(button('\u203a', 'btn btn-small btn-quiet', () => moveDay(1)));
    planHead.append(nav);
    append(planPanel, planHead, timelineHost, tightNote);
    view.append(planPanel);
    paintTimelineBody(plan);

    function paintTimelineBody(next) {
      shown = next.date;
      planDate.textContent = next.date;
      state.date = next.date === dash.today.date ? null : next.date;
      TW.swap(timelineHost, timelineBlock(next.date, next.bookings, next.tables, next.periods, next.tight, next.offset_min));
      tightNote.hidden = !next.tight.length;
      tightNote.textContent = next.tight.length
        ? 'Tight turns: ' + next.tight.length + ' table handover(s) under 15 minutes.'
        : '';
    }

    function moveDay(delta) {
      const day = new Date(shown + 'T00:00:00');
      day.setDate(day.getDate() + delta);
      state.date = TW.isoLocal(day);
      paintTimeline(state.date);
    }

    async function paintTimeline(date) {
      const finish = TW.busyLater(timelineHost);
      let next;
      try {
        next = await TW.api('timeline' + (date ? '?date=' + date : ''));
      } catch (error) {
        finish();
        fail(error);
        return;
      }
      finish();
      paintTimelineBody(next);
    }
  }

  /* ------------------------------------------------------------ bookings */

  function dayGroups(rows) {
    const groups = new Map();
    rows.forEach((row) => {
      const key = TW.dayLabel(row.start_at);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(row);
    });
    return groups;
  }

  async function bookings(view) {
    let dash;
    try {
      dash = await TW.api('dashboard');
    } catch (error) {
      return fail(error);
    }
    clear(view);
    const head = el('div', null, 'section-head');
    const title = el('div');
    const subtitle = el('p', '', 'muted');
    title.append(el('p', 'LEDGER', 'eyebrow'), el('h2', 'Every booking'), subtitle);
    head.append(title);
    view.append(head);

    const filters = el('form', null, 'filters');
    filters.setAttribute('aria-label', 'Filter bookings');
    const selects = {};
    function addSelect(key, label, options) {
      const select = el('select', null, null, { id: 'filter-' + key });
      options.forEach(([value, text]) => {
        const option = el('option', text);
        option.value = value;
        select.append(option);
      });
      select.value = state[key];
      /* The control keeps its node and its focus; only the ledger below changes. */
      select.addEventListener('change', () => { state[key] = select.value; state.limit = 200; paintResults(); });
      selects[key] = select;
      filters.append(TW.field(label, select));
    }
    addSelect('scope', 'Show', [['all', 'All bookings'], ['upcoming', 'Upcoming'], ['past', 'Past']]);
    const dateInput = el('input', null, null, { id: 'filter-date', type: 'text', value: state.ledgerDate });
    TW.attachDatePicker(dateInput);
    dateInput.addEventListener('change', () => {
      state.ledgerDate = dateInput.value;
      /* A picked day is a whole-day view; an Upcoming/Past slice on top of it
         would silently hide part of that day. */
      if (dateInput.value) {
        state.scope = 'all';
        selects.scope.value = 'all';
      }
      state.limit = 200;
      paintResults();
    });
    filters.append(TW.field('Date', dateInput));
    addSelect('status', 'Status', [['', 'All statuses'], ['booked', 'Booked'], ['attended', 'Attended'], ['no_show', 'No-show'], ['cancelled', 'Cancelled']]);
    addSelect('table', 'Table', [['', 'All tables']].concat(dash.tables.map((t) => [String(t.id), t.label + ' · ' + t.capacity])));
    view.append(filters);
    filters.addEventListener('submit', (event) => event.preventDefault());

    const resultsHost = el('div', null, 'ledger');
    view.append(resultsHost);

    let token = 0;

    function resetFilters() {
      state.scope = 'all';
      state.status = '';
      state.table = '';
      state.ledgerDate = '';
      state.limit = 200;
      selects.scope.value = 'all';
      selects.status.value = '';
      selects.table.value = '';
      dateInput.value = '';
      paintResults();
    }

    async function paintResults() {
      const mine = ++token;
      const finish = TW.busyLater(resultsHost);
      let data;
      try {
        data = await TW.api('reservations?scope=' + state.scope + '&status=' + state.status
          + '&table_id=' + state.table + '&date=' + encodeURIComponent(state.ledgerDate)
          + '&limit=' + state.limit);
      } catch (error) {
        finish();
        if (mine === token) fail(error);
        return;
      }
      finish();
      if (mine !== token) return;
      subtitle.textContent = data.total + ' booking(s) match. Showing ' + data.reservations.length + '.';
      TW.swap(resultsHost, ledgerOf(data));
    }

    function ledgerOf(data) {
      const box = el('div');
      if (!data.reservations.length) {
        box.append(TW.emptyState('No bookings match', 'Try a wider date range or clear the table filter.',
          button('Reset filters', 'btn btn-quiet', resetFilters)));
        return box;
      }

      const wrap = el('div', null, 'table-wrap');
      const table = el('table', null, 'stack-mobile');
      table.append(el('caption', 'Bookings for ' + dash.restaurant.name + ', grouped by day.'));
      const headRow = el('tr');
      ['When', 'Guest', 'Table', 'Party', 'Status', 'Actions'].forEach((text) => headRow.append(el('th', text, null, { scope: 'col' })));
      const thead = el('thead');
      thead.append(headRow);
      table.append(thead);

      dayGroups(data.reservations).forEach((rows, label) => {
        const body = el('tbody');
        const groupRow = el('tr');
        const groupCell = el('th', label + ' · ' + rows.length, null, { scope: 'colgroup', colspan: '6' });
        groupCell.className = 'group-cell';
        groupRow.append(groupCell);
        body.append(groupRow);
        rows.forEach((row) => {
          const tr = el('tr');
          tr.append(el('td', TW.clock(row.start_at) + ' – ' + TW.clock(row.end_at), null, { 'data-label': 'When' }));
          const guestCell = el('td', null, null, { 'data-label': 'Guest' });
          const guestHead = el('div', null, 'guest-head');
          guestHead.append(el('strong', row.guest.name));
          if (row.note) {
            const marker = badge('Note', 'warn');
            marker.title = row.note;
            guestHead.append(marker);
          }
          guestCell.append(guestHead);
          const guestFlags = el('div', null, 'guest-badges');
          guestBadges(row.guest).forEach((b) => guestFlags.append(b));
          guestCell.append(guestFlags);
          tr.append(guestCell);
          tr.append(el('td', row.label + ' · ' + row.capacity, null, { 'data-label': 'Table' }));
          tr.append(el('td', String(row.party_size), null, { 'data-label': 'Party' }));
          const statusCell = el('td', null, null, { 'data-label': 'Status' });
          statusCell.append(statusBadge(row.status));
          if (row.confirmed) statusCell.append(document.createTextNode(' '), badge('Confirmed', 'accent'));
          tr.append(statusCell);
          const actionCell = el('td', null, null, { 'data-label': 'Actions' });
          actionCell.append(actionButtons(row));
          tr.append(actionCell);
          body.append(tr);
        });
        table.append(body);
      });
      wrap.append(table);
      box.append(wrap);

      if (data.reservations.length < data.total) {
        box.append(button('Load more (' + (data.total - data.reservations.length) + ' left)', 'btn btn-quiet',
          () => { state.limit += 200; paintResults(); }));
      }
      return box;
    }

    await paintResults();
  }

  /* ------------------------------------------------------------- insight */

  const NS = 'http://www.w3.org/2000/svg';
  const SOURCE_NAMES = { online: 'Online', phone: 'Phone', walk_in: 'Walk-in' };

  function svgEl(tag, attrs) {
    const node = document.createElementNS(NS, tag);
    Object.keys(attrs || {}).forEach((key) => node.setAttribute(key, String(attrs[key])));
    return node;
  }

  /* A friendly tick size, so the vertical axis reads 0 / 5 / 10 instead of 0 / 3.7. */
  function niceStep(peak) {
    const rough = Math.max(1, peak) / 4;
    const steps = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000];
    for (let index = 0; index < steps.length; index++) {
      if (steps[index] >= rough) return steps[index];
    }
    return Math.ceil(rough / 1000) * 1000;
  }

  function shortDay(day) {
    return day.slice(5).replace('-', '/');
  }

  function percent(value) {
    return value === null || value === undefined ? '\u2014' : Math.round(value * 100) + '%';
  }

  /** Bookings per day with both axes drawn: a line without axes is decoration, not a chart. */
  function lineChart(series, days) {
    const width = 720, height = 270;
    const pad = { top: 22, right: 18, bottom: 44, left: 52 };
    const plotW = width - pad.left - pad.right, plotH = height - pad.top - pad.bottom;
    const peak = Math.max.apply(null, series.map((day) => Math.max(day.bookings, day.no_shows)).concat([1]));
    const step = niceStep(peak);
    const top = Math.ceil(peak / step) * step;
    const x = (index) => pad.left + (series.length > 1 ? (index / (series.length - 1)) * plotW : plotW / 2);
    const y = (value) => pad.top + plotH - (value / top) * plotH;

    const svg = svgEl('svg', { viewBox: '0 0 ' + width + ' ' + height, role: 'img', class: 'chart' });
    svg.setAttribute('aria-label', 'Bookings and no-shows per day, ' + series[0].date + ' to ' + series[series.length - 1].date);
    const title = svgEl('title');
    title.textContent = 'Bookings and no-shows per day';
    svg.append(title);

    for (let value = 0; value <= top; value += step) {
      svg.append(svgEl('line', {
        x1: pad.left, x2: width - pad.right, y1: y(value), y2: y(value),
        class: value === 0 ? 'chart-axis' : 'chart-grid'
      }));
      const tick = svgEl('text', { x: pad.left - 10, y: y(value) + 4, class: 'chart-tick', 'text-anchor': 'end' });
      tick.textContent = String(value);
      svg.append(tick);
    }

    const stride = Math.max(1, Math.ceil(series.length / 7));
    series.forEach((day, index) => {
      if (index % stride !== 0 && index !== series.length - 1) return;
      const label = svgEl('text', { x: x(index), y: height - 18, class: 'chart-tick', 'text-anchor': 'middle' });
      label.textContent = shortDay(day.date);
      svg.append(label);
    });

    svg.append(svgEl('line', { x1: pad.left, x2: pad.left, y1: pad.top, y2: pad.top + plotH, class: 'chart-axis' }));
    const axisName = svgEl('text', {
      x: 14, y: pad.top + plotH / 2, class: 'chart-axis-name', 'text-anchor': 'middle',
      transform: 'rotate(-90 14 ' + (pad.top + plotH / 2) + ')'
    });
    axisName.textContent = 'Bookings per day';
    svg.append(axisName);
    const dayName = svgEl('text', { x: width - pad.right, y: height - 3, class: 'chart-axis-name', 'text-anchor': 'end' });
    dayName.textContent = 'Date · ' + days + ' day' + (days === 1 ? '' : 's');
    svg.append(dayName);

    [['bookings', 'chart-bookings'], ['no_shows', 'chart-noshows']].forEach(([key, cls]) => {
      svg.append(svgEl('polyline', { points: series.map((day, index) => x(index) + ',' + y(day[key])).join(' '), class: cls }));
    });
    if (series.length <= 40) {
      series.forEach((day, index) => svg.append(svgEl('circle', { cx: x(index), cy: y(day.bookings), r: 2.4, class: 'chart-dot' })));
    }
    return svg;
  }

  function legendItem(cls, text) {
    const item = el('li');
    item.append(el('span', null, 'swatch ' + cls), el('span', text, 'legend-name'));
    return item;
  }

  function pieChart(rows) {
    const size = 200, centre = size / 2, radius = 84;
    const total = rows.reduce((sum, row) => sum + row.count, 0);
    const svg = svgEl('svg', { viewBox: '0 0 ' + size + ' ' + size, role: 'img', class: 'pie' });
    svg.setAttribute('aria-label', 'Share of bookings by source');
    const title = svgEl('title');
    title.textContent = 'Share of bookings by source';
    svg.append(title);
    if (rows.length === 1) {
      svg.append(svgEl('circle', { cx: centre, cy: centre, r: radius, class: 'slice slice-0' }));
      return svg;
    }
    let angle = -Math.PI / 2;
    rows.forEach((row, index) => {
      const sweep = (row.count / total) * Math.PI * 2;
      if (sweep > 0.0001) {
        const large = sweep > Math.PI ? 1 : 0;
        const x1 = centre + radius * Math.cos(angle), y1 = centre + radius * Math.sin(angle);
        const x2 = centre + radius * Math.cos(angle + sweep), y2 = centre + radius * Math.sin(angle + sweep);
        svg.append(svgEl('path', {
          d: 'M' + centre + ' ' + centre + 'L' + x1 + ' ' + y1 + 'A' + radius + ' ' + radius + ' 0 ' + large + ' 1 ' + x2 + ' ' + y2 + 'Z',
          class: 'slice slice-' + index
        }));
      }
      angle += sweep;
    });
    return svg;
  }

  function sourceLegend(rows) {
    const list = el('ul', null, 'legend');
    rows.forEach((row, index) => {
      const item = el('li');
      item.append(el('span', null, 'swatch slice-' + index));
      item.append(el('span', SOURCE_NAMES[row.source] || row.source, 'legend-name'));
      item.append(el('span', row.count + ' · ' + percent(row.share), 'legend-value'));
      list.append(item);
    });
    return list;
  }

  function insightQuery() {
    const chosen = state.insight;
    return chosen.mode === 'range'
      ? 'insights?from=' + encodeURIComponent(chosen.from) + '&to=' + encodeURIComponent(chosen.to)
      : 'insights?days=' + chosen.days;
  }

  async function insight(view) {
    let data;
    try {
      data = await TW.api(insightQuery());
    } catch (error) {
      return fail(error);
    }
    clear(view);
    const head = el('div', null, 'section-head');
    const title = el('div');
    const heading = el('h2', '');
    const rangeLine = el('p', '', 'muted');
    title.append(el('p', 'INSIGHT', 'eyebrow'), heading, rangeLine);
    head.append(title);
    view.append(head);

    const controls = el('form', null, 'filters');
    controls.setAttribute('aria-label', 'Reporting window');
    const presets = el('div', null, 'presets', { role: 'group', 'aria-labelledby': 'insight-quick-label' });
    const chips = [];
    [7, 14, 30, 90].forEach((days) => {
      const chip = button(days + ' days', 'preset', () => {
        state.insight = { mode: 'days', days: days, from: '', to: '' };
        syncPresets();
        load();
      });
      chips.push({ days: days, node: chip });
      presets.append(chip);
    });
    /* A group of buttons must not be wrapped in <label>: the label nominates its
       first button as the labelled control, and browsers can mirror hover onto
       that button (e.g. 7 days staying lit while 90 days is hovered). */
    const quick = el('div', null, 'field');
    quick.append(el('span', 'Quick range', 'field-label', { id: 'insight-quick-label' }), presets);
    controls.append(quick);
    const from = el('input', null, null, { type: 'text', id: 'insight-from', value: data.from, max: data.to });
    const to = el('input', null, null, { type: 'text', id: 'insight-to', value: data.to, max: data.to });
    TW.attachDatePicker(from);
    TW.attachDatePicker(to);
    controls.append(TW.field('From', from), TW.field('To', to));
    const apply = el('button', 'Apply dates', 'btn btn-primary');
    apply.type = 'submit';
    controls.append(apply);
    controls.addEventListener('submit', (event) => {
      event.preventDefault();
      if (!from.value || !to.value) {
        TW.notify('Pick both dates', 'error');
        return;
      }
      state.insight = { mode: 'range', days: state.insight.days, from: from.value, to: to.value };
      syncPresets();
      load();
    });
    view.append(controls);

    /* The window controls stay put; the report under them is replaced in one step. */
    const report = el('div', null, 'insight-report');
    view.append(report);

    function syncPresets() {
      chips.forEach((chip) => {
        const on = state.insight.mode === 'days' && state.insight.days === chip.days;
        chip.node.setAttribute('aria-pressed', on ? 'true' : 'false');
        chip.node.classList.toggle('preset-on', on);
      });
    }

    async function load() {
      const finish = TW.busyLater(report);
      let next;
      try {
        next = await TW.api(insightQuery());
      } catch (error) {
        finish();
        fail(error);
        return;
      }
      finish();
      paint(next);
    }

    syncPresets();
    paint(data);

    function paint(data) {
      heading.textContent = data.days === 1 ? 'One day' : 'Last ' + data.days + ' days';
      rangeLine.textContent = data.from + ' \u2192 ' + data.to + ' \u00b7 the venue\u2019s own clock';
      /* Keep the date fields honest: a quick range changes them too, and the report
         and the fields must never disagree. */
      from.value = data.from;
      to.value = data.to;
      from.max = data.to;
      to.max = data.to;
      const box = el('div');

      const strip = el('div', null, 'kpis');
      append(strip,
        kpi('Bookings', data.totals.bookings, data.totals.guests + ' guests'),
        kpi('Seated', data.totals.attended, data.totals.completed + ' completed sittings'),
        kpi('No-show rate', percent(data.totals.no_show_rate), data.totals.no_shows + ' of ' + data.totals.completed),
        kpi('Cancelled', data.totals.cancelled, percent(data.totals.cancel_rate) + ' of bookings'));
      box.append(strip);

      const trend = el('section', null, 'panel');
      trend.append(el('h3', 'Bookings per day'));
      trend.append(lineChart(data.series, data.days));
      const legend = el('ul', null, 'legend legend-inline');
      legend.append(legendItem('chart-bookings', 'Bookings'), legendItem('chart-noshows', 'No-shows'));
      trend.append(legend);
      const numbers = el('details', null, 'done');
      numbers.append(el('summary', 'Show the daily numbers'));
      const daily = el('table', null, 'stack-mobile');
      daily.append(el('caption', 'The same series as the chart, day by day.'));
      const dailyHead = el('tr');
      ['Date', 'Bookings', 'Guests', 'Seated', 'No-shows'].forEach((text) => dailyHead.append(el('th', text, null, { scope: 'col' })));
      const dailyHeadGroup = el('thead');
      dailyHeadGroup.append(dailyHead);
      daily.append(dailyHeadGroup);
      const dailyBody = el('tbody');
      data.series.forEach((day) => {
        const tr = el('tr');
        tr.append(el('td', day.date, null, { 'data-label': 'Date' }), el('td', String(day.bookings), null, { 'data-label': 'Bookings' }),
          el('td', String(day.guests), null, { 'data-label': 'Guests' }), el('td', String(day.attended), null, { 'data-label': 'Seated' }),
          el('td', String(day.no_shows), null, { 'data-label': 'No-shows' }));
        dailyBody.append(tr);
      });
      daily.append(dailyBody);
      numbers.append(daily);
      trend.append(numbers);
      box.append(trend);

      const grid = el('div', null, 'grid grid-2');
      const sources = el('section', null, 'panel');
      sources.append(el('h3', 'Where bookings come from'));
      if (!data.sources.length) {
        sources.append(el('p', 'No bookings in this window.', 'muted'));
      } else {
        const pieWrap = el('div', null, 'pie-wrap');
        pieWrap.append(pieChart(data.sources));
        sources.append(pieWrap, sourceLegend(data.sources));
        sources.append(el('p', 'Share of ' + data.totals.bookings + ' bookings taken in this window.', 'muted'));
      }
      grid.append(sources);

      const bands = el('section', null, 'panel');
      bands.append(el('h3', 'No-shows by party size'));
      const bandTable = el('table', null, 'stack-mobile');
      bandTable.append(el('caption', 'Rate is no-shows divided by completed sittings, so unstarted bookings do not dilute it.'));
      const bandHead = el('tr');
      ['Party', 'Bookings', 'Completed', 'No-shows', 'No-show rate'].forEach((text) => bandHead.append(el('th', text, null, { scope: 'col' })));
      const bandHeadGroup = el('thead');
      bandHeadGroup.append(bandHead);
      bandTable.append(bandHeadGroup);
      const bandBody = el('tbody');
      data.party_bands.forEach((band) => {
        const tr = el('tr');
        tr.append(el('td', band.band, null, { 'data-label': 'Party' }), el('td', String(band.bookings), null, { 'data-label': 'Bookings' }),
          el('td', String(band.completed), null, { 'data-label': 'Completed' }), el('td', String(band.no_shows), null, { 'data-label': 'No-shows' }),
          el('td', percent(band.rate), null, { 'data-label': 'No-show rate' }));
        bandBody.append(tr);
      });
      bandTable.append(bandBody);
      const bandFoot = el('tr');
      bandFoot.append(el('th', 'All parties', null, { scope: 'row' }), el('td', String(data.totals.bookings), null, { 'data-label': 'Bookings' }),
        el('td', String(data.totals.completed), null, { 'data-label': 'Completed' }), el('td', String(data.totals.no_shows), null, { 'data-label': 'No-shows' }),
        el('td', percent(data.totals.no_show_rate), null, { 'data-label': 'No-show rate' }));
      const bandFootGroup = el('tfoot');
      bandFootGroup.append(bandFoot);
      bandTable.append(bandFootGroup);
      bands.append(bandTable);
      if (!data.totals.completed) {
        bands.append(el('p', 'No completed sittings yet in this window, so there is no rate to quote.', 'muted'));
      }
      grid.append(bands);
      box.append(grid);

      const rule = el('section', null, 'panel');
      rule.append(el('h3', 'How a guest is marked'));
      rule.append(el('p', 'A booking shows "Needs confirmation" when the guest has at least ' + data.rule.min_samples + ' completed bookings at this venue and at least ' + Math.round(data.rule.ratio * 100) + '% of the last ' + data.rule.completed_window + ' were no-shows.', 'muted'));
      rule.append(el('p', 'Only this venue\u2019s history is counted. Nothing from other restaurants is visible here.', 'muted'));
      box.append(rule);

      TW.swap(report, box);
    }
  }

  /* ------------------------------------------------------------ settings */

  async function settings(view) {
    let dash, waitlist;
    try {
      [dash, waitlist] = await Promise.all([TW.api('dashboard'), TW.api('waitlist')]);
    } catch (error) {
      return fail(error);
    }
    clear(view);
    const head = el('div', null, 'section-head');
    const title = el('div');
    title.append(el('p', 'SETTINGS', 'eyebrow'), el('h2', dash.restaurant.name));
    title.append(el('p', dash.restaurant.address + ' · ' + dash.restaurant.phone, 'muted'));
    head.append(title);
    head.append(button('+ Add table', 'btn btn-primary', () => addTable(dash)));
    view.append(head);
    view.append(hoursPanel(dash));
    view.append(rulesPanel(dash));

    const tablePanel = el('section', null, 'panel');
    tablePanel.append(el('h3', 'Dining tables'));
    const wrap = el('div', null, 'table-wrap');
    const grid = el('table', null, 'stack-mobile');
    grid.append(el('caption', 'Deactivating a table keeps its history; it only stops new bookings.'));
    const headRow = el('tr');
    ['Table', 'Seats', 'Status', ''].forEach((text) => headRow.append(el('th', text, null, { scope: 'col' })));
    const gridHead = el('thead');
    gridHead.append(headRow);
    grid.append(gridHead);
    const body = el('tbody');
    dash.tables.forEach((table) => {
      const tr = el('tr');
      tr.append(el('td', table.label, null, { 'data-label': 'Table' }));
      const seatCell = el('td', null, null, { 'data-label': 'Seats' });
      const seats = el('input', null, 'seat-input', { type: 'number', min: '1', max: '20', value: String(table.capacity), 'aria-label': 'Seats for ' + table.label });
      seatCell.append(seats);
      tr.append(seatCell);
      tr.append(el('td', table.active ? 'Active' : 'Inactive', null, { 'data-label': 'Status' }));
      const actionCell = el('td', null, 'actions', { 'data-label': 'Actions' });
      actionCell.append(button('Save seats', 'btn btn-small btn-quiet', async () => {
        try {
          await TW.api('tables/' + table.id, { capacity: Number(seats.value) }, 'PATCH');
          TW.notify('Table updated', 'ok');
          TW.refresh();
        } catch (error) {
          TW.fieldError(seats, error.message);
        }
      }));
      actionCell.append(button(table.active ? 'Deactivate' : 'Reactivate', 'btn btn-small ' + (table.active ? 'btn-danger' : 'btn-quiet'), async () => {
        try {
          await TW.api('tables/' + table.id, { active: !table.active }, 'PATCH');
          TW.notify(table.active ? 'Table deactivated' : 'Table reactivated', 'ok');
          TW.refresh();
        } catch (error) {
          TW.notify(error.message, 'error');
        }
      }));
      tr.append(actionCell);
      body.append(tr);
    });
    grid.append(body);
    wrap.append(grid);
    tablePanel.append(wrap);
    view.append(tablePanel);

    const waitPanel = el('section', null, 'panel');
    waitPanel.append(el('h3', 'Waiting list'));
    if (!waitlist.requests.length) {
      waitPanel.append(TW.emptyState('Nobody waiting', 'Guests who ask to be told about a free table appear here.'));
    } else {
      const list = el('ul', null, 'plain');
      waitlist.requests.forEach((request) => {
        const item = el('li');
        item.append(el('strong', request.guest), document.createTextNode(' · ' + request.date + ' · ' + request.party_size + ' guests · ' + twMinutes(request.from_min) + '–' + twMinutes(request.to_min) + ' · ' + request.status));
        if (request.status === 'active') {
          item.append(button('Notify', 'btn btn-small btn-primary', async () => {
            try {
              await TW.api('waitlist/' + request.id + '/notify', {}, 'POST');
              TW.notify('Guest notified. The table is still not held.', 'ok');
              TW.refresh();
            } catch (error) {
              fail(error);
            }
          }));
        }
        list.append(item);
      });
      waitPanel.append(list);
    }
    waitPanel.append(el('p', 'A notification never holds a table. The guest has to book it.', 'muted'));
    view.append(waitPanel);
  }

  function twMinutes(minutes) {
    return (minutes < 600 ? '0' : '') + Math.floor(minutes / 60) + ':' + (minutes % 60 < 10 ? '0' : '') + (minutes % 60);
  }

  function clockMinutes(value) {
    const match = /^(\d{1,2}):(\d{2})$/.exec(String(value || ''));
    if (!match) return NaN;
    const minutes = Number(match[1]) * 60 + Number(match[2]);
    return minutes >= 0 && minutes <= 1440 ? minutes : NaN;
  }

  /* --------------------------------------------------------- hours & rules */

  function hoursPanel(dash) {
    const panel = el('section', null, 'panel');
    panel.append(el('h3', 'Opening hours'));
    panel.append(el('p', 'Every start time a guest can pick is generated from these windows. A day with no window is closed.', 'muted'));
    const wrap = el('div', null, 'table-wrap');
    const table = el('table', null, 'stack-mobile');
    table.append(el('caption', 'Service periods per weekday, on the venue\u2019s own clock.'));
    const headRow = el('tr');
    ['Day', 'Service', 'Add'].forEach((text) => headRow.append(el('th', text, null, { scope: 'col' })));
    const thead = el('thead');
    thead.append(headRow);
    table.append(thead);
    const body = el('tbody');
    WEEKDAYS.forEach((name, weekday) => {
      const tr = el('tr');
      tr.append(el('th', name, null, { scope: 'row' }));
      const cell = el('td', null, null, { 'data-label': 'Service' });
      const periods = dash.service_periods.filter((period) => Number(period.weekday) === weekday);
      if (!periods.length) cell.append(badge('Closed', 'warn'));
      periods.forEach((period) => {
        const chip = el('span', null, 'period');
        chip.append(el('strong', period.label), el('span', twMinutes(period.open_min) + '\u2013' + twMinutes(period.close_min), 'period-time'));
        chip.append(button('Edit', 'btn btn-small btn-quiet', () => editPeriod(dash, period, weekday)));
        chip.append(button('Remove', 'btn btn-small btn-quiet', () => removePeriod(period)));
        cell.append(chip);
      });
      tr.append(cell);
      const addCell = el('td', null, 'actions', { 'data-label': 'Add' });
      addCell.append(button('+ Period', 'btn btn-small btn-quiet', () => editPeriod(dash, null, weekday)));
      tr.append(addCell);
      body.append(tr);
    });
    table.append(body);
    wrap.append(table);
    panel.append(wrap);
    panel.append(el('p', 'Shortening or closing a day is refused while a confirmed booking would fall outside the new hours.', 'muted'));
    return panel;
  }

  function editPeriod(dash, period, weekday) {
    const form = el('form', null, 'stack');
    const label = el('input', null, null, { id: 'period-label', maxlength: '24', value: period ? period.label : '' });
    const open = el('input', null, null, { id: 'period-open', type: 'text', value: period ? twMinutes(period.open_min) : '18:00' });
    const close = el('input', null, null, { id: 'period-close', type: 'text', value: period ? twMinutes(period.close_min) : '22:00' });
    TW.attachTimePicker(open);
    TW.attachTimePicker(close);
    form.append(TW.field('Name', label, 'For example Lunch or Dinner.'),
      TW.field('Opens', open), TW.field('Closes', close));
    const submit = el('button', period ? 'Save hours' : 'Add hours', 'btn btn-primary');
    submit.type = 'submit';
    const submitRow = el('div', null, 'actions');
    submitRow.append(submit);
    form.append(submitRow);
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const openMin = clockMinutes(open.value);
      const closeMin = clockMinutes(close.value);
      if (!(openMin < closeMin)) {
        TW.fieldError(close, 'Closing time must be after opening time');
        return;
      }
      submit.disabled = true;
      try {
        const body = { label: label.value.trim(), open_min: openMin, close_min: closeMin };
        if (period) await TW.api('service-periods/' + period.id, body, 'PATCH');
        else await TW.api('service-periods', { weekday: weekday, label: body.label, open_min: openMin, close_min: closeMin });
        TW.closeLayer();
        TW.notify(period ? 'Hours updated' : 'Hours added', 'ok');
        TW.refresh();
      } catch (error) {
        TW.fieldError(label, error.message);
        submit.disabled = false;
      }
    });
    TW.drawer((period ? 'Edit ' : 'Add ') + 'service \u00b7 ' + WEEKDAYS[weekday], form);
  }

  async function removePeriod(period) {
    const question = 'Remove ' + period.label + ' (' + twMinutes(period.open_min) + '\u2013' + twMinutes(period.close_min) + ')?';
    if (!(await TW.confirmDialog(question, 'Remove hours', true))) return;
    try {
      await TW.api('service-periods/' + period.id, {}, 'DELETE');
      TW.notify('Hours removed', 'ok');
      TW.refresh();
    } catch (error) {
      fail(error);
    }
  }

  function rulesPanel(dash) {
    const panel = el('section', null, 'panel');
    panel.append(el('h3', 'Booking rules'));
    panel.append(el('p', 'These decide which start times a guest sees on the venue page, and how long they may keep the table.', 'muted'));
    const form = el('form', null, 'stack');
    const gridSelect = el('select', null, null, { id: 'slot-interval' });
    [15, 30, 45, 60, 90, 120].forEach((value) => {
      const option = el('option', 'Every ' + value + ' minutes');
      option.value = String(value);
      gridSelect.append(option);
    });
    gridSelect.value = String(dash.restaurant.slot_interval_min);
    form.append(TW.field('Offer a start time', gridSelect, 'Inside each service period, counting from the moment it opens.'));

    const choices = el('fieldset', null, 'choices');
    choices.append(el('legend', 'Sitting lengths on offer'));
    const boxes = [];
    [60, 90, 120].forEach((value) => {
      const input = el('input', null, null, { id: 'sitting-' + value, type: 'checkbox', value: String(value) });
      input.checked = dash.durations.indexOf(value) >= 0;
      const box = el('label', null, 'choice', { for: 'sitting-' + value });
      box.append(input, el('span', value + ' minutes'));
      choices.append(box);
      boxes.push({ value: value, input: input });
    });
    form.append(choices);

    const submit = el('button', 'Save booking rules', 'btn btn-primary');
    submit.type = 'submit';
    const submitRow = el('div', null, 'actions');
    submitRow.append(submit);
    form.append(submitRow);
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const durations = boxes.filter((box) => box.input.checked).map((box) => box.value);
      if (!durations.length) {
        TW.notify('Keep at least one sitting length', 'error');
        return;
      }
      submit.disabled = true;
      try {
        await TW.api('settings', { slot_interval_min: Number(gridSelect.value), durations: durations }, 'PATCH');
        TW.notify('Booking rules saved', 'ok');
        TW.refresh();
      } catch (error) {
        TW.notify(error.message, 'error');
        submit.disabled = false;
      }
    });
    panel.append(form);
    panel.append(el('p', 'Changing a sitting length never moves a booking that already exists.', 'muted'));
    return panel;
  }

  function addTable(dash) {
    const form = el('form', null, 'stack');
    const label = el('input', null, null, { id: 'new-table-label', maxlength: '30', placeholder: 'T07', required: 'required' });
    const seats = el('input', null, null, { id: 'new-table-seats', type: 'number', min: '1', max: '20', value: '4', required: 'required' });
    form.append(TW.field('Table label', label), TW.field('Seats', seats));
    const submit = el('button', 'Add table', 'btn btn-primary');
    submit.type = 'submit';
    form.append(submit);
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      submit.disabled = true;
      try {
        await TW.api('tables', { label: label.value.trim(), capacity: Number(seats.value) });
        TW.closeLayer();
        TW.notify('Table added', 'ok');
        TW.refresh();
      } catch (error) {
        TW.fieldError(label, error.message);
        submit.disabled = false;
      }
    });
    TW.drawer('New table for ' + dash.restaurant.name, form);
  }

  /* --------------------------------------------------------------- brief */

  async function brief(view) {
    let dash, todos, plan;
    try {
      [dash, todos, plan] = await Promise.all([TW.api('dashboard'), TW.api('actions'), TW.api('timeline')]);
    } catch (error) {
      return fail(error);
    }
    clear(view);
    view.append(el('p', 'PRE-SHIFT BRIEF', 'eyebrow'), el('h1', dash.restaurant.name), el('p', dash.today.date + ' · ' + dash.today.bookings + ' bookings · ' + dash.today.guests + ' guests', 'muted'));
    view.append(button('Print', 'btn btn-primary', () => window.print()));
    const sections = [
      ['Needs attention', todos.actions.map((item) => item.fact + ' — ' + item.advice)],
      ['Still unconfirmed', plan.bookings.filter((b) => b.status === 'booked' && !b.confirmed)
        .map((b) => b.start_local + ' ' + b.label + ' · ' + b.guest.name + ' · ' + guestsLabel(b.party_size))],
      ['Running order', plan.bookings.map((b) => b.start_local + ' ' + b.label + ' · ' + b.guest.name + ' · ' + guestsLabel(b.party_size) + (b.note ? ' · ' + b.note : ''))],
      ['Confirmed guests with a note', plan.bookings.filter((b) => b.note).map((b) => b.guest.name + ': ' + b.note)]
    ];
    sections.forEach(([title, lines]) => {
      const panel = el('section', null, 'panel');
      panel.append(el('h3', title));
      if (!lines.length) panel.append(el('p', 'Nothing flagged for this shift.', 'muted'));
      else {
        const list = el('ul', null, 'plain');
        lines.forEach((text) => list.append(el('li', text)));
        panel.append(list);
      }
      view.append(panel);
    });
  }

  TW.views.manager = { today: today, bookings: bookings, insight: insight, settings: settings, brief: brief };
})();
