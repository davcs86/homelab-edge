#!/usr/bin/env python3
"""Summarises `ansible-playbook --check --diff` output from the ansible.posix.json stdout callback as the tasks that would
change something: one line per changed task (host, play, task name, task file). No result content is ever printed.

usage: plan-report.py [--allow FILE] [CALLBACK_JSON]   (standard input without CALLBACK_JSON)

Allow-list lines are `<role> : <task name>  # <reason>`, matched exactly against the task name Ansible prints; a line
without a reason is refused, and an entry that matched no changed task is reported as stale.
Exit 0: nothing changed, or only allowed tasks. 1: a task not allowed changed, or an entry is stale.
2: the input or the allow-list is unusable, or a host failed or was unreachable, so the plan is incomplete."""
import argparse
import json
import sys


class Unusable(Exception):
    pass


def read_allow(text):
    """[(line number, entry, reason)] from the allow-list text."""
    entries = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        entry, _, reason = line.partition("#")
        if not entry.strip() or not reason.strip():
            raise Unusable(f"allow-list line {n}: an entry needs a task and a reason after '#'")
        entries.append((n, entry.strip(), reason.strip()))
    return entries


def task_file(path):
    """The task file relative to the repository, with its line: the path is the runner's absolute path."""
    for marker in ("/roles/", "/playbooks/"):
        at = path.rfind(marker)
        if at >= 0:
            return path[at + 1:]
    return path or "-"


def changed_tasks(data):
    """[(host, play, task, file)] for each host result that reports changed, in play order."""
    if not isinstance(data, dict) or not isinstance(data.get("plays"), list) or not isinstance(data.get("stats"), dict):
        raise Unusable("not ansible.posix.json callback output (no plays or stats)")
    if not data["stats"]:
        raise Unusable("no host ran")
    out = []
    for play in data["plays"]:
        try:
            play_name = play["play"]["name"]
            for t in play["tasks"]:
                name, path, hosts = t["task"]["name"], t["task"].get("path", ""), t["hosts"]
                for host, res in hosts.items():
                    if not isinstance(res, dict):
                        raise Unusable(f"a result of task {name!r} is not a mapping")
                    if res.get("changed") is True:
                        out.append((host, play_name, name, task_file(path)))
        except (KeyError, TypeError, AttributeError):
            raise Unusable("a play or task lacks its name, tasks or hosts") from None
    return out


def incomplete(stats):
    """Hosts with a failure that no rescue handled, or that were unreachable."""
    bad = []
    for host, s in sorted(stats.items()):
        if not isinstance(s, dict):
            raise Unusable(f"stats of {host} are not a mapping")
        if s.get("failures", 0) or s.get("unreachable", 0):
            bad.append(f"{host} (failed {s.get('failures', 0)}, unreachable {s.get('unreachable', 0)})")
    return bad


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--allow", help="allow-list file")
    p.add_argument("callback_json", nargs="?", help="callback output (default: standard input)")
    a = p.parse_args(argv)
    try:
        try:
            allow = read_allow(open(a.allow, encoding="utf-8").read()) if a.allow else []
            raw = open(a.callback_json, encoding="utf-8").read() if a.callback_json else sys.stdin.read()
        except OSError as e:
            raise Unusable(f"cannot read {e.filename}: {e.strerror}") from None
        try:
            data = json.loads(raw)
        except ValueError:
            raise Unusable("the input is not one JSON document (set ANSIBLE_STDOUT_CALLBACK=ansible.posix.json)") from None
        changes = changed_tasks(data)
        failed = incomplete(data["stats"])
    except Unusable as e:
        print(f"plan-report: {e}", file=sys.stderr)
        return 2
    allowed = {entry for _, entry, _ in allow}
    for host, play, name, path in changes:
        print(f"{'ALLOWED' if name in allowed else 'CHANGED'} {host} | {play} | {name} | {path}")
    if failed:
        print(f"plan-report: plan incomplete, so it proves nothing: {', '.join(failed)}", file=sys.stderr)
        return 2
    names = {name for _, _, name, _ in changes}
    stale = [(n, entry) for n, entry, _ in allow if entry not in names]
    for n, entry in stale:
        print(f"STALE {entry} (allow-list line {n})")
    not_allowed = [c for c in changes if c[2] not in allowed]
    print(f"plan: {len(changes)} changed, {len(changes) - len(not_allowed)} allowed, {len(not_allowed)} not allowed, "
          f"{len(stale)} stale allow-list entries")
    return 1 if not_allowed or stale else 0


if __name__ == "__main__":
    sys.exit(main())
