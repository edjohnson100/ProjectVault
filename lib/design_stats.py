"""
Per-design stats scraped while a design is open (during a backup or an attribute scan):
how many Changelog Sidecar entries and milestones it carries, how many attributes it has,
and its newest changelog entry. Stored in design_stats.json (per machine, gitignored),
separate from catalog.json so re-indexing a project never wipes it.

Pure of palette concerns. Reading attributes needs an open document, which is why this only
happens where ProjectVault already opens designs. Designs skipped as up to date keep their
previous stats.

The attribute names mirror D:\\GitHub\\ChangelogSidecar\\config.py (CHANGELOG_GROUP_KEY,
CHANGELOG_NAME_KEY, ARCHIVE_LOG_PREFIX): the active log is one JSON list of
{timestamp, user, note} on the root component; each milestone is another attribute in the
same group named archive_<timestamp>.
"""
import os
import json
import time

from . import datastore

SIDECAR_GROUP = 'EdJ_ChangelogSidecar_Group'
SIDECAR_ACTIVE_NAME = 'EdJ_ChangelogSidecar_Data'
SIDECAR_ARCHIVE_PREFIX = 'archive_'

STATS_NAME = 'design_stats.json'  # lives in the active data folder (see datastore.py)
STATS_VERSION = 1
NOTE_PREVIEW_CHARS = 120


# ------------------------------------------------------------------------------
# Storage
# ------------------------------------------------------------------------------
def load():
    """{file_id: stats dict}. Missing or unreadable file -> empty."""
    try:
        with open(datastore.path(STATS_NAME), 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception:
        return {}
    if not isinstance(data, dict) or data.get('version') != STATS_VERSION:
        return {}
    files = data.get('files')
    return files if isinstance(files, dict) else {}


def save(files):
    """Compact JSON via a temp file so a crash never leaves a half-written file."""
    datastore.prepare_write()
    target = datastore.path(STATS_NAME)
    tmp = target + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'version': STATS_VERSION, 'files': files}, f, separators=(',', ':'))
    os.replace(tmp, target)


def merge_and_save(new_stats):
    """Fold this run's {file_id: stats} into the stored stats. Returns an error string or None."""
    if not new_stats:
        return None
    try:
        files = load()
        files.update(new_stats)
        save(files)
        return None
    except Exception as err:
        return str(err)


# ------------------------------------------------------------------------------
# Scraping
# ------------------------------------------------------------------------------
def _entries(attr):
    """Parse a Sidecar attribute value into a list of entry dicts ([] if unreadable)."""
    try:
        value = json.loads(attr.value)
    except Exception:
        return []
    return [e for e in value if isinstance(e, dict)] if isinstance(value, list) else []


def _count_all_attributes(design):
    """Attributes on the design, the root component and every other component."""
    total = 0
    try:
        total += design.attributes.count
    except Exception:
        pass
    try:
        for comp in design.allComponents:
            total += comp.attributes.count
    except Exception:
        try:
            total += design.rootComponent.attributes.count
        except Exception:
            pass
    return total


def scan_design(design):
    """Read the stats from an open Design. Never raises; returns a plain dict."""
    stats = {'entries': 0, 'milestones': 0, 'archived': 0, 'attrs': 0, 'components': 0,
             'last': None, 'scanned': int(time.time())}
    try:
        root = design.rootComponent
    except Exception:
        return stats

    last_entry = None
    try:
        active = root.attributes.itemByName(SIDECAR_GROUP, SIDECAR_ACTIVE_NAME)
        if active:
            entries = _entries(active)
            stats['entries'] = len(entries)
            if entries:
                last_entry = entries[-1]
    except Exception:
        pass

    try:
        archives = [a for a in root.attributes.itemsByGroup(SIDECAR_GROUP)
                    if a.name.startswith(SIDECAR_ARCHIVE_PREFIX)]
        stats['milestones'] = len(archives)
        archives.sort(key=lambda a: a.name)
        for attr in archives:
            stats['archived'] += len(_entries(attr))
        if last_entry is None and archives:
            archived = _entries(archives[-1])
            if archived:
                last_entry = archived[-1]
    except Exception:
        pass

    if last_entry:
        stats['last'] = {
            'when': str(last_entry.get('timestamp', ''))[:21],  # "YYYY-MM-DD - HH:MM:SS", the time zone tail is dropped
            'user': str(last_entry.get('user', '')),
            'note': str(last_entry.get('note', ''))[:NOTE_PREVIEW_CHARS],
        }

    stats['attrs'] = _count_all_attributes(design)
    try:
        stats['components'] = design.allComponents.count
    except Exception:
        pass
    return stats


# ------------------------------------------------------------------------------
# Search helpers
# ------------------------------------------------------------------------------
def has_changelog(stats):
    return bool(stats) and (stats.get('entries', 0) > 0 or stats.get('milestones', 0) > 0)


def total_entries(stats):
    """Active plus archived entries: the 'how good is this changelog' number."""
    return (stats.get('entries', 0) + stats.get('archived', 0)) if stats else 0
