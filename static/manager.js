/* Manager workspace: the shift in one screen, the booking ledger, and the insight page.
   Written against the contract in docs/ux-revision-plan.md (D3-D14, D21, D22). */
(function () {
  'use strict';

  const { el, button, badge, clear, append } = TW;
  const state = { date: null, limit: 200, scope: 'all', status: '', table: '' };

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
      TW.render();
    } catch (error) {
      fail(error);
    }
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
      : button(item.action.label, 'btn btn-small btn-primary', async () => {
        if (item.action.status === 'menu') return openBooking(item.reservation_id);
        await setOutcome(item.reservation_id, { label: item.action.label, status: item.action.status });
      });
    row.append(go);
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
      kpi('Today bookings', dash.today.bookings),
      kpi('Guests expected', dash.today.guests),
      kpi('Seats used', dash.today.seats_used + ' / ' + dash.today.seats_total, Math.round((dash.today.seats_used / (dash.today.seats_total || 1)) * 100) + '% of the room'),
      kpi('Needs attention', dash.today.pending, waitlist.requests.length + ' on the waiting list'));
    view.append(strip);

    const todoPanel = el('section', null, 'panel');
    todoPanel.append(el('h3', 'Needs you now'));
    if (!todos.actions.length) {
      todoPanel.append(TW.emptyState('Nothing waiting', 'Every booking today has an outcome recorded, and nobody is late.'));
    } else {
      const list = el('ul', null, 'todos');
      todos.actions.forEach((item) => list.append(actionRow(item)));
      todoPanel.append(list);
    }
    view.append(todoPanel);

    const planPanel = el('section', null, 'panel');
    const planHead = el('div', null, 'section-head');
    const planTitle = el('div');
    planTitle.append(el('h3', 'Table timeline'), el('p', plan.date, 'muted'));
    planHead.append(planTitle);
    const nav = el('div', null, 'actions');
    nav.append(button('‹', 'btn btn-small btn-quiet', () => shiftDay(plan.date, -1)));
    nav.append(button('Today', 'btn btn-small btn-quiet', () => { state.date = null; TW.render(); }));
    nav.append(button('›', 'btn btn-small btn-quiet', () => shiftDay(plan.date, 1)));
    planHead.append(nav);
    planPanel.append(planHead);
    planPanel.append(timelineBlock(plan.date, plan.bookings, plan.tables, plan.periods, plan.tight, plan.offset_min));
    if (plan.tight.length) {
      planPanel.append(el('p', 'Tight turns: ' + plan.tight.length + ' table handover(s) under 15 minutes.', 'muted'));
    }
    view.append(planPanel);
  }

  function shiftDay(date, delta) {
    const day = new Date(date + 'T00:00:00');
    day.setDate(day.getDate() + delta);
    state.date = TW.isoLocal(day);
    TW.render();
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
    let dash, data;
    try {
      [dash, data] = await Promise.all([
        TW.api('dashboard'),
        TW.api('reservations?scope=' + state.scope + '&status=' + state.status + '&table_id=' + state.table + '&limit=' + state.limit)
      ]);
    } catch (error) {
      return fail(error);
    }
    clear(view);
    const head = el('div', null, 'section-head');
    const title = el('div');
    title.append(el('p', 'LEDGER', 'eyebrow'), el('h2', 'Every booking'));
    title.append(el('p', data.total + ' booking(s) match. Showing ' + data.reservations.length + '.', 'muted'));
    head.append(title);
    view.append(head);

    const filters = el('form', null, 'filters');
    filters.setAttribute('aria-label', 'Filter bookings');
    const selects = {};
    [['scope', 'Show', [['all', 'All bookings'], ['upcoming', 'Upcoming'], ['past', 'Past']]],
     ['status', 'Status', [['', 'All statuses'], ['booked', 'Booked'], ['attended', 'Attended'], ['no_show', 'No-show'], ['cancelled', 'Cancelled']]],
     ['table', 'Table', [['', 'All tables']].concat(dash.tables.map((t) => [String(t.id), t.label + ' · ' + t.capacity]))]]
      .forEach(([key, label, options]) => {
        const select = el('select', null, null, { id: 'filter-' + key });
        options.forEach(([value, text]) => {
          const option = el('option', text);
          option.value = value;
          select.append(option);
        });
        select.value = state[key];
        select.addEventListener('change', () => { state[key] = select.value; state.limit = 200; TW.render(); });
        selects[key] = select;
        filters.append(TW.field(label, select));
      });
    view.append(filters);
    filters.addEventListener('submit', (event) => event.preventDefault());

    if (!data.reservations.length) {
      view.append(TW.emptyState('No bookings match', 'Try a wider date range or clear the table filter.',
        button('Reset filters', 'btn btn-quiet', () => { state.scope = 'all'; state.status = ''; state.table = ''; TW.render(); })));
      return;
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
        guestCell.append(el('strong', row.guest.name));
        if (row.note) {
          const marker = badge('Note', 'warn');
          marker.title = row.note;
          guestCell.append(document.createTextNode(' '), marker);
        }
        guestCell.append(el('div'));
        guestBadges(row.guest).forEach((b) => guestCell.lastChild.append(b));
        tr.append(guestCell);
        tr.append(el('td', row.label + ' · ' + row.capacity, null, { 'data-label': 'Table' }));
        tr.append(el('td', String(row.party_size), null, { 'data-label': 'Party' }));
        const statusCell = el('td', null, null, { 'data-label': 'Status' });
        statusCell.append(statusBadge(row.status));
        tr.append(statusCell);
        const actionCell = el('td', null, null, { 'data-label': 'Actions' });
        actionCell.append(actionButtons(row));
        tr.append(actionCell);
        body.append(tr);
      });
      table.append(body);
    });
    wrap.append(table);
    view.append(wrap);

    if (data.reservations.length < data.total) {
      view.append(button('Load more (' + (data.total - data.reservations.length) + ' left)', 'btn btn-quiet', () => { state.limit += 200; TW.render(); }));
    }
  }

  /* ------------------------------------------------------------- insight */

  function chart(series, days) {
    const width = 640, height = 140, pad = 24;
    const max = Math.max.apply(null, series.map((d) => d.bookings).concat([1]));
    const step = series.length > 1 ? (width - pad * 2) / (series.length - 1) : 0;
    const y = (value) => height - pad - (value / max) * (height - pad * 2);
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 ' + width + ' ' + height);
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', 'Bookings per day over the last ' + days + ' days');
    svg.setAttribute('class', 'chart');
    const line = (key, cls) => {
      const points = series.map((d, i) => (pad + i * step) + ',' + y(d[key])).join(' ');
      const poly = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
      poly.setAttribute('points', points);
      poly.setAttribute('class', cls);
      svg.append(poly);
    };
    line('bookings', 'chart-bookings');
    line('no_shows', 'chart-noshows');
    const caption = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    caption.setAttribute('x', pad);
    caption.setAttribute('y', 16);
    caption.setAttribute('class', 'chart-caption');
    caption.textContent = 'Peak ' + max + ' bookings/day';
    svg.append(caption);
    return svg;
  }

  async function insight(view) {
    let data;
    try {
      data = await TW.api('insights?days=30');
    } catch (error) {
      return fail(error);
    }
    clear(view);
    const head = el('div', null, 'section-head');
    head.append(el('h2', 'Last ' + data.days + ' days'));
    view.append(head);
    view.append(el('p', data.from + ' → ' + data.to + ' · ' + data.totals.bookings + ' bookings · ' + data.totals.attended + ' attended · ' + data.totals.no_shows + ' no-shows · ' + data.totals.cancelled + ' cancelled', 'muted'));

    const trend = el('section', null, 'panel');
    trend.append(el('h3', 'Bookings per day'), chart(data.series.length ? data.series : [{ date: data.to, bookings: 0, no_shows: 0 }], data.days));
    trend.append(el('p', 'Solid line: bookings. Second line: no-shows. Horizontal axis is one point per day with bookings.', 'muted'));
    view.append(trend);

    const grid = el('div', null, 'grid grid-2');
    const sources = el('section', null, 'panel');
    sources.append(el('h3', 'Where bookings come from'));
    const sourceList = el('ul', null, 'plain');
    data.sources.forEach((row) => sourceList.append(el('li', row.source + ': ' + row.count)));
    if (!data.sources.length) sourceList.append(el('li', 'No bookings in this window.'));
    sources.append(sourceList);
    grid.append(sources);

    const bands = el('section', null, 'panel');
    bands.append(el('h3', 'No-shows by party size'));
    const bandTable = el('table', null, 'stack-mobile');
    bandTable.append(el('caption', 'Share of completed bookings that were no-shows.'));
    const bandHead = el('tr');
    ['Party', 'Bookings', 'No-shows'].forEach((text) => bandHead.append(el('th', text, null, { scope: 'col' })));
    const bandHeadGroup = el('thead');
    bandHeadGroup.append(bandHead);
    bandTable.append(bandHeadGroup);
    const bandBody = el('tbody');
    data.party_bands.forEach((band) => {
      const tr = el('tr');
      tr.append(el('td', band.band, null, { 'data-label': 'Party' }), el('td', String(band.bookings), null, { 'data-label': 'Bookings' }), el('td', String(band.no_shows), null, { 'data-label': 'No-shows' }));
      bandBody.append(tr);
    });
    bandTable.append(bandBody);
    bands.append(bandTable);
    grid.append(bands);
    view.append(grid);

    const rule = el('section', null, 'panel');
    rule.append(el('h3', 'How a guest is marked'));
    rule.append(el('p', 'A booking shows "Needs confirmation" when the guest has at least ' + data.rule.min_samples + ' completed bookings at this venue and at least ' + Math.round(data.rule.ratio * 100) + '% of the last ' + data.rule.completed_window + ' were no-shows.', 'muted'));
    rule.append(el('p', 'Only this venue\u2019s history is counted. Nothing from other restaurants is visible here.', 'muted'));
    view.append(rule);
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
          TW.render();
        } catch (error) {
          TW.fieldError(seats, error.message);
        }
      }));
      actionCell.append(button(table.active ? 'Deactivate' : 'Reactivate', 'btn btn-small ' + (table.active ? 'btn-danger' : 'btn-quiet'), async () => {
        try {
          await TW.api('tables/' + table.id, { active: !table.active }, 'PATCH');
          TW.notify(table.active ? 'Table deactivated' : 'Table reactivated', 'ok');
          TW.render();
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
              TW.render();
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
        TW.render();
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
