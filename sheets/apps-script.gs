/**
 * Saved Reel Reader -> Google Sheets
 *
 * Paste this whole file into your sheet's Apps Script editor
 * (Extensions > Apps Script), then Deploy > New deployment > Web app,
 * "Execute as: Me", "Who has access: Anyone". Copy the web app URL into the
 * extension's Settings.
 *
 * The extension sends your library here. This script writes it into four tabs:
 *   Library        one row per saved item (summary, key points, transcript...)
 *   Actions        one row per thing you could do, with a Done tick box
 *   Content ideas  one row per idea for your own posts, with a Used tick box
 *   Agent tasks    tasks agents can do for you: tick Approve, and the daily run does them
 *   Topics         how many items you have per category
 *
 * Tick boxes you set in Actions and Content ideas are kept when items re-sync.
 * Other edits you make in the Library tab are overwritten by the next sync,
 * so change status, tags and notes in the extension instead.
 *
 * Weekly digest: run turnOnWeeklyDigest once (select it in the toolbar and
 * press Run) to get an email every Monday morning. Run weeklyDigest to preview it.
 */

// Shared secret so only your extension can write to this sheet. Filled in by the extension.
const SECRET = '__SECRET__';

const LIB = 'Library';
const ACT = 'Actions';
const IDEAS = 'Content ideas';
const TOPICS = 'Topics';
const DIGEST = 'Weekly digest';
const TASKS = 'Agent tasks';
const TASK_COLS = ['Approve', 'Type', 'Task', 'Brief', 'Done looks like', 'Status', 'Result summary', 'Result doc',
  'From reel', 'Reel link', 'Task ID', 'Added'];
const WAITING = 'Waiting for approval';

const LIB_COLS = ['ID', 'Captured', 'Platform', 'Type', 'Creator', 'Link', 'Status', 'Category', 'Usefulness',
  'Summary', 'Key points', 'Action items', 'Content ideas', 'Tags', 'Notes', 'Collection', 'Caption',
  'Transcript', 'Summarized', 'Last synced'];
const LIST_COLS = {
  [ACT]: ['Done', 'Action', 'Creator', 'Category', 'Link', 'Item ID', 'Added'],
  [IDEAS]: ['Used', 'Idea', 'Creator', 'Category', 'Link', 'Item ID', 'Added'],
};

function doGet() {
  return json_({ ok: true, app: 'saved-reel-reader', sheet: SpreadsheetApp.getActive().getName() });
}

function doPost(e) {
  let body;
  try {
    body = JSON.parse(e.postData.contents);
  } catch (err) {
    return json_({ ok: false, error: 'Bad request.' });
  }
  if (!SECRET || SECRET.indexOf('__') === 0 || body.secret !== SECRET) {
    return json_({ ok: false, error: 'The secret does not match. Copy the setup script from the extension again and redeploy.' });
  }
  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    const ss = SpreadsheetApp.getActive();
    setup_(ss);
    if (body.action === 'getTasks') return json_({ ok: true, tasks: approvedTasks_(ss.getSheetByName(TASKS)) });
    if (body.action === 'updateTask') return json_({ ok: true, updated: updateTask_(ss.getSheetByName(TASKS), body.task || {}) });
    const items = body.items || [];
    upsertLibrary_(ss.getSheetByName(LIB), items);
    syncTasks_(ss.getSheetByName(TASKS), items);
    syncList_(ss.getSheetByName(ACT), items, 'action_items');
    syncList_(ss.getSheetByName(IDEAS), items, 'content_ideas');
    if (body.digest) writeDigest_(ss, body.digest);
    return json_({ ok: true, synced: items.length, url: ss.getUrl() });
  } catch (err) {
    return json_({ ok: false, error: String(err && err.message || err) });
  } finally {
    lock.releaseLock();
  }
}

// ------------------------------------------------------------------ setup

function setup_(ss) {
  header_(ss, LIB, LIB_COLS, function (sh) {
    sh.setColumnWidth(10, 360); // Summary
    sh.setColumnWidths(11, 3, 300);
    sh.hideColumns(1); // ID
  });
  header_(ss, ACT, LIST_COLS[ACT], function (sh) {
    sh.setColumnWidth(2, 420);
    sh.hideColumns(6);
  });
  header_(ss, IDEAS, LIST_COLS[IDEAS], function (sh) {
    sh.setColumnWidth(2, 420);
    sh.hideColumns(6);
  });
  header_(ss, TASKS, TASK_COLS, function (sh) {
    sh.setColumnWidth(3, 320);
    sh.setColumnWidth(4, 320);
    sh.setColumnWidth(7, 320);
    sh.hideColumns(11);
  });
  if (!ss.getSheetByName(TOPICS)) {
    const sh = ss.insertSheet(TOPICS);
    sh.getRange('A1').setFormula(
      "=QUERY(" + LIB + "!A1:T, \"select H, count(A) where A is not null and H is not null group by H order by count(A) desc label H 'Category', count(A) 'Items'\", 1)");
    sh.setFrozenRows(1);
    sh.getRange('1:1').setFontWeight('bold');
    sh.setColumnWidth(1, 220);
  }
  const blank = ss.getSheetByName('Sheet1');
  if (blank && blank.getLastRow() === 0 && ss.getSheets().length > 1) ss.deleteSheet(blank);
}

function header_(ss, name, cols, format) {
  if (ss.getSheetByName(name)) return;
  const sh = ss.insertSheet(name);
  sh.getRange(1, 1, 1, cols.length).setValues([cols]).setFontWeight('bold').setBackground('#ede9fe');
  sh.setFrozenRows(1);
  if (format) format(sh);
}

// ---------------------------------------------------------------- library

function libRow_(it) {
  const s = it.summary || {};
  return [
    it.id,
    date_(it.capturedAt),
    it.platform || '',
    it.type || '',
    cell_(it.author),
    it.url || '',
    it.status || '',
    cell_(s.category),
    s.usefulness || '',
    cell_(s.tldr),
    bullets_(s.key_points),
    bullets_(s.action_items),
    bullets_(s.content_ideas),
    cell_((it.tags || []).join(', ')),
    cell_(it.notes),
    cell_(it.collection),
    cell_(clip_(it.caption)),
    cell_(clip_(it.transcript)),
    date_(s.createdAt),
    new Date(),
  ];
}

function upsertLibrary_(sh, items) {
  const width = LIB_COLS.length;
  const last = sh.getLastRow();
  const ids = last > 1 ? sh.getRange(2, 1, last - 1, 1).getValues().map(function (r) { return String(r[0]); }) : [];
  const rowOf = {};
  ids.forEach(function (id, i) { rowOf[id] = i + 2; });
  const fresh = [];
  items.forEach(function (it) {
    const row = libRow_(it);
    if (rowOf[it.id]) sh.getRange(rowOf[it.id], 1, 1, width).setValues([row]);
    else fresh.push(row);
  });
  if (fresh.length) sh.getRange(sh.getLastRow() + 1, 1, fresh.length, width).setValues(fresh);
  sh.getRange(2, 10, Math.max(sh.getLastRow() - 1, 1), 4).setWrap(true).setVerticalAlignment('top');
}

// Replace each synced item's rows in a checklist tab, keeping the tick box
// state of entries whose text hasn't changed.
function syncList_(sh, items, field) {
  const cols = LIST_COLS[sh.getName()];
  const width = cols.length;
  const last = sh.getLastRow();
  let data = last > 1 ? sh.getRange(2, 1, last - 1, width).getValues() : [];
  let changed = false;
  items.forEach(function (it) {
    const list = it.summary && it.summary[field];
    if (!Array.isArray(list)) return; // not summarized yet: leave its rows alone
    const ticked = {};
    data.forEach(function (r) { if (String(r[5]) === it.id) ticked[r[1]] = r[0] === true; });
    const added = {};
    data.forEach(function (r) { if (String(r[5]) === it.id) added[r[1]] = r[6]; });
    // Put the item's rows back where they were, so the list order stays stable.
    let at = -1;
    data.forEach(function (r, i) { if (at < 0 && String(r[5]) === it.id) at = i; });
    data = data.filter(function (r) { return String(r[5]) !== it.id; });
    const rows = list.map(function (text) {
      return [!!ticked[text], text, it.author || '', it.summary.category || '', it.url || '', it.id, added[text] || new Date()];
    });
    if (at < 0) at = data.length;
    data.splice.apply(data, [at, 0].concat(rows));
    changed = true;
  });
  if (!changed) return;
  if (last > 1) sh.getRange(2, 1, last - 1, width).clearContent().removeCheckboxes();
  if (data.length) {
    data.forEach(function (r) { r[1] = cell_(r[1]); r[2] = cell_(r[2]); r[3] = cell_(r[3]); });
    sh.getRange(2, 1, data.length, width).setValues(data);
    sh.getRange(2, 1, data.length, 1).insertCheckboxes();
    sh.getRange(2, 2, data.length, 1).setWrap(true);
  }
}

// -------------------------------------------------------------- agent tasks
// Columns: 0 Approve, 1 Type, 2 Task, 3 Brief, 4 Done looks like, 5 Status, 6 Result summary,
//          7 Result doc, 8 From reel, 9 Reel link, 10 Task ID, 11 Added

// Proposed tasks are added with an empty Approve box. Rows the user has approved, or that agents
// have started or finished, are never changed or removed by a sync.
function syncTasks_(sh, items) {
  const width = TASK_COLS.length;
  const last = sh.getLastRow();
  let data = last > 1 ? sh.getRange(2, 1, last - 1, width).getValues() : [];
  let changed = false;
  items.forEach(function (it) {
    const list = it.summary && it.summary.agent_tasks;
    if (!Array.isArray(list)) return;
    const wanted = {};
    list.forEach(function (t) { wanted[t.id] = t; });
    // Drop untouched proposals that the item no longer suggests.
    data = data.filter(function (r) {
      const id = String(r[10]);
      if (id.indexOf(it.id + '#') !== 0 || wanted[id]) return true;
      const touched = r[0] === true || (r[5] && r[5] !== WAITING);
      if (!touched) changed = true;
      return touched;
    });
    list.forEach(function (t) {
      const row = data.find(function (r) { return String(r[10]) === t.id; });
      const from = (it.author || it.platform) + ': ' + String((it.summary && it.summary.tldr) || '').slice(0, 140);
      if (!row) {
        data.push([false, t.type, t.title, t.brief, t.done, WAITING, '', '', from, it.url || '', t.id, new Date()]);
        changed = true;
      } else if (row[0] !== true && (!row[5] || row[5] === WAITING)) {
        row[1] = t.type; row[2] = t.title; row[3] = t.brief; row[4] = t.done; row[8] = from; row[9] = it.url || '';
        changed = true;
      }
    });
  });
  if (!changed) return;
  if (last > 1) sh.getRange(2, 1, last - 1, width).clearContent().removeCheckboxes();
  if (data.length) {
    data.forEach(function (r) { for (let c = 1; c <= 9; c++) r[c] = cell_(r[c]); });
    sh.getRange(2, 1, data.length, width).setValues(data);
    sh.getRange(2, 1, data.length, 1).insertCheckboxes();
    sh.getRange(2, 3, data.length, 5).setWrap(true).setVerticalAlignment('top');
  }
}

function approvedTasks_(sh) {
  if (!sh || sh.getLastRow() < 2) return [];
  return sh.getRange(2, 1, sh.getLastRow() - 1, TASK_COLS.length).getValues()
    .filter(function (r) { return r[0] === true && (!r[5] || r[5] === WAITING || r[5] === 'Approved'); })
    .map(function (r) {
      return { id: String(r[10]), type: r[1], title: r[2], brief: r[3], done: r[4], from: r[8], url: r[9] };
    });
}

function updateTask_(sh, t) {
  if (!sh || !t.id || sh.getLastRow() < 2) return 0;
  const ids = sh.getRange(2, 11, sh.getLastRow() - 1, 1).getValues();
  for (let i = 0; i < ids.length; i++) {
    if (String(ids[i][0]) !== t.id) continue;
    const row = i + 2;
    if (t.status) sh.getRange(row, 6).setValue(cell_(t.status));
    if (t.summary != null) sh.getRange(row, 7).setValue(cell_(t.summary)).setWrap(true);
    if (t.doc != null) sh.getRange(row, 8).setValue(t.doc);
    return 1;
  }
  return 0;
}

// ------------------------------------------------------------ weekly digest

// Newest digest goes in row 2, so the Monday morning brief only has to read the top row.
function writeDigest_(ss, d) {
  let sh = ss.getSheetByName(DIGEST);
  if (!sh) {
    sh = ss.insertSheet(DIGEST, 0);
    sh.getRange(1, 1, 1, 3).setValues([['Week ending', 'Headline', 'Digest']]).setFontWeight('bold').setBackground('#ede9fe');
    sh.setFrozenRows(1);
    sh.setColumnWidth(2, 260);
    sh.setColumnWidth(3, 700);
  }
  sh.insertRowBefore(2);
  sh.getRange(2, 1, 1, 3).setValues([[cell_(d.date), cell_(d.headline), cell_(clip_(d.markdown))]]);
  sh.getRange(2, 3).setWrap(true).setVerticalAlignment('top');
}

function turnOnWeeklyDigest() {
  ScriptApp.getProjectTriggers()
    .filter(function (t) { return t.getHandlerFunction() === 'weeklyDigest'; })
    .forEach(function (t) { ScriptApp.deleteTrigger(t); });
  ScriptApp.newTrigger('weeklyDigest').timeBased().onWeekDay(ScriptApp.WeekDay.MONDAY).atHour(8).create();
  SpreadsheetApp.getActive().toast('Weekly digest is on: every Monday around 8am.');
}

function turnOffWeeklyDigest() {
  ScriptApp.getProjectTriggers()
    .filter(function (t) { return t.getHandlerFunction() === 'weeklyDigest'; })
    .forEach(function (t) { ScriptApp.deleteTrigger(t); });
}

function weeklyDigest() {
  const ss = SpreadsheetApp.getActive();
  const sh = ss.getSheetByName(LIB);
  if (!sh || sh.getLastRow() < 2) return;
  const v = sh.getDataRange().getValues();
  const h = v.shift();
  const c = function (n) { return h.indexOf(n); };
  const since = Date.now() - 7 * 864e5;
  const rows = v.filter(function (r) {
    const when = r[c('Summarized')] || r[c('Captured')];
    return r[c('Summary')] && when && new Date(when).getTime() >= since && r[c('Status')] !== 'Not useful';
  });

  const act = ss.getSheetByName(ACT);
  const open = act && act.getLastRow() > 1
    ? act.getRange(2, 1, act.getLastRow() - 1, 5).getValues().filter(function (r) { return r[0] !== true && r[1]; })
    : [];
  if (!rows.length && !open.length) return;

  const rank = { high: 0, medium: 1, low: 2, unknown: 3, '': 4 };
  const groups = {};
  rows.forEach(function (r) {
    const k = r[c('Category')] || 'Other';
    (groups[k] = groups[k] || []).push(r);
  });
  let html = '<div style="font-family:Arial,sans-serif;max-width:640px">';
  html += '<h2 style="margin:0 0 4px">Your saved reels this week</h2>';
  html += '<p style="color:#666;margin:0 0 16px">' + rows.length + ' new summaries, ' + open.length + ' open actions. <a href="' + ss.getUrl() + '">Open the sheet</a></p>';
  Object.keys(groups).sort(function (a, b) { return groups[b].length - groups[a].length; }).forEach(function (k) {
    html += '<h3 style="margin:18px 0 6px;color:#6d28d9">' + esc_(k) + ' (' + groups[k].length + ')</h3>';
    groups[k].sort(function (a, b) { return rank[a[c('Usefulness')]] - rank[b[c('Usefulness')]]; }).forEach(function (r) {
      html += '<p style="margin:0 0 10px"><a href="' + esc_(r[c('Link')]) + '"><b>' + esc_(r[c('Creator')] || r[c('Platform')]) + '</b></a>'
        + (r[c('Usefulness')] === 'high' ? ' \u2605' : '') + '<br>' + esc_(r[c('Summary')]);
      if (r[c('Action items')]) html += '<br><span style="color:#444">To do: ' + esc_(String(r[c('Action items')]).split('\n')[0].replace(/^\u2022 /, '')) + '</span>';
      html += '</p>';
    });
  });
  if (open.length) {
    html += '<h3 style="margin:22px 0 6px">Still to do (' + open.length + ')</h3><ul>';
    open.slice(0, 15).forEach(function (r) { html += '<li>' + esc_(r[1]) + ' <a href="' + esc_(r[4]) + '">source</a></li>'; });
    html += '</ul>';
    if (open.length > 15) html += '<p>...and ' + (open.length - 15) + ' more in the Actions tab.</p>';
  }
  html += '</div>';
  MailApp.sendEmail({
    to: Session.getEffectiveUser().getEmail(),
    subject: 'Saved reels: ' + rows.length + ' new this week, ' + open.length + ' to do',
    htmlBody: html,
  });
}

// ---------------------------------------------------------------- helpers

function json_(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}
// Text starting with = + - @ would be read as a formula; the leading quote keeps it as text.
function cell_(s) { s = String(s == null ? '' : s); return /^[=+\-@]/.test(s) ? "'" + s : s; }
function date_(ms) { return ms ? new Date(ms) : ''; }
function bullets_(a) { return Array.isArray(a) && a.length ? a.map(function (x) { return '\u2022 ' + x; }).join('\n') : ''; }
function clip_(s) { s = String(s || ''); return s.length > 45000 ? s.slice(0, 45000) + '\u2026' : s; }
function esc_(s) {
  return String(s == null ? '' : s).replace(/[&<>"]/g, function (ch) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[ch]; });
}
