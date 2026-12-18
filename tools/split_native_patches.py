# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Split OpenMoonRay's changes into a base patch per repository (the Windows build) and a patch per change of the kit's
own (each tools/port_*.py: the MoonRay Source Overrides and the rest), the user, 2026-12-18: "we should streamline the
older overrides into their own patches".

The source tree is the truth (the runtime is built from it). The patches already in features/series.json that were not
split from a script (rotation blur's) are taken off it first where it has them: they stay as they are, after the
others (where it lacks one, it is said, and tools/apply_feature_patches.py puts it in). Each changed
file's difference from the repository's own commit is then cut into its separate changes (difflib's blocks, and an
insertion into runs of lines), and each line given to the change that made it:
  1. the port script its line names ("tools/port_x.py" in a comment);
  2. the one port script that holds the line itself (the script writes it: its lines and its string literals' lines);
  3. the script that first named a Modo identifier or MOONRAY_MODO_ switch the line uses (where several scripts name it,
     git's pickaxe tells which named it first).
A line with none of these goes with the lines before it; a change none of whose lines tells is given by the nearest
line around it that does, or stays in the base. The four Source Overrides of tools/port_source_switches.py are told
apart by their files, and two changes no script made by their files (MoonShine's Toon lines) or their switch (the CL1
pool scale).

The files are then made again change by change - the base, then each change in the order it was first made, then the
series' own patches - and each step written as a patch (git diff of the two states). Checked: all of them applied in
that order with git apply to a clean checkout of each repository's commit give the tree, byte for byte (line endings
aside), and change no other file; nothing is written to patches/ unless they do.

split_native_patches.py [--out folder] [--adopt]   (--adopt: write the checked patches into patches/native-windows)"""
import argparse
import ast
import difflib
import hashlib
import json
import re
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATCHES = ROOT / 'patches/native-windows'
FEATURES = PATCHES / 'features'
REPOS = {'cmake_modules': 'upstream/openmoonray/cmake_modules', 'scene_rdl2': 'upstream/openmoonray/moonray/scene_rdl2',
         'moonray': 'upstream/openmoonray/moonray/moonray', 'mcrt_denoise': 'upstream/openmoonray/moonray/mcrt_denoise',
         'moonshine': 'upstream/openmoonray/moonray/moonshine'}
# A script that converts what the others wrote (every switch's reading) rather than adding a change of its own.
CONVERTERS = {'port_switches_default_on'}
# tools/port_source_switches.py makes four Source Overrides, each in files of its own.
BY_FILE = {'port_source_switches': [('moonray', 'dso/material/UsdPreviewSurface/', 'usd_specular'),
                                    ('moonray', 'lib/rendering/shading/BasicTexture.cc', 'opaque_alpha'),
                                    ('moonray', 'lib/rendering/shading/UdimTexture.cc', 'opaque_alpha'),
                                    ('moonshine', 'lib/material/dwabase/', 'transmission_roughness'),
                                    ('moonray', 'lib/rendering/rndr/RenderContext.cc', 'auto_xpu')]}
# Changes no script made, by their files or by the switch they read, each with the commit that first wrote it.
UNSCRIPTED_FILES = [('moonshine', 'dso/displayfilter/ToonDisplayFilter/', 'toon_lines', '9c7a2c9f')]
UNSCRIPTED_SWITCHES = {'MOONRAY_MODO_CL1_POOL_SCALE': ('cl1_pool_scale', '8671e4fc')}
MIN_KEY = 14
NEAR = 6
MARK = re.compile(r'tools/(port_[a-z0-9_]+)\.py')
IDENT = re.compile(r'\b\w*[Mm]odo\w*\b')
SWITCH = re.compile(r'\bMOONRAY_MODO_[A-Z0-9_]+')
GENERIC = {'moonray_modo', 'MoonRayForModo'}


def remove(path):
    """A folder deleted with what is in it, git's read-only object files too (Windows will not delete those as they are)."""
    def unlock(function, name, *_):
        os.chmod(name, stat.S_IWRITE)
        function(name)
    if Path(path).exists():
        try:
            shutil.rmtree(str(path), onexc=unlock)
        except TypeError:
            shutil.rmtree(str(path), onerror=unlock)


def git(repo, *args, text=False):
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True)
    if done.returncode:
        raise RuntimeError('git %s: %s' % (' '.join(args), done.stderr.decode('utf-8', 'replace')))
    return done.stdout.decode('utf-8', 'surrogateescape') if text else done.stdout


def lines_of(data):
    text = data.decode('utf-8', 'surrogateescape').replace('\r\n', '\n')
    return text.splitlines(keepends=True)


def key(line):
    return re.sub(r'[\s\\"\'`]+', '', line)


def literal_lines(text):
    """The lines of the code a script writes: its string literals' lines (written as Python strings, a line of code
    carries its quotes and a \\n in the script itself)."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    return [line for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)
            for line in node.value.splitlines()]


def symbols_of(text):
    """The Modo identifiers and MOONRAY_MODO_ switches a text names (not the word Modo itself)."""
    return {i for i in IDENT.findall(text) if len(i) > 5 and i not in GENERIC} | set(SWITCH.findall(text))


def changed_files(repo):
    tracked = [f for f in git(repo, 'diff', '--name-only', 'HEAD', text=True).splitlines() if f]
    untracked = [f for f in git(repo, 'ls-files', '--others', '--exclude-standard', text=True).splitlines() if f]
    return sorted(set(tracked) | set(untracked)), set(untracked)


def kept_series():
    """The series' patches that were not split from a script: they stay as they are, after the split ones."""
    series = json.loads((FEATURES / 'series.json').read_text(encoding='utf-8'))
    return [e for e in series['patches'] if not e.get('split')]


def patch_files(patch):
    return re.findall(r'^diff --git a/(\S+) b/', patch.read_text(encoding='utf-8'), re.M)


def without_kept(repo_name):
    """The files the kept patches change, as the tree has them with those of the patches it has taken off again
    ({path: bytes, or None where a kept patch made the file}), and the kept patches the tree lacks."""
    kept = [FEATURES / e['patch'] for e in kept_series() if e['repo'] == REPOS[repo_name]]
    if not kept:
        return {}, []
    repo = ROOT / REPOS[repo_name]
    lacked = []
    work = Path(tempfile.mkdtemp(prefix='split-kept-'))
    try:
        subprocess.run(['git', 'init', '-q', str(work)], check=True)
        touched = sorted({path for patch in kept for path in patch_files(patch)})
        for path in touched:
            (work / path).parent.mkdir(parents=True, exist_ok=True)
            (work / path).write_bytes((repo / path).read_bytes().replace(b'\r\n', b'\n'))
        for patch in reversed(kept):
            off = subprocess.run(['git', '-C', str(work), 'apply', '-R', '--whitespace=nowarn', str(patch.resolve())],
                                 capture_output=True, text=True)
            if off.returncode == 0:
                continue
            on = subprocess.run(['git', '-C', str(work), 'apply', '--check', '--whitespace=nowarn', str(patch.resolve())],
                                capture_output=True, text=True)
            if on.returncode:
                raise RuntimeError('%s neither comes off the tree nor goes on it: %s' % (patch.name, off.stderr.strip()[:300]))
            lacked.insert(0, patch.name)
        return {path: (work / path).read_bytes() if (work / path).is_file() else None for path in touched}, lacked
    finally:
        remove(work)


def first_added(path):
    stamp = subprocess.run(['git', '-C', str(ROOT), 'log', '--diff-filter=A', '--format=%ct', '--', str(path.relative_to(ROOT))],
                           capture_output=True, text=True).stdout.split()
    return int(stamp[-1]) if stamp else 0


def commit_time(commit):
    return int(git(ROOT, 'log', '-1', '--format=%ct', commit, text=True).strip())


def introducer(symbol, names):
    """Of the scripts that name a symbol, the one that named it first (git's pickaxe over tools/port_*.py)."""
    out = subprocess.run(['git', '-C', str(ROOT), 'log', '--reverse', '-S' + symbol, '--format=commit %H', '--name-only',
                          '--', 'tools/port_*.py'], capture_output=True, text=True).stdout
    for line in out.splitlines():
        line = line.strip()
        if line.startswith('tools/port_') and Path(line).stem in names:
            return Path(line).stem
    return None


def owners():
    """The changes lines are given to: each port script (its time, the lines it alone holds, the symbols it named first),
    the parts of a script told apart by file, and the changes no script made; all in the order they were first made."""
    scripts = {}
    for path in sorted((ROOT / 'tools').glob('port_*.py')):
        if path.stem in CONVERTERS:
            continue
        text = path.read_text(encoding='utf-8', errors='replace')
        lines = text.splitlines() + literal_lines(text)
        scripts[path.stem] = {'time': first_added(path), 'keys': {key(l) for l in lines if len(key(l)) >= MIN_KEY},
                              'symbols': symbols_of(text)}
    held = Counter(k for s in scripts.values() for k in s['keys'])
    key_owner = {k: name for name, s in scripts.items() for k in s['keys'] if held[k] == 1}
    namers = defaultdict(set)
    for name, s in scripts.items():
        for symbol in s['symbols']:
            namers[symbol].add(name)
    symbol_owner, shared = {}, 0
    for symbol, names in namers.items():
        if len(names) == 1:
            symbol_owner[symbol] = next(iter(names))
        else:
            shared += 1
            symbol_owner[symbol] = introducer(symbol, names) or min(names, key=lambda n: (scripts[n]['time'], n))
    times = {name: (s['time'], 0, name) for name, s in scripts.items()}
    for script, parts in BY_FILE.items():
        for index, (_, _, part) in enumerate(parts):
            times.setdefault(part, (scripts[script]['time'], index + 1, part))
    for _, _, name, commit in UNSCRIPTED_FILES:
        times[name] = (commit_time(commit), 0, name)
    for switch, (name, commit) in UNSCRIPTED_SWITCHES.items():
        times[name] = (commit_time(commit), 0, name)
        symbol_owner.setdefault(switch, name)
    order = sorted(times, key=lambda n: times[n])
    print('%d scripts, %d lines held by one alone, %d symbols (%d named by several: pickaxe)' % (
        len(scripts), len(key_owner), len(symbol_owner), shared))
    return {'key_owner': key_owner, 'symbol_owner': symbol_owner, 'order': order, 'rank': {n: i for i, n in enumerate(order)}}


def line_owner(line, o, keys=True):
    marks = [m for m in MARK.findall(line) if m in o['rank']]
    if marks:
        return max(marks, key=o['rank'].get)
    if keys:
        k = key(line)
        if len(k) >= MIN_KEY and k in o['key_owner']:
            return o['key_owner'][k]
    named = [o['symbol_owner'][s] for s in symbols_of(line) if s in o['symbol_owner']]
    return max(named, key=o['rank'].get) if named else None


def nearest(new, j1, j2, o):
    """The owner of the nearest line around a change that names one, within NEAR lines."""
    for d in range(1, NEAR + 1):
        for j in (j1 - d, j2 - 1 + d):
            if 0 <= j < len(new) and not j1 <= j < j2:
                found = line_owner(new[j], o, keys=False)
                if found:
                    return found
    return None


def refine(owner, repo_name, path):
    for repo, prefix, part in BY_FILE.get(owner, []):
        if repo == repo_name and path.startswith(prefix):
            return part
    if owner == 'base':
        for repo, prefix, name, _ in UNSCRIPTED_FILES:
            if repo == repo_name and path.startswith(prefix):
                return name
    return owner


def blocks_of(old, new, o, repo_name, path):
    blocks = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        mine = [line_owner(line, o) for line in new[j1:j2]]
        if tag == 'insert' and any(mine):
            # Each line without an owner of its own goes with the one before it (the first ones with the first after).
            last, filled = None, []
            for found in mine:
                last = found or last
                filled.append(last)
            first = next(x for x in filled if x)
            filled = [x or first for x in filled]
            runs = []
            for offset, found in enumerate(filled):
                if runs and runs[-1][2] == found:
                    runs[-1][1] = j1 + offset + 1
                else:
                    runs.append([j1 + offset, j1 + offset + 1, found])
            for a, b, found in runs:
                blocks.append({'old': (i1, i1), 'new': (a, b), 'owner': found})
            continue
        votes = Counter(x for x in mine if x)
        if votes:
            best = max(votes.values())
            owner = max((x for x in votes if votes[x] == best), key=o['rank'].get)
        else:
            owner = nearest(new, j1, j2, o)
        blocks.append({'old': (i1, i2), 'new': (j1, j2), 'owner': owner or 'base'})
    for b in blocks:
        b['owner'] = refine(b['owner'], repo_name, path)
    return blocks


def split():
    o = owners()
    plan = {'repos': {}, 'order': ['base'] + o['order'], 'lacked': []}
    for repo_name, rel in REPOS.items():
        repo = ROOT / rel
        files, untracked = changed_files(repo)
        before_kept, lacked = without_kept(repo_name)
        plan['lacked'] += ['%s (%s)' % (name, repo_name) for name in lacked]
        held = {}
        for path in files:
            if path in before_kept:
                new_data = before_kept[path]
                if new_data is None:
                    continue
            elif (repo / path).is_file():
                new_data = (repo / path).read_bytes()
            else:
                raise RuntimeError('%s: %s is deleted in the tree; not handled' % (repo_name, path))
            old_data = b'' if path in untracked else git(repo, 'show', 'HEAD:' + path)
            if b'\0' in new_data[:8000] or b'\0' in old_data[:8000]:
                raise RuntimeError('%s: %s is binary; not handled' % (repo_name, path))
            old, new = lines_of(old_data), lines_of(new_data)
            if old == new:
                continue
            held[path] = {'old': old, 'new': new, 'blocks': blocks_of(old, new, o, repo_name, path), 'created': path in untracked}
        plan['repos'][repo_name] = held
    return plan


def state(entry, owners):
    """A file with the changes of the owners given made, the others not."""
    out, at = [], 0
    old, new = entry['old'], entry['new']
    for b in entry['blocks']:
        i1, i2 = b['old']
        j1, j2 = b['new']
        out += old[at:i1]
        out += new[j1:j2] if b['owner'] in owners else old[i1:i2]
        at = i2
    out += old[at:]
    return out


def patch_name(owner, repo_name):
    if owner == 'base':
        return '%s.patch' % repo_name
    short = owner[len('port_'):] if owner.startswith('port_') else owner
    return '%s.%s.patch' % (short.replace('_', '-'), repo_name)


def write_patches(plan, out):
    """The base and each owner's patch for each repository, from the states before and after it (git diff --no-index)."""
    written = {}
    work = Path(tempfile.mkdtemp(prefix='split-patches-'))
    try:
        for repo_name, held in plan['repos'].items():
            done = set()
            for owner in plan['order']:
                touched = [p for p, e in held.items() if any(b['owner'] == owner for b in e['blocks'])]
                if not touched:
                    done.add(owner)
                    continue
                before, after = work / 'k0', work / 'k1'
                for folder in (before, after):
                    if folder.exists():
                        remove(folder)
                    folder.mkdir()
                for path in touched:
                    entry = held[path]
                    was = state(entry, done)
                    now = state(entry, done | {owner})
                    created = entry['created'] and not any(b['owner'] in done for b in entry['blocks'])
                    if not created:
                        (before / path).parent.mkdir(parents=True, exist_ok=True)
                        (before / path).write_bytes(''.join(was).encode('utf-8', 'surrogateescape'))
                    (after / path).parent.mkdir(parents=True, exist_ok=True)
                    (after / path).write_bytes(''.join(now).encode('utf-8', 'surrogateescape'))
                done.add(owner)
                diff = subprocess.run(['git', 'diff', '--no-index', '--no-ext-diff', '--binary', 'k0', 'k1'], cwd=str(work),
                                      capture_output=True).stdout.decode('utf-8', 'surrogateescape')
                diff = diff.replace(' a/k0/', ' a/').replace(' b/k1/', ' b/').replace('--- a/k0/', '--- a/').replace('+++ b/k1/', '+++ b/')
                diff = re.sub(r'^diff --git a/k0/', 'diff --git a/', diff, flags=re.M)
                diff = re.sub(r'^diff --git a/k1/', 'diff --git a/', diff, flags=re.M)
                diff = re.sub(r'^(diff --git a/\S+) b/k[01]/', r'\1 b/', diff, flags=re.M)
                name = patch_name(owner, repo_name)
                target = out / ('base' if owner == 'base' else 'features') / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(diff.encode('utf-8', 'surrogateescape'))
                written.setdefault(owner, []).append({'repo': repo_name, 'patch': name, 'files': len(touched),
                                                      'changes': sum(1 for e in held.values() for b in e['blocks'] if b['owner'] == owner)})
    finally:
        remove(work)
    return written


def check(plan, written, out):
    """Each repository's commit checked out clean and its base and each split patch applied in order: the tree's changed
    files (without the series' own patches), byte for byte (line endings aside), and no other file changed; then the
    series' own patches go on after them. Returns what is wrong."""
    wrong = []
    work = Path(tempfile.mkdtemp(prefix='split-check-'))
    try:
        for repo_name, rel in REPOS.items():
            repo = ROOT / rel
            clean = work / repo_name
            subprocess.run(['git', '-c', 'core.autocrlf=false', 'clone', '-q', '--no-checkout', str(repo), str(clean)], check=True)
            subprocess.run(['git', '-C', str(clean), '-c', 'core.autocrlf=false', 'checkout', '-q',
                            git(repo, 'rev-parse', 'HEAD', text=True).strip()], check=True)
            steps = [out / ('base' if owner == 'base' else 'features') / e['patch']
                     for owner in plan['order'] for e in written.get(owner, []) if e['repo'] == repo_name]
            for patch in steps:
                done = subprocess.run(['git', '-C', str(clean), 'apply', '--whitespace=nowarn', str(patch.resolve())],
                                      capture_output=True, text=True)
                if done.returncode:
                    wrong.append('%s does not apply: %s' % (patch.name, done.stderr.strip()[:300]))
            held = plan['repos'][repo_name]
            for path, entry in held.items():
                got = (clean / path).read_bytes().decode('utf-8', 'surrogateescape').replace('\r\n', '\n') if (clean / path).is_file() else None
                if got != ''.join(entry['new']):
                    wrong.append('%s/%s differs' % (repo_name, path))
            made, _ = changed_files(clean)
            for path in sorted(set(made) - set(held)):
                wrong.append('%s/%s changed by the patches, not in the tree' % (repo_name, path))
            for e in kept_series():
                if e['repo'] == rel:
                    done = subprocess.run(['git', '-C', str(clean), 'apply', '--whitespace=nowarn', str((FEATURES / e['patch']).resolve())],
                                          capture_output=True, text=True)
                    if done.returncode:
                        wrong.append('%s does not apply after the split ones: %s' % (e['patch'], done.stderr.strip()[:300]))
    finally:
        remove(work)
    return wrong


def commit_of(owner):
    for _, _, name, commit in UNSCRIPTED_FILES:
        if name == owner:
            return commit
    for name, commit in UNSCRIPTED_SWITCHES.values():
        if name == owner:
            return commit
    return None


def script_of(owner):
    if owner.startswith('port_'):
        return 'tools/%s.py' % owner
    for script, parts in BY_FILE.items():
        if any(part == owner for _, _, part in parts):
            return 'tools/%s.py' % script
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT / 'test-results/patch-split')
    parser.add_argument('--adopt', action='store_true')
    a = parser.parse_args()
    if a.out.exists():
        remove(a.out)
    a.out.mkdir(parents=True)
    plan = split()
    written = write_patches(plan, a.out)
    (a.out / 'split.json').write_text(json.dumps({'order': plan['order'], 'patches': written}, indent=1), encoding='utf-8')
    for owner in plan['order']:
        for entry in written.get(owner, []):
            print('%-36s %-12s %4d files %5d changes' % (owner, entry['repo'], entry['files'], entry['changes']))
    wrong = check(plan, written, a.out)
    if wrong:
        print('NOT THE TREE:')
        for line in wrong[:40]:
            print('  ' + line)
        return 1
    print('checked: the base and the split patches give the tree, byte for byte (line endings aside); the series\' own go on after them')
    if plan['lacked']:
        print('THE TREE LACKS: %s (tools/apply_feature_patches.py puts them in)' % ', '.join(plan['lacked']))
    if a.adopt:
        adopt(plan, written, a.out)
    return 0


def adopt(plan, written, out):
    """The checked patches into patches/native-windows: each repository's base in place of its patch (none where
    nothing is left in it), the others in features/ before the series' own, in order, in series.json; sources.json's
    patch hashes brought up to date."""
    sources_path = PATCHES / 'sources.json'
    sources = json.loads(sources_path.read_text(encoding='utf-8'))
    bases = {entry['repo'] for entry in written.get('base', [])}
    for repo_name in REPOS:
        target = PATCHES / ('%s.patch' % repo_name)
        entry = sources['repositories'].get(repo_name, {})
        if repo_name in bases:
            shutil.copy2(str(out / 'base' / target.name), str(target))
            entry['patch'] = 'patches/native-windows/' + target.name
            entry['patch_sha256'] = hashlib.sha256(target.read_bytes()).hexdigest()
        else:
            if target.exists():
                target.unlink()
            entry.pop('patch', None)
            entry.pop('patch_sha256', None)
    sources_path.write_text(json.dumps(sources, indent=2) + '\n', encoding='utf-8')
    series_path = FEATURES / 'series.json'
    series = json.loads(series_path.read_text(encoding='utf-8'))
    for entry in series['patches']:
        if entry.get('split') and (FEATURES / entry['patch']).exists():
            (FEATURES / entry['patch']).unlink()
    made = []
    for owner in plan['order'][1:]:
        for entry in written.get(owner, []):
            shutil.copy2(str(out / 'features' / entry['patch']), str(FEATURES / entry['patch']))
            item = {'patch': entry['patch'], 'repo': REPOS[entry['repo']]}
            if script_of(owner):
                item['script'] = script_of(owner)
            if commit_of(owner):
                item['commit'] = commit_of(owner)
            item['split'] = True
            made.append(item)
    series['patches'] = made + kept_series()
    series_path.write_text(json.dumps(series, indent=2) + '\n', encoding='utf-8')
    print('adopted: %d base patches, %d split feature patches, %d of the series\' own kept after them' % (
        len(bases), len(made), len(kept_series())))


if __name__ == '__main__':
    sys.exit(main())
