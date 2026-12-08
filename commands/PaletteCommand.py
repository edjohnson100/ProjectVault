"""
Palette lifecycle, Python<->HTML bridge, config manager (backup profiles), and
theme persistence for the add-in's single palette command.

See CLAUDE.md for the conventions this file follows (config manager, theme
system, palette layout). The template's preview/generate/grouped-undo pieces
are intentionally absent: backups never modify the model.
"""
import adsk.core
import adsk.fusion
import traceback
import os
import sys
import datetime
import subprocess
import json
import webbrowser

from .. import config
from ..lib import fusionAddInUtils as futil
from ..lib import appConfig
from ..lib import configUtils
from ..lib import exporter
from ..lib import report
from ..lib import catalog
from ..lib import orphans
from ..lib import backup_history
from ..lib import datastore
from ..lib import webview

app = adsk.core.Application.get()
ui = app.userInterface

WORKSPACE_ID = config.DEFAULT_WORKSPACE_ID
PANEL_ID = config.DEFAULT_PANEL_ID
COMMAND_BESIDE_ID = config.COMMAND_BESIDE_ID

RESOURCES_FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'resources')
ICON_FOLDER = os.path.join(RESOURCES_FOLDER, '')
THEMES_FOLDER = os.path.join(RESOURCES_FOLDER, 'themes')

CONFIG_FOLDER_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'commandConfig')
UI_DEFAULTS_CONFIG_PATH = os.path.join(CONFIG_FOLDER_PATH, 'ui_defaults.json')

PALETTE_VERSION = 1

# Where _write_breadcrumb records the file a run is working on (read it after a crash)
BREADCRUMB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'last_activity.txt')

# Old-file candidates found by "Find old files" (the page only ever asks to move what Python found)
_orphan_state = {'top': '', 'files': []}

# Export folder of the last finished backup (holds !Project_Export_Log.txt)
_last_log_dir = ''

# Local list of event handlers for the command button.
local_handlers = []
# Module-level list of palette handlers, kept alive for the lifetime of the add-in.
_handlers = []

# ------------------------------------------------------------------------------
# Backup tab defaults / validation
# ------------------------------------------------------------------------------
DEFAULT_BACKUP = {
    'project': '',
    'folder': '',
    'scope': 'one',            # 'one' project (+ optional folder) or 'selected' (several whole projects)
    'mode': 'backup',          # 'backup' or 'scan' (index and scan only, exports nothing)
    'destination': '',
    'includeOther': False,
    'drawingMode': 'skip',
    'drawingFormats': 'pdf',
    'skipUpToDate': True,
    'createZip': False,        # extra ZIP of the finished backup, written beside the project folder
    'fmtF3d': True,
    'fmtStep': False,
    'fmtStl': False,
    'fmt3mf': False,
}

DEFAULTS_BY_TAB = {
    'backup': DEFAULT_BACKUP,
}


def validate_backup(form: dict) -> dict:
    fieldErrors = {}
    if form.get('scope') != 'selected' and not (form.get('project') or '').strip():
        fieldErrors['project'] = 'Enter a cloud project name'
    if form.get('mode') == 'scan':
        return {'valid': not fieldErrors, 'fieldErrors': fieldErrors, 'computed': {}}  # nothing is exported
    destination = (form.get('destination') or '').strip()
    if not destination:
        fieldErrors['destination'] = 'Choose a local destination folder'
    elif not os.path.isdir(destination):
        fieldErrors['destination'] = 'This folder does not exist'
    if form.get('drawingMode') == 'export' and not exporter.ExportOptions.parse_formats(form.get('drawingFormats')):
        fieldErrors['drawingFormats'] = 'Enter at least one of: pdf, dxf, dwg'
    if not any(form.get(k) for k in ('fmtF3d', 'fmtStep', 'fmtStl', 'fmt3mf')):
        fieldErrors['fmtF3d'] = 'Choose at least one design format'
    return {'valid': not fieldErrors, 'fieldErrors': fieldErrors, 'computed': {}}


VALIDATE_BY_TAB = {
    'backup': validate_backup,
}


def _options_from_form(form: dict, project: str, folder: str):
    return exporter.ExportOptions(
        project_name=project,
        folder_path=folder,
        dest_dir=form.get('destination'),
        include_other_files=form.get('includeOther'),
        drawing_mode=form.get('drawingMode'),
        drawing_formats=exporter.ExportOptions.parse_formats(form.get('drawingFormats')),
        skip_up_to_date=form.get('skipUpToDate'),
        scan_only=form.get('mode') == 'scan',
        create_zip=form.get('createZip'),
        design_formats=[f for f, key in (('f3d', 'fmtF3d'), ('step', 'fmtStep'),
                                         ('stl', 'fmtStl'), ('3mf', 'fmt3mf')) if form.get(key)],
    )


def _fill_active_context(form: dict) -> dict:
    """Pre-fill blank project/folder from whatever is active in the Data Panel."""
    try:
        if not (form.get('project') or '').strip() and app.data.activeProject:
            form['project'] = app.data.activeProject.name
            active_folder = app.data.activeFolder
            if not (form.get('folder') or '').strip() and active_folder and not active_folder.isRoot:
                form['folder'] = exporter.get_relative_folder_path(active_folder)
    except Exception:
        pass
    return form


# ------------------------------------------------------------------------------
# Palette geometry persistence (config.json, via lib/appConfig.py). Fusion's
# Palette has no move/resize event to hook live, so this is captured at the
# two points a palette actually goes away: the user closing it, and the
# add-in stopping.
# ------------------------------------------------------------------------------
PALETTE_GEOMETRY_KEY = 'paletteGeometry'
DEFAULT_PALETTE_WIDTH = 420
DEFAULT_PALETTE_HEIGHT = 600
DEFAULT_PALETTE_DOCKING_STATE = int(adsk.core.PaletteDockingStates.PaletteDockStateRight)


def _load_palette_geometry() -> dict:
    geometry = appConfig.load().get(PALETTE_GEOMETRY_KEY, {})
    return {
        'width': geometry.get('width', DEFAULT_PALETTE_WIDTH),
        'height': geometry.get('height', DEFAULT_PALETTE_HEIGHT),
        'left': geometry.get('left'),
        'top': geometry.get('top'),
        'dockingState': geometry.get('dockingState', DEFAULT_PALETTE_DOCKING_STATE),
    }


def _read_palette_geometry(palette: adsk.core.Palette) -> dict:
    return {
        'width': palette.width,
        'height': palette.height,
        'left': palette.left,
        'top': palette.top,
        'dockingState': int(palette.dockingState),
    }


def _save_palette_geometry(palette: adsk.core.Palette):
    try:
        appConfig.update({PALETTE_GEOMETRY_KEY: _read_palette_geometry(palette)})
    except Exception:
        futil.log(f'{config.CMD_NAME} failed to save palette geometry:\n{traceback.format_exc()}')


# ------------------------------------------------------------------------------
# Theme persistence (config.json for the active choice, imported_themes.json
# for every theme ever imported -- see lib/appConfig.py and CLAUDE.md).
# ------------------------------------------------------------------------------
THEME_CONFIG_KEY = 'theme'
# Mirrors the --font-family/--font-size-base defaults in style.css's :root
# block -- kept in sync manually since the CSS is the source of truth for
# what "unmodified" looks like, this is just the fallback for a user who has
# never touched the Themes tab's font controls.
DEFAULT_THEME = {
    'name': 'System',
    'fontFamily': '-apple-system, "Segoe UI", Helvetica, Arial, sans-serif',
    'fontSize': 12,
}


BUILT_IN_THEME_NAMES = ('System', 'Default Light', 'Classic Dark', 'Ocean', 'Hacker', 'Gruvbox Light', 'Warm Sepia', 'Hot Pink')

# Old theme names (this add-in's earlier built-ins and other fleet names) -> the standard's names.
LEGACY_THEME_MAP = {
    '': 'Default Light', 'default': 'Default Light', 'light': 'Default Light', 'Light': 'Default Light',
    'Default Light': 'Default Light', 'Classic Light': 'Default Light',
    'dark': 'Classic Dark', 'Dark': 'Classic Dark', 'Forge Dark': 'Classic Dark',
    'Forge Dark (Default)': 'Classic Dark', 'Solarized Dark': 'Classic Dark',
    'Midnight': 'Ocean',
    'sepia': 'Warm Sepia', 'Sepia': 'Warm Sepia', 'Sandstone': 'Warm Sepia', 'Solarized Light': 'Warm Sepia',
    'System': 'System',
}


def _migrate_imported_themes():
    """An imported theme whose name collides with a built-in or legacy name is kept but renamed
    '<name> (imported)', and the saved theme choice follows it."""
    imported = appConfig.load_imported_themes()
    renamed = {}
    for theme_id in list(imported.keys()):
        if theme_id in LEGACY_THEME_MAP or theme_id in BUILT_IN_THEME_NAMES:
            new_id = f'{theme_id} (imported)'
            imported[new_id] = imported.pop(theme_id)
            renamed[theme_id] = new_id
    if renamed:
        configUtils.dumpJsonConfig(appConfig.IMPORTED_THEMES_PATH, imported)
        saved = appConfig.load().get(THEME_CONFIG_KEY, {})
        if saved.get('name') in renamed:
            saved['name'] = renamed[saved['name']]
            appConfig.update({THEME_CONFIG_KEY: saved})


def _load_theme() -> dict:
    _migrate_imported_themes()
    theme = appConfig.load().get(THEME_CONFIG_KEY, {})
    name = theme.get('name', DEFAULT_THEME['name'])
    # Map a stored legacy name to the standard's name; an imported theme's id stays as is;
    # anything unknown falls back to System. Save the mapped value so this runs once.
    if name not in BUILT_IN_THEME_NAMES and name not in appConfig.load_imported_themes():
        name = LEGACY_THEME_MAP.get(name, 'System')
        if 'name' in theme:
            appConfig.update({THEME_CONFIG_KEY: dict(theme, name=name)})
    return {
        'name': name,
        'fontFamily': theme.get('fontFamily', DEFAULT_THEME['fontFamily']),
        'fontSize': theme.get('fontSize', DEFAULT_THEME['fontSize']),
    }


def _save_theme(form: dict):
    appConfig.update({THEME_CONFIG_KEY: {
        'name': form.get('name', DEFAULT_THEME['name']),
        'fontFamily': form.get('fontFamily', DEFAULT_THEME['fontFamily']),
        'fontSize': form.get('fontSize', DEFAULT_THEME['fontSize']),
    }})


# ------------------------------------------------------------------------------
# Add-in lifecycle
# ------------------------------------------------------------------------------
def start():
    futil.log(f'{config.CMD_NAME} Command Start Event')
    addinConfig = configUtils.readConfig(CONFIG_FOLDER_PATH)
    datastore.set_destination(appConfig.load().get(DATA_DESTINATION_KEY, ''))  # may be unavailable: Search says so

    cmd_def = ui.commandDefinitions.addButtonDefinition(config.CMD_ID, config.CMD_NAME, config.CMD_DESCRIPTION, ICON_FOLDER)

    if os.path.exists(config.TOOLCLIP_FILENAME):
        cmd_def.toolClipFilename = config.TOOLCLIP_FILENAME

    futil.add_handler(cmd_def.commandCreated, command_created, local_handlers=local_handlers)

    workspace = ui.workspaces.itemById(WORKSPACE_ID)
    panel = workspace.toolbarPanels.itemById(PANEL_ID)
    control = panel.controls.addCommand(cmd_def, COMMAND_BESIDE_ID, False)
    control.isPromoted = addinConfig['UI'].getboolean('is_promoted')

    # Second, more visible entry in Utilities > Add-Ins. Never lets a missing panel stop the add-in.
    try:
        secondary_panel = workspace.toolbarPanels.itemById(config.SECONDARY_PANEL_ID)
        if secondary_panel and not secondary_panel.controls.itemById(config.CMD_ID):
            secondary_panel.controls.addCommand(cmd_def, COMMAND_BESIDE_ID, False)
        elif not secondary_panel:
            futil.log(f'{config.CMD_NAME}: panel {config.SECONDARY_PANEL_ID} not found; second entry skipped')
    except Exception:
        futil.log(f'{config.CMD_NAME}: could not add the Add-Ins entry:\n{traceback.format_exc()}')


def stop():
    futil.log(f'{config.CMD_NAME} Command Stop Event')
    workspace = ui.workspaces.itemById(WORKSPACE_ID)
    panel = workspace.toolbarPanels.itemById(PANEL_ID)
    command_control = panel.controls.itemById(config.CMD_ID)
    command_definition = ui.commandDefinitions.itemById(config.CMD_ID)

    addinConfig = configUtils.readConfig(CONFIG_FOLDER_PATH)
    addinConfig['UI']['is_promoted'] = 'yes' if command_control and command_control.isPromoted else 'no'
    configUtils.writeConfig(addinConfig, CONFIG_FOLDER_PATH)

    try:
        secondary_panel = workspace.toolbarPanels.itemById(config.SECONDARY_PANEL_ID)
        secondary_control = secondary_panel.controls.itemById(config.CMD_ID) if secondary_panel else None
        if secondary_control:
            secondary_control.deleteMe()
    except Exception:
        futil.log(f'{config.CMD_NAME}: could not remove the Add-Ins entry:\n{traceback.format_exc()}')

    if command_control:
        command_control.deleteMe()
    if command_definition:
        command_definition.deleteMe()

    palette = ui.palettes.itemById(config.PALETTE_ID)
    if palette:
        _save_palette_geometry(palette)
        palette.deleteMe()

    global _handlers, _backup_event_registered, _catalog_event_registered, _open_event_registered
    if _web['server']:
        _web['server'].stop()
        _web['server'] = None
    _open_event_registered = False
    _run['gen'] = None
    _catalog_run['gen'] = None
    exporter.clear_run_state()
    catalog.clear_run_state()
    for event_id in (BACKUP_EVENT_ID, CATALOG_EVENT_ID, OPEN_EVENT_ID):
        try:
            app.unregisterCustomEvent(event_id)
        except Exception:
            pass
    _backup_event_registered = False
    _catalog_event_registered = False
    _handlers = []


def command_created(args: adsk.core.CommandCreatedEventArgs):
    futil.log(f'{config.CMD_NAME} Command Created Event')
    # This command has no dialog inputs of its own, so Fusion auto-executes it
    # immediately after creation instead of showing an empty dialog.
    futil.add_handler(args.command.execute, lambda _: open_palette(), local_handlers=local_handlers)


# ------------------------------------------------------------------------------
# Palette open/close
# ------------------------------------------------------------------------------
def open_palette(geometry=None):
    """Show the palette, creating it if needed. `geometry` (same keys as the saved one) overrides
    the saved position, e.g. where the palette was when a backup started."""
    palette = ui.palettes.itemById(config.PALETTE_ID)
    if palette:
        palette.isVisible = True
        return

    html_path = os.path.join(RESOURCES_FOLDER, config.PALETTE_HTML_FILENAME)
    url = 'file:///' + html_path.replace('\\', '/') + f'?v={PALETTE_VERSION}'

    geometry = geometry or _load_palette_geometry()

    palette = ui.palettes.add(
        config.PALETTE_ID, config.PALETTE_NAME, url,
        True,
        True,
        True,
        geometry['width'], geometry['height'],
    )
    palette.dockingState = geometry['dockingState']
    if geometry['left'] is not None and geometry['top'] is not None:
        palette.setPosition(geometry['left'], geometry['top'])

    on_html_event = PaletteHtmlEventHandler()
    palette.incomingFromHTML.add(on_html_event)
    _handlers.append(on_html_event)

    on_closed = PaletteCloseHandler()
    palette.closed.add(on_closed)
    _handlers.append(on_closed)


def _send(palette: adsk.core.Palette, action: str, payload: dict):
    palette.sendInfoToHTML(action, json.dumps(payload))


# ------------------------------------------------------------------------------
# Config manager (named backup profiles, e.g. "Save As...")
# ------------------------------------------------------------------------------
PRESETS_DIR = os.path.join(CONFIG_FOLDER_PATH, 'presets')
INVALID_CONFIG_NAME_CHARS = '\\/:*?"<>|'


def _presets_dir(tab: str) -> str:
    path = os.path.join(PRESETS_DIR, tab)
    os.makedirs(path, exist_ok=True)
    return path


def _config_path(tab: str, name: str) -> str:
    return os.path.join(_presets_dir(tab), f'{name}.json')


def _sanitize_config_name(name: str) -> str:
    name = (name or '').strip()
    for ch in INVALID_CONFIG_NAME_CHARS:
        name = name.replace(ch, '_')
    if not name:
        raise ValueError('Config name cannot be empty')
    return name


def _list_configs(tab: str) -> list:
    directory = _presets_dir(tab)
    names = [
        os.path.splitext(f)[0]
        for f in os.listdir(directory)
        if f.lower().endswith('.json')
    ]
    return sorted(names, key=str.lower)


def _load_ui_defaults() -> dict:
    data = configUtils.readJsonConfig(UI_DEFAULTS_CONFIG_PATH)
    return data if data else {}


def _get_active_config_name(tab: str):
    data = _load_ui_defaults()
    return data.get(tab, {}).get('activeConfig')


def _set_active_config_name(tab: str, name):
    data = _load_ui_defaults()
    data.setdefault(tab, {})['activeConfig'] = name
    configUtils.dumpJsonConfig(UI_DEFAULTS_CONFIG_PATH, data)


def _get_tab_form(tab: str) -> dict:
    """The form shown when the palette opens: the active saved config if one
    is set (merged over the hardcoded defaults, so older configs missing
    newer fields still work), otherwise the hardcoded defaults."""
    active = _get_active_config_name(tab)
    form = dict(DEFAULTS_BY_TAB[tab])
    if active:
        saved = configUtils.readJsonConfig(_config_path(tab, active))
        if saved is not None:
            form.update(saved)
        else:
            _set_active_config_name(tab, None)
    if tab == 'backup':
        _fill_active_context(form)
    return form


def _send_config_list(palette: adsk.core.Palette, tab: str):
    _send(palette, 'config_list', {
        'tab': tab,
        'configs': _list_configs(tab),
        'activeConfig': _get_active_config_name(tab),
    })


# ------------------------------------------------------------------------------
# Python <-> HTML bridge
# ------------------------------------------------------------------------------
# ------------------------------------------------------------------------------
# Backup stepping
# Fusion delivers palette messages (the Stop button) to Python only while no Python handler is
# running, so a backup cannot be one long handler. exporter.run_export is a generator; each
# custom event runs one step and fires the next, which lets Fusion deliver a Stop click in between.
# ------------------------------------------------------------------------------
BACKUP_EVENT_ID = f'{config.ADDIN_NAME}_backup_step'
_run = {'gen': None, 'palette': None, 'stop_batch': False}
_backup_event_registered = False


class BackupStepHandler(adsk.core.CustomEventHandler):
    def notify(self, args):
        _backup_step()


def _ensure_backup_event():
    global _backup_event_registered
    if _backup_event_registered:
        return
    try:
        app.unregisterCustomEvent(BACKUP_EVENT_ID)  # clear a leftover registration from a previous load
    except Exception:
        pass
    event = app.registerCustomEvent(BACKUP_EVENT_ID)
    handler = BackupStepHandler()
    event.add(handler)
    _handlers.append(handler)
    _backup_event_registered = True


def _backup_step():
    gen = _run['gen']
    palette = _run['palette']
    if gen is None:
        return
    try:
        next(gen)
        app.fireCustomEvent(BACKUP_EVENT_ID)
    except StopIteration as done:
        _run['gen'] = None
        _finish_backup(palette, done.value)
    except Exception:
        _run['gen'] = None
        exporter.clear_run_state()
        app.log(f'{config.CMD_NAME} backup failed:\n{traceback.format_exc()}')
        _try_send('backup_status', {'running': False})
        _try_send('notification', {'type': 'error', 'message': 'The backup failed, see the Text Commands window'})


def _live_palette():
    """A fresh palette handle, or None if it is gone or hidden. Handles captured at the start
    of a run go stale when Fusion closes the palette (opening a drawing can do that)."""
    try:
        palette = ui.palettes.itemById(config.PALETTE_ID)
        return palette if palette and palette.isVisible else None
    except Exception:
        return None


# What the palette needs to show again if Fusion deletes and recreates it mid-run (a workspace
# switch, or opening a drawing). Kept in Python; replayed on the new page's get_defaults.
_run_state = {'status': None, 'result': None, 'stopping': False, 'restore': False, 'dismissed': False,
              'geometry': None}


def _record_run_state(action: str, payload: dict):
    if action == 'backup_status':
        if payload.get('running'):
            _run_state['status'] = dict(payload)
        else:
            _run_state['status'] = None
            _run_state['stopping'] = False
    elif action == 'backup_result':
        _run_state['result'] = dict(payload)


def _replay_run_state(palette):
    """Bring a freshly (re)created page up to date with the run in progress or the last result."""
    status = _run_state.get('status')
    if status:
        _send(palette, 'backup_status', dict(status, stopping=_run_state.get('stopping', False)))
    if _run_state.get('result'):
        _send(palette, 'backup_result', _run_state['result'])


def _restore_palette_after_run() -> bool:
    """After a run that closed the palette (drawings), show it again so the result is visible.
    Skipped when the user closed the palette themselves before the drawing phase began.
    UNVERIFIED in Fusion: that recreating the palette right after the drawing closes sticks."""
    if _run_state.get('dismissed') or not _run_state.get('restore'):
        return False
    try:
        open_palette(_run_state.get('geometry'))  # where it was just before Fusion closed it
        return _live_palette() is not None
    except Exception:
        app.log(f'{config.CMD_NAME} could not restore the palette:\n{traceback.format_exc()}')
        return False


def _try_send(action: str, payload: dict) -> bool:
    _record_run_state(action, payload)
    palette = _live_palette()
    if palette is None:
        return False
    if action == 'backup_status' and payload.get('running'):
        try:  # the last snapshot before Fusion closes the palette is where the restore puts it back
            _run_state['geometry'] = _read_palette_geometry(palette)
        except Exception:
            pass
    try:
        _send(palette, action, payload)
        return True
    except Exception:
        return False


def _run_search(data):
    result = catalog.search(
        query=data.get('query', ''), project_id=data.get('project', ''),
        kind=data.get('kind', ''), max_age_days=int(data.get('days') or 0),
        sort=data.get('sort', 'name'),
        changelog=data.get('changelog', ''), backup=data.get('backup', ''),
        f3z=data.get('f3z', ''))
    result['seq'] = data.get('seq', 0)
    return result


def _backup_file_for(file_id):
    """The backed-up file to show for a cloud id (from the local history, never from the page)."""
    files = (backup_history.load().get(file_id or '') or {}).get('files') or {}
    existing = {fmt: p for fmt, p in files.items() if os.path.isfile(p)}
    if not existing:
        return None
    fmt = next((f for f in ('f3d', 'step', 'file', 'pdf') if f in existing), next(iter(existing)))
    return existing[fmt]


NO_BACKUP_MESSAGE = ('No backed-up file found for this item (not backed up yet, or the file was moved '
                     'or deleted)')


def _open_in_file_manager(path, select=False):
    """Open a folder in Explorer/Finder, or (select=True) open the folder with `path` highlighted."""
    if sys.platform.startswith('win'):
        if select:
            subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')  # explorer exits 1 on success
        else:
            os.startfile(os.path.normpath(path))
    elif sys.platform == 'darwin':
        subprocess.Popen(['open', '-R', path] if select else ['open', path])
    else:
        subprocess.Popen(['xdg-open', os.path.dirname(path) if select else path])


def _write_reports(result):
    """Log the full report to Text Commands and the project's log file; returns the preview text."""
    global _last_log_dir
    preview_text, full_text = report.build_reports(result)
    app.log(f'[{config.ADDIN_NAME}] Batch Export Complete' + chr(10) + full_text)
    log_error = report.write_project_log(result.root_export_dir, full_text) if result.root_export_dir else None
    if log_error:
        app.log(f'[{config.ADDIN_NAME}] Could not write {report.LOG_FILE_NAME}: {log_error}')
    _last_log_dir = result.root_export_dir if result.root_export_dir and not log_error else ''
    return preview_text


def _write_breadcrumb(text):
    """Overwrite last_activity.txt with what the run is about to do. If Fusion crashes there is
    no Python traceback, but this file still names the last file or project being touched."""
    try:
        with open(BREADCRUMB_PATH, 'w', encoding='utf-8') as f:
            f.write(f"{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  {text}\n")
    except Exception:
        pass


def _run_batch(names, form):
    """Generator: run the same backup/scan over several whole projects, one at a time.
    Each project saves its own index, stats, history and log when it finishes, so a crash or
    Stop loses at most the project in progress. Returns a summary dict for _finish_batch."""
    lines = []
    failed = 0
    cancelled = False
    total = len(names)
    scan = form.get('mode') == 'scan'
    for i, name in enumerate(names, 1):
        if _run.get('stop_batch'):
            cancelled = True
            break
        prefix = f'[{i}/{total}] {name}: '
        app.log(f'[{config.ADDIN_NAME}] Starting project {i} of {total}: {name}')
        _write_breadcrumb(prefix + 'starting')

        def on_progress(message, done, total_files, stats, _prefix=prefix):
            _write_breadcrumb(_prefix + message)
            _try_send('backup_status', {'running': True, 'message': _prefix + message, 'done': done,
                                        'total': total_files, 'stats': stats})

        result = yield from exporter.run_export(app, ui, _options_from_form(form, name, ''), on_progress)
        if result.error:
            lines.append(f'{name}: {result.error}')
        else:
            _write_reports(result)
            failed += len(result.failed_files)
            if scan:
                lines.append(f'{name}: scanned {result.scanned_count}, already current {result.skipped_count}, '
                             f'failed {len(result.failed_files)}')
            else:
                lines.append(f'{name}: exported {result.exported_count}, skipped {result.skipped_count}, '
                             f'failed {len(result.failed_files)}')
        if result.cancelled or _run.get('stop_batch'):
            cancelled = True
            break
        yield  # let Fusion breathe between projects
    return {'batch': True, 'lines': lines, 'failed': failed, 'cancelled': cancelled,
            'done': len(lines), 'total': total}


def _finish_batch(summary):
    try:
        head = (f"Stopped after {summary['done']} of {summary['total']} projects."
                if summary['cancelled'] else f"Finished {summary['done']} of {summary['total']} projects.")
        text = head + '\n\n' + '\n'.join(summary['lines'])
        text += '\n\nEach project has its own report in the Text Commands window and in its export folder (when exporting).'
        app.log(f'[{config.ADDIN_NAME}] {head}' + chr(10) + chr(10).join(summary['lines']))
        _try_send('backup_status', {'running': False})
        _try_send('catalog_state', _catalog_state_payload())
        shown = _try_send('backup_result', {'text': text, 'failed': summary['failed'], 'hasLog': bool(_last_log_dir)})
        _try_send('notification', {'type': 'success' if not summary['failed'] else 'info',
                                   'message': 'Batch stopped' if summary['cancelled'] else 'Batch complete'})
        if not shown and not _restore_palette_after_run():
            ui.messageBox(f'{head} The {config.CMD_NAME} palette was closed; see the Text Commands window.',
                          config.CMD_NAME)
    except Exception:
        app.log(f'{config.CMD_NAME} finishing the batch failed:\n{traceback.format_exc()}')


def _finish_backup(palette, result):
    if isinstance(result, dict) and result.get('batch'):
        _finish_batch(result)
        return
    # Reports and the log file come first and never depend on the palette: it may have been
    # closed mid-run (opening a drawing does this), and the user still needs the log.
    try:
        if result.error:
            sent = _try_send('backup_status', {'running': False})
            sent = _try_send('notification', {'type': 'error', 'message': result.error}) and sent
            if not sent:
                app.log(f'[{config.ADDIN_NAME}] Backup error: {result.error}')
            return

        preview_text = _write_reports(result)

        _try_send('backup_status', {'running': False})
        _try_send('catalog_state', _catalog_state_payload())  # the backup refreshed the search index
        shown = _try_send('backup_result', {'text': preview_text, 'failed': len(result.failed_files),
                                            'hasLog': bool(_last_log_dir)})
        _try_send('notification', {
            'type': 'success' if not result.failed_files else 'info',
            'message': 'Backup stopped' if result.cancelled else 'Export complete',
        })
        if not shown and not _restore_palette_after_run():
            log_file = os.path.join(_last_log_dir, report.LOG_FILE_NAME) if _last_log_dir else ''
            where = ' Log: ' + log_file if log_file else ''
            ui.messageBox(f'The backup finished, but the {config.CMD_NAME} palette was closed.{where}',
                          config.CMD_NAME)
    except Exception:
        app.log(f'{config.CMD_NAME} finishing the backup failed:\n{traceback.format_exc()}')


# ------------------------------------------------------------------------------
# Catalog indexing: same stepping pattern as the backup (see above), own event.
# ------------------------------------------------------------------------------
CATALOG_EVENT_ID = f'{config.ADDIN_NAME}_catalog_step'
_catalog_run = {'gen': None, 'palette': None}
_catalog_event_registered = False


class CatalogStepHandler(adsk.core.CustomEventHandler):
    def notify(self, args):
        _catalog_step()


def _ensure_catalog_event():
    global _catalog_event_registered
    if _catalog_event_registered:
        return
    try:
        app.unregisterCustomEvent(CATALOG_EVENT_ID)
    except Exception:
        pass
    event = app.registerCustomEvent(CATALOG_EVENT_ID)
    handler = CatalogStepHandler()
    event.add(handler)
    _handlers.append(handler)
    _catalog_event_registered = True


def _catalog_step():
    gen = _catalog_run['gen']
    palette = _catalog_run['palette']
    if gen is None:
        return
    try:
        next(gen)
        app.fireCustomEvent(CATALOG_EVENT_ID)
    except StopIteration as done:
        _catalog_run['gen'] = None
        _finish_index(palette, done.value or {})
    except Exception:
        _catalog_run['gen'] = None
        catalog.clear_run_state()
        app.log(f'{config.CMD_NAME} indexing failed:\n{traceback.format_exc()}')
        try:
            _send(palette, 'index_status', {'running': False})
            _send(palette, 'notification', {'type': 'error', 'message': 'Indexing failed, see the Text Commands window'})
        except Exception:
            pass


def _finish_index(palette, res):
    try:
        _send(palette, 'index_status', {'running': False})
        if res.get('error'):
            _send(palette, 'notification', {'type': 'error', 'message': res['error']})
            return
        if res.get('cancelled'):
            _send(palette, 'notification', {'type': 'info', 'message': 'Indexing stopped; the previous index was kept'})
            return
        types = ', '.join(f'{k}: {v}' for k, v in sorted(res.get('types', {}).items()))
        app.log(f"[{config.ADDIN_NAME}] Indexed '{res['name']}': {res['count']} files in "
                f"{exporter.format_elapsed(res['elapsed'])} (extension=kind counts: {types})")
        _send_catalog_state(palette)
        if res['first']:
            message = f"Indexed {res['count']} files in {res['name']}"
        else:
            message = (f"{res['name']}: {res['count']} files "
                       f"({res['added']} new, {res['changed']} changed, {res['removed']} removed)")
        _send(palette, 'notification', {'type': 'success', 'message': message})
    except Exception:
        app.log(f'{config.CMD_NAME} finishing the index failed:\n{traceback.format_exc()}')


def _catalog_state_payload():
    active_name = ''
    try:
        if app.data.activeProject:
            active_name = app.data.activeProject.name
    except Exception:
        pass
    return {'projects': catalog.summary(), 'activeProject': active_name, 'data': _data_location_payload()}


# ------------------------------------------------------------------------------
# Backup data location: each backup destination keeps its own !ProjectVault_Data folder
# (catalog, design stats, backup history; see lib/datastore.py).
# ------------------------------------------------------------------------------
DATA_DESTINATION_KEY = 'dataDestination'
RECENT_DESTINATIONS_KEY = 'recentDestinations'
MAX_RECENT_DESTINATIONS = 8


def _data_location_payload():
    return {'destination': datastore.destination(), 'chosen': datastore.is_chosen(),
            'available': datastore.is_available(),
            'recents': appConfig.load().get(RECENT_DESTINATIONS_KEY, [])}


def _activate_destination(dest):
    """Make `dest` the backup location Search, the index and the history use. The first time a
    location is used its data folder is created and seeded from the old add-in-folder files.
    Returns an error message, or None. Remembered across sessions."""
    dest = os.path.normpath((dest or '').strip()) if (dest or '').strip() else ''
    if not dest:
        return 'Choose a backup location first'
    config_now = appConfig.load()
    try:
        info = datastore.initialize(dest, first_ever=not config_now.get(DATA_DESTINATION_KEY))
    except datastore.DataUnavailable as err:
        return str(err)
    except Exception as err:
        app.log(f'{config.CMD_NAME} could not prepare the data folder:\n{traceback.format_exc()}')
        return f'Could not prepare the backup data folder: {err}'
    datastore.set_destination(dest)
    recents = [r for r in config_now.get(RECENT_DESTINATIONS_KEY, []) if os.path.normcase(r) != os.path.normcase(dest)]
    recents.insert(0, dest)
    appConfig.update({DATA_DESTINATION_KEY: dest, RECENT_DESTINATIONS_KEY: recents[:MAX_RECENT_DESTINATIONS]})
    if info.get('created'):
        seeded = ', '.join(info['seeded']) if info['seeded'] else 'nothing (a fresh start)'
        app.log(f'[{config.ADDIN_NAME}] Created {datastore.DATA_DIR_NAME} in {dest}. Copied from the old data: {seeded}.')
    return None


def _ask_for_destination(title):
    """Folder dialog for a backup location. Returns the chosen folder or ''."""
    dialog = ui.createFolderDialog()
    dialog.title = title
    current = datastore.destination()
    if current and os.path.isdir(current):
        dialog.initialDirectory = current
    if dialog.showDialog() != adsk.core.DialogResults.DialogOK:
        return ''
    return dialog.folder


def _ensure_data_location(palette):
    """Index and scan need a backup location but no destination field: ask the first time,
    then use the remembered one. Returns False (after telling the user) when there isn't one."""
    if datastore.is_chosen():
        if datastore.is_available():
            return True
        _send(palette, 'notification', {'type': 'error', 'message':
              f'Backup location not available: {datastore.destination()}. Reconnect it or choose another.'})
        return False
    chosen = _ask_for_destination('Choose the backup location (destination folder) to keep the index and history in')
    if not chosen:
        _send(palette, 'notification', {'type': 'info', 'message': 'No backup location chosen'})
        return False
    error = _activate_destination(chosen)
    if error:
        _send(palette, 'notification', {'type': 'error', 'message': error})
        return False
    _send_catalog_state(palette)
    return True


def _send_catalog_state(palette):
    _send(palette, 'catalog_state', _catalog_state_payload())


# ------------------------------------------------------------------------------
# Browser view of the Search tab (lib/webview.py). Server threads must not touch the Fusion API:
# they read local files only, and hand "Open in Fusion" to the main thread with a custom event.
# ------------------------------------------------------------------------------
RESOURCES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'resources')
OPEN_EVENT_ID = f'{config.ADDIN_NAME}_open_file'
_web = {'server': None, 'theme_messages': []}
_open_event_registered = False


def _open_file_in_fusion(file_id):
    """Main thread only. Returns an error message, or None when the file was opened."""
    try:
        data_file = app.data.findFileById(file_id) if file_id else None
        if not data_file:
            return 'That file was not found in the cloud (deleted or moved?). Re-index the project.'
        app.documents.open(data_file, True)
        return None
    except Exception:
        app.log(f'{config.CMD_NAME} open_file failed:\n{traceback.format_exc()}')
        return 'Could not open the file, see the Text Commands window'


class OpenFileHandler(adsk.core.CustomEventHandler):
    def notify(self, args):
        try:
            info = json.loads(adsk.core.CustomEventArgs.cast(args).additionalInfo or '{}')
            error = _open_file_in_fusion(info.get('id'))
            if error:
                _try_send('notification', {'type': 'error', 'message': error})
        except Exception:
            app.log(f'{config.CMD_NAME} open_file event failed:\n{traceback.format_exc()}')


def _ensure_open_event():
    global _open_event_registered
    if _open_event_registered:
        return
    try:
        app.unregisterCustomEvent(OPEN_EVENT_ID)
    except Exception:
        pass
    event = app.registerCustomEvent(OPEN_EVENT_ID)
    handler = OpenFileHandler()
    event.add(handler)
    _handlers.append(handler)
    _open_event_registered = True


def _browser_handlers():
    """Actions the browser view may call. Each returns [[action, payload], ...] to push to the page."""
    def init(data):
        messages = list(_web['theme_messages'])
        messages.append(['catalog_state', {'projects': catalog.summary(), 'activeProject': '',
                                           'data': _data_location_payload()}])
        messages.append(['init_data', {'version': config.ADDIN_VERSION}])
        return messages

    def search(data):
        return [['search_results', _run_search(data)]]

    def show_backup(data):
        path = _backup_file_for(data.get('id'))
        if not path:
            return [['notification', {'type': 'error', 'message': NO_BACKUP_MESSAGE}]]
        _open_in_file_manager(path, select=True)
        return []

    def open_file(data):
        app.fireCustomEvent(OPEN_EVENT_ID, json.dumps({'id': str(data.get('id') or '')}))  # safe from any thread
        return [['notification', {'type': 'info', 'message': 'Sent to Fusion. The file opens in the Fusion window.'}]]

    return {'get_defaults': init, 'search': search, 'show_backup': show_backup, 'open_file': open_file}


class PaletteHtmlEventHandler(adsk.core.HTMLEventHandler):
    def notify(self, args):
        try:
            html_args = adsk.core.HTMLEventArgs.cast(args)
            data = json.loads(html_args.data)
            action = data.get('action')
            tab = data.get('tab')
            form = data.get('form')
            palette = ui.palettes.itemById(config.PALETTE_ID)
            if palette is None:
                return

            if action == 'get_defaults':
                for t in DEFAULTS_BY_TAB:
                    _send(palette, 'set_state', {
                        'tab': t,
                        'form': _get_tab_form(t),
                        'source': 'defaults',
                    })
                    _send_config_list(palette, t)
                _send(palette, 'set_state', {
                    'tab': 'theme',
                    'form': _load_theme(),
                    'importedThemes': appConfig.load_imported_themes(),
                    'source': 'defaults',
                })
                _send_catalog_state(palette)  # local file + the Data Panel's active project: no cloud read
                _send(palette, 'init_data', {'version': config.ADDIN_VERSION})
                _replay_run_state(palette)  # a run in progress, or its last result, survives a recreated palette
                # The project and folder lists are NOT read here: on a large hub that can hang
                # Fusion. The user loads each list on demand from the Backup tab.

            elif action == 'update_theme':
                _save_theme(form)

            elif action == 'save_imported_theme':
                themeId = data.get('id')
                themeVars = data.get('vars')
                if themeId and isinstance(themeVars, dict):
                    appConfig.save_imported_theme(themeId, themeVars)

            elif action == 'remove_imported_theme':
                themeId = data.get('id')
                if themeId:
                    appConfig.delete_imported_theme(themeId)

            elif action == 'reset_imported_themes':
                appConfig.reset_imported_themes()

            elif action == 'export_theme':
                self._handle_export_theme(palette, data.get('file_type'), data.get('id'), data.get('vars'),
                                           data.get('fontFamily'), data.get('fontSize'), data.get('content'),
                                           data.get('default_name'))

            elif action == 'import_theme':
                self._handle_import_theme(palette, data.get('file_type'))

            elif action == 'validate':
                result = VALIDATE_BY_TAB[tab](form)
                _send(palette, 'validation_result', {
                    'tab': tab,
                    'valid': result['valid'],
                    'fieldErrors': result['fieldErrors'],
                    'computed': result['computed'],
                })

            elif action == 'list_projects':
                self._send_project_list(palette)

            elif action == 'list_folders':
                self._handle_list_folders(palette, data.get('project'))

            elif action == 'use_active_project':
                self._handle_use_active_project(palette, tab, form)

            elif action == 'browse_destination':
                self._handle_browse_destination(palette, tab, form)

            elif action == 'start_backup':
                self._handle_start_backup(palette, tab, form)

            elif action == 'stop_backup':
                if _run['gen'] is not None:
                    _run['stop_batch'] = True  # also ends a multi-project run between projects
                    _run_state['stopping'] = True  # replayed if the palette is recreated
                already = exporter.stop_is_requested()
                at = exporter.request_stop()
                now = datetime.datetime.now().strftime('%H:%M:%S')
                if at is None:
                    app.log(f'[{config.ADDIN_NAME}] {now} Stop received, but no backup was running (it had already finished).')
                elif not already:  # the page resends Stop every second; log only the first
                    app.log(f'[{config.ADDIN_NAME}] {now} Stop received' + (f' during: {at}' if at else '')
                            + '. The backup will stop after the next export.')

            elif action == 'index_project':
                self._handle_index_project(palette, data.get('project'))

            elif action == 'choose_data_location':
                self._handle_choose_data_location(palette)

            elif action == 'set_data_location':
                self._handle_set_data_location(palette, data.get('path'))

            elif action == 'stop_index':
                catalog.request_stop()

            elif action == 'remove_indexed':
                if data.get('id'):
                    catalog.remove_project(data.get('id'))
                _send_catalog_state(palette)

            elif action == 'search':
                _send(palette, 'search_results', _run_search(data))

            elif action == 'open_search_browser':
                self._handle_open_search_browser(palette)

            elif action == 'find_orphans':
                self._handle_find_orphans(palette, form)

            elif action == 'move_orphans':
                self._handle_move_orphans(palette)

            elif action == 'open_file':
                self._handle_open_file(palette, data.get('id'))

            elif action == 'open_output_folder':
                self._handle_open_output_folder(palette, form)

            elif action == 'show_backup':
                self._handle_show_backup(palette, data.get('id'))

            elif action == 'open_log':
                self._open_log(palette, reveal_folder=False)

            elif action == 'open_log_folder':
                self._open_log(palette, reveal_folder=True)

            elif action == 'save_config_as':
                self._handle_save_as(palette, tab, form, data.get('name'))

            elif action == 'update_current_config':
                self._handle_update_current(palette, tab, form)

            elif action == 'load_config':
                self._handle_load_config(palette, tab, data.get('name'))

            elif action == 'delete_config':
                self._handle_delete_config(palette, tab, data.get('name'))

            elif action == 'factory_reset':
                _set_active_config_name(tab, None)
                reset_form = dict(DEFAULTS_BY_TAB[tab])
                if tab == 'backup':
                    _fill_active_context(reset_form)
                _send(palette, 'set_state', {
                    'tab': tab,
                    'form': reset_form,
                    'source': 'factory_reset',
                })
                _send_config_list(palette, tab)

        except Exception:
            app.log(f'{config.CMD_NAME} PaletteHtmlEventHandler failed:\n{traceback.format_exc()}')

    # -- Backup ---------------------------------------------------------------
    def _send_project_list(self, palette):
        try:
            _send(palette, 'project_list', {'projects': exporter.list_project_names(app)})
        except Exception:
            app.log(f'{config.CMD_NAME} list_projects failed:\n{traceback.format_exc()}')
            _send(palette, 'project_list', {'projects': []})

    def _handle_list_folders(self, palette, project_name):
        folders = []
        design_count = 0
        error = None
        try:
            project = exporter.find_project(app, (project_name or '').strip()) if project_name else None
            if project:
                folders, design_count = exporter.list_folder_paths(project)
            elif project_name:
                error = f"Project '{project_name}' was not found in the active Hub."
        except Exception:
            app.log(f'{config.CMD_NAME} list_folders failed:\n{traceback.format_exc()}')
            error = 'Could not read the folder list'
        _send(palette, 'folder_list', {'project': project_name or '', 'folders': folders,
                                       'designCount': design_count, 'error': error})

    def _handle_use_active_project(self, palette, tab, form):
        """Fill the project (and folder) from whatever is active in the Data Panel."""
        try:
            active_project = app.data.activeProject
            if not active_project:
                _send(palette, 'notification', {'type': 'error', 'message': 'No project is open in the Data Panel'})
                return
            new_form = dict(form or {})
            new_form['project'] = active_project.name
            active_folder = app.data.activeFolder
            new_form['folder'] = (exporter.get_relative_folder_path(active_folder)
                                  if active_folder and not active_folder.isRoot else '')
            _send(palette, 'set_state', {'tab': tab, 'form': new_form, 'source': 'active_project'})
        except Exception:
            app.log(f'{config.CMD_NAME} use_active_project failed:\n{traceback.format_exc()}')
            _send(palette, 'notification', {'type': 'error', 'message': 'Could not read the Data Panel project'})

    def _handle_browse_destination(self, palette, tab, form):
        try:
            dialog = ui.createFolderDialog()
            dialog.title = 'Select Local Destination Folder'
            current = ((form or {}).get('destination') or '').strip()
            if current and os.path.isdir(current):
                dialog.initialDirectory = current
            if dialog.showDialog() != adsk.core.DialogResults.DialogOK:
                return
            new_form = dict(form or {})
            new_form['destination'] = dialog.folder
            _send(palette, 'set_state', {'tab': tab, 'form': new_form, 'source': 'browse'})
        except Exception:
            app.log(f'{config.CMD_NAME} browse_destination failed:\n{traceback.format_exc()}')
            _send(palette, 'notification', {'type': 'error', 'message': 'Could not open the folder dialog'})

    def _handle_choose_data_location(self, palette):
        try:
            chosen = _ask_for_destination('Choose the backup location (destination folder) whose data to use')
            if not chosen:
                return
            error = _activate_destination(chosen)
            if error:
                _send(palette, 'notification', {'type': 'error', 'message': error})
                return
            _send_catalog_state(palette)
            _send(palette, 'notification', {'type': 'success', 'message': 'Now using the data for that backup location'})
        except Exception:
            app.log(f'{config.CMD_NAME} choose_data_location failed:\n{traceback.format_exc()}')
            _send(palette, 'notification', {'type': 'error', 'message': 'Could not change the backup location'})

    def _handle_set_data_location(self, palette, path):
        known = appConfig.load().get(RECENT_DESTINATIONS_KEY, [])
        if path not in known:  # only places this add-in has already used
            _send_catalog_state(palette)
            return
        if _run['gen'] is not None or _catalog_run['gen'] is not None:
            _send(palette, 'notification', {'type': 'error', 'message': 'Wait for the running backup or index to finish first'})
            _send_catalog_state(palette)
            return
        error = _activate_destination(path)
        if error:
            _send(palette, 'notification', {'type': 'error', 'message': error})
        _send_catalog_state(palette)

    def _handle_start_backup(self, palette, tab, form):
        validation = VALIDATE_BY_TAB[tab](form)
        if not validation['valid']:
            _send(palette, 'validation_result', {
                'tab': tab, 'valid': False,
                'fieldErrors': validation['fieldErrors'], 'computed': validation['computed'],
            })
            _send(palette, 'notification', {'type': 'error', 'message': 'Fix the highlighted fields before starting'})
            _send(palette, 'backup_status', {'running': False})
            return

        batch_names = []
        if form.get('scope') == 'selected':
            batch_names = [str(n).strip() for n in (form.get('projects') or []) if str(n).strip()]
            if not batch_names:
                _send(palette, 'notification', {'type': 'error', 'message': 'Tick at least one project first'})
                _send(palette, 'backup_status', {'running': False})
                return

        if _run['gen'] is not None:
            return  # a backup is already running
        if form.get('mode') == 'scan':
            ready = _ensure_data_location(palette)
            error = None if ready else 'No backup location to keep the scan data in'
        else:
            error = _activate_destination(form.get('destination'))  # this backup's own data folder
        if error:
            if form.get('mode') != 'scan':
                _send(palette, 'notification', {'type': 'error', 'message': error})
            _send(palette, 'backup_status', {'running': False})
            return
        _send_catalog_state(palette)

        def on_progress(message, done, total, stats):
            _write_breadcrumb(message)
            # Fresh palette lookup every time: the original handle goes stale if Fusion recreates it
            _try_send('backup_status', {'running': True, 'message': message, 'done': done,
                                        'total': total, 'stats': stats})

        if _run['gen'] is not None:
            return  # a backup is already running
        _run_state.update({'status': None, 'result': None, 'stopping': False,
                           'restore': True, 'dismissed': False})
        exporter.reset_drawing_phase()
        _try_send('backup_status', {'running': True, 'message': 'Starting...', 'done': 0, 'total': 0})
        _ensure_backup_event()
        _run['palette'] = palette
        _run['stop_batch'] = False
        if batch_names:
            _run['gen'] = _run_batch(batch_names, form)
        else:
            _run['gen'] = exporter.run_export(app, ui, _options_from_form(form, form.get('project'), form.get('folder')),
                                              on_progress)
        app.fireCustomEvent(BACKUP_EVENT_ID)  # first step runs after this handler returns

    # -- Catalog / Search -----------------------------------------------------
    def _handle_index_project(self, palette, project_name):
        project_name = (project_name or '').strip()
        if not project_name:
            _send(palette, 'notification', {'type': 'error', 'message': 'Choose a project to index first'})
            return
        if _catalog_run['gen'] is not None:
            return  # already indexing
        if not _ensure_data_location(palette):
            _send(palette, 'index_status', {'running': False})
            return

        def on_progress(message, count, stats):
            try:
                _send(palette, 'index_status', {'running': True, 'message': message, 'count': count})
            except Exception:
                pass

        _send(palette, 'index_status', {'running': True, 'message': 'Starting...', 'count': 0})
        _ensure_catalog_event()
        _catalog_run['palette'] = palette
        _catalog_run['gen'] = catalog.crawl_project(app, project_name, on_progress)
        app.fireCustomEvent(CATALOG_EVENT_ID)

    # -- Old files from renamed/moved designs ---------------------------------
    def _handle_find_orphans(self, palette, form):
        form = form or {}
        project = (form.get('project') or '').strip()
        dest = (form.get('destination') or '').strip()
        _orphan_state.update({'top': '', 'files': []})
        if not project or not dest or not os.path.isdir(dest):
            _send(palette, 'orphan_result', {'ok': False, 'text': 'Choose the project and an existing destination folder first.'})
            return
        top = orphans.project_top(dest, project)
        if not os.path.isdir(top):
            _send(palette, 'orphan_result', {'ok': False, 'text': 'No backup folder yet at:\n' + top})
            return
        proj = next((p for p in catalog.load()['projects'].values()
                     if p.get('name', '').lower() == project.lower()), None)
        if not proj or not proj.get('files'):
            _send(palette, 'orphan_result', {'ok': False, 'text': (
                'This project is not in the local index yet. Run a backup or "Index and scan only" '
                'for it first, so there is a current list of cloud names to compare against.')})
            return
        found = orphans.find_orphans(top, proj['files'])
        _orphan_state.update({'top': top, 'files': found})
        if not found:
            text = 'No old files found: every local file matches a cloud file in the index.'
        else:
            lines = [os.path.relpath(p, top) for p in found[:60]]
            if len(found) > 60:
                lines.append(f'... and {len(found) - 60} more')
            text = (f'{len(found)} local file(s) match no cloud file in the index (last indexed '
                    f'{catalog.format_date(proj.get("indexedAt", 0))}).\n' + '\n'.join(lines))
        _send(palette, 'orphan_result', {'ok': True, 'count': len(found), 'text': text})

    def _handle_move_orphans(self, palette):
        top, files = _orphan_state['top'], list(_orphan_state['files'])
        _orphan_state.update({'top': '', 'files': []})
        if not top or not files:
            _send(palette, 'orphan_result', {'ok': False, 'text': 'Nothing to move. Click "Find old files" first.'})
            return
        moved, errors = orphans.move_to_superseded(top, files)
        app.log(f'[{config.ADDIN_NAME}] Moved {len(moved)} old file(s) to {orphans.SUPERSEDED_DIR} in {top}'
                + ('\n' + '\n'.join(errors) if errors else ''))
        text = f'Moved {len(moved)} file(s) to {orphans.SUPERSEDED_DIR} inside the project folder.'
        if errors:
            text += f'\n{len(errors)} could not be moved, see the Text Commands window.'
        _send(palette, 'orphan_result', {'ok': True, 'count': 0, 'moved': True, 'text': text})

    def _handle_open_file(self, palette, file_id):
        """Open a cataloged file in Fusion. The id comes from the catalog the page was shown."""
        error = _open_file_in_fusion(file_id)
        if error:
            _send(palette, 'notification', {'type': 'error', 'message': error})

    # -- Search in a browser window -------------------------------------------
    def _handle_open_search_browser(self, palette):
        try:
            server = _web['server']
            if server is None:
                server = _web['server'] = webview.SearchServer(RESOURCES_DIR, _browser_handlers())
            _ensure_open_event()
            # Theme messages are built here, on the main thread, so server threads never touch config files
            _web['theme_messages'] = [
                ['set_state', {'tab': 'theme', 'form': _load_theme(),
                               'importedThemes': appConfig.load_imported_themes(), 'source': 'defaults'}],
            ]
            webbrowser.open(server.start())
            _send(palette, 'notification', {'type': 'info', 'message': 'Opened Search in your browser. It stays available until you close Fusion or this add-in.'})
        except Exception:
            app.log(f'{config.CMD_NAME} open search in browser failed:\n{traceback.format_exc()}')
            _send(palette, 'notification', {'type': 'error', 'message': 'Could not start the browser view, see the Text Commands window'})

    def _handle_open_output_folder(self, palette, form):
        """Open the backup destination in Explorer/Finder: the project's subfolder (and chosen
        folder) when it exists, otherwise the parent folder."""
        try:
            form = form or {}
            dest = (form.get('destination') or '').strip()
            if not dest or not os.path.isdir(dest):
                _send(palette, 'notification', {'type': 'error', 'message': 'Choose an existing destination folder first'})
                return
            target = dest
            project = (form.get('project') or '').strip()
            if project and form.get('scope') != 'selected':
                folder = [exporter.sanitize_name(p) for p in (form.get('folder') or '').replace('\\', '/').split('/') if p]
                candidate = os.path.join(orphans.project_top(dest, project), *folder)
                if os.path.isdir(candidate):
                    target = candidate
            _open_in_file_manager(target)
        except Exception:
            app.log(f'{config.CMD_NAME} open output folder failed:\n{traceback.format_exc()}')
            _send(palette, 'notification', {'type': 'error', 'message': 'Could not open the folder'})

    def _handle_show_backup(self, palette, file_id):
        """Show a design's backed-up file in Explorer/Finder. The path comes from the local backup
        history for that cloud id, never from the page."""
        try:
            path = _backup_file_for(file_id)
            if not path:
                _send(palette, 'notification', {'type': 'error', 'message': NO_BACKUP_MESSAGE})
                return
            _open_in_file_manager(path, select=True)
        except Exception:
            app.log(f'{config.CMD_NAME} show backup failed:\n{traceback.format_exc()}')
            _send(palette, 'notification', {'type': 'error', 'message': 'Could not open the file location'})

    def _open_log(self, palette, reveal_folder):
        """Open the last backup's log in its associated app, or open its folder.

        Only the path remembered from the last run is used, never a path sent by the page.
        """
        try:
            log_path = os.path.join(_last_log_dir, report.LOG_FILE_NAME) if _last_log_dir else ''
            if not log_path or not os.path.isfile(log_path):
                _send(palette, 'notification', {'type': 'error', 'message': 'No log file found yet. Run a backup first.'})
                return
            target = os.path.dirname(log_path) if reveal_folder else log_path
            if sys.platform.startswith('win'):
                os.startfile(target)  # opens with the associated app, or Explorer for a folder
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', target])
            else:
                subprocess.Popen(['xdg-open', target])
        except Exception:
            app.log(f'{config.CMD_NAME} open log failed:\n{traceback.format_exc()}')
            _send(palette, 'notification', {'type': 'error', 'message': 'Could not open the log'})

    # -- Themes ---------------------------------------------------------------
    def _handle_export_theme(self, palette, file_type, themeId, themeVars, fontFamily, fontSize, content, default_name):
        try:
            dialog = ui.createFileDialog()
            dialog.title = 'Export Theme'
            if file_type == 'css':
                dialog.filter = 'CSS files (*.css)'
                dialog.initialFilename = default_name or 'style.css'
                fileContent = content or ''
            else:
                if not themeId or not isinstance(themeVars, dict):
                    return
                dialog.filter = 'Theme files (*.theme.json)'
                dialog.initialFilename = default_name or f'{themeId}.theme.json'
                fileContent = json.dumps({'id': themeId, 'vars': themeVars, 'fontFamily': fontFamily, 'fontSize': fontSize}, indent=2)
            dialog.initialDirectory = THEMES_FOLDER if os.path.isdir(THEMES_FOLDER) else RESOURCES_FOLDER
            if dialog.showSave() != adsk.core.DialogResults.DialogOK:
                return
            with open(dialog.filename, 'w') as themeFile:
                themeFile.write(fileContent)
            _send(palette, 'notification', {'type': 'success', 'message': f'Exported theme to {os.path.basename(dialog.filename)}'})
        except Exception:
            app.log(f'{config.CMD_NAME} theme export failed:\n{traceback.format_exc()}')
            _send(palette, 'notification', {'type': 'error', 'message': 'Failed to export theme'})

    def _handle_import_theme(self, palette, file_type):
        try:
            dialog = ui.createFileDialog()
            dialog.title = 'Import Theme'
            dialog.filter = 'CSS files (*.css)' if file_type == 'css' else 'Theme files (*.theme.json;*.json)'
            dialog.initialDirectory = THEMES_FOLDER if os.path.isdir(THEMES_FOLDER) else RESOURCES_FOLDER
            if dialog.showOpen() != adsk.core.DialogResults.DialogOK:
                return
            with open(dialog.filename, 'r') as themeFile:
                content = themeFile.read()
            _send(palette, 'theme_imported', {'file_type': file_type, 'content': content})
        except Exception:
            app.log(f'{config.CMD_NAME} theme import failed:\n{traceback.format_exc()}')
            _send(palette, 'notification', {'type': 'error', 'message': 'Failed to import theme'})

    # -- Config manager -------------------------------------------------------
    def _handle_save_as(self, palette, tab, form, rawName):
        try:
            name = _sanitize_config_name(rawName)
        except ValueError:
            _send(palette, 'notification', {'type': 'error', 'message': 'Enter a name for the profile'})
            return
        configUtils.dumpJsonConfig(_config_path(tab, name), form)
        _set_active_config_name(tab, name)
        _send_config_list(palette, tab)
        _send(palette, 'notification', {'type': 'success', 'message': f'Saved as "{name}"'})

    def _handle_update_current(self, palette, tab, form):
        active = _get_active_config_name(tab)
        if not active:
            _send(palette, 'notification', {'type': 'error', 'message': 'No active profile to update, use Save As instead'})
            return
        configUtils.dumpJsonConfig(_config_path(tab, active), form)
        _send(palette, 'notification', {'type': 'success', 'message': f'Updated "{active}"'})

    def _handle_load_config(self, palette, tab, name):
        if not name:
            _send(palette, 'notification', {'type': 'error', 'message': 'Select a profile to load'})
            return
        saved = configUtils.readJsonConfig(_config_path(tab, name))
        if saved is None:
            _send(palette, 'notification', {'type': 'error', 'message': f'Profile "{name}" not found'})
            return
        form = dict(DEFAULTS_BY_TAB[tab])
        form.update(saved)
        _set_active_config_name(tab, name)
        _send(palette, 'set_state', {'tab': tab, 'form': form, 'source': 'load_config'})
        _send_config_list(palette, tab)
        _send(palette, 'notification', {'type': 'success', 'message': f'Loaded "{name}"'})

    def _handle_delete_config(self, palette, tab, name):
        if not name:
            _send(palette, 'notification', {'type': 'error', 'message': 'Select a profile to delete'})
            return
        configUtils.deleteConfigFile(_config_path(tab, name))
        if _get_active_config_name(tab) == name:
            _set_active_config_name(tab, None)
        _send_config_list(palette, tab)
        _send(palette, 'notification', {'type': 'success', 'message': f'Deleted "{name}"'})


class PaletteCloseHandler(adsk.core.UserInterfaceGeneralEventHandler):
    def notify(self, args):
        try:
            palette = ui.palettes.itemById(config.PALETTE_ID)
            if palette:
                _save_palette_geometry(palette)
            # A close before the drawing phase is the user's choice: do not bring it back at the end.
            # Once drawings start, Fusion closes it itself, which is what the restore is for.
            if _run['gen'] is not None and not exporter.drawing_phase_started():
                _run_state['dismissed'] = True
        except Exception:
            app.log(f'{config.CMD_NAME} PaletteCloseHandler failed:\n{traceback.format_exc()}')
