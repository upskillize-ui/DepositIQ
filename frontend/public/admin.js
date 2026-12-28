/* DepositIQ admin page: approve or reject rate changes the collector found. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var esc = function (v) { return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };
  var token = '';

  function call(path, method, body) {
    return fetch(path, { method: method || 'GET', headers: { 'x-admin-token': token, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) { throw new Error(j.detail || 'Request failed'); } return j; }); });
  }

  function load() {
    return call('/api/admin/reviews').then(function (d) {
      $('collect').hidden = false;
      $('status').textContent = d.pending.length + ' change(s) waiting. ' + d.sources.length + ' source page(s) switched on.';
      $('pending').innerHTML = d.pending.map(function (p) {
        var n = p.new, safe = /^https:\/\//.test(n.source) ? n.source : '#';
        return '<article class="card p-4 flex flex-wrap items-center justify-between gap-3" data-id="' + esc(p.id) + '">' +
          '<div class="flex flex-col gap-1"><strong class="text-title-md">' + esc(n.bank) + ' · ' + esc(n.deposit_type) + ' · ' + esc(n.category) + '</strong>' +
          '<span>' + esc(n.wording) + ' (' + esc(n.min_days) + ' to ' + esc(n.max_days) + ' days)</span>' +
          '<span class="figure text-mono-md">' + (p.old ? Number(p.old.rate).toFixed(2) + '% → ' : 'New row: ') + Number(n.rate).toFixed(2) + '%' +
          (n.large_change ? ' <span class="tag bg-h-weak-container text-on-h-weak-container">Large change. Check carefully.</span>' : '') + '</span>' +
          '<a class="underline text-primary" rel="noopener noreferrer" target="_blank" href="' + esc(safe) + '">Open the source page</a></div>' +
          '<div class="flex gap-2"><button class="pill pill-on" data-do="approve">Approve</button><button class="pill pill-off" data-do="reject">Reject</button></div></article>';
      }).join('') || '<p class="card p-4">Nothing is waiting.</p>';
      Array.prototype.forEach.call(document.querySelectorAll('[data-do]'), function (b) {
        b.addEventListener('click', function () {
          var id = b.closest('article').getAttribute('data-id');
          call('/api/admin/reviews/' + id, 'POST', { decision: b.getAttribute('data-do') }).then(load).catch(function (e) { $('status').textContent = e.message; });
        });
      });
      $('runs').innerHTML = d.last_runs.length ? 'Last runs: ' + d.last_runs.map(function (r) { return esc(r.at.slice(0, 16).replace('T', ' ')) + ' · ' + esc(r.result) + ' · ' + esc(r.proposed) + ' proposed'; }).join(' | ') : 'The collector has not run yet.';
    });
  }

  $('gate').addEventListener('submit', function (e) {
    e.preventDefault(); token = $('token').value;
    load().catch(function (err) { $('status').textContent = err.message; });
  });
  $('collect').addEventListener('click', function () {
    $('status').textContent = 'Collecting…';
    call('/api/admin/collect', 'POST').then(function (d) {
      return load().then(function () { $('status').textContent = d.runs.map(function (r) { return r.bank + ': ' + r.result + ', ' + r.proposed + ' proposed'; }).join(' | ') || 'No source pages are switched on.'; });
    }).catch(function (err) { $('status').textContent = err.message; });
  });
})();
