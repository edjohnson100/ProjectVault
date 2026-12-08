// ==========================================================================
// Palette front-end. Python-owned state only -- no localStorage anywhere in
// this file. All durable state (form values, active config, theme choice,
// imported themes) is pushed from Python via 'set_state'/'theme_imported'
// messages and round-tripped back to Python on every user edit. See
// CLAUDE.md for the full bridge contract.
// ==========================================================================

const state = {
  forms: {},          // tab -> form dict
  configs: {},         // tab -> {configs: [names], activeConfig: name|null}
  importedThemes: {},  // themeId -> varsDict
};

const validateDebounceTimers = {};

// --------------------------------------------------------------------------
// Bridge: HTML -> Python. window.adsk is not guaranteed to exist the instant
// this script runs (the Fusion webview bridge attaches asynchronously) -- a
// single unconditional send can silently no-op forever if fired too early.
// This exact bug has shipped in this fleet before; always retry.
// --------------------------------------------------------------------------
// Browser view: the same page served by the add-in's local web server (lib/webview.py). There is no
// adsk bridge there, so messages go to /api and the replies are fed to the same handler.
const IN_BROWSER = location.protocol === 'http:' || location.protocol === 'https:';

function sendToFusion(action, data) {
  const payload = JSON.stringify(Object.assign({ action: action }, data || {}));
  if (IN_BROWSER) {
    fetch('/api', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: payload })
      .then(r => { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(res => (res.messages || []).forEach(m => window.fusionJavaScriptHandler.handle(m[0], m[1])))
      .catch(() => showNotification({ type: 'error', message: 'Lost the connection to Fusion. Is it still running? Click "Open in browser" in ProjectVault again.' }));
    return;
  }
  if (window.adsk && window.adsk.fusionSendData) {
    window.adsk.fusionSendData('message', payload);
  } else {
    setTimeout(() => sendToFusion(action, data), 100);
  }
}

function requestInitData(attempt = 0) {
  if (IN_BROWSER) {
    document.body.classList.add('browser-view');
    sendToFusion('get_defaults', {});
    return;
  }
  if (window.adsk && window.adsk.fusionSendData) {
    sendToFusion('get_defaults', {});
  } else if (attempt < 100) {
    setTimeout(() => requestInitData(attempt + 1), 100);
  }
}

// --------------------------------------------------------------------------
// Bridge: Python -> HTML
// --------------------------------------------------------------------------
window.fusionJavaScriptHandler = {
  handle: function (action, dataStr) {
    try {
      const data = typeof dataStr === 'string' ? JSON.parse(dataStr) : dataStr;
      switch (action) {
        case 'set_state': onSetState(data); break;
        case 'config_list': onConfigList(data); break;
        case 'validation_result': onValidationResult(data); break;
        case 'project_list': onProjectList(data); break;
        case 'orphan_result': onOrphanResult(data); break;
        case 'folder_list': onFolderList(data); break;
        case 'backup_status': onBackupStatus(data); break;
        case 'backup_result': onBackupResult(data); break;
        case 'catalog_state': onCatalogState(data); break;
        case 'index_status': onIndexStatus(data); break;
        case 'search_results': onSearchResults(data); break;
        case 'notification': showNotification(data); break;
        case 'theme_imported': onThemeImported(data); break;
        case 'init_data': onInitData(data); break;
      }
    } catch (e) {
      console.error(e);
    }
    return 'OK';
  },
};

function onInitData(data) {
  const versionTag = document.getElementById('versionTag');
  const footerVersion = document.getElementById('footerVersion');
  const version = data.version ? `v${data.version}` : '';
  if (versionTag) versionTag.textContent = version;
  if (footerVersion) footerVersion.textContent = version;
}

function onSetState(data) {
  const tab = data.tab;
  if (tab === 'theme') {
    if (data.importedThemes) mergeImportedThemes(data.importedThemes);
    state.forms.theme = data.form;
    writeFormToDom('theme', data.form);
    const fontSel = document.getElementById('theme.fontFamily');
    if (fontSel && fontSel.selectedIndex === -1) fontSel.selectedIndex = 0;
    applyTheme(data.form.name);
    applyFontOverrides(data.form.fontFamily, data.form.fontSize);
    return;
  }
  state.forms[tab] = data.form;
  writeFormToDom(tab, data.form);
  renderConfigStatus(tab);
  if (tab === 'backup') {
    applyCachedFolders();
    updateDestPreview();
    applyBackupMode();
    applyBackupScope();
  }
}

// "Index and scan only" exports nothing, so the export sections are switched off (not just ignored).
function applyBackupMode() {
  const scan = document.getElementById('backup.mode')?.value === 'scan';
  document.querySelectorAll('#tab-backup .export-only').forEach(el => {
    el.classList.toggle('mode-disabled', scan);
    if (scan) el.setAttribute('inert', ''); else el.removeAttribute('inert');
  });
  const btn = document.getElementById('backup-start');
  if (btn) btn.textContent = scan ? 'Start Index & Scan' : 'Start Backup';
  const hint = document.getElementById('backup-mode-hint');
  if (hint) hint.textContent = scan
    ? 'Refreshes the Search index and reads each design\'s changelog attributes. Nothing is exported and no destination is needed. Designs already scanned since their last change are not reopened.'
    : 'Exports the selected formats, and also refreshes the Search index and changelog stats.';
}
document.getElementById('backup.mode')?.addEventListener('change', () => {
  applyBackupMode();
  requestValidation('backup');
});
applyBackupMode();

// --------------------------------------------------------------------------
// Project / folder pickers (dropdowns filled from the cloud) and the
// destination preview
// --------------------------------------------------------------------------
state.projects = [];
state.foldersCache = {};     // project name -> [folder paths]
state.foldersPending = null; // project name with a folder request in flight

function ensureOption(select, value) {
  if (!value) return;
  if (![...select.options].some(o => o.value === value)) {
    const opt = document.createElement('option');
    opt.value = value;
    opt.textContent = value;
    select.appendChild(opt);
  }
}

function setSelectOptions(select, values, blankLabel, selected) {
  const keep = selected !== undefined ? selected : select.value;
  select.innerHTML = '';
  const blank = document.createElement('option');
  blank.value = '';
  blank.textContent = blankLabel;
  select.appendChild(blank);
  values.forEach(v => {
    const opt = document.createElement('option');
    opt.value = v;
    opt.textContent = v;
    select.appendChild(opt);
  });
  ensureOption(select, keep);
  select.value = keep || '';
}

// The project and folder lists are read from the cloud ONLY when the user clicks
// the matching "Load list" button: on a large hub or project the read can hang
// Fusion for a while, so it must never happen automatically.
const PROJECT_HINT_DEFAULT = 'Shows the current Data Panel project. Click "Load list" to choose a different one.';
const FOLDER_HINT_DEFAULT = '"(Entire project)" backs up everything from the root. Click "Load list" to pick a single folder.';

function setLoading(buttonId, hintId, loading, message) {
  const btn = document.getElementById(buttonId);
  const hint = document.getElementById(hintId);
  if (btn) btn.disabled = loading;
  if (hint && message) hint.textContent = message;
}

function loadProjects() {
  const msg = 'Loading projects... Fusion may pause until this finishes.';
  setLoading('backup-load-projects', 'backup-project-hint', true, msg);
  setLoading('index-load-projects', 'index-project-hint', true, msg);
  setLoading('batch-load-projects', 'backup-batch-hint', true, msg);
  sendToFusion('list_projects', {});
}

function onOrphanResult(data) {
  const text = document.getElementById('orphan-text');
  const move = document.getElementById('orphan-move');
  if (text) text.textContent = data.text || '';
  if (move) move.disabled = !(data.ok && data.count > 0);
}

function onProjectList(data) {
  state.projects = data.projects || [];
  ['backup.project', 'index-project'].forEach(id => {
    const select = document.getElementById(id);
    if (select) setSelectOptions(select, state.projects, '(Select a project)');
  });
  const msg = `${state.projects.length} project(s) loaded.`;
  setLoading('backup-load-projects', 'backup-project-hint', false, msg);
  setLoading('index-load-projects', 'index-project-hint', false, msg);
  setLoading('batch-load-projects', 'backup-batch-hint', false, msg);
  renderBatchList();
}

// Several-projects scope: the ticked names live here (not in the profile) and go to Python at Start.
state.batchSelected = new Set();

function renderBatchList() {
  const box = document.getElementById('backup-batch-list');
  if (!box) return;
  const filter = (document.getElementById('batch-filter')?.value || '').toLowerCase();
  box.innerHTML = '';
  state.projects.filter(n => n.toLowerCase().includes(filter)).forEach(name => {
    const row = document.createElement('label');
    row.className = 'check-row';
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.checked = state.batchSelected.has(name);
    cb.addEventListener('change', () => {
      if (cb.checked) state.batchSelected.add(name); else state.batchSelected.delete(name);
      updateBatchCount();
    });
    row.append(cb, document.createTextNode(name));
    box.appendChild(row);
  });
  updateBatchCount();
}

function updateBatchCount() {
  const hint = document.getElementById('backup-batch-hint');
  if (hint && state.projects.length) {
    hint.textContent = `${state.batchSelected.size} of ${state.projects.length} project(s) ticked. They run one after another; each saves its own index, stats and log when it finishes.`;
  }
}

function setBatchShown(checked) {
  const filter = (document.getElementById('batch-filter')?.value || '').toLowerCase();
  state.projects.filter(n => n.toLowerCase().includes(filter)).forEach(n => {
    if (checked) state.batchSelected.add(n); else state.batchSelected.delete(n);
  });
  renderBatchList();
}
document.getElementById('batch-select-all')?.addEventListener('click', () => setBatchShown(true));
document.getElementById('batch-select-none')?.addEventListener('click', () => setBatchShown(false));
document.getElementById('batch-filter')?.addEventListener('input', renderBatchList);

function applyBackupScope() {
  const batch = document.getElementById('backup.scope')?.value === 'selected';
  document.getElementById('backup-batch-scope')?.classList.toggle('hidden', !batch);
  document.getElementById('backup-single-scope')?.classList.toggle('hidden', batch);
  updateDestPreview();
}
document.getElementById('backup.scope')?.addEventListener('change', () => {
  applyBackupScope();
  requestValidation('backup');
});

// --------------------------------------------------------------------------
// Search tab: the catalog is stored and searched in Python (local file, no cloud
// reads); the page only sends the filters and draws the capped result list.
// --------------------------------------------------------------------------
let searchSeq = 0;
let searchTimer = null;

// The backup location whose !ProjectVault_Data folder Search and the index are using
function renderDataLocation(data) {
  const text = document.getElementById('data-location-text');
  const recent = document.getElementById('data-recent');
  if (!data) return;
  if (text) {
    if (!data.chosen) {
      text.textContent = 'No backup location chosen yet. Choose one (or start a backup) to keep the index and history with that backup.';
    } else if (!data.available) {
      text.textContent = `Backup location not available: ${data.destination}. Reconnect the drive or choose another location.`;
    } else {
      text.textContent = data.destination;
    }
  }
  if (recent) {
    recent.innerHTML = '';
    const places = (data.recents || []).slice();
    if (data.destination && !places.includes(data.destination)) places.unshift(data.destination);
    if (!places.length) places.push('');
    places.forEach(p => {
      const opt = document.createElement('option');
      opt.value = p;
      opt.textContent = p || '(none yet)';
      recent.appendChild(opt);
    });
    recent.value = data.destination || '';
  }
}

document.getElementById('data-recent')?.addEventListener('change', (e) => {
  if (e.target.value) sendToFusion('set_data_location', { path: e.target.value });
});

function onCatalogState(data) {
  renderDataLocation(data.data);
  state.catalog = data.projects || [];
  const indexSel = document.getElementById('index-project');
  if (indexSel && !indexSel.value && data.activeProject) {
    ensureOption(indexSel, data.activeProject);
    indexSel.value = data.activeProject;
  }
  const filter = document.getElementById('search-project');
  if (filter) {
    const keep = filter.value;
    filter.innerHTML = '';
    const all = document.createElement('option');
    all.value = '';
    all.textContent = 'All indexed projects';
    filter.appendChild(all);
    state.catalog.forEach(p => {
      const opt = document.createElement('option');
      opt.value = p.id;
      opt.textContent = p.name;
      filter.appendChild(opt);
    });
    filter.value = state.catalog.some(p => p.id === keep) ? keep : '';
  }
  renderIndexList();
  runSearch();
}

function renderIndexList() {
  const box = document.getElementById('index-list');
  if (!box) return;
  box.innerHTML = '';
  if (!state.catalog.length) {
    const hint = document.createElement('span');
    hint.className = 'field-hint';
    hint.textContent = 'Nothing indexed yet.';
    box.appendChild(hint);
    return;
  }
  state.catalog.forEach(p => {
    const row = document.createElement('div');
    row.className = 'index-row';
    const text = document.createElement('div');
    const when = p.indexedAt ? new Date(p.indexedAt * 1000).toLocaleDateString() : '';
    const title = document.createElement('b');
    title.textContent = p.name;
    const meta = document.createElement('span');
    meta.className = 'field-hint';
    meta.textContent = `${p.count} files, indexed ${when}`;
    text.append(title, meta);
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.textContent = 'Remove';
    remove.title = 'Remove this project from the local catalog (nothing in the cloud changes)';
    remove.addEventListener('click', () => {
      showConfirmModal('Remove from catalog', `Remove "${p.name}" from the local catalog? Nothing in the cloud changes; you can index it again.`)
        .then(ok => { if (ok) sendToFusion('remove_indexed', { id: p.id }); });
    });
    row.append(text, remove);
    box.appendChild(row);
  });
}

function onIndexStatus(data) {
  const running = !!data.running;
  const start = document.getElementById('index-start');
  const stop = document.getElementById('index-stop');
  const block = document.getElementById('index-progress');
  const text = document.getElementById('index-progress-text');
  if (start) start.disabled = running;
  if (stop) { stop.disabled = !running; stop.textContent = 'Stop'; }
  if (block) block.classList.toggle('hidden', !running);
  if (running && text) text.textContent = `${data.message || ''} (${data.count || 0} files found)`;
}

function runSearch() {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    searchSeq += 1;
    sendToFusion('search', {
      seq: searchSeq,
      query: document.getElementById('search-query')?.value || '',
      project: document.getElementById('search-project')?.value || '',
      kind: document.getElementById('search-kind')?.value || '',
      days: parseInt(document.getElementById('search-days')?.value || '0', 10),
      sort: document.getElementById('search-sort')?.value || 'name',
      changelog: document.getElementById('search-changelog')?.value || '',
      backup: document.getElementById('search-backup')?.value || '',
      f3z: document.getElementById('search-f3z')?.value || '',
    });
  }, 180);
}

const KIND_LABELS = { design: 'Design', assembly: 'Linked assembly', drawing: 'Drawing', other: 'File' };

function onSearchResults(data) {
  if (data.seq !== searchSeq) return; // a newer search is already in flight
  const box = document.getElementById('search-results');
  const count = document.getElementById('search-count');
  if (!box || !count) return;
  const badgeEl = document.getElementById('search-count-badge');
  box.innerHTML = '';
  if (badgeEl) badgeEl.textContent = '';
  if (!state.catalog || !state.catalog.length) {
    count.textContent = 'Back up or index a project to start searching.';
    return;
  }
  if (badgeEl) badgeEl.textContent = String(data.total || 0);
  const shown = (data.results || []).length;
  count.textContent = data.total === 0 ? 'No matches.'
    : (data.total > shown ? `Showing the first ${shown} of ${data.total} matches. Type more to narrow it down.`
                          : `${data.total} match${data.total === 1 ? '' : 'es'}.`);
  (data.results || []).forEach(r => {
    const card = document.createElement('div');
    card.className = 'result-row';
    const main = document.createElement('div');
    main.className = 'result-main';
    const name = document.createElement('div');
    name.className = 'result-name';
    name.textContent = r.name + ' ';
    const badge = document.createElement('span');
    badge.className = 'badge kind-' + (r.kind || 'other');
    badge.textContent = KIND_LABELS[r.kind] || 'File';
    name.appendChild(badge);
    const path = document.createElement('div');
    path.className = 'field-hint';
    path.textContent = [r.project, r.folder].filter(Boolean).join(' / ');
    const meta = document.createElement('div');
    meta.className = 'field-hint';
    meta.textContent = [r.modified && `Modified ${r.modified}`, r.version && `v${r.version}`].filter(Boolean).join('  ');
    main.append(name, path, meta);
    const bk = r.backup;
    const bkLine = document.createElement('div');
    bkLine.className = 'field-hint';
    if (bk) {
      bkLine.textContent = `Last backup: ${bk.when} · ${(bk.formats || []).join(', ')}${bk.version ? ` (v${bk.version})` : ''}`
        + (bk.newer ? ' · cloud has a newer version' : '');
    } else if (r.kind === 'design' || r.kind === 'assembly') {
      bkLine.textContent = 'Not backed up yet';
    }
    if (bkLine.textContent) main.appendChild(bkLine);
    const fz = r.f3z;
    if (fz) {
      const fzLine = document.createElement('div');
      fzLine.className = 'f3z-note ' + (fz.state === 'done' ? 'done' : 'todo');
      const say = (text) => fzLine.appendChild(document.createTextNode(text));
      const sayName = () => { const b = document.createElement('strong'); b.textContent = fz.name; fzLine.appendChild(b); };
      if (fz.state === 'done') {
        say(`Self-contained F3Z saved ${fz.when} ✓`);
      } else {
        say(fz.state === 'stale' ? `F3Z out of date (saved ${fz.when}; the cloud design changed since). `
          : fz.state === 'invalid' ? 'The saved F3Z is not readable. '
          : 'Needs a self-contained F3Z (the backup only has links). ');
        if (fz.name) { say('Open in Fusion, export F3Z and save it as '); sayName(); say(' in the Show Backup folder.'); }
        else say('Back it up first, then export F3Z into its backup folder.');
      }
      main.appendChild(fzLine);
    }
    const st = r.stats;
    if (st) {
      const log = document.createElement('div');
      log.className = 'field-hint';
      const total = (st.entries || 0) + (st.archived || 0);
      log.textContent = total || st.milestones
        ? `Changelog: ${st.entries || 0} active entr${st.entries === 1 ? 'y' : 'ies'}, ${st.milestones || 0} milestone${st.milestones === 1 ? '' : 's'} (${st.archived || 0} archived) · ${st.attrs || 0} attributes`
        : `No changelog · ${st.attrs || 0} attributes`;
      main.appendChild(log);
      if (st.last && st.last.note) {
        const last = document.createElement('div');
        last.className = 'field-hint';
        last.textContent = `Latest: ${[st.last.when, st.last.user].filter(Boolean).join(' ')} – ${st.last.note}`;
        main.appendChild(last);
      }
    }
    const open = document.createElement('button');
    open.type = 'button';
    open.className = 'primary';
    open.textContent = 'Open in Fusion';
    open.title = 'Open this file in Fusion';
    open.addEventListener('click', () => sendToFusion('open_file', { id: r.id }));
    const show = document.createElement('button');
    show.type = 'button';
    show.className = 'secondary';
    show.textContent = 'Show Backup';
    show.disabled = !r.backup;
    show.title = r.backup ? 'Show the backed-up file in your file manager' : 'Not backed up yet';
    show.addEventListener('click', () => sendToFusion('show_backup', { id: r.id }));
    const actions = document.createElement('div');
    actions.className = 'result-actions';
    actions.append(open, show);
    card.append(main, actions);
    box.appendChild(card);
  });
}

['search-query', 'search-project', 'search-kind', 'search-days', 'search-sort', 'search-changelog', 'search-backup', 'search-f3z'].forEach(id => {
  const el = document.getElementById(id);
  if (el) el.addEventListener(el.tagName === 'INPUT' ? 'input' : 'change', runSearch);
});

// Use a folder list that was already loaded this session (no cloud read).
function applyCachedFolders() {
  const projectSel = document.getElementById('backup.project');
  const folderSel = document.getElementById('backup.folder');
  if (!projectSel || !folderSel) return;
  const cached = state.foldersCache[projectSel.value];
  if (cached) setSelectOptions(folderSel, cached, '(Entire project)');
}

function loadFolders() {
  const project = document.getElementById('backup.project')?.value;
  if (!project) {
    showNotification({ type: 'error', message: 'Choose a project first' });
    return;
  }
  state.foldersPending = project;
  setLoading('backup-load-folders', 'backup-folder-hint', true,
    'Loading folders... Fusion may pause until this finishes.');
  sendToFusion('list_folders', { project: project });
}

function onFolderList(data) {
  if (state.foldersPending === data.project) state.foldersPending = null;
  if (data.error) {
    setLoading('backup-load-folders', 'backup-folder-hint', false, data.error);
    return;
  }
  state.foldersCache[data.project] = data.folders || [];
  const projectSel = document.getElementById('backup.project');
  const folderSel = document.getElementById('backup.folder');
  if (projectSel && folderSel && projectSel.value === data.project) {
    setSelectOptions(folderSel, state.foldersCache[data.project], '(Entire project)');
  }
  setLoading('backup-load-folders', 'backup-folder-hint', false,
    `${state.foldersCache[data.project].length} folder(s), ${data.designCount || 0} design(s) loaded.`);
  updateDestPreview();
}

function updateDestPreview() {
  const el = document.getElementById('backup-dest-preview');
  if (!el) return;
  const dest = (document.getElementById('backup.destination')?.value || '').trim();
  const project = document.getElementById('backup.project')?.value || '';
  const folder = document.getElementById('backup.folder')?.value || '';
  if (!dest || !project || document.getElementById('backup.scope')?.value === 'selected') {
    el.textContent = '';
    return;
  }
  const clean = s => s.replace(/[\\\/:*?"<>|]/g, '').trim();
  const parts = [clean(project)].concat(folder ? folder.split('/').map(clean) : []).filter(Boolean);
  const sep = dest.includes('\\') ? '\\' : '/';
  el.textContent = 'Backup will be saved to: ' + dest.replace(/[\\\/]+$/, '') + sep + parts.join(sep);
}

function onConfigList(data) {
  state.configs[data.tab] = { configs: data.configs, activeConfig: data.activeConfig };
  renderConfigStatus(data.tab);
}

function onValidationResult(data) {
  document.querySelectorAll(`#tab-${data.tab} .field-error`).forEach(el => (el.textContent = ''));
  Object.entries(data.fieldErrors || {}).forEach(([field, message]) => {
    const el = document.querySelector(`#tab-${data.tab} [data-error-for="${field}"]`);
    if (el) el.textContent = message;
  });
}

// --------------------------------------------------------------------------
// Backup progress / result
// --------------------------------------------------------------------------
function onBackupStatus(data) {
  const block = document.getElementById('backup-progress');
  const bar = document.getElementById('backup-progress-bar');
  const text = document.getElementById('backup-progress-text');
  const startBtn = document.getElementById('backup-start');
  const running = !!data.running;
  if (startBtn) startBtn.disabled = running;
  if (block) block.classList.toggle('hidden', !running);
  const stopBtn = document.getElementById('backup-stop');
  if (!running) {
    if (stopBtn) { stopBtn.disabled = false; stopBtn.textContent = 'Stop after next export'; }
    return;
  }
  const st = data.stats || {};
  [['exported', 'exported'], ['skipped', 'skipped'], ['failed', 'failed'], ['nobodies', 'noBodies']]
    .forEach(([id, key]) => {
      const el = document.getElementById('stat-' + id);
      if (el) el.textContent = st[key] || 0;
    });
  if (bar) {
    if (data.total) {
      bar.max = data.total;
      bar.value = data.done || 0;
    } else {
      bar.removeAttribute('value'); // indeterminate while the file count is unknown
    }
  }
  if (text) {
    const counts = data.total ? ` (${data.done} of ${data.total})` : '';
    text.textContent = `${data.message || ''}${counts}`;
  }
  // Stop was already clicked before the palette was recreated (Python replays it)
  if (stopBtn && data.stopping) { stopBtn.disabled = true; stopBtn.textContent = 'Stopping... (after the next file that exports)'; }
}

function onBackupResult(data) {
  const section = document.getElementById('backup-result-section');
  const text = document.getElementById('backup-result-text');
  if (text) text.textContent = data.text || '';
  ['open-log', 'open-log-folder'].forEach(id => {
    const b = document.getElementById(id);
    if (b) b.disabled = !data.hasLog;
  });
  if (section) {
    section.hidden = false;
    section.open = true;
  }
}

// --------------------------------------------------------------------------
// Generic form <-> DOM helpers. Every field uses id="{tab}.{fieldName}".
// --------------------------------------------------------------------------
function writeFormToDom(tab, form) {
  Object.entries(form || {}).forEach(([field, value]) => {
    const el = document.getElementById(`${tab}.${field}`);
    if (!el) return;
    if (el.type === 'checkbox') el.checked = !!value;
    else {
      // Dropdowns filled from the cloud: make sure a saved value is selectable
      // even before (or without) the cloud list arriving.
      if (el.tagName === 'SELECT' && el.hasAttribute('data-dynamic-options')) ensureOption(el, value);
      el.value = value;
    }
  });
}

function readFormFromDom(tab) {
  const form = {};
  document.querySelectorAll(`[id^="${tab}."]`).forEach(el => {
    const field = el.id.slice(tab.length + 1);
    if (el.type === 'checkbox') form[field] = el.checked;
    else if (el.type === 'number') form[field] = el.value === '' ? null : parseFloat(el.value);
    else form[field] = el.value;
  });
  return form;
}

function requestValidation(tab) {
  clearTimeout(validateDebounceTimers[tab]);
  validateDebounceTimers[tab] = setTimeout(() => {
    sendToFusion('validate', { tab: tab, form: readFormFromDom(tab) });
  }, 200);
}

// --------------------------------------------------------------------------
// Tabs
// --------------------------------------------------------------------------
function switchTab(tabId) {
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab-button').forEach(b => b.classList.remove('active'));
  document.getElementById(`tab-${tabId}`).classList.add('active');
  document.querySelector(`.tab-button[data-tab="${tabId}"]`).classList.add('active');
  // The pinned Start Backup block belongs to the Backup tab only.
  const pinnedBackup = document.getElementById('pinned-backup');
  if (pinnedBackup) pinnedBackup.classList.toggle('hidden', tabId !== 'backup');
}

// Keep the page's bottom padding equal to the pinned bar's height so nothing hides behind it.
function trackPinnedBarHeight() {
  [['pinned-bar', '--pinned-bar-height'], ['top-bar', '--top-bar-height']].forEach(([id, prop]) => {
    const bar = document.getElementById(id);
    if (!bar) return;
    const update = () => document.documentElement.style.setProperty(prop, `${bar.offsetHeight}px`);
    update();
    if (window.ResizeObserver) new ResizeObserver(update).observe(bar);
    else window.addEventListener('resize', update);
  });
}

// --------------------------------------------------------------------------
// Notifications (top bar + a per-tab bar if present)
// --------------------------------------------------------------------------
function showNotification(data) {
  const targets = [document.getElementById('notification')];
  const active = document.querySelector('.tab-panel.active');
  if (active) {
    const local = document.getElementById(`${active.id.replace('tab-', '')}-notification`);
    if (local) targets.push(local);
  }
  targets.forEach(el => {
    if (!el) return;
    el.textContent = data.message;
    el.className = `notification ${data.type || 'info'}`;
    clearTimeout(el._hideTimer);
    el._hideTimer = setTimeout(() => el.classList.add('hidden'), 4000);
  });
}

// --------------------------------------------------------------------------
// Config manager (Load/Delete/Save As/Update Current/Factory Reset)
// --------------------------------------------------------------------------
function renderConfigStatus(tab) {
  const el = document.getElementById(`${tab}-config-active`);
  const updateBtn = document.getElementById(`${tab}-config-update`);
  const info = state.configs[tab];
  const active = info ? info.activeConfig : null;
  if (el) el.innerHTML = `Active profile: <strong>${active || '(none, using defaults)'}</strong>`;
  if (updateBtn) updateBtn.disabled = !active;
}

async function handleConfigAction(action, tab) {
  const info = state.configs[tab] || { configs: [] };
  if (action === 'save_as') {
    const name = await showPromptModal('Save As', 'Profile name', '');
    if (name) sendToFusion('save_config_as', { tab: tab, form: readFormFromDom(tab), name: name });
  } else if (action === 'update_current') {
    sendToFusion('update_current_config', { tab: tab, form: readFormFromDom(tab) });
  } else if (action === 'load') {
    const name = await showPickerModal('Load Profile', info.configs);
    if (name) sendToFusion('load_config', { tab: tab, name: name });
  } else if (action === 'delete') {
    const name = await showPickerModal('Delete Profile', info.configs);
    if (name) {
      const ok = await showConfirmModal('Delete Profile', `Permanently delete "${name}"?`);
      if (ok) sendToFusion('delete_config', { tab: tab, name: name });
    }
  }
}

// --------------------------------------------------------------------------
// Backup / Browse / Factory Reset button dispatch
// --------------------------------------------------------------------------
document.addEventListener('click', (e) => {
  const configBtn = e.target.closest('button[data-config-action]');
  if (configBtn) {
    handleConfigAction(configBtn.dataset.configAction, configBtn.dataset.tab);
    return;
  }

  const actionBtn = e.target.closest('button[data-action]');
  if (!actionBtn) return;
  const action = actionBtn.dataset.action;
  const tab = actionBtn.dataset.tab;

  if (action === 'factory_reset') {
    showConfirmModal('Factory Reset', 'Reset this tab back to its built-in defaults?').then(ok => {
      if (ok) sendToFusion('factory_reset', { tab: tab });
    });
    return;
  }

  if (action === 'load_projects') {
    loadProjects();
    return;
  }
  if (action === 'load_folders') {
    loadFolders();
    return;
  }
  if (action === 'index_project') {
    const project = document.getElementById('index-project')?.value || '';
    if (!project) {
      showNotification({ type: 'error', message: 'Choose a project to index first' });
      return;
    }
    onIndexStatus({ running: true, message: 'Starting... reading the project', count: 0 });
    requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(() => sendToFusion('index_project', { project: project }), 60)));
    return;
  }
  if (action === 'stop_index') {
    const stopBtn = document.getElementById('index-stop');
    if (stopBtn) { stopBtn.disabled = true; stopBtn.textContent = 'Stopping...'; }
    sendToFusion('stop_index', {});
    return;
  }

  if (action === 'stop_backup') {
    const stopBtn = document.getElementById('backup-stop');
    if (stopBtn) { stopBtn.disabled = true; stopBtn.textContent = 'Stopping... (after the next file that exports)'; }
    sendToFusion('stop_backup', { tab: tab });
    return;
  }

  if (action === 'start_backup') {
    // Instant feedback: the Python side is busy counting files for several seconds before its first update.
    onBackupStatus({ running: true, message: 'Starting... reading the project to count files (can take 10+ seconds)', done: 0, total: 0 });
    const form = readFormFromDom(tab);
    if (form.scope === 'selected') form.projects = state.projects.filter(n => state.batchSelected.has(n));
    // Two animation frames + a short delay so the panel paints before Fusion's main thread gets busy.
    requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(() => sendToFusion(action, { tab: tab, form: form }), 60)));
    return;
  }

  if (action === 'find_orphans') {
    const text = document.getElementById('orphan-text');
    if (text) text.textContent = 'Looking...';
    sendToFusion('find_orphans', { tab: tab, form: readFormFromDom(tab) });
    return;
  }
  if (action === 'move_orphans') {
    const btn = document.getElementById('orphan-move');
    showConfirmModal('Move old files', 'Move the listed old files into the !Superseded folder? Nothing is deleted.').then(ok => {
      if (!ok) return;
      if (btn) btn.disabled = true;
      sendToFusion('move_orphans', {});
    });
    return;
  }

  if (action === 'open_search_browser') {
    sendToFusion('open_search_browser', {});
    return;
  }

  if (action === 'choose_data_location') {
    sendToFusion('choose_data_location', {});
    return;
  }

  if (action === 'open_output_folder') {
    sendToFusion('open_output_folder', { tab: tab, form: readFormFromDom(tab) });
    return;
  }

  if (action === 'open_log' || action === 'open_log_folder') {
    sendToFusion(action, { tab: tab });
    return;
  }

  if (action === 'browse_destination' || action === 'stop_backup' || action === 'use_active_project') {
    sendToFusion(action, { tab: tab, form: readFormFromDom(tab) });
  }
});

document.addEventListener('input', (e) => {
  const tab = e.target.id.includes('.') ? e.target.id.split('.')[0] : null;
  if (tab && tab !== 'theme' && DEFAULTS_TABS.has(tab)) requestValidation(tab);
  if (tab === 'backup') updateDestPreview();
});

// Picking a different project clears the folder choice. Its folders are only listed if they
// were already loaded this session; otherwise the user clicks "Load list" on the folder row.
document.getElementById('backup.project')?.addEventListener('change', () => {
  const folderSel = document.getElementById('backup.folder');
  if (folderSel) setSelectOptions(folderSel, [], '(Entire project)', '');
  applyCachedFolders();
  const hint = document.getElementById('backup-folder-hint');
  if (hint) hint.textContent = FOLDER_HINT_DEFAULT;
  updateDestPreview();
});

const DEFAULTS_TABS = new Set(['backup']);

// ==========================================================================
// Theme system (Theme Designer Pro v1.6.1 standard, fleet theme contract)
// ==========================================================================
// The 72 colour/style variables, in the standard's order (the 74 minus --font-family and
// --font-size-base, which are global add-in settings, not part of a theme).
const THEME_VAR_NAMES = [
  '--bg-body', '--text-main', '--text-sub', '--border-color',
  '--row-bg', '--row-border', '--row-hover',
  '--section-bg', '--section-border', '--section-header-bg', '--section-header-text', '--label-text',
  '--input-bg', '--input-border', '--input-border-focus', '--input-text', '--input-placeholder', '--field-hint',
  '--toggle-bg', '--toggle-knob', '--disabled-bg', '--disabled-text',
  '--header-hover', '--tab-bg', '--tab-active-bg', '--tab-text', '--tab-active-text',
  '--btn-primary', '--btn-primary-hover', '--btn-primary-text',
  '--btn-success', '--btn-success-hover', '--btn-success-text',
  '--btn-secondary', '--btn-secondary-hover', '--btn-secondary-text',
  '--btn-danger', '--btn-danger-hover', '--btn-danger-text',
  '--status-success-bg', '--status-success-text', '--status-error-bg', '--status-error-text',
  '--status-info-bg', '--status-info-text', '--status-warning-bg', '--status-warning-text',
  '--banner-warning-bg', '--banner-warning-text', '--banner-warning-border',
  '--link', '--link-hover',
  '--table-header-bg', '--table-header-text', '--table-stripe-bg', '--table-row-hover',
  '--code-bg', '--code-text', '--badge-bg', '--badge-text',
  '--tooltip-bg', '--tooltip-text',
  '--scrollbar-track', '--scrollbar-thumb', '--scrollbar-thumb-hover',
  '--progress-track', '--progress-fill',
  '--selection-bg', '--selection-text',
  '--focus-ring', '--text-danger', '--overlay-bg',
];

// One list drives the header dropdown, import/export and the "built-in" checks.
const BUILT_IN_THEMES = ['System', 'Default Light', 'Classic Dark', 'Ocean', 'Hacker', 'Gruvbox Light', 'Warm Sepia', 'Hot Pink'];
const BUILT_IN_SET = new Set(BUILT_IN_THEMES);
const DEFAULT_LIGHT = 'Default Light';
const SYSTEM_DARK = 'Classic Dark';
const FONT_SIZE_MIN = 10;
const FONT_SIZE_MAX = 20;

// The theme name that is actually rendered ("System" resolves to Default Light or Classic Dark).
function resolveThemeName(name) {
  if (name === 'System') {
    const dark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    return dark ? SYSTEM_DARK : DEFAULT_LIGHT;
  }
  return name;
}

function applyTheme(name) {
  const themeSelect = document.getElementById('theme.name');
  if (themeSelect && themeSelect.value !== name) themeSelect.value = name;

  const resolved = resolveThemeName(name);
  if (resolved === DEFAULT_LIGHT) document.documentElement.removeAttribute('data-theme');
  else document.documentElement.setAttribute('data-theme', resolved);
  updateThemeRemoveButtonState();
}

function clampFontSize(value) {
  const n = parseFloat(value);
  if (!isFinite(n)) return DEFAULT_THEME_FORM.fontSize;
  return Math.min(FONT_SIZE_MAX, Math.max(FONT_SIZE_MIN, Math.round(n)));
}

function applyFontOverrides(fontFamily, fontSize) {
  let styleTag = document.getElementById('font-overrides');
  if (!styleTag) {
    styleTag = document.createElement('style');
    styleTag.id = 'font-overrides';
    document.head.appendChild(styleTag);
  }
  const rules = [];
  if (fontFamily) rules.push(`--font-family: ${fontFamily};`);
  if (fontSize) rules.push(`--font-size-base: ${clampFontSize(fontSize)}px;`);
  styleTag.textContent = `:root { ${rules.join(' ')} }`;
}

// Imported themes are injected as :root[data-theme="id"] blocks, only for names in THEME_VAR_NAMES.
function injectCustomTheme() {
  let styleTag = document.getElementById('dynamic-theme-overrides');
  if (!styleTag) {
    styleTag = document.createElement('style');
    styleTag.id = 'dynamic-theme-overrides';
    document.head.appendChild(styleTag);
  }
  let out = '';
  Object.entries(state.importedThemes).forEach(([id, themeVars]) => {
    out += `:root[data-theme="${id}"] {\n`;
    THEME_VAR_NAMES.forEach(v => {
      if (themeVars[v]) out += `  ${v}: ${themeVars[v]};\n`;
    });
    out += `}\n`;
  });
  styleTag.textContent = out;
}

function mergeImportedThemes(importedThemes) {
  state.importedThemes = importedThemes || {};
  updateThemeDropdown();
  injectCustomTheme();
  updateThemeRemoveButtonState();
}

// Header dropdown: built-ins from the one list above, then imported themes. No hand-typed options in the HTML.
function updateThemeDropdown() {
  const select = document.getElementById('theme.name');
  if (!select) return;
  const current = select.value;
  select.innerHTML = '';
  const addOption = (value, label) => {
    const opt = document.createElement('option');
    opt.value = value;
    opt.textContent = label;
    select.appendChild(opt);
  };
  BUILT_IN_THEMES.forEach(name => addOption(name, name === 'System' ? 'System (Default)' : name));
  Object.keys(state.importedThemes).forEach(id => addOption(id, id));
  if ([...select.options].some(o => o.value === current)) select.value = current;
  else select.value = 'System';
}

function updateThemeRemoveButtonState() {
  const btn = document.getElementById('theme-remove');
  if (!btn) return;
  const select = document.getElementById('theme.name');
  const id = select ? select.value : null;
  const removable = !!id && !BUILT_IN_SET.has(id) && id in state.importedThemes;
  btn.disabled = !removable;
}

// Read every theme variable as currently rendered for a given theme name, then restore the
// attribute. Used to export built-in themes, which have no JS copy of their values.
function readThemeVars(themeName) {
  const root = document.documentElement;
  const previous = root.getAttribute('data-theme');
  if (themeName === DEFAULT_LIGHT) root.removeAttribute('data-theme');
  else root.setAttribute('data-theme', themeName);
  const cs = getComputedStyle(root);
  const vars = {};
  THEME_VAR_NAMES.forEach(v => {
    const value = cs.getPropertyValue(v).trim();
    if (value) vars[v] = value;
  });
  if (previous === null) root.removeAttribute('data-theme');
  else root.setAttribute('data-theme', previous);
  return vars;
}

function themeBlockCss(selector, vars) {
  let out = `${selector} {\n`;
  THEME_VAR_NAMES.forEach(v => {
    if (vars[v]) out += `  ${v}: ${vars[v]};\n`;
  });
  return out + `}\n\n`;
}

// The add-in's own (non-theme) rules, so an exported style.css is self-contained. Falls back
// to an empty string if the browser won't expose the stylesheet rules.
function collectBaseRules() {
  let out = '';
  try {
    Array.from(document.styleSheets).forEach(sheet => {
      if (!sheet.href || !sheet.href.includes('style.css')) return;
      Array.from(sheet.cssRules).forEach(rule => {
        const sel = rule.selectorText || '';
        if (sel.startsWith(':root')) return; // theme blocks are written separately
        out += rule.cssText + '\n';
      });
    });
  } catch (e) {
    return '';
  }
  return out;
}

function generateFullCSS() {
  let out = '/* Exported from ProjectVault. Default Light is :root; other themes are :root[data-theme] blocks. */\n\n';
  out += themeBlockCss(':root', readThemeVars(DEFAULT_LIGHT));
  BUILT_IN_THEMES.filter(n => n !== 'System' && n !== DEFAULT_LIGHT).forEach(name => {
    out += themeBlockCss(`:root[data-theme="${name}"]`, readThemeVars(name));
  });
  Object.entries(state.importedThemes).forEach(([id, vars]) => {
    out += themeBlockCss(`:root[data-theme="${id}"]`, vars);
  });
  const base = collectBaseRules();
  if (base) out += '/* Base rules */\nbody { border: 2px solid var(--btn-primary); }\n' + base;
  return out;
}

// Parses :root[data-theme="X"], [data-theme="X"] and [data-theme='X'] blocks. A bare :root block
// (Default Light) is ignored.
function parseStyleCSS(cssText) {
  const themeRegex = /(?::root)?\[data-theme=["']?([^"'\]]+)["']?\]\s*\{([^}]+)\}/g;
  const parsedThemes = {};
  let match;
  while ((match = themeRegex.exec(cssText)) !== null) {
    const id = match[1];
    const content = match[2];
    const vars = {};
    const varRegex = /(--[\w-]+)\s*:\s*([^;]+?)(?=\s*;|\s*$)/g;
    let vMatch;
    while ((vMatch = varRegex.exec(content)) !== null) {
      vars[vMatch[1].trim()] = vMatch[2].trim();
    }
    parsedThemes[id] = vars;
  }
  return parsedThemes;
}

const BUILT_IN_NAME_MESSAGE = 'That name is built in. Rename the theme and import again.';

function onThemeImported(data) {
  if (data.file_type === 'css') {
    const parsed = parseStyleCSS(data.content);
    let imported = 0;
    let skipped = 0;
    Object.entries(parsed).forEach(([id, vars]) => {
      if (BUILT_IN_SET.has(id)) { skipped += 1; return; }
      state.importedThemes[id] = vars;
      sendToFusion('save_imported_theme', { id: id, vars: vars });
      imported += 1;
    });
    updateThemeDropdown();
    injectCustomTheme();
    updateThemeRemoveButtonState();
    const message = `${imported} theme(s) imported` + (skipped ? `, ${skipped} skipped (built-in names)` : '');
    showNotification({ type: imported ? 'success' : 'info', message: message });
    return;
  }

  try {
    const themeData = JSON.parse(data.content);
    const id = (themeData.id || '').trim();
    if (!id) {
      showNotification({ type: 'error', message: 'This theme has no name' });
      return;
    }
    if (BUILT_IN_SET.has(id)) {
      showNotification({ type: 'error', message: BUILT_IN_NAME_MESSAGE });
      return;
    }
    if (!themeData.vars || typeof themeData.vars !== 'object') {
      showNotification({ type: 'error', message: 'Invalid theme.json file' });
      return;
    }
    state.importedThemes[id] = themeData.vars;
    sendToFusion('save_imported_theme', { id: id, vars: themeData.vars });
    updateThemeDropdown();
    injectCustomTheme();
    const select = document.getElementById('theme.name');
    if (select) select.value = id;
    applyTheme(id);

    // Fonts: top-level keys if present, else the theme's own --font-* variables ("16px" -> 16).
    let fontFamily = themeData.fontFamily || themeData.vars['--font-family'];
    let fontSize = themeData.fontSize || parseFloat(themeData.vars['--font-size-base']);
    const form = readFormFromDom('theme');
    form.name = id;
    if (fontFamily) form.fontFamily = fontFamily;
    if (fontSize) form.fontSize = clampFontSize(fontSize);
    writeFormToDom('theme', form);
    applyFontOverrides(form.fontFamily, form.fontSize);
    sendToFusion('update_theme', { form: form });
    showNotification({ type: 'success', message: `Theme "${id}" imported` });
  } catch (e) {
    showNotification({ type: 'error', message: 'Invalid theme.json file' });
  }
}

document.getElementById('theme.name')?.addEventListener('change', (e) => {
  applyTheme(e.target.value);
  sendToFusion('update_theme', { form: Object.assign(readFormFromDom('theme'), { name: e.target.value }) });
});

function onFontControlChanged() {
  const form = readFormFromDom('theme');
  form.fontSize = clampFontSize(form.fontSize);
  writeFormToDom('theme', form);
  applyFontOverrides(form.fontFamily, form.fontSize);
  sendToFusion('update_theme', { form: form });
}
document.getElementById('theme.fontFamily')?.addEventListener('change', onFontControlChanged);
document.getElementById('theme.fontSize')?.addEventListener('change', onFontControlChanged);

document.getElementById('theme-import-json')?.addEventListener('click', () => sendToFusion('import_theme', { file_type: 'json' }));
document.getElementById('theme-export-json')?.addEventListener('click', () => {
  const select = document.getElementById('theme.name');
  const selected = select ? select.value : 'System';
  // System exports the theme it currently resolves to, named after that theme.
  const id = resolveThemeName(selected);
  const vars = BUILT_IN_SET.has(selected) ? readThemeVars(id) : (state.importedThemes[selected] || readThemeVars(DEFAULT_LIGHT));
  const form = readFormFromDom('theme');
  sendToFusion('export_theme', {
    file_type: 'json', id: id, vars: vars,
    fontFamily: form.fontFamily, fontSize: clampFontSize(form.fontSize), default_name: `${id}.theme.json`,
  });
});
document.getElementById('theme-import-css')?.addEventListener('click', () => sendToFusion('import_theme', { file_type: 'css' }));
document.getElementById('theme-export-css')?.addEventListener('click', () => {
  sendToFusion('export_theme', { file_type: 'css', content: generateFullCSS(), default_name: 'style.css' });
});
document.getElementById('theme-remove')?.addEventListener('click', async () => {
  const select = document.getElementById('theme.name');
  const id = select ? select.value : null;
  if (!id || BUILT_IN_SET.has(id) || !(id in state.importedThemes)) return;
  const ok = await showConfirmModal('Remove Theme', `Permanently remove the "${id}" theme? Re-import its .theme.json to bring it back.`);
  if (!ok) return;
  delete state.importedThemes[id];
  sendToFusion('remove_imported_theme', { id: id });
  updateThemeDropdown();
  injectCustomTheme();
  select.value = 'System';
  applyTheme('System');
  sendToFusion('update_theme', { form: Object.assign(readFormFromDom('theme'), { name: 'System' }) });
});
document.getElementById('theme-factory-reset')?.addEventListener('click', async () => {
  const ok = await showConfirmModal('Factory Reset Themes', 'Permanently delete all imported themes and reset the theme and fonts?');
  if (!ok) return;
  state.importedThemes = {};
  sendToFusion('reset_imported_themes', {});
  updateThemeDropdown();
  injectCustomTheme();
  const styleTag = document.getElementById('font-overrides');
  if (styleTag) styleTag.remove();
  applyTheme('System');
  writeFormToDom('theme', DEFAULT_THEME_FORM);
  sendToFusion('update_theme', { form: Object.assign({}, DEFAULT_THEME_FORM) });
  showNotification({ type: 'success', message: 'Themes reset' });
});

const DEFAULT_THEME_FORM = {
  name: 'System',
  fontFamily: '-apple-system, "Segoe UI", Helvetica, Arial, sans-serif',
  fontSize: 12,
};

// ==========================================================================
// Modal (Promise-based confirm/prompt/picker; no native confirm()/prompt())
// ==========================================================================
let _modalResolve = null;
let _modalTriggerEl = null;

function _openModal(title, bodyHtml, { showCancel = true, focusSelector = null } = {}) {
  if (_modalResolve) {
    console.error('_openModal called while a modal is already open');
    return Promise.resolve(null);
  }
  _modalTriggerEl = document.activeElement;
  document.getElementById('modal-title').textContent = title;
  document.getElementById('modal-body').innerHTML = bodyHtml;
  document.getElementById('modal-btn-cancel').classList.toggle('hidden', !showCancel);
  document.getElementById('modal-overlay').classList.remove('hidden');
  const modal = document.querySelector('.modal');
  modal.focus();
  const focusEl = focusSelector && document.querySelector(focusSelector);
  if (focusEl) focusEl.focus();
  return new Promise(resolve => { _modalResolve = resolve; });
}

function _closeModal(result) {
  document.getElementById('modal-overlay').classList.add('hidden');
  if (_modalResolve) {
    const resolve = _modalResolve;
    _modalResolve = null;
    resolve(result);
  }
  if (_modalTriggerEl) {
    _modalTriggerEl.focus();
    _modalTriggerEl = null;
  }
}

function showConfirmModal(title, message) {
  return _openModal(title, `<p>${message}</p>`);
}

function showPromptModal(title, label, defaultValue = '') {
  const html = `<label>${label}<input type="text" id="modal-input" value="${defaultValue}"></label>`;
  return _openModal(title, html, { focusSelector: '#modal-input' }).then(ok => {
    if (!ok) return null;
    const input = document.getElementById('modal-input');
    return input ? input.value : null;
  });
}

function showPickerModal(title, options) {
  if (!options || options.length === 0) {
    return _openModal(title, '<p>No saved profiles yet.</p>', { showCancel: false }).then(() => null);
  }
  const opts = options.map(o => `<option value="${o}">${o}</option>`).join('');
  const html = `<label>Profile<select id="modal-select">${opts}</select></label>`;
  return _openModal(title, html, { focusSelector: '#modal-select' }).then(ok => {
    if (!ok) return null;
    const select = document.getElementById('modal-select');
    return select ? select.value : null;
  });
}

document.getElementById('modal-btn-confirm')?.addEventListener('click', () => _closeModal(true));
document.getElementById('modal-btn-cancel')?.addEventListener('click', () => _closeModal(false));
document.getElementById('modal-overlay')?.addEventListener('click', (e) => {
  if (e.target.id === 'modal-overlay') _closeModal(false);
});
document.addEventListener('keydown', (e) => {
  if (!_modalResolve) return;
  if (e.key === 'Escape') { e.preventDefault(); _closeModal(false); }
  else if (e.key === 'Enter' && e.target.tagName !== 'SELECT') { e.preventDefault(); _closeModal(true); }
  else if (e.key === 'Tab') {
    const focusables = document.querySelectorAll('.modal button, .modal input, .modal select');
    if (focusables.length === 0) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }
});

// ==========================================================================
// Startup
// ==========================================================================
document.querySelectorAll('.tab-button').forEach(btn => {
  btn.addEventListener('click', () => switchTab(btn.dataset.tab));
});

if (window.matchMedia) {
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
    const select = document.getElementById('theme.name');
    if (select && select.value === 'System') applyTheme('System');
  });
}

updateThemeDropdown();
trackPinnedBarHeight();
requestInitData();
