"""Offline, reversible installer. Never changes executables, DLLs or game manifests."""
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import uuid
from archive_patch import transform, read_json, sha
from luajit_base import need
from platform_windows import ensure_closed, mutation_lock

VERSION = "0.2.5-diagnostic"
STATE = ".aniimo-client-tweaks"
BASES = tuple(Path(data) / sub / "cvs/res/lua"
              for data in ("Aniimo_Data", "worldx_Data")
              for sub in ("StreamingAssets", ""))
ALLOWED = {str(base / ("LuaScripts."+ext)).replace("\\", "/")
           for base in BASES for ext in ("xdf", "xdt")}


def digest_file(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024*1024), b""):
            h.update(b)
    return h.hexdigest()


def game_root(path):
    root = Path(path).resolve(strict=True)
    need(root.is_dir() and (root / "Aniimo.exe").is_file(), "Select the game folder containing Aniimo.exe.")
    return root


def patch_inputs(root):
    source_root = root / "modding/tools/Aniimor/client"
    xlua_path = root / "Aniimo_Data/Plugins/x86_64/xlua.dll"
    need(source_root.is_dir(), "Audited Aniimor source tree is missing from modding/tools.")
    need(xlua_path.is_file(), "Aniimo xLua runtime is missing.")
    return source_root, xlua_path


def safe(root, relative):
    relative = str(relative).replace("\\", "/")
    need(relative and not relative.startswith("/") and ":" not in relative
         and all(p not in ("", ".", "..") for p in relative.split("/")), "Invalid relative file path.")
    path = root / relative
    for p in (path, *path.parents):
        if p.exists() or p.is_symlink():
            need(not p.is_symlink() and not (getattr(p.lstat(), "st_file_attributes", 0) & 0x400),
                 "Links inside the game/backup directories are unsupported: " + str(p))
        if p == root:
            break
    return path


def write_atomic(path, data, expected=None, create_only=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".acaf-" + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("xb") as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        if expected:
            need(digest_file(tmp) == expected, "Temporary file verification failed.")
        if create_only:
            # Windows rename does not replace an existing destination.
            need(not path.exists(), "Backup destination already exists.")
            os.rename(tmp, path)
        else:
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def journal(root, doc):
    payload = (json.dumps(doc, indent=2) + "\n").encode("utf-8")
    write_atomic(safe(root, STATE + "/active.json"), payload)


def load_journal(root):
    file = safe(root, STATE + "/active.json")
    if not file.exists():
        return None
    need(file.stat().st_size < 1024*1024, "Oversized backup manifest.")
    doc = read_json(file.read_bytes())
    need(doc.get("schema") == 1 and re.fullmatch(r"[0-9a-f]{32}", doc.get("generation", ""))
         and doc.get("status") in ("prepared", "installed", "restored", "rolled_back"), "Invalid backup manifest.")
    records = doc.get("files", [])
    need(isinstance(records, list) and 0 < len(records) <= len(ALLOWED), "Invalid backup file list.")
    seen = set()
    for r in records:
        need(isinstance(r, dict) and r.get("relative") in ALLOWED and r["relative"] not in seen,
             "Invalid or duplicate backup path.")
        seen.add(r["relative"])
        need(all(re.fullmatch(r"[0-9a-f]{64}", r.get(k, "")) for k in ("before", "after")), "Invalid backup hashes.")
    return doc


def backup_path(root, doc, record):
    return safe(root, STATE + "/backups/" + doc["generation"] + "/" + record["relative"])


@dataclass
class Change:
    relative: str
    before: str
    after: str
    data: bytes


def plan(root):
    root = game_root(root)
    changes, details, recognized = [], [], []
    source_root, xlua_path = patch_inputs(root)
    for base in BASES:
        archive, index = safe(root, base / "LuaScripts.xdf"), safe(root, base / "LuaScripts.xdt")
        if not archive.exists() and not index.exists():
            continue
        need(archive.is_file() and index.is_file(), "Incomplete resource pair: " + str(base))
        original_archive, original_index = archive.read_bytes(), index.read_bytes()
        new_archive, new_index, detail = transform(
            original_archive, original_index, source_root, xlua_path
        )
        detail["resource"] = base.as_posix()
        details.append(detail)
        for path, before, after in ((archive, original_archive, new_archive), (index, original_index, new_index)):
            rel = path.relative_to(root).as_posix()
            recognized.append(rel)
            if before != after:
                changes.append(Change(rel, sha(before), sha(after), after))
    need(details, "No supported Aniimo Lua resource archives were found.")
    return root, changes, details, recognized


def fresh_generation_allowed(root, doc, changes, details, recognized):
    # A game update must have replaced ALL recorded files and BOTH hooks in
    # every resource pair. New backups always capture the current game build.
    return (all(d['state'] == 'patched' for d in details)
            and {c.relative for c in changes} == set(recognized)
            and {r['relative'] for r in doc['files']} == set(recognized)
            and all(safe(root,r['relative']).is_file()
                    and digest_file(safe(root,r['relative'])) != r['after'] for r in doc['files']))



def known_repair(root, doc, changes, details):
    """Repair only exact recorded before->after files; retain the backup baseline."""
    if not doc or doc['status'] != 'installed' or not changes:
        return False
    if any(d['state'] not in ('patched', 'equal') for d in details):
        return False
    records = {r['relative']:r for r in doc['files']}
    for c in changes:
        r = records.get(c.relative)
        if not r or (c.before,c.after) != (r['before'],r['after']):
            return False
        source = backup_path(root,doc,r)
        if not source.is_file() or digest_file(source) != r['before']:
            return False
    return True


def repair_known(root, doc, changes, details):
    # plan() already validated every present archive/index, including resources
    # that another mod changed and which this repair must leave untouched.
    need(known_repair(root,doc,changes,details), 'Repair no longer matches verified backups.')
    records = {r['relative']:r for r in doc['files']}
    written = []
    try:
        for c in changes:
            ensure_closed(root)
            dest = safe(root,c.relative)
            need(digest_file(dest) == c.before, 'Game files changed during repair.')
            write_atomic(dest,c.data,c.after)
            written.append(c)
        need(all(digest_file(safe(root,c.relative)) == c.after for c in changes),
             'Repair verification failed.')
    except BaseException:
        errors = []
        for c in reversed(written):
            try:
                dest = safe(root,c.relative)
                source = backup_path(root,doc,records[c.relative])
                need(digest_file(dest) == c.after and digest_file(source) == c.before,
                     'External change during repair rollback.')
                write_atomic(dest,source.read_bytes(),c.before)
            except Exception as exc:
                errors.append(str(exc))
        if errors:
            raise RuntimeError('Repair rollback incomplete. Keep the game closed. ' + '; '.join(errors))
        raise
    return {'state':'repaired','files_changed':len(changes),'resources':details}


def check(root):
    root = game_root(root)
    doc = load_journal(root)
    if doc and doc["status"] in ("prepared", "installed"):
        paths = [safe(root, r["relative"]) for r in doc["files"]]
        hashes = [digest_file(p) if p.is_file() else None for p in paths]
        if doc['status'] == 'prepared':
            return {"version":VERSION,"state":"recovery_required","resources":doc["resources"]}
    root, changes, details, recognized = plan(root)
    if known_repair(root,doc,changes,details):
        return {"version":VERSION,"state":"repair_available","files_to_change":len(changes),"resources":details}
    if not changes:
        return {"version":VERSION,"state":"already_equal","files_to_change":0,"resources":details}
    state = "compatible" if changes else "already_equal"
    if doc and doc["status"] in ("prepared", "installed"):
        state = "installed" if all(h == r["after"] for h, r in zip(hashes, doc["files"])) else "game_updated_or_modified"
        if state == "installed" and doc.get("tool_version") != VERSION and changes:
            state = "upgrade_required"
        elif doc['status'] == 'installed' and changes and fresh_generation_allowed(root,doc,changes,details,recognized):
            state = "updated_reinstall_ready"
    return {"version": VERSION, "state": state, "files_to_change": len(changes), "resources": details}



def finish_install(root, result):
    """Remove only verified obsolete generations of THIS mod after success."""
    removed = 0
    warnings = []
    try:
        doc = load_journal(root)
        if not doc or doc['status'] != 'installed':
            return result
        # Never prune anything unless the complete active uninstall backup works.
        for record in doc['files']:
            source = backup_path(root,doc,record)
            need(source.is_file() and digest_file(source) == record['before'],
                 'Active uninstall backup is missing or damaged; old backups kept.')
        history = safe(root,STATE+'/history')
        if not history.exists():
            return result
        for item in sorted(history.iterdir()):
            generation = item.stem
            if item.suffix != '.json' or not re.fullmatch(r'[0-9a-f]{32}',generation) or generation == doc['generation']:
                continue
            try:
                item = safe(root,STATE+'/history/'+item.name)
                need(item.is_file() and item.stat().st_size < 1024*1024, 'Invalid old manifest.')
                old = read_json(item.read_bytes())
                need(isinstance(old,dict) and old.get('schema') == 1 and old.get('generation') == generation
                     and old.get('status') in ('installed','restored','rolled_back'), 'Unresolved old generation.')
                records = old.get('files')
                need(isinstance(records,list) and 0 < len(records) <= len(ALLOWED), 'Invalid old backup list.')
                paths = []
                for record in records:
                    need(isinstance(record,dict) and record.get('relative') in ALLOWED
                         and isinstance(record.get('before'),str)
                         and re.fullmatch(r'[0-9a-f]{64}',record['before']), 'Invalid old backup record.')
                    source = backup_path(root,old,record)
                    need(source.is_file() and digest_file(source) == record['before'], 'Old backup is unknown or damaged.')
                    paths.append(source)
                need(len(set(paths)) == len(paths), 'Duplicate old backup path.')
                generation_dir = safe(root,STATE+'/backups/'+generation)
                # Delete known files individually, never recursively remove a
                # computed directory or follow links into another directory.
                ensure_closed(root)
                need(load_journal(root) == doc, 'Active backup changed during cleanup.')
                for source,record in zip(paths,records):
                    source = safe(root,source.relative_to(root))
                    need(digest_file(source) == record['before'], 'Old backup changed during cleanup.')
                    source.unlink()
                # Only empty directories are removed. Unrecognized contents stay.
                parents = {parent for source in paths for parent in source.parents
                           if parent == generation_dir or generation_dir in parent.parents}
                for directory in sorted(parents,key=lambda p:len(p.parts),reverse=True):
                    safe(root,directory.relative_to(root))
                    try: directory.rmdir()
                    except OSError: pass
                item.unlink()
                removed += 1
            except (OSError,ValueError,RuntimeError) as exc:
                warnings.append(str(exc))
    except (OSError,ValueError,RuntimeError) as exc:
        warnings.append(str(exc))
    result['obsolete_generations_removed'] = removed
    if warnings:
        result['cleanup_warnings'] = warnings
    return result



def reinstall_present(root):
    """Rewrite a fully applied fix without restoring any whole-archive backup.

    Each replacement equals the verified current file. A failed/interrupted
    write therefore leaves the same content, including any other installed mod.
    The original uninstall baseline and its journal are deliberately retained.
    """
    doc = load_journal(root)
    need(doc is not None and doc['status'] == 'installed',
         'The fix is present but its active uninstall backup is missing. Reinstallation stopped.')
    for record in doc['files']:
        source = backup_path(root,doc,record)
        need(source.is_file() and digest_file(source) == record['before'],
             'A required uninstall backup is missing or damaged. Reinstallation stopped.')
    replacements, details = [], []
    source_root, xlua_path = patch_inputs(root)
    recorded = {r['relative'] for r in doc['files']}
    for base in BASES:
        archive, index = safe(root,base/'LuaScripts.xdf'), safe(root,base/'LuaScripts.xdt')
        if not archive.exists() and not index.exists():
            continue
        need(archive.is_file() and index.is_file(), 'Incomplete resource pair.')
        before_archive, before_index = archive.read_bytes(), index.read_bytes()
        patched_archive, patched_index, detail = transform(
            before_archive, before_index, source_root, xlua_path
        )
        need(detail['state'] == 'equal' and patched_archive == before_archive
             and patched_index == before_index, 'Resources changed before reinstallation. Try Install fix again.')
        detail['resource'] = base.as_posix()
        # A backup for different target scripts must not become the uninstall
        # baseline. A changed build number alone is not an incompatibility.
        prior = next((r for r in doc['resources'] if r.get('resource') == base.as_posix()),None)
        need(prior is not None and prior.get('after') == detail.get('after'),
             'The existing backup belongs to another script/game version. Reinstallation stopped.')
        details.append(detail)
        for path,data in ((archive,patched_archive),(index,patched_index)):
            relative = path.relative_to(root).as_posix()
            need(relative in recorded, 'No uninstall backup exists for this resource.')
            replacements.append((path,data,sha(data)))
    need(details, 'No resource pairs found.')
    need({p.relative_to(root).as_posix() for p,_,_ in replacements} == recorded,
         'The resource layout differs from the uninstall backup.')
    need(load_journal(root) == doc, 'Backup journal changed during reinstallation.')
    for path,data,digest in replacements:
        ensure_closed(root)
        need(digest_file(path) == digest, 'A game resource changed during reinstallation.')
        write_atomic(path,data,digest)
    need(all(digest_file(path) == digest for path,_,digest in replacements),
         'Reinstallation verification failed.')
    return {'state':'reinstalled','files_rewritten':len(replacements),'resources':details}



def retained_backups(root, doc, changes, details, recognized):
    """Carry forward valid backups of still-patched resource copies after an update.

    Different resource copies may legitimately be updated at different times.
    Changed, original copies get fresh backups. Already-patched copies retain
    their own exact uninstall baseline, never a backup of an installed patch.
    """
    if not doc or doc['status'] != 'installed' or not changes:
        return []
    if not all(d['state'] in ('patched','equal') for d in details):
        return []
    retained=[]
    for detail in details:
        if detail['state'] != 'equal':continue
        prior=next((d for d in doc['resources'] if d.get('resource')==detail['resource']),None)
        need(prior is not None and prior.get('after') == detail.get('after'),
             'An existing patch does not match its uninstall backup. No files changed.')
        for ext in ('xdf','xdt'):
            relative=detail['resource']+'/LuaScripts.'+ext
            record=next((r for r in doc['files'] if r['relative']==relative),None)
            need(record is not None, 'A patched resource has no uninstall backup.')
            source=backup_path(root,doc,record)
            need(source.is_file() and digest_file(source)==record['before'],
                 'A required uninstall backup is missing or damaged.')
            retained.append((dict(record),source))
    if retained:
        need({c.relative for c in changes}.isdisjoint(r['relative'] for r,_ in retained)
             and {c.relative for c in changes}|{r['relative'] for r,_ in retained}==set(recognized),
             'Incomplete per-resource backup plan.')
    return retained


def install(root):
    with mutation_lock():
        root = game_root(root)
        ensure_closed(root)
        old_doc = load_journal(root)
        if old_doc and old_doc["status"] == "prepared":
            raise RuntimeError("Interrupted installation: Restore first, then install again.")
        root, changes, details, recognized = plan(root)
        if not changes:
            return finish_install(root, reinstall_present(root))
        if known_repair(root,old_doc,changes,details):
            repair_known(root,old_doc,changes,details)
            return finish_install(root, reinstall_present(root))
        retained = retained_backups(root,old_doc,changes,details,recognized)
        if old_doc and old_doc["status"] == "installed" and not retained:
            need(fresh_generation_allowed(root,old_doc,changes,details,recognized),
                 "Previous client-tweaks patch or incomplete update detected. No files changed. "
                 "On an unchanged game, remove the previous fix first. After a game update, "
                 "finish updating/repairing the game; do not restore old resource backups.")
        elif not retained:
            need(all(d['state'] == 'patched' for d in details),
                 "Mixed twining hooks detected. Restore the matching previous mod or repair the game before installing.")
        needed = sum(len(c.data) for c in changes) * 2 + sum(p.stat().st_size for _,p in retained) + 32*1024*1024
        need(shutil.disk_usage(root).free >= needed, "Insufficient free space for verified backups and replacement files.")
        doc = {"schema": 1, "tool_version": VERSION, "generation": uuid.uuid4().hex,
               "created_utc": datetime.now(timezone.utc).isoformat(), "status": "prepared",
               "files": [{"relative": c.relative, "before": c.before, "after": c.after} for c in changes],
               "resources": details}
        for c, r in zip(changes, doc["files"]):
            original = safe(root, c.relative).read_bytes()
            need(sha(original) == c.before, "Game files changed while preparing. Try again with the launcher closed.")
            write_atomic(backup_path(root, doc, r), original, c.before, create_only=True)
        for record,source in retained:
            original=source.read_bytes()
            need(sha(original)==record['before'], 'Carried backup changed during preparation.')
            write_atomic(backup_path(root,doc,record),original,record['before'],create_only=True)
            doc['files'].append(record)
        # The durable manifest exists before any game resource can change.
        if old_doc:
            write_atomic(safe(root, STATE + "/history/" + old_doc["generation"] + ".json"),
                         json.dumps(old_doc, indent=2).encode("utf-8"))
        journal(root, doc)
        written = []
        try:
            for i, c in enumerate(changes):
                ensure_closed(root)
                dest = safe(root, c.relative)
                need(digest_file(dest) == c.before, "A game resource changed during installation.")
                write_atomic(dest, c.data, c.after)
                written.append(i)
            need(all(digest_file(safe(root, c.relative)) == c.after for c in changes), "Final file verification failed.")
            doc["status"] = "installed"
            journal(root, doc)
        except BaseException:
            errors = []
            for i in written:
                r = doc["files"][i]
                try:
                    dest = safe(root, r["relative"])
                    need(digest_file(dest) == r["after"], "External change: refusing automatic rollback.")
                    source = backup_path(root, doc, r)
                    need(digest_file(source) == r["before"], "Backup corrupted during rollback.")
                    write_atomic(dest, source.read_bytes(), r["before"])
                except Exception as exc:
                    errors.append(str(exc))
            doc["status"] = "prepared" if errors else "rolled_back"
            try:
                journal(root, doc)
            except OSError:
                pass
            if errors:
                raise RuntimeError("Rollback incomplete. Do not launch the game; use Restore. " + "; ".join(errors))
            raise
        return finish_install(root, {"state": "installed", "files_changed": len(changes), "resources": details})


def restore(root):
    with mutation_lock():
        root = game_root(root)
        ensure_closed(root)
        doc = load_journal(root)
        if doc is None:
            raise RuntimeError("No backups from Aniimo Client Tweaks were found.")
        records = doc["files"]

        def source_record(record, current):
            if current == record["before"]:
                return None
            name = Path(record["relative"]).name
            candidates = [
                other for other in records
                if Path(other["relative"]).name == name and other["after"] == current
            ]
            need(candidates and len({candidate["before"] for candidate in candidates}) == 1,
                 "Game updated or another mod changed a resource. Refusing to overwrite it with an old backup.")
            return candidates[0]

        # Aniimo may synchronize a newer primary resource over the secondary copy.
        # Restore that copied resource from the backup belonging to the matching
        # patched hash, rather than writing the secondary copy's stale old build.
        plan = []
        for record in records:
            dest = safe(root, record["relative"])
            need(dest.is_file(), "A game resource is missing.")
            current = digest_file(dest)
            source_record_for_dest = source_record(record, current)
            if source_record_for_dest is None:
                plan.append((record, None, record["before"]))
                continue
            source = backup_path(root, doc, source_record_for_dest)
            need(source.is_file() and digest_file(source) == source_record_for_dest["before"],
                 "A required backup is missing or damaged.")
            plan.append((record, source_record_for_dest, source_record_for_dest["before"]))

        changed = 0
        for record, source_record_for_dest, expected in plan:
            ensure_closed(root)
            dest = safe(root, record["relative"])
            current = digest_file(dest)
            if source_record_for_dest is not None:
                need(current == source_record_for_dest["after"], "Game files changed during restoration.")
                source = backup_path(root, doc, source_record_for_dest)
                original = source.read_bytes()
                need(sha(original) == expected, "Backup changed during restoration.")
                write_atomic(dest, original, expected)
                changed += 1
        need(all(digest_file(safe(root, record["relative"])) == expected
                 for record, _, expected in plan), "Restoration verification failed.")
        doc["status"] = "restored"
        journal(root, doc)
        return {"state": "restored", "files_changed": changed}

