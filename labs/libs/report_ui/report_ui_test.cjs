// Unit tests for the shared offline report explorer script (zero npm dependencies).
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const SCRIPT = fs.readFileSync(path.join(__dirname, 'report.js'), 'utf8');

function makeControl(value, dataset = {}) {
  return {
    value,
    dataset,
    events: {},
    addEventListener(name, fn) {
      this.events[name] = fn;
    },
  };
}

function runHarness({ rows, filterAttr = 'policy', hash = '', targetNode = null }) {
  const search = makeControl('');
  const filter = makeControl('all', { reportFilter: filterAttr });
  const sort = makeControl('');
  const reset = makeControl('');
  const count = { textContent: '' };
  const body = {
    rows,
    appendChild(fragment) {
      this.rows = fragment.children;
    },
  };
  const controls = {
    'table[data-report-table]': { tBodies: [body] },
    '[data-report-search]': search,
    '[data-report-sort]': sort,
    '[data-report-count]': count,
    '[data-report-reset]': reset,
  };
  const root = {
    querySelector: key => controls[key],
    querySelectorAll: () => [filter],
  };
  const listeners = {};
  const document = {
    querySelectorAll: () => [root],
    createDocumentFragment: () => ({
      children: [],
      appendChild(row) {
        this.children.push(row);
      },
    }),
    getElementById: id => (targetNode && targetNode.id === id ? targetNode : null),
    addEventListener(name, fn) {
      listeners[name] = fn;
    },
  };
  const windowListeners = {};
  vm.runInNewContext(SCRIPT, {
    document,
    location: { hash },
    addEventListener(name, fn) {
      windowListeners[name] = fn;
    },
    requestAnimationFrame: fn => fn(),
  });
  return { search, filter, sort, reset, count, body, listeners, windowListeners };
}

// 1. Search, filter (including multi-token datasets), no-match, reset, numeric/NaN sort.
{
  const rows = [
    { dataset: { ns: '12.5', delta: '-40', policy: 'slru baseline' }, textContent: 'slru scan_mix', hidden: false },
    { dataset: { ns: '2.5', delta: '15', policy: 'lru' }, textContent: 'lru uniform', hidden: false },
    { dataset: { ns: '', delta: 'not-a-number', policy: 'arc' }, textContent: 'arc scan_mix', hidden: false },
    { dataset: { ns: '12.5', delta: '15', policy: 'fifo', search: 'custom-token' }, textContent: 'ignored', hidden: false },
  ];
  const { search, filter, sort, reset, count, body } = runHarness({ rows });
  assert.match(count.textContent, /4 \/ 4/);

  search.value = 'SCAN_MIX';
  search.events.input();
  assert.equal(body.rows.filter(r => !r.hidden).length, 2);
  assert.match(count.textContent, /2 \/ 4/);

  filter.value = 'baseline';
  filter.events.change();
  assert.equal(body.rows.filter(r => !r.hidden).length, 1);

  search.value = 'custom-token';
  filter.value = 'all';
  search.events.input();
  assert.deepEqual(
    body.rows.filter(r => !r.hidden).map(r => r.dataset.policy),
    ['fifo'],
  );

  search.value = 'definitely-missing';
  search.events.input();
  assert.equal(body.rows.filter(r => !r.hidden).length, 0);

  reset.events.click();
  assert.equal(body.rows.filter(r => !r.hidden).length, 4);

  sort.value = 'ns:asc';
  sort.events.change();
  assert.deepEqual(body.rows.map(r => r.dataset.ns), ['2.5', '12.5', '12.5', '']);
  // Tie-break preserves original row order (slru before fifo).
  assert.deepEqual(
    body.rows.slice(1, 3).map(r => r.dataset.policy),
    ['slru baseline', 'fifo'],
  );

  sort.value = 'delta:desc';
  sort.events.change();
  assert.deepEqual(body.rows.map(r => r.dataset.delta), ['15', '15', '-40', 'not-a-number']);

  sort.value = '';
  sort.events.change();
  assert.deepEqual(body.rows.map(r => r.dataset.policy), ['slru baseline', 'lru', 'arc', 'fifo']);
}

// 2. Hash reveal opens ancestor and direct child <details> and scrolls into view.
{
  let scrolled = false;
  const ancestor = { tagName: 'DETAILS', open: false, parentElement: null };
  const childDetail = { tagName: 'DETAILS', open: false };
  const target = {
    id: 'detail-2',
    tagName: 'ARTICLE',
    parentElement: ancestor,
    querySelector: sel => (sel === ':scope > details' ? childDetail : null),
    scrollIntoView: () => {
      scrolled = true;
    },
  };
  runHarness({ rows: [], hash: '#detail-2', targetNode: target });
  assert.equal(ancestor.open, true);
  assert.equal(childDetail.open, true);
  assert.equal(scrolled, true);
}

console.log('PASS: shared report_ui explorer controls, tie-breaking sort, invalid numbers, and hash reveal');
