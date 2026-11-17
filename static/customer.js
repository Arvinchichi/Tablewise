/* Diner experience: discovery, venue page, booking confirmation, my bookings. */
(function () {
  'use strict';
  TW.navs.customer = [
    { route: 'discover', label: 'Find a table' },
    { route: 'mine', label: 'My bookings' }
  ];
  TW.views.customer = {
    discover: async (view) => { view.append(TW.el('h2', 'Find a table')); },
    mine: async (view) => { view.append(TW.el('h2', 'My bookings')); }
  };
})();
