/* TableWise boot: resolve the session, then hand control to the router. */
(async function () {
  let user = null;
  try {
    user = (await TW.api('me')).user;
  } catch (error) {
    // A failed session probe just means "signed out"; the server may also be down,
    // in which case the sign-in form reports it on submit.
  }
  await TW.boot(user);
})();
