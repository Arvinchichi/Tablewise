/* Manager workspace: shift to-do list, table timeline, ledger, insight, settings. */
(function () {
  'use strict';
  TW.navs.manager = [
    { route: 'today', label: 'Today' },
    { route: 'bookings', label: 'Bookings' },
    { route: 'insight', label: 'Insight' },
    { route: 'settings', label: 'Settings' }
  ];
  TW.views.manager = {
    today: async (view) => { view.append(TW.el('h2', 'Today')); },
    bookings: async (view) => { view.append(TW.el('h2', 'Bookings')); },
    insight: async (view) => { view.append(TW.el('h2', 'Insight')); },
    settings: async (view) => { view.append(TW.el('h2', 'Settings')); }
  };
})();
