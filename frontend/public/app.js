/* DepositIQ front end.
 * The page never decides or calculates a result: every figure and every sentence
 * of the highlighted result comes from the API, which gets it from the match
 * engine. Text from the API is escaped before it is placed in the page. */
(function () {
  'use strict';

  var $ = function (id) { return document.getElementById(id); };
  var esc = function (v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };
  var inr = function (n) { return '₹' + Math.round(n).toLocaleString('en-IN'); };
  var icon = function (name, cls) { return '<svg class="icon ' + (cls || '') + '"><use href="#i-' + name + '"/></svg>'; };
  var each = function (list, fn) { Array.prototype.forEach.call(list, fn); };

  var state = { deposit_type: 'FD', profile: 'senior', amount: 400000, months: 28, maturity_date: null,
                need_early: 'no', risk: 'low', bank_types: [], place: null, channel: 'online', pin: '', filter: 'all', feature: 'fit' };
  var meta = null, result = null, timer = null, seq = 0, openBankId = null, lastFocus = null;

  var RISK_HINT = {
    low: 'Insured banks with a health score of 60 or more.',
    medium: 'Insured banks with a score of 50 or more, or not yet scored.',
    high: 'Every institution, including deposits with no insurance cover.'
  };
  // Health colours. Green shades mean healthy, orange means watch, red means weak. A word always goes with the colour.
  var H_TAG = { strong: 'bg-h-strong-c text-on-h-strong', sound: 'bg-h-sound-c text-on-h-sound', watch: 'bg-h-watch-c text-on-h-watch',
                weak: 'bg-h-weak-c text-on-h-weak', unknown: 'bg-h-unknown-c text-on-h-unknown' };
  var H_BAR = { strong: 'bg-h-strong', sound: 'bg-h-sound', watch: 'bg-h-watch', weak: 'bg-h-weak', unknown: 'bg-h-unknown' };
  var H_TOP = { strong: 'border-t-h-strong', sound: 'border-t-h-sound', watch: 'border-t-h-watch', weak: 'border-t-h-weak', unknown: 'border-t-h-unknown' };
  var H_WORD = { strong: 'Strong', sound: 'Sound', watch: 'Watch', weak: 'Weak', unknown: 'Not scored' };
  var PART_LABEL = { safety: 'Safety', 'return': 'Return', liquidity: 'Easy to withdraw', access: 'Easy to reach', extras: 'Extras' };

  function metric(o, key) { return o.metrics.filter(function (m) { return m.key === key; })[0]; }
  function metricFeature(key, label) {
    return { key: key, label: label, kind: 'metric',
             value: function (o) { var m = metric(o, key); return m.score == null ? null : m.score; },
             show: function (o) { return metric(o, key).value.toFixed(2) + '%'; },
             tone: function (o) { return metric(o, key).tone; } };
  }
  var FEATURES = [
    { key: 'fit', label: 'Fit for you', plain: 'How well each option fits your answers, out of 100. Longer bar is a closer fit.', max: 100,
      value: function (o) { return o.suitability.score; }, show: function (o) { return o.suitability.score + ' / 100'; } },
    { key: 'yield', label: 'Yearly yield', plain: 'What you really earn in a year, after compounding. Longer bar earns more.',
      value: function (o) { return o.effective_yield; }, show: function (o) { return o.effective_yield.toFixed(2) + '%'; } },
    { key: 'maturity', label: 'Money at maturity', plain: 'What you would get back at the end. Longer bar is more money.',
      value: function (o) { return o.maturity_value; }, show: function (o) { return inr(o.maturity_value); } },
    { key: 'health', label: 'Bank health', plain: 'Health score out of 100 from the bank\'s published figures. Longer bar is healthier.', max: 100,
      value: function (o) { return o.stability.score; }, show: function (o) { return o.stability.score + ' / 100'; }, tone: function (o) { return o.health; } },
    { key: 'insured', label: 'Insured share', plain: 'How much of your money, with interest, deposit insurance would cover at that one bank.', max: 100,
      value: function (o) { return o.insured_share_pct; }, show: function (o) { return o.insured_share_pct + '%'; },
      tone: function (o) { return o.insured_share_pct >= 100 ? 'strong' : o.insured_share_pct >= 50 ? 'watch' : 'weak'; } },
    metricFeature('crar', 'Capital cushion'), metricFeature('gnpa', 'Bad loans'), metricFeature('nnpa', 'Bad loans after provisions'),
    metricFeature('pcr', 'Provision cover'), metricFeature('roa', 'Profit'), metricFeature('lcr', 'Ready cash')
  ];

  // ---------------------------------------------------------------- theme
  function syncTheme() {
    var dark = document.documentElement.classList.contains('dark');
    $('theme-icon').setAttribute('href', dark ? '#i-sun' : '#i-moon');
    $('theme-toggle').setAttribute('aria-label', dark ? 'Switch to light mode' : 'Switch to dark mode');
  }
  $('theme-toggle').addEventListener('click', function () {
    var dark = document.documentElement.classList.toggle('dark');
    try { localStorage.setItem('depositiq-theme', dark ? 'dark' : 'light'); } catch (e) { /* not saved */ }
    syncTheme();
  });
  syncTheme();

  // ---------------------------------------------------------------- controls
  function chips(boxId, items, isOn, onPick) {
    var box = $(boxId);
    box.innerHTML = items.map(function (it) {
      return '<button type="button" class="pill ' + (isOn(it.value) ? 'pill-on' : 'pill-off') + '" aria-pressed="' +
        isOn(it.value) + '" data-value="' + esc(it.value) + '">' + esc(it.label) + '</button>';
    }).join('');
    each(box.children, function (btn) { btn.addEventListener('click', function () { onPick(btn.getAttribute('data-value')); }); });
  }
  function one(key) {
    return [function (v) { return state[key] === v; }, function (v) { state[key] = v; drawControls(); search(); }];
  }
  function pinOk() { return /^[1-9][0-9]{5}$/.test(state.pin); }
  // The district a PIN code belongs to, when DepositIQ has that district's banks loaded.
  function pinPlace() {
    var hit = meta.places.filter(function (p) { return p.pin_codes.indexOf(state.pin) >= 0; })[0];
    return hit ? hit.name : null;
  }

  function drawControls() {
    var p;
    p = one('need_early'); chips('need-chips', [{ value: 'no', label: 'No' }, { value: 'maybe', label: 'Maybe' }, { value: 'yes', label: 'Yes' }], p[0], p[1]);
    p = one('risk'); chips('risk-chips', [{ value: 'low', label: 'Low' }, { value: 'medium', label: 'Medium' }, { value: 'high', label: 'High' }], p[0], p[1]);
    p = one('channel'); chips('channel-chips', [{ value: 'online', label: 'Online' }, { value: 'branch', label: 'Visit a branch' }], p[0], p[1]);
    $('risk-hint').textContent = RISK_HINT[state.risk];
    $('pin-hint').textContent = !state.pin ? 'Optional. A Latur PIN code shows banks with a branch confirmed in Latur. It is not saved.'
      : !pinOk() ? 'A PIN code has 6 digits and does not start with 0.'
      : pinPlace() ? 'This PIN code is in ' + pinPlace() + ' district. Showing banks with a branch confirmed in ' + pinPlace() + '. It is not saved.'
      : 'PIN code accepted, but DepositIQ has no branch data for this area yet, so all banks are shown. It is not saved.';
    chips('place-chips', [{ value: '', label: 'All of India' }].concat(meta.places.map(function (p) {
      return { value: p.name, label: 'Banks in ' + p.name + ' (' + p.institutions + ')' };
    })), function (v) { return (state.place || '') === v; }, function (v) { state.place = v || null; drawControls(); search(); });
    chips('type-chips', meta.bank_types.filter(function (t) { return t.institutions > 0; }).map(function (t) {
      return { value: t.name, label: t.name + ' (' + t.institutions + ')' };
    }), function (v) { return state.bank_types.indexOf(v) >= 0; }, function (v) {
      var i = state.bank_types.indexOf(v);
      if (i >= 0) { state.bank_types.splice(i, 1); } else { state.bank_types.push(v); }
      state.filter = 'all'; drawControls(); search();
    });
    var needsTenure = meta.deposit_types.filter(function (d) { return d.code === state.deposit_type; })[0].needs_tenure;
    $('tenure-block').hidden = !needsTenure;
    $('tenure-display').textContent = state.maturity_date ? 'Until ' + niceDate(state.maturity_date)
      : state.months + ' months · ' + Math.round(state.months * 365 / 12) + ' days';
    $('tenure-slider').disabled = !!state.maturity_date;
    $('clear-date').hidden = !state.maturity_date;
  }

  // Select a deposit type in the list. One the assistant searched that has no rates yet is added, so the list never shows blank.
  function showType(code) {
    var box = $('deposit-type');
    if (!Array.prototype.some.call(box.options, function (o) { return o.value === code; })) {
      var option = document.createElement('option');
      option.value = code; option.textContent = label(meta.deposit_types, code);
      box.appendChild(option);
    }
    box.value = code;
  }

  function niceDate(iso) {
    var d = new Date(iso + 'T00:00:00');
    return isNaN(d) ? iso : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  }

  function bindControls() {
    // Only deposit types with rates loaded are listed, so no choice leads to an empty result.
    var withRates = meta.deposit_types.filter(function (d) { return d.has_rates; });
    $('deposit-type').innerHTML = (withRates.length ? withRates : meta.deposit_types).map(function (d) { return '<option value="' + esc(d.code) + '">' + esc(d.label) + '</option>'; }).join('');
    var waiting = meta.deposit_types.length - withRates.length;
    $('type-hint').textContent = withRates.length && waiting ? waiting + ' more deposit types will appear here when their rates are loaded.' : '';
    $('profile').innerHTML = meta.profiles.map(function (p) { return '<option value="' + esc(p.code) + '">' + esc(p.label) + '</option>'; }).join('');
    $('deposit-type').value = state.deposit_type;
    $('profile').value = state.profile;
    $('amount-slider').value = state.amount;
    $('amount-input').value = state.amount;
    $('tenure-slider').value = state.months;
    $('maturity-date').min = new Date(Date.now() + 8 * 864e5).toISOString().slice(0, 10);

    $('deposit-type').addEventListener('change', function (e) { state.deposit_type = e.target.value; drawControls(); search(); });
    $('profile').addEventListener('change', function (e) { state.profile = e.target.value; search(); });
    $('amount-slider').addEventListener('input', function (e) { state.amount = Number(e.target.value); $('amount-input').value = state.amount; search(true); });
    $('amount-input').addEventListener('input', function (e) {
      var v = Number(e.target.value);
      if (!isFinite(v) || v < 1000) { return; }
      state.amount = v; $('amount-slider').value = Math.min(Math.max(v, 50000), 2500000); search(true);
    });
    $('tenure-slider').addEventListener('input', function (e) { state.months = Number(e.target.value); drawControls(); search(true); });
    $('maturity-date').addEventListener('change', function (e) { state.maturity_date = e.target.value || null; drawControls(); search(); });
    $('clear-date').addEventListener('click', function () { state.maturity_date = null; $('maturity-date').value = ''; drawControls(); search(); });
    $('pin-code').addEventListener('input', function (e) {
      state.pin = e.target.value.replace(/\D/g, '').slice(0, 6); e.target.value = state.pin;
      // A Latur PIN code switches on the Latur filter. Changing the PIN code away from Latur switches it off again.
      if (pinOk() && pinPlace()) { state.place = pinPlace(); state.placeByPin = true; }
      else if (state.placeByPin) { state.place = null; state.placeByPin = false; }
      drawControls();
      if (pinOk() || !state.pin) { search(true); }
    });
    $('controls').addEventListener('submit', function (e) {
      e.preventDefault();
      if (state.pin && !pinOk()) { $('pin-code').focus(); return; }
      searched = true; jump = true; clearTimeout(timer); runSearch();
    });
  }

  // ---------------------------------------------------------------- search
  // Nothing is shown until the person presses the button. After that, a changed answer
  // only marks the result as out of date; the button runs the search again.
  var searched = false, jump = false;
  function search() { if (searched) { $('stale-hint').hidden = false; } }

  function reveal() {
    ['result-panel', 'options', 'compare', 'nav-options', 'nav-compare', 'summary-badge'].forEach(function (id) { $(id).hidden = false; });
    $('controls').classList.remove('lg:col-span-6', 'lg:col-start-4');
    $('controls').classList.add('lg:col-span-5');
    $('stale-hint').hidden = true;
    if (jump) { jump = false; $('options').scrollIntoView({ behavior: 'smooth', block: 'start' }); }
  }

  function runSearch() {
    var mine = ++seq;
    var body = { deposit_type: state.deposit_type, profile: state.profile, amount: state.amount, need_early: state.need_early,
                 risk: state.risk, bank_types: state.bank_types, channel: state.channel };
    if (state.place) { body.place = state.place; }
    if (pinOk()) { body.pin_code = state.pin; }
    if (state.maturity_date) { body.maturity_date = state.maturity_date; } else { body.tenure_days = Math.round(state.months * 365 / 12); }
    fetch('/api/search', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, json: j }; }); })
      .then(function (r) {
        if (mine !== seq) { return; }
        if (!r.ok) { return fail(typeof r.json.detail === 'string' ? r.json.detail : 'Please check the amount and tenure.'); }
        result = r.json; notePage(); reveal(); draw();
      })
      .catch(function () { if (mine === seq) { fail('The service did not answer. Check that it is running, then try again.'); } });
  }

  function fail(message) {
    result = null; reveal();
    ['options-grid', 'filter-tabs', 'advice', 'feature-chart', 'feature-tabs', 'scatter'].forEach(function (id) { $(id).innerHTML = ''; });
    $('all-title').hidden = true;
    $('empty-state').hidden = false;
    $('empty-state').innerHTML = '<h3 class="font-body text-title-lg text-ink">We could not run that search</h3><p class="hint">' + esc(message) + '</p>';
    $('summary-badge').textContent = 'No result';
  }

  // ---------------------------------------------------------------- small pieces
  function label(list, code) { var hit = list.filter(function (x) { return x.code === code; })[0]; return hit ? hit.label : code; }
  function byId(id) { return result.options.filter(function (x) { return x.bank_id === id; })[0]; }

  function healthTag(o) {
    var text = o.bank_type === 'NBFC' ? (o.credit_rating ? 'Rated ' + o.credit_rating : 'No rating loaded')
      : o.tier === 2 ? 'Basic check only'
      : o.stability.score == null ? 'Health not scored' : 'Health ' + o.stability.score + ' · ' + H_WORD[o.health];
    return '<span class="tag ' + H_TAG[o.health] + '">' + esc(text) + '</span>';
  }
  function insuredTag(o) {
    if (!o.insured) { return '<span class="tag ' + H_TAG.weak + '">Not insured</span>'; }
    if (o.insured_share_pct >= 100) { return '<span class="tag ' + H_TAG.strong + '">' + icon('shield') + 'Fully insured</span>'; }
    return '<span class="tag ' + H_TAG.watch + '">' + o.insured_share_pct + '% insured</span>';
  }
  function confirmTag(o) { return o.confirm_with_bank ? '<span class="tag bg-chip text-ink border border-line">Confirm with bank</span>' : ''; }

  function wireOpeners(root) {
    each(root.querySelectorAll('[data-open]'), function (el) {
      el.addEventListener('click', function () { openModal(Number(el.getAttribute('data-open')), el); });
    });
  }

  // ---------------------------------------------------------------- the highlighted result
  function drawAdvice() {
    var s = result.summary, box = $('advice');
    if (!s) { box.innerHTML = ''; return; }
    var reasons = s.reasons.map(function (r) {
      return '<div class="rounded-lg p-4 ' + H_TAG[r.tone] + '"><p class="font-body text-title-md">' + esc(r.title) + '</p><p class="font-body text-body-md mt-1">' + esc(r.text) + '</p></div>';
    }).join('');
    box.innerHTML =
      '<div class="relative overflow-hidden rounded-xl border-2 border-primary bg-card shadow-md p-5 sm:p-8 mb-10">' +
        '<svg class="deco text-primary opacity-[0.07] w-72 h-72 -right-16 -top-16" viewBox="0 0 24 24" aria-hidden="true"><path stroke-width="0.6" d="M12 3l2.7 5.6 6.1.8-4.5 4.3 1.1 6.1L12 16.9 6.6 19.8l1.1-6.1L3.2 9.4l6.1-.8z"/></svg>' +
        '<div class="relative flex flex-col gap-6">' +
          '<span class="inline-flex items-center gap-2 self-start rounded-full bg-primary text-on-primary font-body text-label-lg px-4 py-2 text-[18px]">' + icon('star') + '<span class="text-label-lg">' + esc(s.label) + '</span></span>' +
          '<div class="grid grid-cols-1 lg:grid-cols-12 gap-6 items-center">' +
            '<div class="lg:col-span-7 flex flex-col gap-3">' +
              '<p class="figure text-mono-md text-primary">' + esc(s.bank_type) + '</p>' +
              '<h3 class="font-display text-display-sm lg:text-display-md text-ink">' + esc(s.bank) + '</h3>' +
              '<p class="font-body text-title-lg font-normal text-ink">' + esc(s.result) + ' <strong>' + esc(s.interest) + '</strong></p>' +
            '</div>' +
            '<div class="lg:col-span-5 rounded-lg bg-secondary-container text-on-secondary-container p-5 sm:p-6 text-center">' +
              '<p class="font-body text-label-lg">You would get back about</p>' +
              '<p class="font-display text-display-sm sm:text-display-md tabular-nums">' + inr(s.maturity_value) + '</p>' +
              '<p class="figure text-mono-md">+' + inr(s.interest_value) + ' interest</p>' +
            '</div>' +
          '</div>' +
          '<div><h4 class="font-body text-title-md text-ink mb-3">Why this one</h4><div class="grid grid-cols-1 md:grid-cols-3 gap-3">' + reasons + '</div></div>' +
          '<div class="tile flex items-start gap-3 text-[22px] text-primary">' + icon('swap') + '<p class="font-body text-body-lg text-ink"><strong>What you give up: </strong>' + esc(s.gives_up) + '</p></div>' +
          (s.split ? '<div class="tile flex flex-wrap items-center justify-between gap-3"><p class="font-body text-body-lg text-ink flex items-start gap-3"><span class="text-[22px] text-secondary">' + icon('shield') + '</span><span>' + esc(s.split.text) + '</span></p><button type="button" id="see-split" class="pill pill-off">Show the split</button></div>' : '') +
          '<div class="flex flex-wrap items-center gap-3">' +
            '<button type="button" data-open="' + s.bank_id + '" class="inline-flex items-center gap-2 px-6 py-3 rounded-md bg-primary text-on-primary font-body text-label-lg hover:bg-primary-container transition-colors duration-state">See all its figures ' + icon('right', 'text-[18px]') + '</button>' +
            (s.second ? '<button type="button" data-open="' + s.second.bank_id + '" class="inline-flex items-center gap-2 px-5 py-3 rounded-md bg-card text-ink border border-line font-body text-label-lg hover:bg-chip transition-colors duration-state">' + esc(s.second.text) + '</button>' : '') +
          '</div>' +
          '<p class="hint">' + esc(s.reminder) + '</p>' +
        '</div></div>';
    wireOpeners(box);
    if ($('see-split')) {
      $('see-split').addEventListener('click', function () { setView(false); $('finder').scrollIntoView(); $('tab-split').focus(); });
    }
  }

  // ---------------------------------------------------------------- option cards
  function card(o) {
    return '<article class="card border-t-4 ' + H_TOP[o.health] + ' h-full flex flex-col justify-between gap-4 p-5 sm:p-6 transition-transform duration-state hover:-translate-y-0.5">' +
      '<div class="flex flex-col gap-3">' +
        '<header class="flex items-start justify-between gap-2"><div>' +
          '<span class="figure text-mono-md text-primary">#' + o.rank + ' · ' + esc(o.bank_type) + '</span>' +
          '<h3 class="font-body text-title-lg text-ink">' + esc(o.bank) + '</h3></div>' +
          (o.highest_yield ? '<span class="tag bg-primary text-on-primary whitespace-nowrap">Highest yield</span>' : '') +
        '</header>' +
        '<div class="flex flex-wrap items-center gap-2">' + healthTag(o) + insuredTag(o) + confirmTag(o) + '</div>' +
        '<dl class="grid grid-cols-2 gap-3 fact">' +
          '<div><dt>Rate</dt><dd class="!text-mono-lg">' + o.rate.toFixed(2) + '%</dd></div>' +
          '<div><dt>Yearly yield</dt><dd class="!text-mono-lg">' + o.effective_yield.toFixed(2) + '%</dd></div></dl>' +
        '<div><div class="flex justify-between font-body text-label-sm text-muted mb-1.5"><span>Fit for your answers</span><span class="figure text-ink">' + o.suitability.score + ' / 100</span></div>' +
          '<div class="h-2 rounded-full bg-track overflow-hidden"><div class="h-full rounded-full bg-secondary" style="width:' + o.suitability.score + '%"></div></div></div>' +
      '</div>' +
      '<footer class="flex flex-wrap items-center justify-between gap-2 pt-4 border-t border-line">' +
        '<span class="figure text-mono-md text-secondary">' + inr(o.maturity_value) + ' at maturity</span>' +
        '<button type="button" class="inline-flex items-center gap-1.5 min-h-[44px] font-body text-label-lg text-primary hover:underline" data-open="' + o.bank_id + '">See the figures ' + icon('right', 'text-[18px]') + '</button>' +
      '</footer></article>';
  }

  // ---------------------------------------------------------------- growth and split
  function drawGrowth(top) {
    var svg = $('growth-svg');
    if (!top) { svg.innerHTML = ''; $('growth-note').textContent = ''; return; }
    var P = result.inputs.amount, years = result.inputs.tenure_years, n = result.assumptions.compounding_periods;
    var cover = result.assumptions.insurance_limit, end = top.maturity_value;
    var x0 = 60, x1 = 580, yBase = 190, yTop = 30;
    var hi = Math.max(end, top.insured && cover < end * 1.6 ? cover : end) * 1.04, lo = P * 0.94;
    var y = function (v) { return yBase - (v - lo) / (hi - lo) * (yBase - yTop); };
    var line = '', area = '', steps = 24;
    for (var i = 0; i <= steps; i++) {
      var t = i / steps, px = x0 + t * (x1 - x0);
      var v = i === steps ? end : P * Math.pow(1 + top.rate / 100 / n, n * years * t);
      line += (i ? ' L ' : 'M ') + px.toFixed(1) + ' ' + y(v).toFixed(1);
      area += (i ? ' L ' : 'M ' + px.toFixed(1) + ' ' + yBase + ' L ') + px.toFixed(1) + ' ' + y(v).toFixed(1);
    }
    area += ' L ' + x1 + ' ' + yBase + ' Z';
    var short = function (v) { return v >= 1e7 ? '₹' + (v / 1e7).toFixed(2) + ' cr' : '₹' + (v / 1e5).toFixed(2) + ' L'; };
    var showCover = top.insured && cover > lo && cover < hi;
    var txt = 'font-family:Spline Sans Mono,monospace;font-size:11px;fill:var(--muted)';
    svg.innerHTML =
      '<line x1="' + x0 + '" y1="' + yBase + '" x2="' + x1 + '" y2="' + yBase + '" stroke="var(--line)"/>' +
      '<line x1="' + x0 + '" y1="' + y(P) + '" x2="' + x1 + '" y2="' + y(P) + '" stroke="var(--outline)" stroke-dasharray="2 4" stroke-width="1.5"/>' +
      (showCover ? '<line x1="' + x0 + '" y1="' + y(cover) + '" x2="' + x1 + '" y2="' + y(cover) + '" stroke="var(--primary)" stroke-dasharray="6 4" stroke-width="1.5"/>' +
        '<text x="' + (x1 - 4) + '" y="' + (y(cover) - 6) + '" text-anchor="end" style="' + txt + ';fill:var(--primary)">Insurance cover ' + short(cover) + '</text>' : '') +
      '<path d="' + area + '" fill="var(--secondary)" opacity="0.14"/>' +
      '<path d="' + line + '" fill="none" stroke="var(--secondary)" stroke-width="3" stroke-linecap="round"/>' +
      '<circle cx="' + x1 + '" cy="' + y(end) + '" r="6" fill="var(--primary)"/>' +
      '<text x="4" y="' + (y(end) + 4) + '" style="' + txt + '">' + short(end) + '</text>' +
      '<text x="4" y="' + (y(P) + 4) + '" style="' + txt + '">' + short(P) + '</text>' +
      '<text x="' + x0 + '" y="212" style="' + txt + '">Today</text>' +
      '<text x="' + x1 + '" y="212" text-anchor="end" style="' + txt + '">Day ' + result.inputs.tenure_days + '</text>';
    $('growth-note').textContent = 'Dotted line: the amount you put in.' + (showCover ? ' Dashed line: the deposit insurance cover.' : '') +
      ' Assumes interest is compounded every quarter.';
  }

  function drawSplit() {
    var plan = result.split_plan, amount = result.inputs.amount;
    if (!plan.parts.length) {
      $('split-note').textContent = 'No insured option is available for this request, so there is nothing to split.';
      $('split-rows').innerHTML = ''; return;
    }
    $('split-note').textContent = plan.needed
      ? (plan.fully_insured ? 'One way to keep all principal and interest inside the cover, using the options in ranked order:'
                            : 'The insured options below cannot hold the full amount inside the cover:')
      : 'The full amount fits inside the cover at the first insured option. A split is not needed.';
    var rows = plan.parts.map(function (p) {
      return '<div class="flex flex-col gap-1.5 p-3 rounded-md bg-chip border border-line">' +
        '<div class="flex flex-wrap items-center justify-between gap-2"><span class="font-body text-body-md text-ink">' + esc(p.bank) +
        ' <span class="figure text-mono-sm text-muted">' + p.rate.toFixed(2) + '%</span></span>' +
        '<span class="figure text-mono-md text-secondary">' + inr(p.principal) + ' → ' + inr(p.maturity) + '</span></div>' +
        '<div class="h-2 rounded-full bg-track overflow-hidden"><div class="h-full rounded-full bg-h-strong" style="width:' + (p.principal / amount * 100).toFixed(1) + '%"></div></div></div>';
    });
    if (plan.unplaced > 0) {
      rows.push('<div class="p-3 rounded-md ' + H_TAG.weak + ' font-body text-body-md">' + inr(plan.unplaced) + ' could not be placed inside the cover with the options shown.</div>');
    }
    $('split-rows').innerHTML = rows.join('');
  }

  // ---------------------------------------------------------------- comparison charts
  function growBars(root) {
    requestAnimationFrame(function () { requestAnimationFrame(function () {
      each(root.querySelectorAll('[data-w]'), function (el) { el.style.width = el.getAttribute('data-w') + '%'; });
    }); });
  }

  function drawCompare() {
    var all = result.options;
    $('feature-tabs').innerHTML = FEATURES.map(function (f) {
      return '<button type="button" role="tab" class="pill ' + (state.feature === f.key ? 'pill-on' : 'pill-off') + '" aria-selected="' + (state.feature === f.key) + '" data-feature="' + f.key + '">' + esc(f.label) + '</button>';
    }).join('');
    each($('feature-tabs').children, function (btn) {
      btn.addEventListener('click', function () { state.feature = btn.getAttribute('data-feature'); drawCompare(); });
    });

    var f = FEATURES.filter(function (x) { return x.key === state.feature; })[0];
    var rows = all.filter(function (o) { return f.value(o) != null; })
      .sort(function (a, b) {
        var tie = 0;
        if (f.kind === 'metric') {   // same score: the better raw figure goes first
          var ma = metric(a, f.key), mb = metric(b, f.key);
          tie = ma.lower_is_better ? ma.value - mb.value : mb.value - ma.value;
        }
        return f.value(b) - f.value(a) || tie || a.rank - b.rank;
      }).slice(0, 5);
    var sample = rows[0] && f.kind === 'metric' ? metric(rows[0], f.key) : null;
    $('feature-title').textContent = 'Top ' + rows.length + ': ' + f.label;
    $('feature-plain').textContent = sample
      ? sample.plain + ' The bar shows how close each bank is to the ideal' + (sample.ideal_at != null ? ' of ' + sample.ideal_at.toFixed(2) + '%' + (sample.lower_is_better ? ' or less.' : ' or more.') : '.')
      : f.plain;
    if (!rows.length) {
      $('feature-chart').innerHTML = '<p class="hint py-6">None of the options shown has this figure published.</p>';
    } else {
      var max = f.max || (f.kind === 'metric' ? 100 : Math.max.apply(null, rows.map(f.value)));
      var lead = f.value(rows[0]);
      $('feature-chart').innerHTML = rows.map(function (o, i) {
        var t = f.tone ? f.tone(o) : null, v = f.value(o);
        var gap = i === 0 ? 'Leads' : f.kind === 'metric' ? '' : lead - v === 0 ? 'Same as the leader'
          : f.key === 'maturity' ? inr(lead - v) + ' less' : f.key === 'yield' ? (lead - v).toFixed(2) + ' points less' : (lead - v) + ' less';
        return '<button type="button" class="bar-row" data-open="' + o.bank_id + '">' +
          '<span class="flex items-baseline justify-between gap-3"><span class="font-body text-label-lg text-ink">' + (i + 1) + '. ' + esc(o.bank) + '</span>' +
          '<span class="figure text-mono-md text-ink">' + f.show(o) + '</span></span>' +
          '<span class="block h-4 rounded-full bg-track overflow-hidden mt-1.5"><span class="grow-bar block h-full rounded-full ' + (t ? H_BAR[t] : 'bg-secondary') + '" style="width:0%" data-w="' + Math.max(2, v / max * 100).toFixed(1) + '"></span></span>' +
          '<span class="flex justify-between gap-3 font-body text-label-sm text-muted mt-1"><span>' + (t ? H_WORD[t] === 'Not scored' ? '' : H_WORD[t] : esc(o.bank_type)) + '</span><span>' + gap + '</span></span></button>';
      }).join('');
      wireOpeners($('feature-chart'));
      growBars($('feature-chart'));
    }
    $('health-legend').innerHTML = ['strong', 'sound', 'watch', 'weak', 'unknown'].map(function (k) {
      return '<span class="tag ' + H_TAG[k] + '"><span class="inline-block w-2.5 h-2.5 rounded-full ' + H_BAR[k] + '"></span>' + H_WORD[k] + '</span>';
    }).join('');
    drawScatter(all);
  }

  function drawScatter(all) {
    var svg = $('scatter'), tip = $('tip');
    if (!all.length) { svg.innerHTML = ''; return; }
    var xs = all.map(function (o) { return o.suitability.parts.safety; }), ys = all.map(function (o) { return o.effective_yield; });
    var xLo = Math.max(0, Math.min.apply(null, xs) - 8), xHi = Math.min(100, Math.max.apply(null, xs) + 8);
    var yLo = Math.min.apply(null, ys) - 0.25, yHi = Math.max.apply(null, ys) + 0.25;
    var L = 48, R = 400, T = 16, B = 250;
    var X = function (v) { return L + (v - xLo) / (xHi - xLo || 1) * (R - L); };
    var Y = function (v) { return B - (v - yLo) / (yHi - yLo || 1) * (B - T); };
    var txt = 'font-family:Spline Sans Mono,monospace;font-size:11px;fill:var(--muted)';
    var html = '<rect x="' + L + '" y="' + T + '" width="' + (R - L) + '" height="' + (B - T) + '" fill="var(--panel)" stroke="var(--line)" rx="8"/>';
    for (var g = 1; g < 4; g++) {
      var gy = T + g * (B - T) / 4;
      html += '<line x1="' + L + '" y1="' + gy + '" x2="' + R + '" y2="' + gy + '" stroke="var(--line)" stroke-dasharray="3 5"/>';
    }
    html += '<text x="' + L + '" y="272" style="' + txt + '">Less safe</text><text x="' + R + '" y="272" text-anchor="end" style="' + txt + '">Safer →</text>' +
      '<text x="' + (L - 6) + '" y="' + (T + 10) + '" text-anchor="end" style="' + txt + '">' + yHi.toFixed(1) + '%</text>' +
      '<text x="' + (L - 6) + '" y="' + B + '" text-anchor="end" style="' + txt + '">' + yLo.toFixed(1) + '%</text>' +
      '<text x="' + ((L + R) / 2) + '" y="292" text-anchor="middle" style="' + txt + '">Safety score</text>';
    all.slice().reverse().forEach(function (o) {
      var cx = X(o.suitability.parts.safety), cy = Y(o.effective_yield);
      if (o.rank === 1) { html += '<circle cx="' + cx + '" cy="' + cy + '" r="14" fill="none" stroke="var(--primary)" stroke-width="2"/>'; }
      html += '<circle class="dot" tabindex="0" role="button" aria-label="' + esc(o.bank) + ', yield ' + o.effective_yield.toFixed(2) + ' percent, safety ' + o.suitability.parts.safety + '" data-open="' + o.bank_id + '" cx="' + cx + '" cy="' + cy + '" r="8" fill="var(--h-' + o.health + ')" stroke="var(--card)" stroke-width="2"/>';
    });
    svg.innerHTML = html;
    each(svg.querySelectorAll('.dot'), function (dot) {
      var o = byId(Number(dot.getAttribute('data-open')));
      var show = function () {
        tip.innerHTML = '<strong>' + esc(o.bank) + '</strong><br>Yield ' + o.effective_yield.toFixed(2) + '% · Safety ' + o.suitability.parts.safety + '<br>' + esc(H_WORD[o.health]);
        tip.hidden = false;
        var box = svg.getBoundingClientRect(), k = box.width / 420;
        var left = Number(dot.getAttribute('cx')) * k, top = Number(dot.getAttribute('cy')) * k;
        tip.style.left = Math.min(Math.max(left - 70, 0), box.width - 150) + 'px';
        tip.style.top = (top > 90 ? top - 78 : top + 16) + 'px';
      };
      var hide = function () { tip.hidden = true; };
      dot.addEventListener('mouseenter', show); dot.addEventListener('focus', show);
      dot.addEventListener('mouseleave', hide); dot.addEventListener('blur', hide);
      dot.addEventListener('click', function () { openModal(o.bank_id, dot); });
      dot.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openModal(o.bank_id, dot); } });
    });
  }

  // ---------------------------------------------------------------- the whole result
  function draw() {
    var all = result.options, top = all[0], types = [];
    all.forEach(function (o) { if (types.indexOf(o.bank_type) < 0) { types.push(o.bank_type); } });
    if (state.filter !== 'all' && types.indexOf(state.filter) < 0) { state.filter = 'all'; }
    var shown = all.filter(function (o) { return state.filter === 'all' || o.bank_type === state.filter; });

    $('summary-badge').textContent = all.length + (all.length === 1 ? ' option · ' : ' options · ') +
      label(meta.deposit_types, result.inputs.deposit_type) + ' · ' + label(meta.profiles, state.profile);

    if (top) {
      $('headline-label').textContent = 'Closest match: money at maturity';
      $('headline-value').textContent = inr(top.maturity_value);
      $('headline-gain').textContent = '+' + inr(top.interest) + ' interest';
      $('headline-bank').textContent = top.bank + ' at ' + top.rate.toFixed(2) + '% for ' + result.inputs.tenure_days + ' days';
      $('insured-value').textContent = top.insured ? top.insured_share_pct + '%' : '0%';
      $('insured-note').textContent = !top.insured ? 'This institution is not covered by deposit insurance.'
        : top.uninsured_amount > 0 ? inr(top.uninsured_amount) + ' of the maturity value would sit above the cover here. See the insured split.'
        : 'Principal and interest stay inside the cover.';
    } else {
      $('headline-label').textContent = 'No option matches yet';
      $('headline-value').textContent = '–'; $('headline-gain').textContent = ''; $('headline-bank').textContent = '';
      $('insured-value').textContent = '–'; $('insured-note').textContent = '';
    }
    drawGrowth(top); drawSplit(); drawAdvice(); drawCompare();
    $('compare').hidden = !all.length;
    $('all-title').hidden = !all.length;

    $('filter-tabs').hidden = types.length < 2;
    $('filter-tabs').innerHTML = [['all', 'All']].concat(types.map(function (t) { return [t, t]; })).map(function (t) {
      return '<button type="button" role="tab" class="filter-tab" aria-selected="' + (state.filter === t[0]) + '" data-filter="' + esc(t[0]) + '">' + esc(t[1]) + '</button>';
    }).join('');
    each($('filter-tabs').children, function (btn) { btn.addEventListener('click', function () { state.filter = btn.getAttribute('data-filter'); draw(); }); });

    $('options-grid').innerHTML = shown.map(card).join('');
    wireOpeners($('options-grid'));

    var empty = $('empty-state');
    empty.hidden = all.length > 0;
    if (!all.length) {
      var reasons = {};
      result.dropped.forEach(function (d) { reasons[d.reason] = (reasons[d.reason] || 0) + 1; });
      var loaded = meta.coverage.map(function (c) { return label(meta.deposit_types, c.deposit_type) + ' for ' + c.category.toLowerCase() + ' customers (' + c.institutions + ' institutions)'; });
      empty.innerHTML = '<h3 class="font-body text-title-lg text-ink">No option matches these answers yet</h3>' +
        '<ul class="hint list-disc pl-5">' + Object.keys(reasons).map(function (r) { return '<li>' + esc(r) + ': ' + reasons[r] + '</li>'; }).join('') + '</ul>' +
        '<p class="hint">Rates loaded so far: ' + esc(loaded.join('; ') || 'none') + '. Nothing is shown for a deposit type until its rates are loaded.</p>';
    }
    $('notes').innerHTML = result.notes.map(function (n) { return '<li>' + esc(n) + '</li>'; }).join('');
    $('dropped-box').hidden = !result.dropped.length || !all.length;
    $('dropped-list').innerHTML = result.dropped.map(function (d) { return '<li>' + esc(d.bank) + ' — ' + esc(d.reason) + '</li>'; }).join('');
    $('disclaimer').textContent = result.disclaimer;
  }

  // ---------------------------------------------------------------- view tabs
  function setView(growth) {
    $('tab-growth').setAttribute('aria-selected', String(growth));
    $('tab-split').setAttribute('aria-selected', String(!growth));
    $('panel-growth').hidden = !growth;
    $('panel-split').hidden = growth;
  }
  $('tab-growth').addEventListener('click', function () { setView(true); });
  $('tab-split').addEventListener('click', function () { setView(false); });

  // ---------------------------------------------------------------- "See the figures" dialog
  function statTile(name, value, strong) {
    return '<div class="rounded-lg p-4 ' + (strong ? 'bg-secondary-container text-on-secondary-container' : 'bg-chip text-ink border border-line') + '">' +
      '<p class="font-body text-label-sm opacity-80">' + esc(name) + '</p><p class="figure text-mono-lg mt-1">' + value + '</p></div>';
  }

  function gauge(o) {
    var score = o.stability.score, r = 70, len = Math.PI * r;
    var arc = 'M 20 90 A 70 70 0 0 1 160 90';
    return '<svg viewBox="0 0 180 112" class="w-48 h-auto mx-auto" role="img" aria-label="Health score ' + (score == null ? 'not available' : score + ' out of 100') + '">' +
      '<path d="' + arc + '" fill="none" stroke="var(--track)" stroke-width="16" stroke-linecap="round"/>' +
      (score == null ? '' : '<path d="' + arc + '" fill="none" stroke="var(--h-' + o.health + ')" stroke-width="16" stroke-linecap="round" stroke-dasharray="' + (score / 100 * len).toFixed(1) + ' ' + len.toFixed(1) + '"/>') +
      '<text x="90" y="84" text-anchor="middle" style="font-family:Newsreader,Georgia,serif;font-size:38px;font-weight:600;fill:var(--ink)">' + (score == null ? '–' : score) + '</text>' +
      '<text x="90" y="106" text-anchor="middle" style="font-family:Lato,sans-serif;font-size:12px;font-weight:700;fill:var(--muted)">' + (score == null ? 'not scored' : 'out of 100') + '</text></svg>';
  }

  function miniBar(name, value, toneKey, right) {
    return '<div><div class="flex justify-between gap-3 font-body text-label-sm text-muted"><span>' + esc(name) + '</span><span class="figure text-ink">' + right + '</span></div>' +
      '<div class="h-2.5 rounded-full bg-track overflow-hidden mt-1"><div class="grow-bar h-full rounded-full ' + (toneKey ? H_BAR[toneKey] : 'bg-secondary') + '" style="width:0%" data-w="' + (value == null ? 0 : Math.max(2, value)) + '"></div></div></div>';
  }

  function toneOf(score) { return score == null ? 'unknown' : score >= 75 ? 'strong' : score >= 60 ? 'sound' : score >= 50 ? 'watch' : 'weak'; }

  function bullet(m) {
    var scored = m.score != null, info = m.score == null && m.position != null, drawn = scored || info;
    var level = scored ? m.score : m.position;
    var value = m.value == null ? '<span class="text-muted">Not loaded</span>' : m.value.toFixed(2) + '%';
    var ideal = m.ideal_at == null ? '' : 'Ideal: ' + m.ideal_at.toFixed(2) + '%' + (m.lower_is_better ? ' or less' : ' or more');
    var weak = m.worst_at == null ? '' : 'Weak at ' + m.worst_at.toFixed(2) + '%';
    return '<div class="grid grid-cols-1 sm:grid-cols-12 gap-x-4 gap-y-2 py-3 border-b border-line last:border-b-0">' +
      '<div class="sm:col-span-5"><p class="font-body text-label-lg text-ink">' + esc(m.label) + '</p><p class="font-body text-label-sm font-normal text-muted">' + esc(m.plain) + '</p></div>' +
      '<div class="sm:col-span-7 flex flex-col gap-1">' +
        '<div class="flex items-baseline justify-between gap-3"><span class="figure text-mono-lg text-ink">' + value + '</span>' +
          (scored ? '<span class="tag ' + H_TAG[m.tone] + '">' + H_WORD[m.tone] + ' · ' + m.score + '/100</span>'
            : info ? '<span class="tag ' + H_TAG[m.tone] + '">' + H_WORD[m.tone] + ' · for information</span>'
            : '<span class="tag ' + H_TAG.unknown + '">' + esc(m.note || 'Not scored') + '</span>') + '</div>' +
        '<div class="relative h-3 rounded-full ' + (drawn ? 'bg-track' : 'border border-dashed border-outline') + '">' +
          (drawn ? '<div class="grow-bar absolute inset-y-0 left-0 rounded-full ' + H_BAR[m.tone] + '" style="width:0%" data-w="' + Math.max(3, level) + '"></div><div class="absolute -top-1 -bottom-1 right-0 w-0.5 bg-ink" title="Ideal"></div>' : '') + '</div>' +
        '<div class="flex justify-between gap-3 font-body text-label-sm font-normal text-muted"><span>' + weak + '</span><span>' + ideal + '</span></div>' +
      '</div></div>';
  }

  function openModal(id, from) {
    var o = byId(id);
    if (!o) { return; }
    openBankId = id; lastFocus = from;
    $('modal-type').textContent = '#' + o.rank + ' · ' + o.bank_type;
    $('modal-title').textContent = o.bank;
    $('modal-tags').innerHTML = healthTag(o) + insuredTag(o) + confirmTag(o);

    var dims = Object.keys(o.stability.dimensions).map(function (d) {
      var v = o.stability.dimensions[d]; return miniBar(d, v, toneOf(v), v + ' / 100');
    }).join('');
    var healthText = o.bank_type === 'NBFC' ? 'A finance company, not a bank, so it has no health score. Credit rating: ' + esc(o.credit_rating || 'not loaded') + '.'
      : o.tier === 2 ? 'This type of bank gets a basic safety check, not a score.' + (o.tier2 && o.tier2.has_data ? '' : ' Its safety figures are not in our data yet.')
      : o.stability.score == null ? esc(o.stability.reason) + '.'
      : '<strong>' + esc(o.stability.band) + '.</strong> Built from ' + o.stability.coverage + ' of 6 published figures, as of ' + esc(o.ratios_as_of || 'date not stated') + '.';
    var parts = Object.keys(PART_LABEL).map(function (k) {
      var v = o.suitability.parts[k], w = o.suitability.weights_used[k];
      return v == null ? '<div class="flex justify-between gap-3 font-body text-label-sm text-muted"><span>' + PART_LABEL[k] + '</span><span>No data loaded</span></div>'
        : miniBar(PART_LABEL[k] + (w ? ' · counts for ' + w + '%' : ''), v, null, v + ' / 100');
    }).join('');
    var cover = result.assumptions.insurance_limit;

    $('modal-body').innerHTML =
      '<div class="grid grid-cols-2 lg:grid-cols-4 gap-3">' + statTile('You get back', inr(o.maturity_value), true) + statTile('Interest earned', inr(o.interest)) +
        statTile('Rate', o.rate.toFixed(2) + '%') + statTile('Yearly yield', o.effective_yield.toFixed(2) + '%') + '</div>' +
      '<p class="hint -mt-2">' + (o.slab_wording ? 'Bank\'s own wording for this rate: “' + esc(o.slab_wording) + '”. ' : '') + 'Rates dated ' + esc(o.rates_effective || 'not stated') +
        (o.confirm_with_bank ? '. Older than 7 days, so please confirm with the bank.' : '.') + '</p>' +

      '<div class="grid grid-cols-1 md:grid-cols-2 gap-4">' +
        '<section class="sect"><h4><span class="text-[20px] text-secondary">' + icon('chart') + '</span>Bank health</h4>' + gauge(o) +
          '<p class="font-body text-body-md text-ink text-center mt-1">' + healthText + '</p>' + (dims ? '<div class="flex flex-col gap-3 mt-4">' + dims + '</div>' : '') + '</section>' +
        '<section class="sect"><h4><span class="text-[20px] text-primary">' + icon('star') + '</span>Fit for your answers: ' + o.suitability.score + ' / 100</h4><div class="flex flex-col gap-3">' + parts + '</div>' +
          '<div class="mt-5 pt-4 border-t border-line"><div class="flex justify-between gap-3 font-body text-label-sm text-muted"><span>Inside the ' + inr(cover) + ' insurance cover</span><span class="figure text-ink">' + (o.insured ? o.insured_share_pct + '%' : 'Not insured') + '</span></div>' +
          '<div class="h-2.5 rounded-full bg-track overflow-hidden mt-1"><div class="grow-bar h-full rounded-full ' + (o.insured && o.insured_share_pct >= 100 ? H_BAR.strong : o.insured ? H_BAR.watch : H_BAR.weak) + '" style="width:0%" data-w="' + (o.insured ? o.insured_share_pct : 3) + '"></div></div>' +
          (o.uninsured_amount > 0 ? '<p class="hint mt-2">' + inr(o.uninsured_amount) + ' would be above the cover at this one bank.</p>' : '') + '</div></section>' +
      '</div>' +

      '<section class="sect"><h4><span class="text-[20px] text-secondary">' + icon('split') + '</span>Each figure against its ideal</h4>' +
        (function () {
          var have = o.metrics.filter(function (m) { return m.value != null; });      // figures with no value are left out
          if (!have.length) { return '<p class="hint mb-1">No figures are available for this institution yet.</p>'; }
          return '<p class="hint mb-1">Showing the ' + have.length + ' figures available for this bank. A longer bar is closer to the ideal. The black line marks the ideal. Figures marked “for information” are not part of the health score.</p>' + have.map(bullet).join('');
        })() + '</section>' +

      '<section class="sect"><h4><span class="text-[20px] text-primary">' + icon('yield') + '</span>All rates loaded for this kind of deposit</h4><div id="modal-slabs" class="hint">Loading…</div></section>' +

      '<section class="sect"><h4><span class="text-[20px] text-primary">' + icon('link') + '</span>Where these figures come from</h4><div class="flex flex-wrap gap-2">' +
        (o.rate_source ? '<a class="pill pill-off" href="' + esc(o.rate_source) + '" target="_blank" rel="noopener noreferrer">' + icon('link') + 'Rate source</a>' : '<span class="tag ' + H_TAG.unknown + '">Rate source not loaded</span>') +
        (o.ratio_source ? '<a class="pill pill-off" href="' + esc(o.ratio_source) + '" target="_blank" rel="noopener noreferrer">' + icon('link') + 'Ratio source</a>' : '<span class="tag ' + H_TAG.unknown + '">Ratio source not loaded</span>') + '</div>' +
        (o.notes ? '<p class="hint mt-3">Note: ' + esc(o.notes) + '</p>' : '') + '</section>';

    $('feedback-status').textContent = ''; $('feedback-text').value = '';
    $('modal').hidden = false;
    $('modal').firstElementChild.scrollTop = 0;
    $('modal-close').focus();
    growBars($('modal-body'));

    fetch('/api/banks/' + id).then(function (x) { return x.json(); }).then(function (bank) {
      if (openBankId !== id || !bank.slabs) { return; }
      var mine = bank.slabs.filter(function (s) { return s.deposit_type === result.inputs.deposit_type && s.category === result.inputs.category; });
      $('modal-slabs').innerHTML = '<ul class="grid grid-cols-1 md:grid-cols-2 gap-x-6">' + mine.map(function (s) {
        var hit = s.wording === o.slab_wording && s.rate === o.rate;
        return '<li class="flex justify-between gap-3 border-b border-line py-2 px-2 rounded-sm ' + (hit ? 'bg-secondary-container text-on-secondary-container font-bold' : '') + '"><span>' +
          esc(s.wording || s.min_days + ' to ' + s.max_days + ' days') + (hit ? ' · your tenure' : '') + '</span><span class="figure">' + s.rate.toFixed(2) + '%</span></li>';
      }).join('') + '</ul>';
    }).catch(function () { $('modal-slabs').textContent = 'Could not load the rate list.'; });
  }

  function closeModal() {
    $('modal').hidden = true; openBankId = null;
    if (lastFocus && lastFocus.focus) { lastFocus.focus(); }
  }
  $('modal-close').addEventListener('click', closeModal);
  $('modal').addEventListener('click', function (e) { if (e.target === $('modal')) { closeModal(); } });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !$('modal').hidden) { closeModal(); } });

  $('feedback-form').addEventListener('submit', function (e) {
    e.preventDefault();
    var text = $('feedback-text').value.trim();
    if (text.length < 3) { return; }
    $('feedback-status').textContent = 'Sending…';
    fetch('/api/feedback', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ bank_id: openBankId, message: text }) })
      .then(function (r) { $('feedback-status').textContent = r.ok ? 'Thank you. Your report was received.' : 'Could not send. Please try again.'; if (r.ok) { $('feedback-text').value = ''; } })
      .catch(function () { $('feedback-status').textContent = 'Could not send. Please try again.'; });
  });

  // ---------------------------------------------------------------- the AI assistant
  var talk = [], busy = false;
  function say(role, textValue, extra) {
    var mine = role === 'user';
    var row = document.createElement('div');
    row.className = 'flex ' + (mine ? 'justify-end' : 'justify-start');
    row.innerHTML = '<div class="bubble font-body text-body-md ' + (mine ? 'bg-primary text-on-primary' : 'bg-card text-ink border border-line') + '">' + esc(textValue) + (extra || '') + '</div>';
    $('chat-log').appendChild(row); $('chat-log').scrollTop = $('chat-log').scrollHeight;
    return row;
  }
  function applyFromAssistant(a) {
    state.deposit_type = a.deposit_type; state.profile = a.profile; state.amount = a.amount;
    state.months = Math.min(Math.max(a.months, 1), 120); state.maturity_date = null;
    state.place = a.place || null; state.placeByPin = false;      // show the same list the assistant ranked
    state.risk = a.risk; state.need_early = a.need_early; state.bank_types = []; state.filter = 'all';
    showType(state.deposit_type); $('profile').value = state.profile;
    $('amount-input').value = state.amount; $('amount-slider').value = Math.min(Math.max(state.amount, 50000), 2500000);
    $('tenure-slider').value = state.months; $('maturity-date').value = '';
    drawControls(); searched = true; jump = false; runSearch();
  }
  // What the page shows now, and what it showed just before, so the assistant can explain a change.
  var shownNow = null, shownBefore = null;
  function notePage() {
    var i = result.inputs;
    var p = { deposit_type: i.deposit_type === 'NRE' && i.profile === 'nri' ? state.deposit_type : i.deposit_type, profile: i.profile, amount: i.amount,
              tenure_months: Math.min(Math.max(Math.round(i.tenure_days * 12 / 365), 1), 120), risk: i.risk, need_early: i.need_early,
              place: i.place || null, bank_types: i.bank_types || [] };      // so the assistant ranks the same list the page shows
    if (shownNow && JSON.stringify(shownNow) !== JSON.stringify(p)) { shownBefore = shownNow; }
    shownNow = p;
  }
  function pageNow() {
    if (!result || !shownNow) { return null; }
    var p = JSON.parse(JSON.stringify(shownNow));
    if (shownBefore) { p.previous = shownBefore; }
    return p;
  }
  function ask(question) {
    if (busy || !question) { return; }
    busy = true; $('chat-ideas').innerHTML = ''; say('user', question); talk.push({ role: 'user', content: question });
    var wait = say('assistant', 'Working on it…');
    fetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ messages: talk.slice(-20), page: pageNow() }) })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, json: j }; }); })
      .then(function (r) {
        wait.remove(); busy = false;
        if (!r.ok) { talk.pop(); say('assistant', typeof r.json.detail === 'string' ? r.json.detail : 'Please shorten your message and try again.'); return; }
        talk.push({ role: 'assistant', content: r.json.reply });
        var more = r.json.applied ? '<button type="button" class="pill pill-off mt-2 block" data-see>See the options and charts</button>' : '';
        var row = say('assistant', r.json.reply, more);
        if (r.json.applied) {
          applyFromAssistant(r.json.applied);
          row.querySelector('[data-see]').addEventListener('click', function () { $('chat').hidden = true; $('options').scrollIntoView({ behavior: 'smooth' }); });
        }
      })
      .catch(function () { wait.remove(); busy = false; talk.pop(); say('assistant', 'The assistant did not answer. Please try again.'); });
  }
  function startChat(on) {
    $('chat-open').addEventListener('click', function () { $('chat').hidden = !$('chat').hidden; if (!$('chat').hidden) { $('chat-input').focus(); } });
    $('chat-close').addEventListener('click', function () { $('chat').hidden = true; $('chat-open').focus(); });
    if (!on) {
      say('assistant', 'The AI assistant is switched off on this copy. To switch it on, add a free Groq API key to the .env file and restart. The form on the page works without it.');
      $('chat-input').disabled = true; $('chat-send').disabled = true; return;
    }
    say('assistant', 'Hello. Tell me how much you want to deposit, for how long, and who it is for. I will suggest options and show them on the page. You decide.');
    $('chat-ideas').innerHTML = ['I am 62 and have ₹4 lakh for 2 years', 'How healthy is HDFC Bank?', 'What data do you have?'].map(function (q) {
      return '<button type="button" class="pill pill-off">' + esc(q) + '</button>';
    }).join('');
    each($('chat-ideas').children, function (b) { b.addEventListener('click', function () { ask(b.textContent); }); });
    $('chat-form').addEventListener('submit', function (e) { e.preventDefault(); var q = $('chat-input').value.trim(); $('chat-input').value = ''; ask(q); });
    $('chat-input').addEventListener('keydown', function (e) { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('chat-form').requestSubmit(); } });
  }

  // ---------------------------------------------------------------- start
  fetch('/api/meta').then(function (r) { return r.json(); }).then(function (m) {
    meta = m;
    $('hero-badge').textContent = m.rates_to ? 'Rates dated up to ' + niceDate(m.rates_to) + ' · ' + m.institutions_with_rates + ' institutions with rates' : 'No rates loaded yet';
    $('stat-banks').textContent = m.institutions;
    $('stat-slabs').textContent = m.rate_slabs;
    $('stat-cover').textContent = inr(m.insurance_limit);
    $('not-loaded').innerHTML = m.not_loaded.map(function (x) { return '<li class="tag bg-chip text-ink border border-line">' + esc(x) + '</li>'; }).join('');
    bindControls(); drawControls(); startChat(m.assistant);
  }).catch(function () { fail('The service did not answer. Check that it is running, then reload this page.'); });
})();
