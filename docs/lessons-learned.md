# Lessons from the version 2.11 code review

Version 2.11 is a tidy-up of code that was written quickly, feature by feature, over versions
2.0 and 2.1. This note records what the review found, what was done about it, and what the
same patterns would mean for any other project built the same way. The findings are listed
from the most useful habit to the least.

## 1. Run a linter from day one

`ruff check` on the 2.1 code found about 150 things straight away: unused imports, unused
variables, f-strings with nothing in them, trailing whitespace, `typing.Callable` where
`collections.abc.Callable` is current, and a method with `@functools.lru_cache` on it (which
keeps every instance alive for the life of the process). None of them was a bug on its own,
but each one is noise that hides a real mistake, and all of them were a one-line fix when
found early.

**For other projects:** add `[tool.ruff]` to `pyproject.toml` and a lint step to CI in the
first commit. The rule set here is small on purpose (`F`, `E9`, `W`, `I`, `B`, `UP`, `SIM`,
`PLE`, `PLW`) and every ignored rule has a comment saying why. Ignoring a rule with a reason is
fine; not running the linter is how the list grows to 150.

## 2. Registries built from strings hide broken features

The post-scan finders, review checks and suggestion handlers were each wired up through a
list of module names, imported with `importlib.import_module` and `getattr`, wrapped in
`except ImportError: continue`. That shape is attractive while adding features one at a
time, because a half-written module never breaks the scan. It also means a renamed function,
a typo in the list, or a module that fails to import makes the feature silently disappear.
A review check that raised was swallowed by `except Exception: continue`, so a broken check
emptied part of the review list with no trace.

**For other projects:** import the functions directly and put them in a plain list. If one
step must not stop the others, catch the error at the call site and *report* it
(`warnings.warn`, a log line, a count of failures in the result) rather than `continue`. Use
`importlib` only for things that are genuinely optional, and say so in the message when they
are missing, as `sqlglot` and `pypdf` already do here.

## 3. Names that say when something was written go stale

`aipack21.py`, `drafts2.py`, `V21_STEPS`, `_v2_candidates`, `_v21_candidates` and
`test_v21_*.py` all name the release they were added in, not what they do. Six months on,
nobody will know or care that the SAP section of the Copilot pack arrived in 2.1, and
`backups.py` (main and backup table pairs) sat next to `backup.py` (copies of the catalogue
file) with nothing to tell them apart.

**For other projects:** name modules and functions after their job (`tablepairs`,
`commentdrafts`, `FEATURE_CHECKS`). When a new release extends an existing module, extend
it; a `thing2.py` beside `thing.py` is a sign the first file needed a tidy, not a sibling.
Release numbers belong in the README and the changelog.

## 4. Optional-dependency fallbacks spread further than they need to

Because the app has to run without `pyarrow`, `sqlglot`, `pypdf` and `pywin32`, the
`try: import … except ImportError` pattern became the default way to import anything,
including the project's own modules (`from .series import series_files` was wrapped in
one). A fallback around an internal import only ever hides a mistake.

**For other projects:** keep the fallback at the single place that needs it (one import in
one module, with a `HAVE_X` flag or a helper that explains what to install), and import
everything else plainly.

## 5. The same thing written three ways

The UTF-8 byte-order mark that makes Excel open CSV files correctly was written as
`"﻿"`, as the invisible character itself, and as an escape, in four places. The
`--db`/`--config` arguments were parsed twice in two functions. The catalogue was opened
and closed by hand in eleven CLI commands, twice in one of them, and once not at all on an
early return. Each case is harmless alone and costly together, because the next person has
to work out whether the three spellings are meant to differ.

**For other projects:** when a value or a sequence of calls appears a third time, give it a
name (`BOM`, `_app_args()`, `with Catalogue(path) as cat:`). Context managers for anything
that is opened and closed remove a whole class of early-return leaks.

## 6. Dead code accumulates when features are built in a hurry

Ten functions had no caller anywhere in the source, tests or scripts: helpers written for
a page that was later merged into another, a second way to do something the first way
already covered, and an `__all__` list that existed only to silence an unused-import
warning. A quick way to find them is `vulture src` plus a word search for each name, keeping
anything reached through a registry or a string.

**For other projects:** when a page or feature is reworked, delete what it replaced in the
same change. Unused code is not free: it still has to be read, and it still breaks when its
dependencies change.

## 7. Where the version number lives

The version was in two places (`pyproject.toml` and `pdcat.__version__`) that had to be
kept in step by hand, and the upgrade message in the app had its own copy of the number.
`pyproject.toml` now reads it from the package (`dynamic = ["version"]`), and the message
uses `__version__`.

## 8. Tests were good; CI was missing

The project had 300 tests covering most behaviour, including a run with `pyarrow`
deliberately broken, but no workflow ran them on a push. The only CI was the Windows
release build. A `tests.yml` that installs the package and runs `ruff` and `pytest` on
Linux and Windows now runs on every push and pull request, so a change that breaks the
Windows-specific paths (Access via DAO, scheduled tasks, Excel macros) is caught before a
release.

**For other projects:** CI is a ten-line file. Add it with the first test.

## Two real bugs the review found

Neither was reported; both were found by reading code with a linter's eye.

- Reference documents appeared as `doc://<uid>` in search results and in the Home page's
  recently viewed list, because the display-name lookup had every other kind of key but not
  documents (added in 2.1 after the lookup was written). A test now covers it.
- A project's data files were catalogued even when they sat under a folder marked *ignore*
  in Folder roles, while data folders honoured the same marking. Both paths now use the same
  filter.

Both are the second pattern again: a feature added at the edge of the system without
walking back to the places that enumerate "every kind of thing".

## 9. A long job with no feedback looks broken (2.12)

A folder scan was reported as "stuck". Nothing had hung for good, but every slow part was
silent: the scan sat under one spinner, the two dozen post-scan steps ran after the spinner
had gone, the folder was walked four times (once per file type, plus once more for code),
the walk went into `.git`, `node_modules` and conda environments, a big `.pbix` was unpacked
by a third-party library with no time limit, and an Excel workbook full of data had all of
its shared strings parsed just to read a header row.

The fix was mostly plumbing: one walk that steps around tool folders, a `report(text, done,
total)` function passed down to every scanner, a progress box in the app that names the file
being read and mentions any that take long, the same updates in the terminal, and the
third-party parser run in its own process with a timeout.

The same release fixed "database is locked". SQLite allows one writer at a time, and each
scan wrote inside a single transaction (good: a failed scan changes nothing) while it also
read every file (bad: minutes with the lock held). Worse, merely opening the catalogue ran
migration `UPDATE`s that matched no rows but still needed the write lock. Files are now read
before the transaction opens, migrations write only when there is something to change, and
the busy timeout is a minute rather than five seconds.

**For other projects:** give every long-running job a progress callback from day one, even if
the first caller ignores it. Run libraries you don't control in a subprocess with a timeout
when they chew on user files. Walk a file tree once and prune what you will never want. With SQLite, do slow work outside
the write transaction, and never write on open unless something actually needs changing.

## 10. Save as you go, and count the cost of progress updates (2.14)

Version 2.12 read every file first and wrote the whole folder in one transaction, so a failed
scan changed nothing. That is the right instinct for a database load and the wrong one for a
scan a person watches: pressing Stop after twenty minutes threw away twenty minutes of
reading, and nothing could be looked at until the whole folder was done. 2.14 saves each
batch (a few reports, a dated series, two hundred files) in its own short transaction and
marks what has gone missing only when the scan completes. The "all or nothing" guarantee was
never what the person wanted; "what I read is kept" was.

Two more things the 20,000-file folder taught:

- **Progress updates are not free.** Reporting every file, including the ones skipped as
  unchanged, drew 20,000 Streamlit updates at a few milliseconds each: a minute of drawing
  for a rescan that read nothing. Files that aren't opened are now counted and reported every
  half second.
- **Measure before optimising, and the hot spot moves.** Profiling showed the database writes
  (the suspected cause) at a few percent; the time went to turning numeric columns into text
  for value counts, to `csv.Sniffer`, and to counting lines in files that never needed
  opening. Sampling by date took most of the time away by not reading at all; the per-file
  fixes halved what was left.

## 11. Time it on something the size of the real thing, and save what you worked out (2.8.3)

Every test passed and every page worked on the small test catalogue, yet on a made-up catalogue the size of
a real warehouse the after-scan steps took over a minute even when almost nothing had changed. Profiling
found three habits behind most of it:

- **Doing the same work twice.** The SQL checks ran once as an after-scan step and again for the review
  list, and once more for the SQL queries page. Results that only depend on a piece of text are now saved
  by a hash of that text, so a rescan only checks what is new or changed.
- **One query per item inside a loop.** Each join's column type and profile was looked up with its own
  query, about 300,000 of them. Reading what a step needs once (per table, then from a dict) took that
  part from seconds to nothing.
- **A pattern run on every character, or on every line.** A regex per character to spot FROM, and a
  backtracking regex on every line of SQL to find a comment that most lines don't have. A cheap check
  first (`"--" in line`, `ch in "fi"`) keeps the regex for the few places it can match.

The code review that ran alongside found bugs no test had caught because the tests used tidy inputs:
names with `_` or `%` used in SQL LIKE patterns, functions calling each other in a cycle, folders dated
in the future, keys that look like folders but hold file paths.

**For other projects:** keep a script that builds a big fake dataset and times the slow paths, and run it
before a release, not only the tests. When a result depends only on some text, save it by the text's hash.
Escape anything user-named that goes into a LIKE pattern.


## 12. Keep history as small readings, and decide how it thins before it grows (2.9)

Change tracking needed history the catalogue didn't keep: row counts over time, files per folder, every
profile rather than the latest. Copying data would have grown a 280 MB catalogue quickly, so each kind of
history is a small reading kept only when a number moves (one row per table per change, counts per day and
column for change trackers, never the values), and thinning was designed with it: every reading for 90 days,
weekly to a year, monthly after that, with a Tidy up button and a size page to see where the space goes.

Two other habits paid off:

- **Backfill from what you already have.** The old change history held row counts as text ("1,200 → 1,350");
  parsing it once gave the graphs months of past readings on the first day.
- **Read growing files incrementally, by date, not by position.** Change files grow at the end but may be
  re-sorted or rewritten. Re-reading from the last change date read (the whole of that day again, after
  deleting its counts) is correct either way; a file that shrank is read again in full.

**For other projects:** when adding history, write down how big it gets per year and how it is thinned in
the same change, and give the user a way to see and reclaim the space.

## 13. A row number is not an identity (2.34)

The full review after 2.33 found one mistake in several forms: something chosen or typed was remembered by its
position or its text instead of by what it was.

- An editable grid keeps edits by row number. Save an edit, sort the rows again, and the edit lands on whatever row
  has that number now. Give the grid a key made from its rows and their saved values (`edit_key`), so a changed table
  starts clean.
- A drop-down works out the pick from the text of the line. Two items that read the same are one item to it.
  `ui/picklabels.py` gives repeated lines their own text in every drop-down at once, which also covers the ones
  written next.
- `LIKE 'STOCK_A#%'` also matches STOCKXA. Escape it, or use a range.

Tests that only render pages missed all three, because nothing was picked, edited or saved twice.

**For other projects:** for every place a person picks or edits, test with two things of the same name, and make the
same edit twice with the list in a different order.

**Dates in tests:** a test with a fixed "recent" date passes until that date is old. Work it out from today. Running
the whole suite once with the clock set 300 days ahead (libfaketime) finds the others in a minute.
