"""Adding things by hand: pasted SQL and folders of data files."""
from __future__ import annotations

import time
from pathlib import Path

import streamlit as st

from pdcat.scanprogress import find_files, gb, size_up, size_warning
from pdcat.store import MANUAL_SOURCE, Catalogue

from .common import asset_button, edit_key, go, page_title
from .scan_status import ScanStatus, after_scan_with_status


def add_sql_page(cat: Catalogue) -> None:
    page_title("Add SQL")
    st.caption("Paste a query or snippet you want to remember. It becomes searchable, and the tables it "
               "reads and writes are linked, so it shows up under \"Read by\" on those tables.")
    snippet_form(cat)


def folders_page(cat: Catalogue) -> None:
    from pdcat.scan_files import scan_folder, scanned_recently

    page_title("Data folders")
    if st.session_state.get("last-folder-scan"):
        st.success("Last scan: " + st.session_state.pop("last-folder-scan"), icon="✅")
    st.caption("Point the catalogue at any folder and it records every CSV and Parquet file in it (size, "
               "modified date, row count, columns and value ranges), every Power BI report (.pbix, .pbit, .pbip: "
               "pages, visuals, measures and what they load) and every Excel workbook (sheets, Power Query, "
               "Microsoft Query connections, pivot tables and SQL in macros). Re-scan whenever the files change.")
    for i, f in enumerate(cat.folders()):
        with st.container(border=True):
            c1, c2, c3 = st.columns([4, 1, 1])
            with c1:
                asset_button(f"files://{f['name']}", f["name"], "folder", f"folder-{i}")
                from pdcat.folderroles import mode_of
                kind = {"master": " · master folder (each project folder is its own project)",
                        "single": " · a single project"}.get(mode_of(cat, f["path"]) or "", "")
                st.caption(f"`{f['path']}`" + (" · includes subfolders" if f["recursive"] else "") + kind)
            if c2.button("Re-scan", key=f"rescan-{i}"):
                ago = scanned_recently(cat, f["name"])
                asked = st.session_state.get(f"rescan-anyway-{f['name']}", 0)
                if ago and time.monotonic() - asked > 300:  # a second press within 5 minutes goes ahead
                    st.session_state[f"rescan-anyway-{f['name']}"] = time.monotonic()
                    st.warning(f"{f['name']} was scanned {ago}, and a re-scan only reads files that have changed "
                               "since. Press Re-scan again to scan it anyway.", icon="⏱️")
                else:
                    st.session_state.pop(f"rescan-anyway-{f['name']}", None)
                    _run_folder_scan(cat, scan_folder, f["name"], f["path"], bool(f["recursive"]),
                                     ScanStatus(f"Scanning {f['name']} …"))
            if c3.button("Remove", key=f"remove-{i}", help="Forget this folder and its files (notes are kept)"):
                for lib in cat.libraries():
                    if lib["from_folder"] == f["name"]:
                        cat.remove_library(lib["name"])
                cat.remove_folder(f["name"])
                st.rerun()
            code = [lib for lib in cat.libraries() if lib["from_folder"] == f["name"]]
            if code:
                st.caption("🐍 Code catalogued as " + ", ".join(f"**{lib['name']}**" for lib in code))
            sampling_note(cat, f["name"], i)
            roles_editor(cat, f["path"], f["name"])

    st.subheader("Add a folder")
    bulk_add(cat)
    path = st.text_input("Folder path", placeholder=r"C:\Users\you\data\extracts", key="add-folder-path",
                         help="Tip: in File Explorer, Shift + right-click the folder → Copy as path.").strip().strip('"')
    found = None
    if path and Path(path).is_dir():
        found = folder_preview(path, _analyse(path))
        found = _as_mode(found, path, st.session_state.get(f"add-folder-mode-{path}", found["mode"]))
    elif path:
        st.error(f"Can't find a folder at {path}")
    with st.form("add-folder"):
        c1, c2 = st.columns([2, 1])
        name = c1.text_input("Short name", placeholder="e.g. forecast-extracts")
        recursive = c2.checkbox("Include subfolders", value=True)
        with_code = st.checkbox("Also catalogue the Python code in it (scripts, notebooks, .sql files)", value=True,
                                help="As one code project for a single project, or one per project folder for a "
                                     "master folder.")
        submitted = st.form_submit_button("Add and scan", type="primary", disabled=found is None)
    if submitted and found is not None:
        name = (name.strip() or Path(path).name or "folder").replace("/", "-")
        taken = set(cat.sources()) - {f["name"] for f in cat.folders()}
        if name in taken or name == MANUAL_SOURCE:
            st.warning(f"The name '{name}' is already used by another source. Pick another.")
        elif cat.folder_overlaps(path) and not st.session_state.get(f"overlap-ok-{path}"):
            st.session_state[f"overlap-ok-{path}"] = True
            st.warning(f"This overlaps a folder you already added ({', '.join(cat.folder_overlaps(path))}), so the "
                       "same files would be catalogued twice. Press Add and scan again to add it anyway.")
        else:
            cat.add_folder(name, path, recursive)
            from pdcat.folderroles import save
            save(cat, path, found["roles"], confirmed=False, mode=found["mode"])
            status = ScanStatus(f"Adding {name} …")
            if with_code:
                add_code_projects(cat, name, path, found, status)
            _run_folder_scan(cat, scan_folder, name, path, recursive, status)


def bulk_add(cat: Catalogue) -> None:
    """Several folders at once: paste a list, pick the subfolders of a parent, or load a folder list file. One
    preview table to look over, then one button scans them one after another."""
    import pandas as pd

    from pdcat import bulkfolders as B
    with st.expander("➕ Add several folders at once"):
        tab1, tab2, tab3 = st.tabs(["Paste a list", "Subfolders of a parent", "From a file"])
        rows: list[dict] = []
        with tab1:
            text = st.text_area("One folder path per line", key="bulk-paste", height=120,
                                placeholder="C:\\data\\forecasting\nC:\\data\\pricing\n\\\\server\\share\\extracts")
            if text.strip():
                rows = [{"path": p, "name": "", "recursive": True} for p in B.parse_paths(text)]
        with tab2:
            parent = st.text_input("Parent folder", key="bulk-parent", placeholder=r"C:\data\projects",
                                   help="Each folder directly inside it becomes a source of its own.").strip().strip('"')
            if parent:
                subs = B.subfolders(parent)
                if subs:
                    st.caption(f"{len(subs)} subfolder(s) found.")
                    rows = [{"path": p, "name": "", "recursive": True} for p in subs]
                else:
                    st.error(f"No subfolders found at {parent}")
        with tab3:
            up = st.file_uploader("A text file with one path per line, or CSV with path, name, subfolders columns",
                                  type=["txt", "csv"], key="bulk-file")
            if up is not None:
                rows = B.parse_list_file(up.getvalue())
            st.download_button("⬇️ Export the folders already added (CSV)", B.export_list(cat), "pdcat-folders.csv",
                               "text/csv", key="bulk-export")
        if not rows:
            return
        with st.spinner("Looking at the folders …"):
            preview = _bulk_preview(str(cat.path), cat.revision(), tuple((r["path"], r.get("name", ""), r.get("recursive", True))
                                                                    for r in rows))
        if not preview:
            return
        df = pd.DataFrame(preview)
        table_key = edit_key("bulk-table", df, ["path", "add"])
        edited = st.data_editor(df, hide_index=True, width="stretch", key=table_key,
                                column_config={"add": st.column_config.CheckboxColumn(width="small"),
                                               "subfolders": st.column_config.CheckboxColumn(width="small"),
                                               "exists": st.column_config.CheckboxColumn(width="small", disabled=True)},
                                disabled=["path", "exists", "files", "size", "overlaps", "treated as"])
        st.caption("Edit names, untick what you don't want. Folders that overlap one already added would catalogue "
                   "the same files twice. Each folder is scanned in turn; stopping keeps what was read.")
        with_code = st.checkbox("Also catalogue the Python code in them", value=True, key="bulk-code")
        picked = [r for _, r in edited.iterrows() if r["add"] and r["exists"]]
        if st.button(f"Add and scan {len(picked)} folder(s)", type="primary", disabled=not picked, key="bulk-go"):
            from pdcat.folderroles import analyse, save
            from pdcat.scan_files import scan_folder
            taken = set(cat.sources()) | {f["name"] for f in cat.folders()} | {MANUAL_SOURCE}
            status = ScanStatus(f"Adding {len(picked)} folders …")
            done = 0
            for r in picked:
                name = str(r["name"]).strip().replace("/", "-") or B.suggest_name(str(r["path"]), taken)
                if name in taken:
                    name = B.suggest_name(name, taken)
                taken.add(name)
                path = str(r["path"])
                status.phase(f"{name} ({done + 1} of {len(picked)}): looking at the folder …")
                found = analyse(path)
                cat.add_folder(name, path, bool(r["subfolders"]))
                save(cat, path, found["roles"], confirmed=False, mode=found["mode"])
                if with_code:
                    add_code_projects(cat, name, path, found, status)
                status.phase(f"{name} ({done + 1} of {len(picked)}): scanning {path} …")
                try:
                    scan_folder(cat, name, path, bool(r["subfolders"]), report=status)
                except Exception as e:  # one unreadable folder must not stop the rest
                    status.note(f"{name}: scan failed: {type(e).__name__}: {e}")
                done += 1
            after_scan_with_status(cat, status)
            status.done(f"Added and scanned {done} folder(s)")
            st.session_state["last-folder-scan"] = f"Added and scanned {done} folder(s) in {status.took()}."
            st.session_state.pop(table_key, None)
            st.rerun()


@st.cache_data(ttl=300, show_spinner=False)
def _bulk_preview(db: str, revision: int, rows: tuple) -> list[dict]:
    """Kept a few minutes: counting files on a network drive is slow and the page redraws on every click."""
    from pdcat import bulkfolders as B
    from pdcat.store import Catalogue
    with Catalogue(db) as cat:
        return B.preview(cat, [{"path": p, "name": n, "recursive": r} for p, n, r in rows])


def sampling_note(cat: Catalogue, name: str, i: int) -> None:
    """How the last scan of a big folder sampled it, with a switch to read every file (or sample again)."""
    last = next((e for e in cat.scan_log(50) if e["source"] == name), None)
    read_all = cat.setting("read_all_sources", [])
    if name in read_all:
        c1, c2 = st.columns([4, 1])
        c1.caption("📅 Every data file in this folder is read, however many there are.")
        if c2.button("Sample by date", key=f"sample-{i}", help="Big folders: read only the newest files of each "
                     "dated series and the newest stand-alone files; list the rest without opening them."):
            cat.set_setting("read_all_sources", [n for n in read_all if n != name], quiet=True)
            st.rerun()
    elif last and any(last["summary"].get(k) for k in ("sampled", "listed", "deferred", "dated_trees",
                                                       "log_folders")):
        s = last["summary"]
        c1, c2 = st.columns([4, 1])
        c1.caption(f"📅 {'Sampled by date' if s.get('sampled') else 'History listed'}: "
                   f"{s.get('files_read', 0):,} of {s.get('files_found', 0):,} files were opened; "
                   f"{s.get('listed', 0):,} history or older files in dated series are listed without being read."
                   + (f" {s['deferred']:,} new or changed workbooks and reports are left for the next scan."
                      if s.get("deferred") else ""))
        if s.get("history"):
            from pdcat.historyfolders import describe
            with c1.expander(f"History folders ({len(s['history'])})"):
                for line in describe(s["history"], limit=30):
                    st.caption(line)
                st.caption("Give a folder another role in 📂 Folder roles to read it in full.")
        if s.get("dated_trees") or s.get("log_folders"):
            from pdcat.datedfolders import describe as describe_dated
            from pdcat.scan_files import log_line
            with c1.expander("Folders not opened (" + ", ".join(
                    b for b in (f"{len(s.get('dated_trees') or [])} dated" if s.get("dated_trees") else "",
                                f"{len(s.get('log_folders') or [])} log" if s.get("log_folders") else "") if b) + ")"):
                for line in describe_dated(s.get("dated_trees") or [], limit=30):
                    st.caption(f"📅 {line}")
                for lg in s.get("log_folders") or []:
                    st.caption(f"🧾 {log_line(lg)}")
                st.caption("Settings › Data files: days of dated folders walked, and log folders.")
        if c2.button("Read every file", key=f"readall-{i}",
                     help="From the next scan, open every file in this folder (slow for thousands of files)."):
            cat.set_setting("read_all_sources", [*read_all, name], quiet=True)
            st.rerun()


@st.cache_data(ttl=300, show_spinner="Looking at the folder …")
def _analyse(path: str) -> dict:
    """Kept for a few minutes: the page redraws on every click, and a big network folder is slow to look at."""
    from pdcat.folderroles import analyse
    return analyse(path)


@st.cache_data(ttl=300, show_spinner="Adding up the files …")
def _size_up(path: str) -> dict:
    from pdcat.datedfolders import DatedWalk
    from pdcat.profiling import DATA_SUFFIXES
    from pdcat.scan_access import SUFFIXES as ACCESS_SUFFIXES
    from pdcat.scan_excel import WORKBOOK_SUFFIXES
    from pdcat.scan_powerbi import REPORT_SUFFIXES
    found, _ = find_files(Path(path), (*DATA_SUFFIXES, *REPORT_SUFFIXES, ".pbip", *WORKBOOK_SUFFIXES,
                                       *ACCESS_SUFFIXES), dated=DatedWalk(), logs=[])  # as a default scan would
    return size_up(p for paths in found.values() for p in paths)


@st.cache_data(ttl=300, show_spinner="Looking for project folders …")
def _as_mode(found: dict, path: str, mode: str) -> dict:
    from pdcat.folderroles import as_mode
    return as_mode(found, path, mode)


MODES = {"master": "A master folder: each project folder in it is its own project",
         "single": "A single project: everything in it belongs together"}


def folder_preview(path: str, found: dict) -> dict:
    """What the app makes of a folder before it's added: master folder or single project, and why."""
    with st.container(border=True):
        st.markdown("**How this folder will be treated**")
        st.caption("A **master folder** holds several separate projects side by side (for example `forecasting/`, "
                   "`pricing/`, `stock/`, each with its own README, environment file or git repository). Each one "
                   "becomes its own code project, so the code map and search keep them apart. A **single project** is "
                   "one piece of work whose subfolders (`code/`, `data/`, `raw_data/`, `output/`, `archive/`…) "
                   "belong together; each subfolder gets a role instead. Either way, all the data files in the "
                   "folder are catalogued as one data folder.")
        if found["mode"] == "master":
            st.markdown(f"It looks like a **master folder**: {len(found['projects'])} project folders found.")
            for p in found["projects"]:
                st.caption(f"📁 {p}/ ({found['why'].get(p, '')})")
        else:
            st.markdown("It looks like a **single project**: fewer than two subfolders look like projects of their "
                        "own (a project folder has at least two of: README, environment.yml or requirements.txt, "
                        "pyproject.toml, setup.py, src/, or its own .git).")
        st.radio("Treat it as", list(MODES), index=list(MODES).index(found["mode"]), format_func=MODES.get,
                 key=f"add-folder-mode-{path}")
        size = _size_up(path)
        warning = size_warning(size)
        st.caption(f"{size['files']:,} data, Power BI, Excel and Access file(s), {gb(size['bytes'])} in all.")
        if warning:
            st.warning(f"This scan may take a while: {warning}. Files are read one by one with a progress bar, "
                       "and only changed files are read again on a rescan. A large CSV is sampled (the first "
                       "200,000 rows); a large Power BI model gets three minutes before it is skipped.", icon="⏳")
        roles = {k: v for k, v in found["roles"].items() if v != "project"}
        if roles:
            st.caption("Suggested roles for subfolders (you can change them after adding): " + ", ".join(
                f"`{k}/` {v}" for k, v in sorted(roles.items())[:12]) + (" …" if len(roles) > 12 else ""))
    return found


def add_code_projects(cat: Catalogue, name: str, path: str, found: dict, status: ScanStatus) -> None:
    """Catalogue the Python code in a data folder: one project per project folder in a master folder."""
    from pdcat.config import PythonSource
    from pdcat.scan_python import scan_project
    root = Path(path)
    status.phase(f"Looking for Python code in {path} …")
    code, _ = find_files(root, (".py", ".ipynb"), report=status)
    if not any(code.values()):
        return
    targets = [(f"{name}-{sub}", root / sub) for sub in found["projects"]] if found["mode"] == "master" \
        else [(f"{name}-code", root)]
    for i, (lib_name, lib_path) in enumerate(targets):
        status.phase(f"Reading the code in {lib_name}" + (f" ({i + 1} of {len(targets)})" if len(targets) > 1 else "")
                     + " …")
        cat.add_library(lib_name, str(lib_path), role="project", from_folder=name)
        try:
            scan_project(cat, PythonSource(name=lib_name, path=lib_path, role="project", data_files=False), status)
        except Exception as e:  # one unreadable project must not stop the folder
            status.note(f"Couldn't read the code in {lib_path}: {type(e).__name__}: {e}")


def roles_editor(cat: Catalogue, path: str, source: str) -> None:
    """The folder's role (master folder or single project) and each subfolder's role, to confirm or change."""
    import pandas as pd

    from pdcat.folderroles import ROLES, analyse, mode_of, roles_under, save
    stored = roles_under(cat, path)
    pending = sum(not v.get("confirmed") for v in stored.values())
    mode = mode_of(cat, path)
    label = "📂 Folder roles" + (f" ({pending} to confirm)" if pending else f" ({len(stored)})" if stored else "")
    with st.expander(label, expanded=bool(pending)):
        if not stored and not mode:
            if st.button("Suggest roles for this folder's subfolders", key=f"roles-suggest-{source}"):
                found = analyse(path)
                save(cat, path, found["roles"], confirmed=False, mode=found["mode"])
                st.rerun()
            return
        modes = {"single": "A single project: its subfolders belong together",
                 "master": "A master folder: each project folder is its own project"}
        new_mode = st.radio("This folder is", list(modes), index=list(modes).index(mode or "single"),
                            format_func=modes.get, key=f"roles-mode-{source}")
        df = pd.DataFrame([{"folder": rel + "/", "role": v["role"],
                            "status": "confirmed" if v.get("confirmed") else "suggested"}
                           for rel, v in sorted(stored.items())])
        if df.empty:
            df = pd.DataFrame(columns=["folder", "role", "status"])
        edited = st.data_editor(df, hide_index=True, width="stretch", num_rows="dynamic",
                                key=edit_key(f"roles-ed-{source}", df, ["folder", "role", "status"]),
                                column_config={"role": st.column_config.SelectboxColumn(
                                    "role", options=[r for r in ROLES if r], help="; ".join(
                                        f"{k}: {v}" for k, v in ROLES.items() if k)),
                                    "status": st.column_config.TextColumn(disabled=True)})
        st.caption("Roles apply to everything below the folder. Archive folders are treated as old (hidden from "
                   "the code map); ignored folders aren't catalogued from the next scan; raw data isn't expected "
                   "to be made by your scripts. Add a row to give any folder at any depth a role.")
        if st.button("Confirm these roles", key=f"roles-ok-{source}", type="primary"):
            roles = {str(r["folder"]).strip().strip("/"): r["role"] or "" for _, r in edited.iterrows()
                     if str(r["folder"]).strip()}
            gone = {rel: "" for rel in stored if rel not in roles}
            save(cat, path, {**gone, **roles}, confirmed=True, mode=new_mode)
            st.toast("Saved. Rescan the folder for ignored folders to drop out.")
            st.rerun()


def _run_folder_scan(cat: Catalogue, scan_folder, name: str, path: str, recursive: bool,
                     status: ScanStatus) -> None:
    status.phase(f"Scanning {path} …")
    try:
        counts = scan_folder(cat, name, path, recursive, report=status)
    except Exception as e:
        status.done("Scan failed", ok=False)
        st.error(f"Scan failed: {type(e).__name__}: {e}. What had been read before that is saved.")
        return
    except BaseException:  # the Stop button: what was read so far is saved, the page redraws
        st.session_state["last-folder-scan"] = (f"{name}: scan stopped after {status.took()}. The reports, workbooks "
                                                "and files read before that are saved; re-scan to carry on.")
        raise
    msg = f"Scanned {counts['files']} file(s)" + (f" ({counts['series']} dated series)" if counts.get("series") else "") \
        + (f", {counts['reports']} Power BI report(s)" if counts.get("reports") else "") \
        + (f", {counts['workbooks']} Excel workbook(s)" if counts.get("workbooks") else "") \
        + (f", {counts['access']} Access database(s)" if counts.get("access") else "") \
        + (f", {counts['documents']} design document(s)" if counts.get("documents") else "") \
        + (f", {counts['errors']} couldn't be read" if counts["errors"] else "")
    after_scan_with_status(cat, status)
    status.done(msg)
    st.session_state["last-folder-scan"] = f"{name}: {msg} in {status.took()}."
    st.toast(msg)
    st.rerun()


def snippet_form(cat: Catalogue, existing: dict | None = None) -> None:
    attrs = existing["attrs"] if existing else {}
    databases = cat.databases()
    options = ["Not sure / any", *databases]
    current = attrs.get("database") or ""
    with st.form(f"snippet-{existing['key'] if existing else 'new'}", clear_on_submit=existing is None):
        title = st.text_input("Title", value=existing["name"] if existing else "",
                              placeholder="e.g. Weekly sales by store for the forecast")
        sql = st.text_area("SQL", value=attrs.get("sql", ""), height=220,
                           placeholder="SELECT ... FROM dbo.SalesDaily ...")
        description = st.text_area("What it's for (optional)", value=(existing or {}).get("description") or "",
                                   height=80, placeholder="Why it matters, when to use it, gotchas… (Markdown works)")
        c1, c2 = st.columns(2)
        database = c1.selectbox("Runs against", options,
                                index=options.index(current) if current in options else 0,
                                help="Where bare table names like \"Sales\" live, so they link to the right table.")
        tags = c2.text_input("Tags", value=attrs.get("tags", ""), placeholder="comma separated")
        save_col, delete_col = st.columns([1, 1])
        saved = save_col.form_submit_button("Save SQL", type="primary")
        deleted = delete_col.form_submit_button("Delete") if existing else False
    if saved:
        if not sql.strip():
            st.warning("Paste some SQL first.")
            return
        key = cat.save_snippet(title, sql, description=description, tags=tags,
                               database=None if database == options[0] else database,
                               key=existing["key"] if existing else None)
        from pdcat import sqllibrary
        with st.spinner("Adding it to the SQL library…"):
            sqllibrary.build_library(cat)  # so its tables list it and its page can draw its diagram
        go(key)
        st.rerun()
    if deleted:
        cat.delete_snippet(existing["key"])
        go(None)
        st.rerun()



def add_library(cat: Catalogue, name: str, path: str) -> None:
    from pdcat.config import PythonSource
    from pdcat.scan_python import scan_project

    path = path.strip().strip('"')
    name = (name.strip() or Path(path).name).replace("/", "-")
    taken = set(cat.sources()) - {l["name"] for l in cat.libraries()}
    if not path or not Path(path).is_dir():
        st.error(f"Can't find a folder at {path or '(empty)'}")
        return
    if name in taken or name == MANUAL_SOURCE:
        st.warning(f"The name '{name}' is already used by another source.")
        return
    cat.add_library(name, path)
    status = ScanStatus(f"Scanning {path} …")
    counts = scan_project(cat, PythonSource(name=name, path=Path(path), role="library", data_files=False), status)
    after_scan_with_status(cat, status)
    status.done(f"Scanned {counts['files']} file(s) in {name}")
    st.toast(f"Scanned {counts['files']} file(s) in {name}")
    st.rerun()
