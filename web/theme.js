// Runs before the page paints, so the chosen theme shows with no flash.
(function () {
  var saved = null;
  try { saved = localStorage.getItem('depositiq-theme'); } catch (e) { /* storage unavailable */ }
  var dark = saved ? saved === 'dark' : window.matchMedia('(prefers-color-scheme: dark)').matches;
  document.documentElement.classList.toggle('dark', dark);
})();
