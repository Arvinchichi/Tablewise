/* Diner experience: discover, venue page, booking confirmation, my bookings.
   Search and booking are separate steps: nothing is written to the database
   until the guest confirms inside the drawer. */
(function () {
  'use strict';

  const FALLBACK_SITTING = 90;   // only used if the venue reports no sittings at all
  const SUMMARY_TTL = 60000;     // 60s cache for the per-date availability summary
  const PERIODS = [
    { value: 'any', label: 'Any' },
    { value: 'lunch', label: 'Lunch' },
    { value: 'dinner', label: 'Dinner' }
  ];
  const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  const FULL_DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

  const pad2 = (value) => String(value).padStart(2, '0');

  function todayIso() {
    return TW.isoLocal(new Date());
  }

  /* Local noon of today + n days, so a daylight-saving edge cannot move the date. */
  function dateAt(days) {
    const date = new Date();
    date.setHours(12, 0, 0, 0);
    date.setDate(date.getDate() + days);
    return date;
  }

  function guests(count) {
    return count + (count === 1 ? ' guest' : ' guests');
  }

  function partySize(raw, fallback) {
    const value = parseInt(raw, 10);
    if (!value || value < 1) return fallback || 2;
    return Math.min(value, 20);
  }

  function clockOf(minutes) {
    return pad2(Math.floor(minutes / 60)) + ':' + pad2(minutes % 60);
  }

  /* The diner UI is English only, so day/month names are spelled out here
     instead of relying on the browser locale (which may be any language). */
  const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

  /* Relative day for today/tomorrow/yesterday, otherwise "Mon 16 Nov". */
  function dayLabelAt(iso) {
    const when = TW.asDate(iso);
    const today = new Date();
    if (TW.sameDay(when, today)) return 'Today';
    if (TW.sameDay(when, new Date(today.getTime() + 86400000))) return 'Tomorrow';
    if (TW.sameDay(when, new Date(today.getTime() - 86400000))) return 'Yesterday';
    return WEEKDAYS[when.getDay()] + ' ' + when.getDate() + ' ' + MONTHS[when.getMonth()];
  }

  function stampAt(iso) {
    return dayLabelAt(iso) + ' · ' + TW.clock(iso);
  }

  /* The API speaks in "YYYY-MM-DD"; noon keeps the calendar date stable. */
  function dateLabel(isoDay) {
    return dayLabelAt(isoDay + 'T12:00');
  }

  function serviceOf(label) {
    if (!label) return '';
    return Number(label.slice(0, 2)) < 17 ? 'Lunch' : 'Dinner';
  }

  /* 0 = Monday, matching the service_periods.weekday column. */
  function weekdayOf(isoDay) {
    const date = new Date(isoDay + 'T12:00:00');
    return (date.getDay() + 6) % 7;
  }

  function statusText(status) {
    if (status === 'attended') return 'Attended';
    if (status === 'no_show') return 'No-show';
    if (status === 'cancelled') return 'Cancelled';
    return 'Booked';
  }

  function statusKind(status) {
    if (status === 'attended') return 'attended';
    if (status === 'no_show') return 'no-show';
    if (status === 'cancelled') return 'cancelled';
    return 'booked';
  }

  function hashQuery() {
    const out = {};
    const tail = location.hash.split('?')[1] || '';
    tail.split('&').forEach((pair) => {
      if (!pair) return;
      const at = pair.indexOf('=');
      const key = decodeURIComponent(at < 0 ? pair : pair.slice(0, at));
      const value = at < 0 ? '' : decodeURIComponent(pair.slice(at + 1));
      out[key] = value;
    });
    return out;
  }

  function errorText(error, fallback) {
    return (error && error.message) || fallback;
  }

  /* ------------------------------------------------------- availability summary */

  const summaryCache = new Map();

  function summaryFor(date, party, meal) {
    const label = meal === 'lunch' ? 'Lunch' : meal === 'dinner' ? 'Dinner' : '';
    const key = date + '|' + party + '|' + label;
    const hit = summaryCache.get(key);
    if (hit && Date.now() - hit.at < SUMMARY_TTL) return Promise.resolve(hit.data);
    const query = 'availability/summary?date=' + encodeURIComponent(date) + '&party_size=' + party
      + (label ? '&period=' + label : '');
    return TW.api(query).then((payload) => {
      const map = {};
      (payload.restaurants || []).forEach((row) => { map[row.id] = row; });
      summaryCache.set(key, { at: Date.now(), data: map });
      return map;
    });
  }

  function forgetSummary() {
    summaryCache.clear();
  }

  /* -------------------------------------------------------------- chip groups */

  /* options: { id, label, items: [{value,label}], value, onPick }. The returned
     block exposes sync(value) so a caller can repaint pressed states. */
  function chipGroup(options) {
    const block = TW.el('div', null, 'filter-block');
    block.append(TW.el('span', options.label, 'filter-label', { id: options.id }));
    const group = TW.el('div', null, 'chip-group', { role: 'group', 'aria-labelledby': options.id });
    const buttons = [];
    options.items.forEach((item) => {
      const node = TW.button(item.label, 'chip', () => options.onPick(item.value));
      node.dataset.value = item.value;
      buttons.push(node);
      group.append(node);
    });
    block.append(group);
    block.sync = function (next) {
      buttons.forEach((node) => {
        const on = node.dataset.value === String(next);
        node.setAttribute('aria-pressed', on ? 'true' : 'false');
        node.classList.toggle('chip-on', on);
      });
    };
    block.sync(options.value);
    return block;
  }

  function dateChoices() {
    const items = [];
    for (let shift = 0; shift < 4; shift++) {
      const date = dateAt(shift);
      const label = shift === 0 ? 'Today'
        : shift === 1 ? 'Tomorrow'
          : WEEKDAYS[date.getDay()] + ' ' + date.getDate() + ' ' + MONTHS[date.getMonth()];
      items.push({ value: TW.isoLocal(date), label: label });
    }
    return items;
  }

  /* ------------------------------------------------------------------ discover */

  const find = { party: 2, date: todayIso(), period: 'any', q: '' };

  function venueHref(venueId) {
    return '#/venue/' + venueId + '?party=' + find.party + '&date=' + find.date + '&period=' + find.period;
  }

  function availabilityLine(summary, period) {
    const line = TW.el('p', null, 'venue-avail');
    const wanted = period === 'lunch' ? 'Lunch' : period === 'dinner' ? 'Dinner' : '';
    if (!summary) {
      line.append(TW.el('span', 'Availability unavailable', 'muted'));
      return line;
    }
    // The summary is requested for the chosen meal, so "full" means full for that meal.
    if (summary.status !== 'available' || !summary.next_label) {
      line.append(TW.badge(wanted ? 'No ' + wanted.toLowerCase() + ' table that day' : 'Full that day', 'warn'));
      return line;
    }
    if (!wanted) {
      line.append(TW.badge('Next table ' + summary.next_label, 'accent'));
      line.append(TW.el('span', serviceOf(summary.next_label) + ' service', 'muted'));
      return line;
    }
    line.append(TW.badge('Next ' + wanted.toLowerCase() + ' table ' + summary.next_label, 'accent'));
    return line;
  }

  function availabilityScore(summary) {
    return summary && summary.status === 'available' && summary.next_label ? 0 : 2;
  }

  function venueCard(venue, summary, period) {
    const card = TW.el('a', null, 'venue-card', { href: venueHref(venue.id) });
    const top = TW.el('div', null, 'venue-card-head');
    top.append(TW.el('h3', venue.name));
    if (venue.price_level) top.append(TW.el('span', venue.price_level, 'price'));
    card.append(top);
    const meta = [venue.cuisine, venue.location].filter(Boolean).join(' · ');
    if (meta) card.append(TW.el('p', meta, 'venue-meta'));
    if (venue.address) card.append(TW.el('p', venue.address, 'venue-address'));
    if (venue.description) card.append(TW.el('p', venue.description, 'venue-desc'));
    card.append(availabilityLine(summary, period));
    return card;
  }

  function partySelect(id, value, onChange) {
    const select = TW.el('select', null, null, { id: id });
    for (let size = 1; size <= 12; size++) {
      select.append(TW.el('option', size + (size === 1 ? ' guest' : ' guests'), null, { value: String(size) }));
    }
    select.value = String(value);
    select.addEventListener('change', () => onChange(partySize(select.value)));
    return select;
  }

  async function discoverView(view) {
    if (find.date < todayIso()) find.date = todayIso();
    TW.clear(view);

    const head = TW.el('header', null, 'page-head');
    head.append(TW.el('p', 'FIND A TABLE', 'eyebrow'));
    head.append(TW.el('h1', 'A seat for every occasion.'));
    head.append(TW.el('p', 'Pick who is coming and when. Each card shows the earliest table we can hold, live from the book.', 'muted'));
    view.append(head);

    const filters = TW.el('section', null, 'panel filter-panel', { 'aria-label': 'Search a table' });
    const grid = TW.el('div', null, 'filter-grid filter-grid-split');
    filters.append(grid);

    const partyField = TW.field('Party size', partySelect('find-party', find.party, (value) => {
      find.party = value;
      refresh();
    }));
    partyField.classList.add('span-3');
    grid.append(partyField);

    const dateBlock = chipGroup({
      id: 'find-date-label',
      label: 'Date',
      items: dateChoices(),
      value: find.date,
      onPick: (value) => {
        find.date = value;
        dateInput.value = value;
        dateBlock.sync(value);
        refresh();
      }
    });
    dateBlock.classList.add('span-6');
    grid.append(dateBlock);

    const dateInput = TW.el('input', null, null, { id: 'find-date', type: 'text', value: find.date });
    TW.attachDatePicker(dateInput);
    dateInput.addEventListener('change', () => {
      if (!dateInput.value) { dateInput.value = find.date; return; }
      find.date = dateInput.value;
      dateBlock.sync(find.date);
      refresh();
    });
    const whenField = TW.field('Another date', dateInput);
    whenField.classList.add('span-3');
    grid.append(whenField);

    const search = TW.el('input', null, null, {
      id: 'find-search', type: 'search', value: find.q,
      placeholder: 'Name, cuisine or area', autocomplete: 'off'
    });
    let debounce = null;
    search.addEventListener('input', () => {
      clearTimeout(debounce);
      debounce = setTimeout(() => {
        find.q = search.value.trim();
        refresh();
      }, 250);
    });
    const searchField = TW.field('Search', search);
    searchField.classList.add('span-6');
    grid.append(searchField);

    const periodBlock = chipGroup({
      id: 'find-period-label',
      label: 'Meal',
      items: PERIODS,
      value: find.period,
      onPick: (value) => {
        find.period = value;
        periodBlock.sync(value);
        refresh();
      }
    });
    periodBlock.classList.add('span-6');
    grid.append(periodBlock);

    const count = TW.el('p', null, 'result-count muted', { role: 'status' });
    const list = TW.el('div', null, 'venue-grid grid grid-2');
    TW.append(view, filters, count, list);

    function clearFilters() {
      find.q = '';
      find.period = 'any';
      search.value = '';
      periodBlock.sync('any');
      refresh();
    }

    let token = 0;

    async function refresh() {
      const mine = ++token;
      /* The cards already on screen stay there until the new ones are ready; only a
         first load, when there is nothing to keep, shows a skeleton. */
      if (!list.firstChild) TW.clear(list).append(TW.skeleton(4));
      const finish = TW.busyLater(list);
      let venues;
      let map;
      try {
        const results = await Promise.all([
          TW.api('restaurants?q=' + encodeURIComponent(find.q)),
          summaryFor(find.date, find.party, find.period).catch(() => null)
        ]);
        venues = (results[0].restaurants || []).slice();
        map = results[1];
      } catch (error) {
        finish();
        if (mine !== token) return;
        TW.clear(list).append(TW.emptyState('Could not load restaurants', errorText(error, 'Please try again.'),
          TW.button('Try again', 'btn btn-primary', refresh)));
        return;
      }
      finish();
      if (mine !== token) return;

      venues.sort((a, b) => availabilityScore(map && map[a.id]) - availabilityScore(map && map[b.id]));

      const stage = TW.el('div');
      if (!venues.length) {
        count.textContent = '';
        const detail = find.q
          ? 'Nothing matched "' + find.q + '". Try a cuisine or an area instead.'
          : 'No restaurants are listed yet.';
        stage.append(TW.emptyState('No restaurants match', detail, TW.button('Clear filters', 'btn btn-quiet', clearFilters)));
      } else {
        count.textContent = venues.length + (venues.length === 1 ? ' restaurant' : ' restaurants') + ' on ' + dateLabel(find.date);
        venues.forEach((venue) => stage.append(venueCard(venue, map && map[venue.id], find.period)));
      }
      TW.swap(list, stage);
    }

    refresh();
  }

  /* --------------------------------------------------------------- venue page */

  async function venueView(view, params) {
    const id = parseInt(params[0], 10);
    TW.clear(view);
    if (!id) {
      view.append(TW.emptyState('Restaurant not found', 'Pick a restaurant from the list.',
        TW.button('Find a table', 'btn btn-primary', () => TW.go('discover'))));
      return;
    }

    const query = hashQuery();
    const state = {
      id: id,
      party: partySize(query.party, 2),
      date: query.date || todayIso(),
      /* null on the first load: the API's own default sitting applies, then the
         response tells us which one it used (see loadDetail). */
      duration: null,
      durations: [],
      restaurant: {},
      periods: [],
      slots: [],
      selected: null,
      selectedLabel: null,
      paint: null
    };

    const root = TW.el('div', null, 'venue-page');
    const back = TW.el('a', 'Find a table', 'back-link', { href: '#/discover' });
    const headHost = TW.el('div', null, 'venue-head');
    const slotHost = TW.el('div', null, 'venue-slot');
    const results = TW.el('div', null, 'venue-results', { 'aria-label': 'Availability results', tabindex: '-1' });
    TW.append(root, back, headHost, slotHost, results);
    view.append(root);

    function offsetMinutes() {
      const offset = state.restaurant && state.restaurant.utc_offset_min;
      return typeof offset === 'number' ? offset : 0;
    }

    /* Venue-local calendar date of a UTC instant, regardless of the browser zone. */
    function venueDateOf(iso) {
      const shifted = new Date(TW.asDate(iso).getTime() + offsetMinutes() * 60000);
      return shifted.getUTCFullYear() + '-' + pad2(shifted.getUTCMonth() + 1) + '-' + pad2(shifted.getUTCDate());
    }

    /* Minutes after local midnight, which is what the waitlist endpoint expects. */
    function venueMinutesOf(iso) {
      const stamp = Math.floor(TW.asDate(iso).getTime() / 60000) + offsetMinutes();
      return ((stamp % 1440) + 1440) % 1440;
    }

    function hoursList() {
      const byDay = [[], [], [], [], [], [], []];
      state.periods.forEach((period) => {
        const index = Number(period.weekday);
        if (byDay[index]) byDay[index].push(period);
      });
      const signature = byDay.map((dayPeriods) => dayPeriods
        .slice()
        .sort((a, b) => a.open_min - b.open_min)
        .map((period) => clockOf(period.open_min) + '–' + clockOf(period.close_min))
        .join(' · '));
      const groups = [];
      let start = 0;
      for (let index = 1; index <= 7; index++) {
        if (index === 7 || signature[index] !== signature[start]) {
          groups.push({ from: start, to: index - 1, value: signature[start] });
          start = index;
        }
      }
      const wrap = TW.el('div', null, 'hours');
      groups.forEach((group) => {
        const row = TW.el('div', null, 'hours-row');
        const label = group.from === group.to
          ? DAY_NAMES[group.from]
          : DAY_NAMES[group.from] + '–' + DAY_NAMES[group.to];
        row.append(TW.el('span', label, 'hours-days'));
        row.append(TW.el('span', group.value || 'Closed', group.value ? 'hours-time' : 'hours-time is-closed'));
        wrap.append(row);
      });
      return wrap;
    }

    function renderHead() {
      const venue = state.restaurant || {};
      TW.clear(headHost);
      const panel = TW.el('section', null, 'panel venue-header');
      panel.append(TW.el('p', 'RESTAURANT', 'eyebrow'));
      panel.append(TW.el('h1', venue.name || 'Restaurant'));
      const meta = [venue.cuisine, venue.location, venue.price_level].filter(Boolean).join(' · ');
      if (meta) panel.append(TW.el('p', meta, 'venue-meta'));
      if (venue.description) panel.append(TW.el('p', venue.description, 'venue-desc'));

      const facts = TW.el('dl', null, 'venue-facts');
      if (venue.address) {
        facts.append(TW.el('dt', 'Address'), TW.el('dd', venue.address));
      }
      if (venue.phone) {
        const cell = TW.el('dd');
        cell.append(TW.el('a', venue.phone, 'venue-phone', { href: 'tel:' + String(venue.phone).replace(/[^+0-9]/g, '') }));
        facts.append(TW.el('dt', 'Phone'), cell);
      }
      panel.append(facts);
      panel.append(TW.el('h2', 'Opening hours'), hoursList());
      headHost.append(panel);
    }

    function waitlistBlock(day, from, to, intro) {
      const wrap = TW.el('div', null, 'waitlist');
      wrap.append(TW.el('h3', 'Notify me when a table opens'));
      wrap.append(TW.el('p', intro + ' This does not hold a table.', 'muted'));
      const note = TW.el('textarea', null, null, { id: 'waitlist-note', rows: '2', maxlength: '200' });
      const send = TW.button('Notify me', 'btn');
      const row = TW.el('div', null, 'actions', { role: 'group', 'aria-label': 'Notification request' });
      row.append(send);
      wrap.append(TW.field('Anything we should know? (optional)', note), row);
      send.addEventListener('click', async () => {
        send.disabled = true;
        send.setAttribute('aria-disabled', 'true');
        try {
          const result = await TW.api('waitlist', {
            restaurant_id: state.id,
            date: day,
            from_min: from,
            to_min: to,
            party_size: state.party,
            note: note.value.trim()
          }, 'POST');
          TW.clear(wrap);
          wrap.append(TW.el('h3', 'Request sent'));
          wrap.append(TW.el('p', result.note || 'We will let you know if a table opens. This does not hold a table.', 'policy'));
          wrap.append(TW.el('p', 'Window: ' + clockOf(from) + '–' + clockOf(to) + ' on ' + dateLabel(day) + '.', 'muted'));
          TW.notify('Notification request sent', 'ok');
        } catch (error) {
          TW.notify(errorText(error, 'Could not send that request'), 'error');
          send.disabled = false;
          send.setAttribute('aria-disabled', 'false');
        }
      });
      return wrap;
    }

    function renderResults(data) {
      const panel = TW.el('section', null, 'panel results-panel');
      const when = (state.selectedLabel || TW.clock(state.selected)) + ' on ' + dateLabel(venueDateOf(state.selected));
      TW.clear(results).append(panel);

      if (!data.open) {
        panel.append(TW.el('h2', 'Closed at that time'));
        panel.append(TW.el('p', 'The kitchen is not serving at ' + when + '. The opening hours above show when it is.', 'muted'));
        panel.append(candidates(data, 'Next available times'));
        panel.append(waitlistBlock(venueDateOf(state.selected), Math.max(0, venueMinutesOf(state.selected) - 60),
          Math.min(1440, venueMinutesOf(state.selected) + 60),
          'We will let you know if a table frees up between ' + clockOf(Math.max(0, venueMinutesOf(state.selected) - 60)) + ' and ' + clockOf(Math.min(1440, venueMinutesOf(state.selected) + 60)) + ' on ' + dateLabel(venueDateOf(state.selected)) + '.'));
        return;
      }

      const tables = data.tables || [];
      if (!tables.length) {
        panel.append(TW.el('h2', 'No table free at ' + (state.selectedLabel || TW.clock(state.selected))));
        panel.append(TW.el('p', 'Every table that fits ' + guests(state.party) + ' is taken for that sitting. The times below are checked live.', 'muted'));
        panel.append(candidates(data, 'Try a nearby time'));
        panel.append(waitlistBlock(venueDateOf(state.selected), Math.max(0, venueMinutesOf(state.selected) - 60),
          Math.min(1440, venueMinutesOf(state.selected) + 60),
          'We will let you know if a table frees up between ' + clockOf(Math.max(0, venueMinutesOf(state.selected) - 60)) + ' and ' + clockOf(Math.min(1440, venueMinutesOf(state.selected) + 60)) + ' on ' + dateLabel(venueDateOf(state.selected)) + '.'));
        return;
      }

      panel.append(TW.el('h2', 'Choose a table'));
      panel.append(TW.el('p', tables.length + (tables.length === 1 ? ' table is' : ' tables are') + ' free at '
        + (state.selectedLabel || TW.clock(state.selected)) + ' for ' + guests(state.party) + '.', 'muted'));
      const grid = TW.el('div', null, 'grid grid-3 table-grid', { role: 'group', 'aria-label': 'Tables free at ' + when });
      tables.forEach((table) => {
        const card = TW.el('button', null, 'table-card', {
          type: 'button',
          'aria-label': 'Table ' + table.label + ', seats ' + table.capacity + '. Review this table.'
        });
        card.append(TW.el('span', table.label, 'table-label'));
        card.append(TW.el('span', 'Seats ' + table.capacity, 'table-seats'));
        card.append(TW.el('span', 'Review booking', 'table-cta'));
        card.addEventListener('click', () => openConfirm(table));
        grid.append(card);
      });
      panel.append(grid);
      panel.append(TW.el('p', 'You confirm the details on the next step. Nothing is booked yet.', 'muted note-line'));
    }

    function candidates(data, title) {
      const block = TW.el('div', null, 'candidates');
      let list;
      if (data.nearby && data.nearby.length) {
        list = data.nearby.map((item) => ({ start_at: item.start_at, label: item.label }));
      } else {
        list = (data.next_slots || []).map((iso) => ({ start_at: iso, label: '' }));
      }
      if (!list.length) {
        block.append(TW.el('p', 'No other times are free that day. Try another date, or ask us to notify you below.', 'muted'));
        return block;
      }
      block.append(TW.el('h3', title));
      const row = TW.el('div', null, 'chip-group', { role: 'group', 'aria-label': title });
      list.forEach((item) => {
        const label = item.label || (dateLabel(venueDateOf(item.start_at)) + ' ' + TW.clock(item.start_at));
        row.append(TW.button(label, 'chip', () => pickCandidate(item)));
      });
      block.append(row);
      return block;
    }

    async function pickCandidate(item) {
      state.selected = item.start_at;
      /* The nearby label ("Wed 13:00") already carries a weekday, so the chosen
         line rebuilds the day from the timestamp instead of repeating it. */
      state.selectedLabel = '';
      if (venueDateOf(item.start_at) !== state.date) {
        state.date = venueDateOf(item.start_at);
        await refreshDetail();
        state.selected = item.start_at;
        state.selectedLabel = '';
      }
      if (state.paint) state.paint();
      checkAvailability();
    }

    function openConfirm(table) {
      const venue = state.restaurant || {};
      const chosenDay = venueDateOf(state.selected);
      const chosenClock = state.selectedLabel || TW.clock(state.selected);
      const body = TW.el('div', null, 'stack confirm');
      const facts = TW.el('dl', null, 'confirm-facts');
      const fact = (term, value) => {
        facts.append(TW.el('dt', term), TW.el('dd', value));
      };
      fact('Restaurant', venue.name || 'Restaurant');
      fact('When', dateLabel(chosenDay) + ' · ' + chosenClock);
      fact('Sitting', (state.duration || FALLBACK_SITTING) + ' minutes');
      fact('Table', table.label + ' · seats ' + table.capacity);
      fact('Party', guests(state.party));
      body.append(facts);

      const note = TW.el('textarea', null, null, { id: 'confirm-note', rows: '3', maxlength: '200' });
      body.append(TW.field('Note for the restaurant (optional)', note,
        'Occasions, allergies or a seating preference. Up to 200 characters.'));
      body.append(TW.el('p', 'Free cancellation until the start time. Cancel from My bookings before the table starts.', 'policy'));

      const actions = TW.el('div', null, 'dialog-actions confirm-actions', { role: 'group', 'aria-label': 'Confirm booking' });
      const confirm = TW.button('Confirm booking', 'btn btn-primary');
      const abandon = TW.button('Not yet', 'btn btn-quiet', TW.closeLayer);
      TW.append(actions, abandon, confirm);
      body.append(actions);

      confirm.addEventListener('click', async () => {
        confirm.disabled = true;
        confirm.setAttribute('aria-disabled', 'true');
        try {
          await TW.api('reservations', {
            table_id: table.id,
            start_at: state.selected,
            duration: state.duration || FALLBACK_SITTING,
            party_size: state.party,
            note: note.value.trim()
          }, 'POST');
          forgetSummary();
          TW.closeLayer();
          TW.notify('Table booked', 'ok');
          TW.go('#/mine');
        } catch (error) {
          TW.notify(errorText(error, 'Could not book that table'), 'error');
          confirm.disabled = false;
          confirm.setAttribute('aria-disabled', 'false');
        }
      });

      TW.drawer('Confirm your table', body);
      confirm.focus();
    }

    function renderSlots() {
      TW.clear(slotHost);
      const panel = TW.el('section', null, 'panel slot-panel');
      panel.append(TW.el('h2', 'Book a table'));

      const controls = TW.el('div', null, 'filter-grid slot-controls');
      controls.append(TW.field('Party size', partySelect('venue-party', state.party, (value) => {
        state.party = value;
        refreshDetail();
      })));
      const dateInput = TW.el('input', null, null, { id: 'venue-date', type: 'text', value: state.date });
      TW.attachDatePicker(dateInput);
      dateInput.addEventListener('change', () => {
        if (!dateInput.value) { dateInput.value = state.date; return; }
        state.date = dateInput.value;
        refreshDetail();
      });
      controls.append(TW.field('Date', dateInput));
      const sittings = state.durations.length ? state.durations : [state.duration || FALLBACK_SITTING];
      const sittingBlock = chipGroup({
        id: 'venue-sitting-label',
        label: 'Sitting',
        items: sittings.map((minutes) => ({ value: String(minutes), label: minutes + ' min' })),
        value: state.duration,
        onPick: (value) => {
          state.duration = Number(value);
          sittingBlock.sync(value);
          refreshDetail();
        }
      });
      controls.append(sittingBlock);
      panel.append(controls);

      const strip = TW.el('div', null, 'slot-strip', { role: 'group', 'aria-label': 'Available times on ' + dateLabel(state.date) });
      const empty = TW.el('p', null, 'muted slot-empty');
      const hint = TW.el('p', null, 'muted slot-hint');
      const actions = TW.el('div', null, 'venue-actions');
      TW.append(panel, strip, empty, hint, actions);
      slotHost.append(panel);
      /* The times currently in the strip, so a pick does not rebuild them. */
      let shown = null;
      state.paint = paintSlots;
      paintSlots();

      function slotsFor(meal) {
        return state.slots.filter((slot) => (slot.meal || serviceOf(slot.label)) === meal);
      }

      /* A slot without a status comes from the older bookable-only list. */
      function openSlots() {
        return state.slots.filter((slot) => slot.status !== 'full' && slot.status !== 'past');
      }

      function periodOf(meal) {
        const weekday = weekdayOf(state.date);
        return state.periods
          .filter((period) => Number(period.weekday) === weekday && period.label === meal)
          .sort((a, b) => a.open_min - b.open_min)[0] || null;
      }

      function lastSitting() {
        const labels = state.slots.filter((slot) => slot.status !== 'past').map((slot) => slot.label).sort();
        return labels.length ? labels[labels.length - 1] : '';
      }

      /* One row per meal: the whole grid, minus the times that are already gone. */
      function mealGroups() {
        return ['Lunch', 'Dinner']
          .map((meal) => {
            const all = slotsFor(meal);
            return {
              meal,
              served: all.length > 0,
              live: all.filter((slot) => slot.status !== 'past'),
              period: periodOf(meal)
            };
          })
          .filter((group) => group.served);
      }

      function paintActions() {
        TW.clear(actions);
        if (!openSlots().length) {
          actions.style.display = 'none';
          return;
        }
        actions.style.display = '';
        const chosen = TW.el('p', null, 'chosen');
        if (state.selected) {
          chosen.append(TW.el('strong', dateLabel(venueDateOf(state.selected)) + ' · ' + (state.selectedLabel || TW.clock(state.selected))));
          chosen.append(TW.el('span', ' · ' + guests(state.party), 'muted'));
        } else {
          chosen.append(TW.el('span', 'Choose a time above.', 'muted'));
        }
        const check = TW.button('Check availability', 'btn btn-primary');
        check.setAttribute('aria-disabled', state.selected ? 'false' : 'true');
        check.addEventListener('click', () => {
          if (!state.selected) {
            TW.notify('Choose a time first, then check availability.', 'error');
            const first = strip.querySelector('button');
            if (first) first.focus();
            return;
          }
          checkAvailability();
        });
        actions.append(chosen, check);
      }

      function dayHasService() {
        const weekday = weekdayOf(state.date);
        return state.periods.some((period) => Number(period.weekday) === weekday);
      }

      function paintSlots() {
        /* The date can move without this panel being rebuilt: the "try another
           date" chips, and a nearby time on another day, both write state.date and
           only repaint. Keep the picker on the day the guest is looking at. */
        dateInput.value = state.date;
        const last = lastSitting();
        hint.textContent = last ? (state.date === todayIso() ? 'Last sitting today: ' : 'Last sitting: ') + last : '';
        hint.hidden = !hint.textContent;
        const open = openSlots();
        const list = mealGroups();

        /* Nothing left to show: either the venue is closed, or every sitting is
           already behind us, so a timetable would only be a wall of past times. */
        if (!list.some((group) => group.live.length)) {
          shown = null;
          TW.clear(strip);
          empty.hidden = false;
          empty.textContent = state.slots.length
            ? 'No times left on ' + dateLabel(state.date) + '.'
            : 'No service on this date.';
          paintActions();
          TW.clear(results).append(noSlotPanel());
          return;
        }
        empty.hidden = true;
        empty.textContent = '';
        if (!open.length) {
          /* A full day still shows its times, so "sold out" reads differently from
             "we are not open" - and the panel below carries the waiting list. */
          const legend = 'Fully booked — pick a time for the nearest alternatives.';
          hint.textContent = hint.textContent ? hint.textContent + ' · ' + legend : legend;
          hint.hidden = false;
        } else if (list.some((group) => group.live.some((slot) => slot.status === 'full'))) {
          const legend = 'Dashed times are fully booked — pick one for nearby times.';
          hint.textContent = hint.textContent ? hint.textContent + ' · ' + legend : legend;
          hint.hidden = false;
        }
        /* Rebuild the strip only when the times themselves changed. Picking a time
           is a pressed-state change: the chip under the guest's finger stays. */
        const key = list.map((group) => group.meal + ':' + group.live.map((slot) => slot.start_at + slot.status).join(','))
          .join('|');
        if (key !== shown) {
          shown = key;
          TW.clear(strip);
          strip.setAttribute('aria-label', 'Available times on ' + dateLabel(state.date));
          list.forEach((group) => {
            const row = TW.el('div', null, 'slot-group');
            row.append(TW.el('span', group.meal, 'slot-group-label'));
            const chips = TW.el('div', null, 'slot-group-chips');
            if (!group.live.length) {
              chips.append(TW.el('span', 'ended ' + clockOf(Number(group.period ? group.period.close_min : 0)), 'slot-ended'));
            } else {
              group.live.forEach((slot) => {
                const full = slot.status === 'full';
                const chip = TW.button(slot.label, 'chip slot-chip' + (full ? ' is-full' : ''), () => {
                  state.selected = slot.start_at;
                  state.selectedLabel = slot.label;
                  paintSlots();
                  /* A full time cannot be picked, but tapping it still helps: the
                     availability panel offers nearby times and the waiting list. */
                  if (full) checkAvailability();
                });
                if (full) {
                  chip.setAttribute('aria-label', slot.label + ' — fully booked. Shows nearby times and the waiting list.');
                  chip.setAttribute('title', 'Fully booked — see nearby times');
                }
                chips.append(chip);
              });
            }
            row.append(chips);
            strip.append(row);
          });
        }
        const flat = [];
        list.forEach((group) => group.live.forEach((slot) => flat.push(slot)));
        Array.prototype.forEach.call(strip.querySelectorAll('.slot-chip'), (chip, index) => {
          /* A sold-out time can be inspected but never looks "chosen": the dark
             pressed style would promise a table that is not there. */
          const picked = flat[index] && flat[index].start_at === state.selected && flat[index].status !== 'full';
          chip.setAttribute('aria-pressed', picked ? 'true' : 'false');
        });
        /* The old table answer belonged to the old inputs; a sold-out day swaps it
           for the waiting-list panel. */
        if (open.length) TW.clear(results);
        else TW.clear(results).append(noSlotPanel());
        paintActions();
      }

      /* The whole service window of that date, for the waiting-list request: a day
         can have more than one sitting, and a full day needs all of them. */
      function dayWindow() {
        const weekday = weekdayOf(state.date);
        const periods = state.periods
          .filter((period) => Number(period.weekday) === weekday)
          .sort((a, b) => a.open_min - b.open_min);
        if (!periods.length) return null;
        return { open: periods[0].open_min, close: periods[periods.length - 1].close_min };
      }

      function noSlotPanel() {
        const panel = TW.el('section', null, 'panel results-panel');
        const serves = dayHasService();
        const over = serves && state.slots.length > 0
          && !state.slots.some((slot) => slot.status === 'open' || slot.status === 'full');
        if (!serves) {
          panel.append(TW.el('h2', 'Closed on ' + dateLabel(state.date)));
          panel.append(TW.el('p', (state.restaurant.name || 'This restaurant') + ' does not serve on '
            + FULL_DAYS[weekdayOf(state.date)] + '. Pick another date below.', 'muted'));
        } else if (over) {
          panel.append(TW.el('h2', 'Service is over on ' + dateLabel(state.date)));
          panel.append(TW.el('p', 'The last sitting has passed. Pick another date below, or book ahead for tomorrow.', 'muted'));
        } else {
          panel.append(TW.el('h2', 'Fully booked on ' + dateLabel(state.date)));
          panel.append(TW.el('p', 'Every table is taken for ' + guests(state.party) + ' that day. Try another date, or ask us to notify you.', 'muted'));
        }
        panel.append(TW.el('h3', 'Try another date'));
        const dates = TW.el('div', null, 'chip-group', { role: 'group', 'aria-label': 'Try another date' });
        [1, 2, 3].forEach((shift) => {
          /* Relative to the date on screen, not to today: looking at Friday must
             offer Saturday, not the "Tomorrow" button that brought you here. */
          const base = new Date(state.date + 'T12:00:00');
          base.setDate(base.getDate() + shift);
          const day = TW.isoLocal(base);
          dates.append(TW.button(dateLabel(day), 'chip', () => {
            state.date = day;
            refreshDetail();
          }));
        });
        panel.append(dates);
        if (!serves || over) return panel;
        const window = dayWindow();
        if (!window) return panel;
        panel.append(waitlistBlock(state.date, window.open, window.close,
          'We will let you know if a table frees up between ' + clockOf(window.open) + ' and ' + clockOf(window.close) + ' on ' + dateLabel(state.date) + '.'));
        return panel;
      }
    }

    async function checkAvailability() {
      const start = state.selected;
      /* Keep the previous answer on screen while the next one is on its way; a
         skeleton only when there is nothing to keep. */
      if (!results.firstChild) TW.clear(results).append(TW.skeleton(4));
      const finish = TW.busyLater(results);
      let data;
      try {
        data = await TW.api('availability?restaurant_id=' + state.id
          + '&start_at=' + encodeURIComponent(start)
          + '&duration=' + (state.duration || FALLBACK_SITTING)
          + '&party_size=' + state.party
          + '&nearby=1');
      } catch (error) {
        finish();
        TW.clear(results).append(TW.emptyState('Could not check availability', errorText(error, 'Please try again.'),
          TW.button('Try again', 'btn btn-primary', checkAvailability)));
        return;
      }
      finish();
      renderResults(data);
      results.focus();
    }

    /* Rebuilding the panel is reserved for the first paint and for a venue whose
       sitting lengths changed; everything else only repaints the times. */
    let panelBuilt = false;
    let panelDurations = '';
    let headBuilt = false;
    let detailToken = 0;

    async function loadDetail() {
      const mine = ++detailToken;
      const detail = await TW.api('restaurants/' + state.id
        + '?date=' + encodeURIComponent(state.date)
        + '&party_size=' + state.party
        + (state.duration ? '&duration=' + state.duration : ''));
      if (mine !== detailToken) return;   // a newer choice already won
      applyDetail(detail);
    }

    function applyDetail(detail) {
      const durations = (detail.durations && detail.durations.length ? detail.durations : []).slice();
      const duration = detail.duration || state.duration || FALLBACK_SITTING;
      state.restaurant = detail.restaurant || {};
      state.periods = detail.service_periods || [];
      /* `grid` is the whole timetable (open / full / past); `slots` is the older
         bookable-only list and stays as a fallback for an older server. */
      state.slots = detail.grid || detail.slots || [];
      state.durations = durations.length ? durations : [duration];
      state.duration = duration;
      state.selected = null;
      state.selectedLabel = null;
      const signature = state.durations.join(',');
      if (!headBuilt) {
        renderHead();   // opening hours do not depend on the date or the party
        headBuilt = true;
      }
      if (!panelBuilt || signature !== panelDurations) {
        renderSlots();
        panelBuilt = true;
        panelDurations = signature;
      } else {
        state.paint();
      }
      /* paintSlots owns the results region: it either clears the old availability
         answer or puts the waiting-list panel there, so do not wipe it here. */
    }

    async function refreshDetail() {
      const finish = TW.busyLater(slotHost);
      try {
        await loadDetail();
      } catch (error) {
        TW.notify(errorText(error, 'Could not load this restaurant'), 'error');
      } finally {
        finish();
      }
    }

    TW.clear(slotHost).append(TW.skeleton(3));
    try {
      await loadDetail();
    } catch (error) {
      TW.clear(slotHost).append(TW.emptyState('Could not load this restaurant', errorText(error, 'Please try again.'),
        TW.button('Try again', 'btn btn-primary', refreshDetail)));
    }
  }

  /* -------------------------------------------------------------- calendar file */

  function icsStamp(iso) {
    const date = iso instanceof Date ? iso : TW.asDate(iso);
    return date.getUTCFullYear() + pad2(date.getUTCMonth() + 1) + pad2(date.getUTCDate())
      + 'T' + pad2(date.getUTCHours()) + pad2(date.getUTCMinutes()) + '00Z';
  }

  function icsText(value) {
    return String(value || '')
      .replace(/\\/g, '\\\\')
      .replace(/;/g, '\\;')
      .replace(/,/g, '\\,')
      .replace(/\r?\n/g, '\\n');
  }

  function downloadCalendar(booking) {
    try {
      const lines = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        'PRODID:-//TableWise//Reservations//EN',
        'CALSCALE:GREGORIAN',
        'METHOD:PUBLISH',
        'BEGIN:VEVENT',
        'UID:tablewise-' + booking.id + '@tablewise.local',
        'DTSTAMP:' + icsStamp(new Date()),
        'DTSTART:' + icsStamp(booking.start_at),
        'DTEND:' + icsStamp(booking.end_at),
        'SUMMARY:' + icsText('Table for ' + guests(booking.party_size) + ' at ' + booking.restaurant),
        'LOCATION:' + icsText(booking.restaurant),
        'DESCRIPTION:' + icsText('Table ' + booking.label + '.' + (booking.note ? ' Note: ' + booking.note : '')),
        'END:VEVENT',
        'END:VCALENDAR'
      ];
      const blob = new Blob([lines.join('\r\n') + '\r\n'], { type: 'text/calendar;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const link = TW.el('a', null, null, { href: url, download: 'tablewise-' + booking.id + '.ics' });
      link.style.display = 'none';
      document.body.append(link);
      link.click();
      document.body.removeChild(link);
      setTimeout(() => URL.revokeObjectURL(url), 1500);
      TW.notify('Calendar file downloaded', 'ok');
    } catch (error) {
      TW.notify('Could not create the calendar file', 'error');
    }
  }

  /* ---------------------------------------------------------------- my bookings */

  async function mineView(view) {
    TW.clear(view);

    const head = TW.el('header', null, 'page-head');
    head.append(TW.el('p', 'YOUR BOOKINGS', 'eyebrow'));
    head.append(TW.el('h1', 'My bookings'));
    head.append(TW.el('p', 'The rules that apply to your tables, and the record they build over time.', 'muted'));
    view.append(head);

    let payload;
    let records;
    try {
      const results = await Promise.all([
        TW.api('reservations?limit=500').catch((error) => ({ error: error })),
        TW.api('me/records').catch((error) => ({ error: error }))
      ]);
      if (results[0].error) throw results[0].error;
      payload = results[0];
      records = results[1].error ? null : results[1];
    } catch (error) {
      view.append(TW.emptyState('Could not load your bookings', errorText(error, 'Please try again.'),
        TW.button('Try again', 'btn btn-primary', () => TW.render())));
      return;
    }

    const filters = TW.el('form', null, 'filters booking-filters');
    filters.setAttribute('aria-label', 'Filter your bookings');
    const dateInput = TW.el('input', null, null, { id: 'mine-date', type: 'text' });
    TW.attachDatePicker(dateInput);
    const searchInput = TW.el('input', null, null, {
      id: 'mine-search', type: 'search', placeholder: 'Restaurant, cuisine or area', autocomplete: 'off'
    });
    const searchField = TW.field('Restaurant', searchInput);
    searchField.classList.add('field-search');
    const clear = TW.button('Clear filters', 'btn btn-quiet');
    clear.hidden = true;
    filters.append(TW.field('Date', dateInput), searchField, clear);
    filters.addEventListener('submit', (event) => event.preventDefault());

    const summary = TW.el('p', null, 'result-count muted', { role: 'status' });
    summary.hidden = true;
    const groupsHost = TW.el('div', null, 'booking-groups');
    view.append(filters, summary, groupsHost, recordPanel(records));

    /* A sitting stays under "Upcoming" until it ends, so a table in progress is
       still visible; changes are closed on it once the start time has passed. */
    const stillLive = (booking) => booking.status === 'booked' && TW.asDate(booking.end_at).getTime() > Date.now();
    const hasStarted = (booking) => TW.asDate(booking.start_at).getTime() <= Date.now();
    let token = 0;

    function filterActive() {
      return Boolean(dateInput.value || searchInput.value.trim());
    }

    function countLabel(count) {
      return count + (count === 1 ? ' booking' : ' bookings');
    }

    function clearFilters() {
      dateInput.value = '';
      searchInput.value = '';
      clear.hidden = true;
      summary.hidden = true;
      refreshBookings();
    }
    clear.addEventListener('click', clearFilters);

    function paintBookings(bookings, total) {
      TW.clear(groupsHost);
      const active = filterActive();
      clear.hidden = !active;
      summary.hidden = !active;
      if (active) {
        summary.textContent = total + (total === 1 ? ' booking matches' : ' bookings match')
          + (bookings.length < total ? ' · showing ' + bookings.length : '');
        if (!bookings.length) {
          groupsHost.append(TW.emptyState('No bookings match', 'Try another date or search term.',
            TW.button('Clear filters', 'btn btn-quiet', clearFilters)));
          return;
        }
        if (dateInput.value) {
          const ordered = bookings.slice().sort((a, b) => (a.start_at < b.start_at ? -1 : 1));
          groupsHost.append(matchesSection(ordered));
          return;
        }
      }
      const upcoming = bookings.filter(stillLive).sort((a, b) => (a.start_at < b.start_at ? -1 : 1));
      const past = bookings.filter((booking) => !stillLive(booking)).sort((a, b) => (a.start_at > b.start_at ? -1 : 1));
      groupsHost.append(bookingSection('Upcoming', upcoming, true));
      groupsHost.append(bookingSection('Past', past, false));
    }

    async function refreshBookings() {
      const mine = ++token;
      const finish = TW.busyLater(groupsHost);
      const params = [];
      if (dateInput.value) params.push('date=' + encodeURIComponent(dateInput.value));
      const term = searchInput.value.trim();
      if (term) params.push('q=' + encodeURIComponent(term));
      params.push('limit=500');
      let data;
      try {
        data = await TW.api('reservations?' + params.join('&'));
      } catch (error) {
        finish();
        if (mine === token) TW.notify(error.message || 'Could not load your bookings', 'error');
        return;
      }
      finish();
      if (mine !== token) return;
      paintBookings(data.reservations || [], data.total || 0);
    }

    let debounce = null;
    searchInput.addEventListener('input', () => {
      clearTimeout(debounce);
      debounce = setTimeout(refreshBookings, 250);
    });
    dateInput.addEventListener('change', refreshBookings);

    paintBookings(payload.reservations || [], payload.total || 0);

    function matchesSection(items) {
      const panel = TW.el('section', null, 'panel bookings-panel');
      const headRow = TW.el('div', null, 'section-head');
      headRow.append(TW.el('h2', 'Bookings · ' + dateLabel(dateInput.value)));
      headRow.append(TW.el('span', countLabel(items.length), 'muted'));
      panel.append(headRow);
      const list = TW.el('div', null, 'booking-list');
      items.forEach((booking) => list.append(bookingCard(booking, stillLive(booking))));
      panel.append(list);
      return panel;
    }

    function bookingSection(title, items, future) {
      const panel = TW.el('section', null, 'panel bookings-panel');
      const headRow = TW.el('div', null, 'section-head');
      headRow.append(TW.el('h2', title));
      headRow.append(TW.el('span', countLabel(items.length), 'muted'));
      panel.append(headRow);
      if (!items.length) {
        const active = filterActive();
        panel.append(future
          ? TW.emptyState(active ? 'No upcoming matches' : 'No upcoming bookings',
            active ? 'Try another restaurant search.' : 'Pick a date and we will hold the table.',
            active ? null : TW.button('Find a table', 'btn btn-primary', () => TW.go('discover')))
          : TW.emptyState(active ? 'No past matches' : 'No past bookings yet',
            active ? 'No past booking matches this search.' : 'A booking appears here once its start time has passed.'));
        return panel;
      }
      const list = TW.el('div', null, 'booking-list');
      items.forEach((booking) => list.append(bookingCard(booking, future)));
      panel.append(list);
      return panel;
    }

    function bookingCard(booking, future) {
      const started = hasStarted(booking);
      const card = TW.el('article', null, 'booking-card');
      const top = TW.el('div', null, 'booking-card-head');
      const left = TW.el('div');
      left.append(TW.el('h3', booking.restaurant));
      left.append(TW.el('p', 'Table ' + booking.label + ' · ' + guests(booking.party_size), 'muted'));
      top.append(left);
      const side = TW.el('div', null, 'booking-side');
      side.append(TW.badge(statusText(booking.status), statusKind(booking.status)));
      /* Only what the restaurant actually confirmed: a cancelled or attended
         booking never gets the badge on the strength of its status. */
      if (booking.confirmed) side.append(TW.badge('Confirmed by restaurant', 'accent'));
      if (future && !started) side.append(TW.el('span', 'Starts ' + TW.delay(booking.start_at), 'countdown'));
      if (future && started) side.append(TW.el('span', 'Sitting has started', 'countdown is-live'));
      top.append(side);
      card.append(top);
      card.append(TW.el('p', stampAt(booking.start_at) + ' – ' + TW.clock(booking.end_at), 'booking-when'));
      if (booking.note) card.append(TW.el('p', 'Note: ' + booking.note, 'booking-note'));
      if (future && started) {
        card.append(TW.el('p', 'Changes are closed once the sitting starts. Ask the restaurant if you need anything.', 'muted note-line'));
      } else if (future) {
        card.append(bookingActions(booking));
      }
      return card;
    }

    function bookingActions(booking) {
      const row = TW.el('div', null, 'actions booking-actions', {
        role: 'group',
        'aria-label': 'Actions for ' + booking.restaurant + ', ' + stampAt(booking.start_at)
      });
      row.append(TW.button('Add to calendar', 'btn btn-small', () => downloadCalendar(booking)));
      row.append(TW.button('Add a note', 'btn btn-small', () => openNoteEditor(booking, row)));
      row.append(TW.button('Reschedule', 'btn btn-small', () => reschedule(booking)));
      row.append(TW.button('Cancel booking', 'btn btn-small btn-cancel', () => cancelBooking(booking)));
      return row;
    }

    function openNoteEditor(booking, row) {
      const form = TW.el('form', null, 'note-editor');
      const input = TW.el('textarea', null, null, { id: 'note-' + booking.id, rows: '3', maxlength: '200' });
      input.value = booking.note || '';
      form.append(TW.field('Note for the restaurant', input, 'Up to 200 characters. The restaurant sees this before you arrive.'));
      const buttons = TW.el('div', null, 'actions');
      const save = TW.el('button', 'Save note', 'btn btn-primary btn-small');
      save.type = 'submit';
      const close = TW.button('Cancel', 'btn btn-quiet btn-small', () => {
        form.remove();
        row.style.display = '';
      });
      TW.append(buttons, save, close);
      form.append(buttons);

      row.style.display = 'none';
      row.parentNode.append(form);
      input.focus();

      form.addEventListener('submit', async (event) => {
        event.preventDefault();
        save.disabled = true;
        try {
          await TW.api('reservations/' + booking.id, { note: input.value.trim() }, 'PATCH');
          TW.notify('Note saved', 'ok');
          await TW.refresh();
        } catch (error) {
          TW.fieldError(input, errorText(error, 'Could not save that note'));
          save.disabled = false;
        }
      });
    }

    async function cancelBooking(booking) {
      const okay = await TW.confirmDialog(
        'Cancel the table for ' + guests(booking.party_size) + ' at ' + booking.restaurant
        + ' on ' + stampAt(booking.start_at) + '? Cancellation closes when the booking starts.',
        'Cancel booking', true);
      if (!okay) return;
      try {
        await TW.api('status', { id: booking.id, status: 'cancelled' }, 'POST');
        forgetSummary();
        TW.notify('Booking cancelled', 'ok');
        await TW.refresh();
      } catch (error) {
        TW.notify(errorText(error, 'Could not cancel that booking'), 'error');
      }
    }

    async function reschedule(booking) {
      if (!booking.restaurant_id) {
        TW.notify('This booking cannot be moved online', 'error');
        return;
      }
      const duration = Math.round((TW.asDate(booking.end_at) - TW.asDate(booking.start_at)) / 60000);
      const body = TW.el('div', null, 'stack');
      const dateInput = TW.el('input', null, null, {
        id: 'reschedule-date', type: 'text', value: TW.isoLocal(TW.asDate(booking.start_at))
      });
      TW.attachDatePicker(dateInput);
      const partyInput = TW.el('input', null, null, {
        id: 'reschedule-party', type: 'number', min: '1', max: '20', value: String(booking.party_size)
      });
      const slots = TW.el('div', null, 'chip-group', { id: 'reschedule-slots', role: 'group', 'aria-label': 'Available times' });
      const hint = TW.el('p', 'Checking availability…', 'muted');
      const confirm = TW.button('Move my booking', 'btn btn-primary');
      confirm.disabled = true;
      let chosen = null;

      async function load() {
        TW.clear(slots);
        chosen = null;
        confirm.disabled = true;
        hint.textContent = 'Checking availability…';
        try {
          const data = await TW.api('restaurants/' + booking.restaurant_id + '?date=' + dateInput.value
            + '&party_size=' + partyInput.value + '&slot_limit=12');
          const options = data.slots || [];
          if (!options.length) {
            hint.textContent = 'No table that day. Try another date.';
            return;
          }
          hint.textContent = 'Pick a new time. The table you hold now is released when you confirm.';
          options.forEach((slot) => {
            const chip = TW.button(slot.label, 'chip', () => {
              chosen = slot;
              Array.from(slots.children).forEach((node) => node.setAttribute('aria-pressed', node === chip ? 'true' : 'false'));
              confirm.disabled = false;
            });
            chip.setAttribute('aria-pressed', 'false');
            slots.append(chip);
          });
        } catch (error) {
          hint.textContent = errorText(error, 'Could not load times');
        }
      }

      dateInput.addEventListener('change', load);
      partyInput.addEventListener('change', load);
      confirm.addEventListener('click', async () => {
        if (!chosen) return;
        confirm.disabled = true;
        try {
          await TW.api('reservations/' + booking.id + '/reschedule', {
            start_at: chosen.start_at, duration: duration, party_size: Number(partyInput.value)
          }, 'POST');
          TW.closeLayer();
          TW.notify('Booking moved to ' + chosen.label, 'ok');
          TW.refresh();
        } catch (error) {
          TW.fieldError(slots, errorText(error, 'Could not move this booking'));
          confirm.disabled = false;
        }
      });

      TW.append(body,
        TW.field('New date', dateInput),
        TW.field('Guests', partyInput),
        hint, slots, confirm);
      TW.drawer('Move this booking', body);
      await load();
    }

    function recordPanel(data) {
      const panel = TW.el('section', null, 'panel record-panel', { 'aria-label': 'Your record' });
      panel.append(TW.el('p', 'YOUR RECORD', 'eyebrow'));
      panel.append(TW.el('h2', 'Your record'));
      if (!data) {
        panel.append(TW.el('p', 'Your record is unavailable right now. Your bookings above are unaffected.', 'muted'));
        return panel;
      }
      const stats = TW.el('p', null, 'record-stats');
      stats.append(TW.el('strong', 'Completed ' + data.completed));
      stats.append(TW.el('span', ' · ', 'muted'));
      stats.append(TW.el('strong', 'No-shows ' + data.no_shows));
      panel.append(stats);

      const rule = data.rule || {};
      const window = rule.completed_window || 20;
      const minimum = rule.min_samples || 3;
      panel.append(TW.el('p', 'Counted separately at each restaurant, using its most recent ' + window
        + ' completed bookings. Fewer than ' + minimum + ' is not judged. Cancellations are not counted.', 'muted'));

      const venues = data.venues || [];
      if (venues.length) {
        const list = TW.el('ul', null, 'plain record-venues');
        venues.forEach((venue) => {
          const line = TW.el('li');
          TW.append(line,
            TW.el('strong', venue.name),
            TW.el('span', venue.no_shows + ' no-show in ' + venue.completed + ' completed booking'
              + (venue.completed === 1 ? '' : 's'), 'muted'));
          list.append(line);
        });
        panel.append(list);
      }

      const history = (data.history || []).slice(0, 10);
      if (!history.length) {
        panel.append(TW.el('p', 'No completed bookings yet. Your history appears after a table is recorded.', 'muted'));
        return panel;
      }
      const wrap = TW.el('div', null, 'table-wrap');
      const table = TW.el('table', null, 'stack-mobile');
      table.append(TW.el('caption', 'Your last ' + history.length + (history.length === 1 ? ' outcome' : ' outcomes')));
      const headRow = TW.el('tr');
      ['Date', 'Restaurant', 'Outcome'].forEach((label) => {
        headRow.append(TW.el('th', label, null, { scope: 'col' }));
      });
      const thead = TW.el('thead');
      thead.append(headRow);
      const tbody = TW.el('tbody');
      history.forEach((item) => {
        const row = TW.el('tr');
        const outcome = TW.el('td', null, null, { 'data-label': 'Outcome' });
        outcome.append(TW.badge(statusText(item.status), statusKind(item.status)));
        TW.append(row,
          TW.el('td', stampAt(item.start_at), null, { 'data-label': 'Date' }),
          TW.el('td', item.restaurant, null, { 'data-label': 'Restaurant' }),
          outcome);
        tbody.append(row);
      });
      TW.append(table, thead, tbody);
      wrap.append(table);
      panel.append(wrap);
      return panel;
    }
  }

  /* ------------------------------------------------------------------- routing */

  TW.navs.customer = [
    { route: 'discover', label: 'Find a table', match: ['venue'] },
    { route: 'mine', label: 'My bookings' }
  ];
  TW.views.customer = {
    discover: discoverView,
    venue: venueView,
    mine: mineView
  };
})();
