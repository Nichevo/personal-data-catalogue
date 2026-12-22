"""Settings: your name, backups, the pace of SQL Server queries, note re-checks, timings."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from pdcat import backup, pacing
from pdcat.store import Catalogue

from .common import size_label


def settings_page(cat: Catalogue) -> None:
    st.title("Settings")
    st.caption("Stored in the catalogue file itself, so they travel with it.")

    st.subheader("You")
    with st.form("settings-you"):
        author = st.text_input("Your name on notes", value=cat.setting("author", "") or "",
                               placeholder=cat.author(),
                               help="Shown on your notes, and on notes you share with colleagues.")
        if st.form_submit_button("Save"):
            cat.set_setting("author", author.strip())
            st.toast("Saved")

    backups_section(cat)
    schedule_section(cat)
    review_section(cat)

    st.subheader("SQL Server: pace and limits")
    st.caption("Every query the catalogue sends follows these. Lower them if your DBA asks; the query log on the "
               "SQL scanning page shows exactly what ran.")
    s = pacing.settings(cat)
    with st.form("settings-sql"):
        c1, c2, c3 = st.columns(3)
        pause = c1.number_input(pacing.LABELS["sql_pause_seconds"], 0.0, 600.0, float(s["sql_pause_seconds"]), 0.5)
        timeout = c2.number_input(pacing.LABELS["sql_timeout_seconds"], 5, 3600, int(s["sql_timeout_seconds"]), 5)
        cap = c3.number_input(pacing.LABELS["sql_max_tables_per_run"], 1, 10_000, int(s["sql_max_tables_per_run"]))
        c4, c5, c6 = st.columns(3)
        over = c4.number_input(pacing.LABELS["sql_sample_over_rows"], 0, 10**10, int(s["sql_sample_over_rows"]),
                               50_000)
        sample = c5.number_input(pacing.LABELS["sql_sample_rows"], 1000, 10**8, int(s["sql_sample_rows"]), 10_000)
        top = c6.number_input(pacing.LABELS["sql_top_values_rows"], 100, 10**7, int(s["sql_top_values_rows"]), 1000)
        c10, c11 = st.columns([1, 2])
        planned = c10.number_input(pacing.LABELS["sql_max_tables_scheduled"], 0, 10_000,
                                   int(s["sql_max_tables_scheduled"]),
                                   help="For `pdcat profile --queue`, which the scheduled scan runs. Set it to at least "
                                        "the number of tables with a weekly rule, or some wait a week longer.")
        quiet = c11.text_input(pacing.LABELS["sql_quiet_hours"], value=s["sql_quiet_hours"])
        c7, c8, c9 = st.columns(3)
        stop = c7.checkbox(pacing.LABELS["sql_stop_on_timeout"], value=bool(s["sql_stop_on_timeout"]))
        defs = c8.checkbox(pacing.LABELS["sql_scan_definitions"], value=bool(s["sql_scan_definitions"]),
                           help="Turn off to skip reading view and procedure code (fewer links between tables).")
        tools = c9.checkbox(pacing.LABELS["sql_skip_tool_tables"], value=bool(s["sql_skip_tool_tables"]),
                            help="Tables marked microsoft_database_tools_support, which SQL Server Management Studio "
                                 "creates for database diagrams.")
        if st.form_submit_button("Save", type="primary"):
            for k, v in {"sql_pause_seconds": pause, "sql_timeout_seconds": int(timeout),
                         "sql_max_tables_per_run": int(cap), "sql_max_tables_scheduled": int(planned),
                         "sql_sample_over_rows": int(over),
                         "sql_sample_rows": int(sample), "sql_top_values_rows": int(top),
                         "sql_quiet_hours": quiet.strip(), "sql_stop_on_timeout": stop,
                         "sql_scan_definitions": defs, "sql_skip_tool_tables": tools}.items():
                cat.set_setting(k, v)
            st.toast("Saved")

    st.subheader("Data files")
    group = st.checkbox("Group files that differ only by a date into one dated series",
                        value=bool(cat.setting("series_grouping", True)),
                        help="sales_2026-01.csv, sales_2026-02.csv… become one entry. Takes effect on the next scan.")
    if group != bool(cat.setting("series_grouping", True)):
        cat.set_setting("series_grouping", group)
        st.rerun()
    from pdcat.historyfolders import HISTORY_READ_NEWEST
    from pdcat.scan_files import MAX_OFFICE_OPENS, RECENT_MINUTES, SAMPLE_NEWEST, SAMPLE_OVER
    with st.form("scan-pace"):
        c1, c2, c3 = st.columns(3)
        over = c1.number_input("Sample folders with more data files than (0 = read every file)", 0, 10 ** 7,
                               int(cat.setting("sample_over_files", SAMPLE_OVER)), 100,
                               help="In a bigger folder only the newest files of each dated series and the newest "
                                    "stand-alone files are opened; the rest are listed from the file system.")
        newest = c2.number_input("Files read per dated series when sampling", 1, 1000,
                                 int(cat.setting("sample_newest", SAMPLE_NEWEST)))
        recent = c3.number_input("Skip a re-scan of a source scanned less than (minutes, 0 = never skip)", 0, 10 ** 5,
                                 int(cat.setting("recent_scan_minutes", RECENT_MINUTES)), 5,
                                 help="Applies to Re-scan in the app and to `pdcat scan` (use --force to override).")
        c4, c5, c6 = st.columns(3)
        opens = c4.number_input("Workbooks and reports opened per scan (0 = no limit)", 0, 10 ** 6,
                                int(cat.setting("max_office_opens", MAX_OFFICE_OPENS)), 50,
                                help="New or changed ones beyond this are left for the next scan, newest first. "
                                     "Each takes a second or two on a network drive.")
        hist_newest = c5.number_input("Files opened per dated series in history folders", 1, 1000,
                                      int(cat.setting("history_read_newest", HISTORY_READ_NEWEST)))
        by_name = c6.checkbox("Treat archive, old, backup, history … folders as history",
                              value=bool(cat.setting("history_by_name", True)),
                              help="Their files are listed without being opened, except the newest of each dated "
                                   "series. Give a folder another role in Folder roles to read it in full.")
        c7, c8, _ = st.columns(3)
        from pdcat.datedfolders import DATED_FOLDERS_DAYS
        dated_days = c7.number_input("Days of dated folders walked (0 = walk them all)", 0, 10 ** 5,
                                     int(cat.setting("dated_folders_days", DATED_FOLDERS_DAYS)), 7,
                                     help="Folders named by date (2026, 05 2026, 20260514 …): only those from the "
                                          "last this many days before the newest are opened; older ones are counted.")
        skip_logs = c8.checkbox("Count log folders without reading them", value=bool(cat.setting("skip_log_folders", True)),
                                help="log/, logs/ … folders: the number of files and their dates are noted, nothing "
                                     "inside is read.")
        if st.form_submit_button("Save scan settings"):
            cat.set_setting("dated_folders_days", int(dated_days), quiet=True)
            cat.set_setting("skip_log_folders", bool(skip_logs), quiet=True)
            cat.set_setting("max_office_opens", int(opens), quiet=True)
            cat.set_setting("history_read_newest", int(hist_newest), quiet=True)
            cat.set_setting("history_by_name", bool(by_name), quiet=True)
            cat.set_setting("sample_over_files", int(over), quiet=True)
            cat.set_setting("sample_newest", int(newest), quiet=True)
            cat.set_setting("recent_scan_minutes", int(recent), quiet=True)
            st.toast("Saved")
    split = cat.setting("series_split", [])
    if split:
        with st.expander(f"Series you split ({len(split)})"):
            for k in split:
                c1, c2 = st.columns([4, 1])
                c1.caption(k)
                if c2.button("Group again", key=f"regroup-{k}"):
                    cat.set_setting("series_split", [x for x in split if x != k])
                    st.rerun()

    features_section(cat)
    ml_section(cat)
    hidden_section(cat)

    st.subheader("Notes")
    with st.form("settings-notes"):
        days = st.number_input("Ask me to re-check notes older than (days, 0 = never)", 0, 3650,
                               int(cat.setting("note_recheck_days", 0) or 0), 30,
                               help="Notes are always flagged when what they describe changes. This also flags "
                                    "notes nobody has confirmed for a while.")
        if st.form_submit_button("Save"):
            cat.set_setting("note_recheck_days", int(days))
            st.toast("Saved")

    st.subheader("App")
    show = st.checkbox("Show how long each page takes (in the sidebar)", value=bool(cat.setting("show_timings", False)))
    if show != bool(cat.setting("show_timings", False)):
        cat.set_setting("show_timings", show, quiet=True)
        st.rerun()
    upgraded = cat.setting("upgrade_backup")
    if upgraded:
        st.caption(f"Upgraded from version 1. The untouched copy made before the upgrade: `{upgraded}`")
    st.caption(f"Catalogue file: `{cat.path}`")


def schedule_section(cat: Catalogue) -> None:
    from pdcat import taskscheduler as T

    from .common import config_path
    st.subheader("Scan on a schedule")
    folder = Path(cat.path).parent
    scope_picker(cat)
    if not T.available():
        st.caption("Windows only: creates a weekly Task Scheduler task that runs `pdcat scan` and then "
                   "`pdcat profile --queue`. On this machine, use cron to run those two commands.")
        return
    from pdcat import profilerules
    if profilerules.rules(cat) and not profilerules.rule_approves(cat):
        st.caption("Tables with a profiling rule are queued by the scheduled scan but wait for your approval. To have "
                   "it profile them too, tick *A rule is my approval* on Add › Sources › Profiling.")
    state = T.status()
    if state:
        worked = {True: "✅ worked", False: f"❌ failed (code {state['last_result']})", None: "not run yet"}[
            state["worked"]]
        st.markdown(f"The weekly scan is set up: {state['schedule'] or 'weekly'}.  \n"
                    f"Last run {state['last_run'] or 'never'}, {worked}. Next run {state['next_run'] or '?'}.")
        tail = T.log_tail(folder)
        if tail:
            with st.expander("The end of scan.log"):
                st.code(tail, language="text")
        if st.button("Remove the scheduled scan", key="sched-remove"):
            try:
                T.remove()
                st.toast("Removed")
            except RuntimeError as e:
                st.error(f"Couldn't remove it: {e}")
            st.rerun()
        return
    st.caption("Refresh the catalogue every week without opening the app: a Task Scheduler task runs "
               "`pdcat scan`, then profiles the tables approved under Add › Sources › SQL scanning. Output goes to "
               f"`{folder / 'scan.log'}`. It runs only while you're signed in to Windows.")
    with st.form("sched-create"):
        c1, c2 = st.columns(2)
        day = c1.selectbox("Day", T.DAYS, format_func=lambda d: d.capitalize())
        time = c2.text_input("Time (24-hour)", value="07:00")
        if st.form_submit_button("Schedule the weekly scan", type="primary"):
            try:
                batch = T.create(folder, config_path(), day, time.strip())
                st.success(f"Scheduled. The task runs `{batch}`.")
            except (RuntimeError, ValueError, OSError) as e:
                st.error(f"Couldn't create the task: {e}")


def backups_section(cat: Catalogue) -> None:
    st.subheader("Backups")
    s = backup.settings(cat)
    if not s["backup_folder"]:
        st.caption("Off. Choose a folder to turn them on, for example one that OneDrive keeps in sync.")
    with st.form("settings-backup"):
        folder = st.text_input("Backup folder", value=s["backup_folder"],
                               placeholder=r"C:\Users\you\OneDrive\catalogue-backups",
                               help="Leave empty to turn backups off.")
        c1, c2 = st.columns(2)
        every = c1.selectbox("How often", list(backup.FREQUENCIES),
                             index=list(backup.FREQUENCIES).index(s["backup_every"])
                             if s["backup_every"] in backup.FREQUENCIES else 1,
                             format_func={"app open": "every time the app opens", "daily": "daily",
                                          "weekly": "weekly"}.get)
        keep = c2.number_input("Copies to keep", 1, 1000, int(s["backup_keep"]))
        if st.form_submit_button("Save", type="primary"):
            folder = folder.strip().strip('"')
            if folder and not Path(folder).expanduser().parent.exists():
                st.error(f"Can't find {Path(folder).parent}")
            else:
                cat.set_setting("backup_folder", folder)
                cat.set_setting("backup_every", every)
                cat.set_setting("backup_keep", int(keep))
                st.toast("Saved")
                st.rerun()
    if not s["backup_folder"]:
        return
    c1, c2 = st.columns([1, 3])
    if c1.button("Back up now"):
        try:
            path = backup.backup_now(cat)
            st.toast(f"Backed up to {path.name}")
        except (OSError, ValueError) as e:
            st.error(f"Backup failed: {e}")
    last = cat.setting("last_backup_at")
    c2.caption(f"Last backup {last[:16].replace('T', ' ')} UTC" if last else "No backup yet.")
    copies = backup.list_backups(s["backup_folder"])
    if copies:
        with st.expander(f"Restore from a backup ({len(copies)})"):
            st.dataframe(pd.DataFrame([{"file": c["file"], "made": c["made"], "size": size_label(c["size"]),
                                        "items": c.get("items"), "notes": c.get("notes")} for c in copies]),
                         hide_index=True, width="stretch")
            pick = st.selectbox("Backup to restore", [c["file"] for c in copies])
            sure = st.checkbox("Replace everything in the catalogue with this backup. The current contents are "
                               "saved first, so this can be undone.")
            if st.button("Restore", disabled=not sure, type="primary"):
                chosen = next(c for c in copies if c["file"] == pick)
                safety = backup.restore(cat, chosen["path"])
                st.success(f"Restored {pick}. What was there before is saved as {safety.name}.")


def scope_picker(cat: Catalogue) -> None:
    """Which sources `pdcat scan` covers when run with no names (the scheduled scan included)."""
    from pdcat import scanscope

    from .common import config_path
    names = []
    try:
        from pdcat.config import find_config, load_config
        names += load_config(find_config(config_path())).source_names()
    except Exception:  # no config file: only the sources added in the app
        pass
    names += [f["name"] for f in cat.folders()] + [lib["name"] for lib in cat.libraries()]
    names = sorted(set(names))
    if not names:
        return
    scope = scanscope.saved(cat)
    everything = st.checkbox("Scheduled and plain `pdcat scan` runs cover every source", value=scope is None,
                             key="scope-all")
    if everything:
        if scope is not None:
            scanscope.save(cat, None)
            st.rerun()
        return
    picked = st.multiselect("Only these sources", names, default=[n for n in (scope or names) if n in names],
                            key="scope-pick", help="`pdcat scan --all` still scans everything, and `--source` picks "
                            "by hand. `pdcat scan --ask` shows this list and waits 60s for an answer.")
    if set(picked) != set(scope or []) and picked:
        scanscope.save(cat, picked)
        st.rerun()


def review_section(cat: Catalogue) -> None:
    """Which review checks run, and the answers that stick (standard type patterns, placeholder values, servers
    not catalogued on purpose, column names usually or never sensitive)."""
    from pdcat import reviewanswers as RA
    from pdcat.profiling import HINT_TEXT
    from pdcat.review import RULES
    st.subheader("Review")
    st.caption("Checks that make To review items. A check switched off hides its items until you switch it back; "
               "nothing is deleted.")
    off = RA.rules_off(cat)
    cols = st.columns(3)
    for i, (rule, (label, category, _)) in enumerate(sorted(RULES.items(), key=lambda kv: kv[1][0])):
        on = cols[i % 3].checkbox(label, value=rule not in off, key=f"rule-{rule}")
        if on == (rule in off):
            RA.set_rule(cat, rule, on)
            st.rerun()
    with st.expander("Answers that stick"):
        ok = sorted(RA.hints_ok(cat))
        st.markdown("**Data type patterns that are our standard** (never raised): "
                    + (", ".join(HINT_TEXT.get(c, c) for c in ok) if ok else "none yet"))
        if ok:
            back = st.selectbox("Raise again", ok, format_func=lambda c: HINT_TEXT.get(c, c), key="hint-back")
            if st.button("Raise it again", key="hint-back-btn"):
                RA.mark_hint_standard(cat, back, standard=False)
                st.rerun()
        text = st.text_input("Placeholder values (a column holding only one of these isn't odd)",
                             value=", ".join(RA.placeholders(cat)), key="placeholders")
        if st.button("Save placeholders", key="placeholders-save"):
            RA.set_placeholders(cat, text.split(","))
            st.rerun()
        ignored = sorted(RA.ignored_prefixes(cat))
        st.markdown("**Servers and databases not catalogued on purpose:** " + (", ".join(ignored) if ignored else "none"))
        if ignored:
            back = st.selectbox("Ask again about", ignored, key="prefix-back")
            if st.button("Ask again", key="prefix-back-btn"):
                RA.ignore_prefix(cat, back, ignore=False)
                st.rerun()
        yes, no = RA.names_usually(cat, "yes"), RA.names_usually(cat, "no")
        if yes or no:
            st.markdown("**Column names answered the same way every time:** "
                        + (f"sensitive: {', '.join(sorted(yes))}. " if yes else "")
                        + (f"not sensitive: {', '.join(sorted(no))}." if no else ""))
            if st.button("Forget these answers", key="sens-forget"):
                cat.set_setting(RA.SENSITIVE_NAMES, {})
                st.rerun()


def features_section(cat: Catalogue) -> None:
    from pdcat import features
    st.subheader("Scan extras")
    st.caption("Steps that run during or after a scan. Turning one off skips it from the next scan; nothing "
               "already found is deleted.")
    cols = st.columns(2)
    for i, (name, label) in enumerate(features.FEATURES.items()):
        on = cols[i % 2].checkbox(label, value=features.on(cat, name), key=f"feat-{name}")
        if on != features.on(cat, name):
            features.set_on(cat, name, on)
            st.rerun()
    pkgs = features.optional_packages()
    st.caption("Optional packages: " + " · ".join(f"{'✅' if ok else '➖'} {n}" for n, ok in pkgs.items())
               + ". Missing ones are fine: the app falls back or skips that step. sqlglot reads SQL more exactly; "
               "pywin32 (Windows) reads Access databases; python-docx and pypdf read Word and PDF reference documents.")


def ml_section(cat: Catalogue) -> None:
    """How much each readiness signal counts towards an ML opportunity's score, and how much history is enough."""
    from pdcat import mlopps
    st.subheader("ML opportunities: readiness score")
    st.caption("Each opportunity gets a readiness score out of 100 from seven checks. A weight says how much a check "
               "counts: 2 counts twice as much as 1, and 0 leaves it out. The defaults count the target and history "
               "double, because without them there is nothing to learn from.")
    w = mlopps.weights(cat)
    with st.form("settings-ml"):
        cols = st.columns(3)
        new = {}
        for i, (sig, label) in enumerate(mlopps.SIGNALS):
            new[sig] = cols[i % 3].number_input(label, 0.0, 5.0, float(w[sig]), 0.5, key=f"mlw-{sig}",
                                                help=mlopps.SIGNAL_HELP[sig])
        months = st.number_input("History counts as enough from (months)", 1, 240, mlopps.min_months(cat), 1,
                                 help="Seasonal patterns need two years or more.")
        a, b = st.columns(2)
        if a.form_submit_button("Save"):
            cat.set_setting("ml_weights", {k: float(v) for k, v in new.items()})
            cat.set_setting("ml_min_history_months", int(months))
            st.toast("Saved")
        if b.form_submit_button("Back to the defaults"):
            cat.set_setting("ml_weights", {})
            cat.set_setting("ml_min_history_months", mlopps.DEFAULT_MIN_MONTHS)
            st.rerun()


def hidden_section(cat: Catalogue) -> None:
    from pdcat import curation
    from pdcat.links import changed_links, forget_manual_link, set_link_mark
    hidden = cat.conn.execute("SELECT i.asset_key, i.relevance, a.name FROM item_info i LEFT JOIN assets a "
                              "ON a.key = i.asset_key WHERE i.relevance IN ('not relevant', 'old') "
                              "ORDER BY i.relevance, a.name").fetchall()
    changed = changed_links(cat)
    if not hidden and not changed:
        return
    st.subheader("Hidden items and links")
    if hidden:
        with st.expander(f"Items marked not relevant or old ({len(hidden)})"):
            for r in hidden:
                c1, c2 = st.columns([5, 1])
                c1.caption(f"{'🙈' if r['relevance'] == 'not relevant' else '🗄️'} {r['name'] or r['asset_key']} "
                           f"· {r['relevance']}")
                if c2.button("Bring back", key=f"unhide-{r['asset_key']}"):
                    curation.set_relevance(cat, r["asset_key"], "")
                    st.rerun()
    if changed:
        with st.expander(f"Removed and not important links ({len(changed)})"):
            for i, l in enumerate(changed):
                c1, c2 = st.columns([5, 1])
                c1.caption(f"{l['change']}: {l['src_name'] or l['src_key']} {l['relation']} "
                           f"{l['dst_name'] or l['dst_key']} · {l['author'] or ''} {(l['created_at'] or '')[:10]}")
                if c2.button("Undo", key=f"unlink-{i}"):
                    if l["change"] == "removed":
                        forget_manual_link(cat, l["src_key"], l["relation"], l["dst_key"])
                        st.toast("The link comes back with the next scan of its source.")
                    else:
                        set_link_mark(cat, l["src_key"], l["relation"], l["dst_key"], None)
                    st.rerun()
