# Design: Own the Walk's Entry Classification

## 1. The rule

One explicit `lstat` per entry decides everything, and it decides
POSITIVELY — the walk accepts two kinds of entry and refuses every
other, rather than listing the kinds it knows to reject. The reparse-tag
line below refuses on the NAME-SURROGATE bit, not on any non-zero tag —
see § 1.1 for why the boundary sits there and not at "non-zero":

```
st = entry.stat(follow_symlinks=False)                                    # lstat; OSError -> REFUSE
if getattr(st, "st_reparse_tag", 0) & _REPARSE_TAG_NAME_SURROGATE_MASK:   # Windows: name-surrogate reparse tag (see 1.1) -> REFUSE
if S_ISLNK(st.st_mode):                                                   # POSIX symlink            -> REFUSE
if S_ISDIR(st.st_mode):                                                   # ordinary directory       -> descend
if S_ISREG(st.st_mode):                                                   # ordinary file            -> candidate
otherwise:                                                                # FIFO/socket/device/...   -> REFUSE
```

`entry.stat(follow_symlinks=False)` is `lstat`, so it describes the
entry itself, never its target — which is what makes a single call
sufficient to answer both "is this a link" and "is this a real
directory".

### 1.1 Why `st_reparse_tag` replaces `is_junction()` — and why "non-zero"
was wrong (Judgment Day round 1 fix)

`Path.is_junction()` detects exactly one reparse tag,
`IO_REPARSE_TAG_MOUNT_POINT`. Windows has many others — AppExec links,
cloud-placeholder tags, `IO_REPARSE_TAG_SYMLINK` itself. `st_reparse_tag`
is set for ALL of them, so checking it is a single call that can close
the whole family instead of the two members this codebase happened to
name. It is absent on non-Windows, hence `getattr(st, "st_reparse_tag",
0)`.

This section originally argued for refusing on ANY non-zero
`st_reparse_tag`. That was WRONG, and both Judgment Day round 1 judges
confirmed it as a genuine REGRESSION rather than mere over-strictness:
the pre-change code hashed these files fine, and "non-zero" refuses far
more than the redirect family it was meant to close. Windows uses
reparse points for transparent storage FILTERS that do NOT redirect to
another path — `IO_REPARSE_TAG_DEDUP` (Windows Server Data
Deduplication, a shipping volume feature on Windows Server 2022, the
platform this project runs on), `IO_REPARSE_TAG_WOF` (system
compression, `compact /exe`), and cloud-placeholder tags (OneDrive /
Known Folder Move). All of those resolve to the SAME bytes at the SAME
path; refusing them turns a working MT5 install into an unconditional
refusal.

The corrected rule refuses only reparse tags that are NAME SURROGATES —
Microsoft's own documented `IsReparseTagNameSurrogate` predicate, i.e.
the tag's bit `0x20000000` (`_REPARSE_TAG_NAME_SURROGATE_MASK`). A name
surrogate is a tag that stands in for ANOTHER named path (a symbolic
link, a mount-point junction); every non-name-surrogate tag this module
has examined is a storage filter that cannot redirect and therefore
cannot hide data from the fingerprint. That is not a universal claim
about every non-name-surrogate tag Windows defines:
`IO_REPARSE_TAG_APPEXECLINK` (0x8000001B) does not carry the bit, yet
stands in for another executable path, and is a documented edge whose
classification is CONTESTED (Judgment Day round 2's two judges examined
it and did not converge). It fails CLOSED at the read regardless of
which reading is right — CPython's `open()` cannot open a file whose
reparse tag no filter handles, and `_hash_streamed()`'s `OSError`
handler turns that into a typed refusal. No such entry is expected under an
MT5 `bases/` tree.

An UNKNOWN tag that DOES carry the bit is still refused, so
the rule stays fail-closed for a name surrogate nobody anticipated — it
is the bit that is checked, not an enumerated list of tags, exactly the
"one structural rule beats an enumeration" move this section made in
the first place; the mistake was drawing the rule's boundary at
"non-zero" instead of at the bit that actually means "redirect".

This is the same move change `rtb-flow-condition-scale-declaration` made
for tolerances and change `campaign-tick-data-pinning` made for cache
layouts: one structural rule beats an enumeration of the cases someone
thought of — the correction above is that move applied a second time,
to the rule itself.

### 1.2 Why the refusal set is exhaustive, not enumerated

The prior code refused symlinks and junctions and accepted everything
else. That is a blocklist, and F1 is exactly what a blocklist misses: a
FIFO is neither a symlink nor a junction nor a directory, so it was
accepted and handed to a hasher that would block on it forever. Flipping
to "accept `S_ISDIR` or `S_ISREG`, refuse the rest" makes the unknown
case fail closed by construction — the same positive-allowlist
philosophy `config_gen._ALLOWED_TESTER_INI_KEYS` and
`registry.models.TerminalConfig`'s `extra="forbid"` already apply
elsewhere in this codebase.

### 1.3 Refuse anywhere, not only under a matching parent

An unclassifiable or non-regular entry refuses wherever it sits under
`bases/`, not only inside a directory naming the declared symbol —
identical to the existing symlink rule. The reason is the same: the
module cannot know what a thing it could not classify was hiding. On a
real MT5 `bases/` tree there is nothing but directories and regular
files, so the over-strictness costs nothing in practice and is loud and
recoverable when it does fire.

## 2. The traversal

An explicit LIFO stack of directory paths, not recursion — depth under
`bases/` is broker-controlled, and a recursive walk would trade a typed
refusal for a `RecursionError`.

```
stack = [bases_dir]
while stack:
    current = stack.pop()
    try:
        with os.scandir(current) as entries:
            entry_list = list(entries)
    except OSError as exc:
        raise TickDataUnavailableError(...) from exc
    for entry in entry_list:
        ...the § 1 rule; directories push, regular files may match...
```

`list(entries)` is materialized INSIDE the `try`: `os.scandir()` can
raise on the initial `opendir` AND on each `readdir` step as the
iterator advances, and only draining it inside the handler catches both.
This is precisely the failure `os.walk`'s `onerror` was covering, kept
rather than lost in the move.

No cycle guard is needed for a LINKED cycle: every link is refused
before it can be descended, and a hardlinked directory is not
constructible on the filesystems in play. That reasoning does not cover
a POSIX BIND MOUNT — a linkless, tag-less directory cycle that
`S_ISDIR` classifies as an ordinary directory and pushes just like any
other. Termination there instead comes from the lengthening path
eventually failing `os.scandir()` with `ENAMETOOLONG`, itself a typed
refusal — not a new gap, since the prior `os.walk()`-based code hit the
same wall for the same reason.

### 2.1 What does NOT change

Selection remains "immediate parent directory name casefold-equals the
symbol". Ordering remains irrelevant — entries are sorted by
`relative_path` after hashing. The zero-match refusal, the size caps,
the streamed hashing, the canonical JSON, the digest, and every layer
above are untouched.

The walk-root check DOES change (Judgment Day round 1, FIX 2): it is now
classified from the module's own `os.lstat()` and shares the § 1 LINK
refusals — the name-surrogate reparse tag and the POSIX symlink — via
one helper both the root and the per-entry loop call, rather than
`Path.is_dir()`/`Path.is_symlink()`/`Path.is_junction()`. What the
helper does NOT share is the kind allowlist, because the root and the
loop legitimately admit different things: the root must be a directory,
so a regular-file `bases` refuses, where the loop would have taken it as
a selection candidate. Sharing the link refusals is what stops the two
from drifting; sharing the allowlist would be wrong. That was itself
a fix to this change, not a pre-existing untouched layer — the root used
to be checked with the stdlib helpers § 1 replaces for walk entries,
which meant an identical unclassifiable-or-linked condition was refused
one directory deep but not at the root itself.

On a tree of ordinary directories and ordinary files the set of matched
paths is IDENTICAL to what `os.walk` produced. That is the correctness
argument for this being a behaviour-preserving change everywhere it
matters, and the existing determinism tests are the evidence: they must
pass unmodified.

## 3. Honesty pass

Both the module docstring's RESIDUAL note and `design.md` § 2.4 of
change `campaign-tick-data-pinning` currently disclose the `DT_UNKNOWN`
sliver as open. Once it is closed, leaving that text in place is its own
defect — a disclosure that is no longer true still misinforms. Both must
be rewritten to state what now holds.

The hardlink residual stays, but is restated accurately: a hardlink
cannot hide bytes from the fingerprint, because the bytes at the path
where it was found are hashed regardless. It is disclosed as a
completeness caveat about provenance, not as an under-coverage channel.

## 4. Residual after this change

`lstat` and the subsequent `open()` for hashing are still two separate
syscalls, so an entry can change kind between classification and read.
Only PART of that race is bounded: if the classified regular file
VANISHES or becomes UNREADABLE in that window, the existing
`_hash_streamed()` `OSError` handler already turns that into a typed
refusal, and the stat-before-read size-bound loop catches the same for
its own re-stat. But a SWAP is NOT detected — if the classified regular
file is replaced by a symlink (or a different file) in that window,
neither the size-bound loop's `path.stat()` (default
`follow_symlinks=True`) nor `path.open("rb")` inside `_hash_streamed()`
refuses it: both FOLLOW the link and hash whatever it now points to,
with no error raised. Not a new gap and not closable without holding a
handle open across the whole walk, which would be a far larger change;
there is also no portable `O_NOFOLLOW`-equivalent open on Windows to
close it more cheaply.
