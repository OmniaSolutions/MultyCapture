# Decisions

Choices that a reader cannot recover from the code, because the code only shows
what was chosen and not what was rejected. Each entry records the alternatives
that were considered and set aside, so that a later change can tell "this was
never tried" from "this was tried and it did not work".

Entries are chronological. Everything before 2026-08-14 was reconstructed from
commit messages after the fact and cites the commit it came from; where a
rejected alternative is recorded there it is repeated here, and where the
commit records only the choice, no alternative is invented to fill the column.
Entries from 2026-08-14 onward were written as the decisions were taken.

---

## 2026-08-11 — Build the Linux bundle on the oldest distribution we support

**Decision.** The Linux CI job builds inside a `python:3.12-bullseye` container
(glibc 2.31) and packs the `.deb` with `dpkg-deb -Zxz` explicitly.
(`38cbca0`)

**Rationale.** The published `.deb` could neither be installed nor run on
Debian 11, for two independent reasons that both came from inheriting the build
host's defaults. `dpkg-deb` on `ubuntu-latest` compresses with zstd, which dpkg
only learned to read in 1.21.18 — Debian 11 ships 1.20.13 and refused the
archive outright. Behind that, PyInstaller bundles the glibc-linked libraries
it finds on the build host, so freezing on glibc 2.39 produced a bundle
demanding `GLIBC_2.38` at runtime. glibc is backward- but not
forward-compatible, so the build host sets the floor for every machine that
will ever run the result.

**Alternatives rejected.**

- *Inherit the host's compression default.* Convenient on the runner and
  unreadable on the target — the failure appears only on the oldest supported
  distribution, which is the one least likely to be tested on.
- *Keep building on `ubuntu-latest`.* Produces a bundle that runs on the
  runner and nowhere older, and nothing in CI notices.

**Consequence worth knowing.** The bullseye image is minimal where the Ubuntu
one was not, which exposed missing build-time dependencies — `xauth`, plus the
xcb/gtk libraries Qt's platform plugins link against. PyInstaller silently
drops libraries it cannot resolve at freeze time, so these would have gone
missing from the bundle rather than failing the build.

---

## 2026-08-11 — Windows autostart as a Startup shortcut, not a registry Run key

**Decision.** The Inno Setup installer's optional autostart writes a
`{commonstartup}` shortcut instead of an `HKCU\...\Run` value. (`74325f4`)

**Rationale.** Under an administrative install the `HKCU` hive belongs to the
elevated account, not to the user who will actually run the application, so the
Run key is written for the wrong user and the option silently does nothing.

**Alternatives rejected.**

- *The `HKCU` Run key.* The obvious mechanism, and wrong for exactly the
  install mode most likely to be used in a managed environment.

---

## 2026-08-11 — The SVG icon is the source of truth; the tray icon is not an asset

**Decision.** The application mark is authored as SVG; the `.png` for the
desktop entry and the `.ico` for the Windows executable are rendered from it.
The `.ico` is assembled from PNG frames rather than ImageMagick's default. The
tray icon is drawn programmatically and reads no asset file. (`d6e0899`)

**Rationale.** One source keeps the desktop entry, the executable and the
installer from drifting apart. ImageMagick writes small `.ico` frames as
uncompressed BMP, which quintupled the file for no visible gain.

**Alternatives rejected.**

- *Hand-maintained raster assets per platform.* Three files to update, and
  nothing that fails when one is forgotten.
- *ImageMagick's default `.ico` assembly.* Five times the size, identical
  appearance.
- *Driving the tray icon from the same asset.* The tray needs a different
  mark per state and a crisp rendering at whatever size a panel asks for;
  see the 2026-08-13 entry on drawing it at seven sizes.

---

## 2026-08-11 — Turn a finished recording into a document without being asked

**Decision.** When a recording stops, the `.docx` is generated and handed to
the system's default editor. It is a checkable menu item, on by default and
remembered. Separately, "Generate .docx from last session" became
"Generate .docx…", which asks for a destination folder *before* building
anything. (`ad09e1b`)

**Rationale.** Finishing a recording and then hunting through the menu to turn
it into a document was the common case; the menu item existed only to serve it.
The on-demand route wrote the document silently beside the capture, which is a
poor place to find it.

**Alternatives rejected.**

- *Writing beside the capture and telling the user where it went.* A path in
  a notification still leaves them navigating to it.
- *Building the document first and asking where to save it afterwards.* The
  build is the slow part; asking first means a cancelled dialog costs nothing.
- *Opening the editor on an empty recording.* Popping open a document with no
  steps in it is worse than doing nothing, so an empty recording is skipped.

**Consequence.** Opening is best-effort per platform (`os.startfile`,
`open(1)`, `xdg-open`, browser fallback). A desktop with no `.docx` handler is
not a generation failure, so it warns rather than reporting that the document
failed.

---

## 2026-08-12 — Test isolation happens at import time, and covers all three platforms

**Decision.** `tests/conftest.py` fixes `HOME` and the Qt platform at import
time rather than in a fixture, and forces `QSettings` into plain ini files in a
scratch directory. A separate fixture redirects the Documents lookup.
(`698cb93`, `48ab125`, `f2547de`)

**Rationale.** pytest imports test modules — and therefore PySide6 — during
collection, and neither the settings location nor the platform plugin can be
changed once a `QApplication` exists. Pointing `HOME` at a scratch directory
only isolates the XDG backend: `QSettings` uses the registry on Windows and
`~/Library/Preferences` on macOS, so a suite run there would have read and
cleared the developer's real settings, and a `.docx` test would have written
into their real Documents folder.

**Alternatives rejected.**

- *Isolating in a fixture.* Runs after the import that already fixed the
  location. Correct-looking and too late.
- *Redirecting `HOME` alone.* Works on the developer's Linux machine and
  damages the two platforms nobody runs the suite on daily.

---

## 2026-08-12 — Resolve every path through `platformdirs`, and split captures from documents

**Decision.** A `paths` module resolves three locations: templates and captures
under application data, generated documents under the user's Documents folder
in a `MultyCapture` subfolder. (`f2547de`)

**Rationale.** The captures root was the *relative* path `"captures"`, so
recordings landed wherever the working directory happened to be and the tray
and the CLI disagreed whenever they were started from different places.
Documents and captures are then separated deliberately: a recording is one
screenshot per event, and Documents is commonly synced to a cloud drive.

**Alternatives rejected.**

- *Building the path from `~/Documents`.* Both obvious guesses are wrong. The
  folder is localised on a non-English desktop (Documenti, Dokumente) and
  redirected under OneDrive on Windows, so string concatenation quietly
  creates a second folder beside the real one.
- *Keeping captures alongside the generated documents.* Pushes hundreds of
  screenshots into a synced folder.

---

## 2026-08-12 — The templates folder is the list of templates

**Decision.** Any `.docx` in the templates folder is a template. There is no
registry, no index and no import step. The template's *content* is kept, not
only its styles: a cover page or preamble survives and the generated steps are
appended after a page break. (`f2547de`)

**Rationale.** The folder is a list the user already knows how to edit, with a
file manager. Keeping content means a company template's cover page works the
way its author intended.

**Alternatives rejected.**

- *A registry of installed templates.* A second source of truth that can
  disagree with the folder, plus an import step for what is otherwise a
  file copy.
- *Applying only the template's styles.* Discards the preamble, which is
  usually the reason a company template exists.

**Details that only show up in use.** Word's `~$name.docx` lock files are
skipped, and an empty template gets no page break so the document does not open
on a blank page.

---

## 2026-08-12 — One rule for choosing a template, on both routes to a document

**Decision.** The Template submenu either names a template (or an explicit
blank document), in which case nothing is asked, or sits at "ask every time",
in which case the chooser opens — including when a recording stops. With no
templates installed the chooser is skipped entirely. (`f2547de`)

**Rationale.** The rule is the user's own: set a default and never be asked,
or leave it unset and be asked every time. One rule covers both the automatic
and the on-demand route, so the two cannot drift.

**Alternatives rejected.**

- *Asking on the on-demand route only.* Makes the automatic route silently
  pick something, which is the route that runs most often.
- *Showing the chooser when only one option exists.* A dialog offering one
  choice is not a choice.
- *Failing when a configured template has been deleted.* It falls back to
  asking instead — a missing template should not cost the document.

---

## 2026-08-12 — Read the clicked label with OCR, at generation time, over a small region

**Decision.** Steps name their target — `Click "Save" in "Orders".` — by
running OCR over a small region around the click point, during document
generation. (`1f3214f`)

**Rationale.** A capture recorded where a click landed but not what it hit, so
every step read `Click in "Some App".` — true, and useless to anyone following
it. The text was already English and already imperative; what it lacked was the
target.

**Alternatives rejected.**

- *OCR over the whole screenshot.* About three times slower per event, and it
  returns a paragraph of surrounding chrome when the useful answer is one or
  two words.
- *OCR during recording.* A tenth of a second per event is not something a
  recorder can spend without dropping events.

**Three things the measurements forced.** Grayscale is required rather than an
optimisation — a colour crop of white text on a blue button reads as nothing at
all, and primary buttons are light-on-coloured nearly everywhere, so skipping
it loses precisely the clicks that matter most. Upscaling 3×, because UI text
is small. Per-word confidence, because a crop clips whatever borders the
control and those fragments come back as characters (`a Salva`, `Annulla |`) —
the real word scores in the 90s, the fragment in the 40s.

---

## 2026-08-12 — OCR is optional, and CI must not silently skip it

**Decision.** No tesseract means no labels and a document that reads exactly as
it did before. The package `Recommends: tesseract-ocr` rather than depending on
it, and CI sets `MULTYCAPTURE_REQUIRE_OCR` so the OCR tests fail rather than
skip. (`1f3214f`)

**Rationale.** The feature degrades cleanly, so it should not be a hard
dependency. But a test that skips when a package is missing reports success for
a workflow that lost the package, which is the one case worth catching.

**Alternatives rejected.**

- *`Depends: tesseract-ocr`.* Forces a large dependency for a feature that
  degrades to exactly the previous behaviour.
- *Letting the OCR tests skip in CI.* Green for the wrong reason.

**Related.** `condense()` stays a pure function of the event stream — labels
are read by `generate.labels` and passed in — so the module that writes the
text needs no files and no OCR to test.

---

## 2026-08-12 — A model may reword steps and do nothing else, and a bad reply is rejected whole

**Decision.** The AI feature rewords steps only. `payload.parse` refuses a
reply that merges, reorders, drops, duplicates or invents steps, and a refused
reply leaves the document with its original text. Only text is sent — no
screenshots, no coordinates, no paths. (`1f3214f`, `ffd0503`)

**Rationale.** Restricting the model to wording is what makes the result
checkable: the reply must describe the same steps, by index, and that is a
property a parser can enforce. Rejecting whole rather than in part matters
because a half-applied rewrite is far harder to notice than one that plainly
did not happen.

**Alternatives rejected.**

- *Letting the model restructure the procedure.* Nothing left to check the
  reply against; an invented step reads exactly like a good one.
- *Applying the steps that parsed and skipping the rest.* Produces a document
  that is partly rewritten and gives no signal that anything was dropped.

---

## 2026-08-12 — The AI feature is off by default

**Decision.** Off by default, unlike every other option added around it.
(`ffd0503`)

**Rationale.** The other options have no consequences beyond the document. This
one sends captured text off the machine unless the chosen backend is local, and
that is not a decision to make on someone's behalf.

**Alternatives rejected.**

- *On by default, like the rest.* Would send the user's captured text on the
  first run, before they had any reason to look for the setting.

---

## 2026-08-12 — Speak HTTP to the AI backends; ship no vendor SDK

**Decision.** Four backends — Ollama, Claude, OpenAI-compatible (one backend
for ChatGPT, Groq, DeepSeek, Mistral, OpenRouter, LM Studio, where the base URL
is the only difference) and Gemini — each a single JSON POST over the standard
library. (`ffd0503`)

**Rationale.** This is a packaging decision, and it was measured. PyInstaller
follows imports inside functions, so a client library merely *installed on the
build machine* ends up in the installer: `anthropic` alone added 16 MB and
dragged in `pydantic_core`, `jiter` and its own copy of libssl — an OpenSSL
shipping to users that nobody chose. HTTP makes the packaged app behave exactly
like a source checkout.

**Alternatives rejected.**

- *Bundling the vendor SDKs.* The 16 MB and the unchosen OpenSSL, per vendor.
- *Excluding the SDKs and telling the user to `pip install anthropic`.* Not
  something that can be done inside a frozen bundle — the instruction is
  impossible to follow in the shipped app.

**Cost accepted.** Protocol details are ours to maintain, so each backend
documents the request and reply shape it depends on, and the tests exercise all
four against a real stub server rather than a mocked client.

---

## 2026-08-12 — Credentials: environment, then keyring, then a private file — never QSettings

**Decision.** Keys are looked up in the environment first (including each
service's conventional variable), then the keyring, then an owner-only file.
They are never written to `QSettings`. (`ffd0503`)

**Rationale.** `keyring` finds its backends through entry-point metadata that
does not survive freezing, so a keyring-only design leaves the packaged app
unable to store a key at all. Consulting the environment first means anyone who
already has `ANTHROPIC_API_KEY` set is not asked to type it again.

**Alternatives rejected.**

- *keyring alone.* Works from a source checkout, fails in the shipped
  application — the inverse of what testing would suggest.
- *`QSettings`.* That is the registry on Windows and a plain ini file on
  Linux; neither is a place for a secret.

---

## 2026-08-12 — Show the prompt, summarise the payload

**Decision.** The prompt is shown before every send and can be edited there or
kept as the new default. The payload is summarised rather than displayed.
(`ffd0503`)

**Rationale.** The prompt is the part worth adjusting per run. The payload is
machine-written JSON, and showing it invites editing it — an edited payload is
the one thing that could put text in the document that was never captured.

**Alternatives rejected.**

- *Displaying the full payload.* Turns a review step into an editing surface
  for the one field whose integrity the whole feature rests on.
- *Showing neither.* Removes the last check before captured text leaves the
  machine.

---

## 2026-08-12 — Say what a step caused, by differencing consecutive screenshots

**Decision.** A step gains a sentence describing what happened —
`"Save changes?" appears.` — from comparing its screenshot with the *next*
step's. No model involved; on by default. (`8b271d5`)

**Rationale.** A capture records what was done; the difference between the
screenshots says what *happened*, which is the half a written procedure
normally supplies from memory. The comparison is against the next step's
screenshot deliberately: those are the two images the reader has in front of
them, so the sentence explains a difference they can see rather than one
recorded between moments they never saw.

**Alternatives rejected — all three were measured.**

- *Flood-filling from the click point to size the widget under it.* Fragile —
  a click landing on a button's letter rather than its fill grows a 1×6 pixel
  region — and up to 2.9 s on a large uniform area, against 95 ms to read a
  label.
- *Describing a single screenshot.* Nothing to compare against, so it can only
  say what is on screen, which the window title and the click label already
  cover.
- *Differencing consecutive screenshots.* About 20 ms for a 1920×1080 pair,
  and it isolates the consequence of one action. Kept.

**A metric that measured less than expected.** Density — how much of the
changed box really differs — separates a wholly replaced view from anything
partial and nothing finer: a dialog only a shade off the background registers
as its border alone and scores *lower* than a few lines of text. Nothing is
built on it beyond that, and both the field and its test say so.

**Three rules against noise, each with a test.** The last step never has an
outcome, since no later screenshot exists; what was just typed is not echoed
back, since the changed region after a "Type …" step holds exactly those words;
and screenshots of differing sizes produce nothing at all, because aligning a
window that moved would invent differences that were never on screen.

---

## 2026-08-13 — Notifications must not go through `QSystemTrayIcon.showMessage` on Linux

**Decision.** Popups go straight to the notification service via `gdbus`, with
`notify-send` behind it and the tooltip behind that. Windows keeps Qt's own
path. (`f6d1a1d`)

**Rationale.** The tray icon vanished the moment a recording started. Under
StatusNotifierItem, Qt implements `showMessage` by putting the item into
`NeedsAttention` and setting its *attention icon* to the message's, so the
panel stops drawing the application's mark and draws `dialog-information`
instead — permanently. On the session bus:

```
before  Status = "Active"          AttentionIconName = ""
after   Status = "NeedsAttention"  AttentionIconName = "dialog-information"
```

The "generic icon" being reported was literally the standard info icon.

**Alternatives rejected.**

- *Three earlier hypotheses — the icon format, the frozen build, the update
  rate.* All measured, all wrong. Recorded because they are the obvious
  places to look and each one costs an afternoon.
- *Calling `Notify` from PySide6 directly.* `replaces_id` is a uint32 and
  PySide6 marshals int32, which the service rejects.

---

## 2026-08-13 — Draw the tray mark at every size a panel might ask for

**Decision.** The tray icon is generated at seven sizes (16/22/24/32/48/64/128)
and tinted per state: blue idle, amber counting down with the seconds inside
the lens, red recording. (`f6d1a1d`)

**Rationale.** A panel asks for the size it wants, and scaling one 64px pixmap
down to 22px turns a crisp mark into mush.

**Alternatives rejected.**

- *One pixmap, scaled on demand.* Blurred at every size but the authored one.

---

## 2026-08-13 — "Local" is a property of the configured host, not of the backend class

**Decision.** `is_local` is derived from the configured host rather than being
a class attribute. (`f6d1a1d`)

**Rationale.** Ollama pointed at another machine was reported as local, so the
confirmation dialog promised the captured text stayed on this machine while
sending it to a server on the network — a false statement in the one dialog
whose job is to let the user decide.

**Alternatives rejected.**

- *A class-level `local = True` for Ollama.* True of the default
  configuration and false of the one the user actually set up.

**Followed up on 2026-08-14** by splitting `needs_key` out of it; see below.

---

## 2026-08-14 — Remove the technical labels from the generated document

**Decision.** The metadata line under the title carries the step count and the
capture date only. The line that read
`8 steps (condensed from 24 events) · captured 2026-08-12 11:23 · Linux-5.10.0-13-amd64-x86_64-with-glibc2.31`
now reads `8 steps · captured 2026-08-12 11:23`. Screenshot captions carry the
application name and no longer the elapsed time (`t+12.3s`).

**Rationale.** The reader of the document is someone following a procedure. The
condensation ratio describes how the tool works, not what they must do; the
kernel version describes the machine that recorded it, not the machine they are
sitting at; and the elapsed time is measured from the start of a recording they
never saw. All three cost nothing to remove and are noise to their only
audience.

**Alternatives rejected.**

- *Keep them behind an option.* Adds a setting for something no reader asked
  for. An option is only worth its surface when both answers have users.
- *Move the OS string into the document properties instead of the body.* The
  data is already in `session.json` next to the capture, which is where a
  developer would look for it; a second copy in a file meant for readers is
  not a better hiding place.

---

## 2026-08-14 — Headings must survive a template that has no heading styles

**Decision.** `_heading()` checks for the `Title` / `Heading N` style before
writing, uses it when present, and falls back to a directly-formatted bold
paragraph when it is not.

**Rationale.** `python-docx`'s `add_heading` resolves the style by name and
raises `KeyError` when the template defines neither. This is not an exotic
case: a company template is usually built by cleaning up an existing document,
and Word drops styles nothing is using. The one that triggered this —
`OmniaSolutions.docx` — carried only Body Text, Caption, Footer, Header,
Heading, Index, List and Normal, and every generation against it failed
outright.

Where the style exists the document inherits the template's own look and stays
navigable in Word's outline. Where it does not, the text is still visibly a
heading and no styles are added to somebody else's template.

**Alternatives rejected.**

- *Inject the missing styles into the template.* Silently modifies a design
  someone else owns, and the injected heading would clash with the template's
  typography rather than match it.
- *Refuse the template with an explanatory error.* The user chose that file
  deliberately. Making them repair a Word template to use the feature is a
  worse outcome than a heading that is bold instead of styled.
- *Call `add_heading` and catch the `KeyError`.* Tried, and wrong:
  `add_heading` inserts the paragraph and only then applies the style, so the
  failed call leaves its paragraph behind and the fallback writes every heading
  twice. Caught only by printing the real document text — the exception path
  looked correct.

---

## 2026-08-14 — A one-hour request timeout for Ollama, and the default for everyone else

**Decision.** `OllamaProvider` defaults to `TIMEOUT = 3600.0`. The cloud
providers keep the shorter shared default.

**Rationale.** A self-hosted model runs as fast as the machine under it, and
that machine is often a spare box without a GPU. The one measured during this
work reported `library=cpu` and 0.66 prompt tokens per second; a twelve-step
procedure is roughly 700 tokens of request, so around twenty minutes before the
model begins to answer. Under the shared default every real session would abort
mid-request and read as a broken integration. For a self-hosted backend the
long wait is the normal case, not a symptom — the timeout should catch a hung
server, not slow hardware.

**Alternatives rejected.**

- *Keep the shared default.* Makes the feature unusable on exactly the setup
  it was added for.
- *Expose the timeout as a setting.* The user cannot know the right number
  before their first run, which is the run that would fail.
- *Short timeout plus automatic retry.* A retry pays the same wait again, and
  the model has no memory of the abandoned attempt.

---

## 2026-08-14 — `needs_key` is a separate question from `is_local`

**Decision.** `Provider` gained a `needs_key` property alongside `is_local`.
Ollama sets `needs_key = False` unconditionally, while `is_local` stays derived
from the configured host.

**Rationale.** The two were one flag and it was wrong in both directions for
the same configuration. An Ollama instance on another machine on the LAN needs
no credential — it authenticates nothing — but the text does leave this
computer. Collapsing the two meant either prompting for a key that does not
exist, or telling the user their capture stays on their machine while it is
being sent to another host. The second is the one that matters: the promise of
a local backend is privacy, and a promise that is silently false is worse than
no promise.

**Alternatives rejected.**

- *Treat a remote Ollama as needing a key.* Asks for a secret that has no
  meaning and blocks a working configuration.
- *Treat all Ollama as local.* Keeps the honest-looking label while the data
  goes over the network — the failure this change exists to prevent.

---

## 2026-08-14 — A rotated log file in the application data directory

**Decision.** `logs.py` writes to `<data_dir>/logs/multycapture.log`, rotated at
1 MB with three backups, at INFO by default and DEBUG under
`MULTYCAPTURE_DEBUG=1`. The tray gained an **Open log** entry.
`ai/rewrite.py` became the single place a rewrite is performed, so that a
rejected reply is recorded in exactly one place.

**Rationale.** The interesting failure is not "the rewrite was rejected" but
*what the model actually replied* — prose instead of JSON, an invented step, a
truncated array. That reply is the only thing that explains the rejection and
there was nowhere for it to go: the tray notification says the rewrite failed
and disappears. The user reported a JSON error with no way to see it; the log
reproduced it on the first run.

DEBUG is off by default because a rewrite request carries the whole procedure,
including every string the user typed while recording.

**Alternatives rejected.**

- *Write to stderr.* The PyInstaller bundle is launched from a desktop entry
  with no console attached; the output goes nowhere a user can reach.
- *Put the detail in a longer notification.* A notification cannot carry a
  multi-line reply and vanishes before it can be read or copied.
- *Upload a crash report.* This is the user's own captured text and the
  model's reply about it. It stays on the machine.

---

## 2026-08-14 — One file holds the version, and a tag that disagrees fails the build

**Decision.** `src/multycapture/_version.py` contains `VERSION = "…"` and
nothing else. `__init__.py` re-exports it, `pyproject.toml` declares the version
dynamically from it, `installer/version.sh` reads it with sed, and
`.github/derive-version.sh` fails a tagged build whose tag does not match it.
The number moved to 0.2.0.

**Rationale.** Five places held a version and three defaulted to the literal
`0.1.0`, so they drifted in silence: the `.deb` under test was labelled 0.1.10
while the application inside it stamped `app_version: "0.1.2"` into every
`session.json`. Every recording made in the last few days is labelled with a
version that never existed, and nothing in the build could have noticed.

A tag is a claim about what is in the artefact, and nothing enforced it.
Bumping is a one-line edit made weeks after the code was written, which is
exactly the kind of omission CI should catch rather than a human.

**Alternatives rejected.**

- *A plain `VERSION.txt`.* Easiest of all to read from a shell, and it breaks
  the shipped application: PyInstaller follows imports, not data files, so the
  file would have to be listed in the spec and would be missing from the frozen
  build the first time someone forgot. A Python module is followed
  automatically.
- *Keeping the string in `__init__.py`.* Works, and puts the sed match in a
  file that has every reason to grow imports later. A file with one job cannot.
- *Deriving the version from the git tag alone.* Leaves a working tree with no
  version at all, and the application needs one at runtime to stamp recordings.
- *Letting a mismatched tag through with a warning.* A warning in a CI log is
  read after the release, not before it.

**Found while doing this.** The old CI step read `${GITHUB_REF_NAME#v}`, which
is the *branch* name outside a tag build, so every branch build produced a
Windows installer versioned `main` — and the `|| '0.1.0'` fallback could never
fire, because `main` is not an empty string.

---

## 2026-08-14 — A dry run against the configured backend, in the settings dialog

**Decision.** **Test this backend** sends two invented steps through the real
prompt and the real parser, on a worker thread polled by a `QTimer`, and reports
one of three outcomes: not reached; reached but the reply did not parse; or
working, with an estimate of how long a real procedure would take.

**Rationale.** Three things can be wrong and the remedies have nothing in
common — a wrong address, a model too slow to be practical, and a model that
cannot produce the requested format. The third is the expensive one: a rewrite
of a real session can take twenty minutes on CPU, and finding out at the end
that the model writes prose is a poor way to spend an afternoon. The probe is
small enough to answer quickly and shaped exactly like a real request, so it
proves the thing that actually fails. The timing estimate turns the "it is
slow" complaint into a number before the user commits to the wait.

**Alternatives rejected.**

- *Check the server with `/api/tags` or an equivalent ping.* Proves the server
  is up and the model exists, which was never the failing part. It cannot
  distinguish a model that will produce the format from one that will not.
- *Run a real rewrite as the test.* That is precisely the twenty minutes the
  test exists to avoid.
- *Run the probe on the GUI thread.* Freezes the application for the duration
  of the call — up to the full hour the Ollama timeout now allows.


---

## 2026-08-23 — The screenshot says which mouse button, not just where

**Decision.** Beside the highlight ring, the document draws a small mouse seen
from above with the button that was used filled in: left, right, middle, or the
wheel with an arrow for the direction a scroll went. The glyph is drawn at
document-generation time, from `ClickDetail.button` and `ScrollDetail`, and the
name of the glyph comes from `steps.pointer_marker` — which shares
`scroll_direction` with `steps.describe`, so the picture and the sentence cannot
drift apart.

**Rationale.** The ring answers "where" and nothing else. A right-click and a
left-click on the same button produced identical pictures, and the distinction
survived only in the sentence above them — which is exactly the part a reader
working through a procedure skims. A reader who is following along rather than
reading looks at the image first.

**Alternatives rejected.**

- *Burn the mark into the PNG during recording.* The captures are the raw
  material: annotation is a rendering decision, and re-rendering an old session
  with a better mark is worth keeping possible. It would also have applied to
  new recordings only.
- *Say it in the caption instead.* The caption already carries the application
  name, and a second line of small grey text is not what a skimming reader sees.
- *Draw the glyph over the click point.* It would cover the thing the reader is
  being told to click. It sits diagonally outside the ring instead, and flips to
  the other side when a click near an edge would push it off the image.

**Not covered.** Double-click and drag, which a reader would want marked just as
much. Neither is recorded: `Recorder._on_click` hardcodes `click_count=1`, and
only the `down` edge is captured, so a release point exists nowhere. Both need
recorder and schema work before there is anything to draw.


---

## 2026-08-24 — The recorder ignores MultyCapture's own interface

**Decision.** Two mechanisms, because our interface reaches the screen in two
different ways. `Recorder._emit` drops any event whose active window carries our
own pid — the tray runs the recorder in-process, so that identifies the settings
dialogs exactly. And `Recorder.suspend()` / `resume()`, called by the tray on its
menu's `aboutToShow` / `aboutToHide`, cover the menu.

**Rationale.** Stopping a recording from the tray was itself a recorded click:
the document ended with a step reading "Click in MultyCapture" over a screenshot
of our own menu covering the user's work. The dialogs are worse than untidy —
the AI-credentials dialog takes an API key, and the screenshot is taken in
`_emit`, so the key would be sitting in a PNG in the capture folder. The pid
test now runs before the grab, not after it.

The menu needs its own answer because it is a popup: under X11 it is
override-redirect and need not become the active window at all, so the pid test
cannot be relied on to see it. Suspension flushes the pending typing buffer as
it engages, while the user's application is still the active one — held instead,
the text would be emitted when the menu closed and attributed to the wrong
window. Modifiers stay tracked through a suspension, so Ctrl held while the menu
opens still produces `ctrl+s` afterwards rather than a bare `s`.

**Alternatives rejected.**

- *Pid alone.* Cannot see the popup menu, which is the case the user actually
  hit.
- *Suspension alone, driven from every UI entry point.* Every future dialog
  would have to remember to ask for it. The pid test needs nothing remembered.
- *Blanking our windows out of the screenshot afterwards.* The screenshot would
  still have been taken, and the step would still be in the document.

**Failure mode considered.** A suspension that is never released records nothing
for the rest of the session, in silence. `_poll_state` already runs every 400 ms
to notice a hotkey stop; it now re-asserts `resume()` whenever the recorder is
suspended and the menu is not on screen. `resume()` is idempotent, so this costs
nothing.


---

## 2026-08-24 — No notification while a recording is live

**Decision.** `TrayApp._notify` sets the tooltip and stops there whenever
`self._recording` is true. `_begin` no longer announces "Recording started" at
all. The countdown message is given a life shorter than the countdown —
`max(1000, (start_delay - 1) * 1000)` — instead of a fixed four seconds.

**Rationale.** "Recording started" was posted *after* `Recorder.start()` had
already gone live, with a four-second life. Measured on a real session of 14
events: it is in shots 1, 2 and 3 — the first 3.8 seconds — in the top-right
corner, camera icon and all, over the user's work. Every recording began with
three contaminated screenshots.

The guard is on `_notify` rather than on the one message that caused it. A
notification is drawn on the screen we are photographing; that is true of every
message, and the next one added would have been in shot too. The fixed
four-second life had the same latent fault: harmless against the default 5s
countdown, and in the first screenshot for anyone who shortened the delay.

The words are not lost — the tooltip carries them, and it is not on the screen
being captured. The countdown message now also names Ctrl+Alt+Q, so stopping
needs neither the menu nor a second popup.

**Alternatives rejected.**

- *Shorten the popup and keep it.* Whether a notification daemon honours
  `expire_timeout` is not ours to decide; several ignore it. A popup that must
  not appear must not be sent.
- *Post it before the recorder starts, then start.* That is what the countdown
  already is. Adding a second wait to cover the popup makes the delay the user
  chose a lie.
- *Detect our own notification window and crop it out.* The screenshot would
  still have been taken with it in, and the popup can be positioned anywhere.

**Kept.** The failure message from `_begin` still pops: `self._recording` is
false on that path, and it is the one message the user must not miss.


---

## 2026-08-24 — The click that stops a recording is unwritten afterwards

**Decision.** `SessionWriter.discard_last_event` truncates the last JSON line,
deletes its screenshot and releases its sequence number.
`Recorder.discard_last_click` calls it when the last event is a click less than
three seconds old. The tray asks on `activated` and on the menu's
`aboutToShow` — the two moments a click can have landed on the tray icon.

**Rationale.** The tray icon lives in the panel, and clicking a panel does not
change the active window. Measured on a real session: event 14 of 14 is "click,
Terminal" — the click on the tray icon that ended the recording, indistinguishable
from the user's own work by every test available at the time it is written.
Neither the pid check nor menu suspension can see it, because both learn about
it from Qt, after pynput has already delivered it and the screenshot is on disk.

Taking it back is therefore the only honest option: whatever is written the
instant the button goes down cannot be filtered, only undone. Both entry points
are covered because a left-click stops the recording and a right-click opens the
menu, and either can be the last thing in a session.

The guards keep it from eating real work. Only a click — if the last event is
typing, the tray click was never recorded and the user's text must survive. Only
a recent one — a three-second window covers Qt's delivery latency and nothing
that could plausibly be someone's real last action.

The sequence number is released rather than skipped: numbers name the screenshot
files, and a gap in them reads as a missing capture rather than a deliberate
one. The truncation is computed from a byte count kept as lines are written,
because `tell()` on a text file returns an opaque cookie rather than an offset,
and it starts from the file's existing size so reopening a session cannot
truncate away someone else's events.

**Alternatives rejected.**

- *Drop clicks that land on the tray icon's rectangle.* `QSystemTrayIcon.geometry()`
  is empty under StatusNotifierItem, which is the protocol in use on this
  desktop — see the note in `gui/notify.py`.
- *Stop only by hotkey and remove the click-to-stop.* Ctrl+Alt+Q is already
  never recorded, but taking away the obvious way to stop is a worse tool.
- *Filter it when the document is generated.* The event and the screenshot would
  still be in the capture, and the capture is what a later re-render reads.


---

## 2026-10-15 — Test recordings ask UI Automation for the clicked control, through comtypes

**Decision.** A new capture mode, `test`, stores on every click the element the
accessibility API finds under the pointer (`Event.element`). On Windows it is
one `IUIAutomation::ElementFromPointBuildCache` call through `comtypes`, made
inside the input hook before the screenshot, with UIA's timeouts lowered to
250 ms. `PlatformBackend.element_at` returns `None` on Linux for now.

**Rationale.** The aim is a recording a machine can replay and check, and the
documentation output could not support it: OCR names a control by its pixels
("Fron; Plane" for "Front Plane") and nothing at all where there is no text.
Measured on a VM with Inventor 2025 and SolidWorks 2025 open, sampling a
336-point grid twice: a lookup takes 3.3 ms median with the cache request,
about 4.5 ms without it; OCR of a label took about 95 ms (entry of 2026-08-12).
Inventor's ribbon buttons come back with stable ids (`AppEditLinksCmd`) and
SolidWorks' feature tree with its item names (`Extrude2`).

Three measured or documented facts set the details:

- pynput 1.8.2 calls `on_click` from inside the low-level hook procedure
  (read in its source), and Windows silently removes a low-level hook that
  overruns `LowLevelHooksTimeout`, at most one second (Microsoft's
  `LowLevelMouseProc` documentation). Hence one round trip, and no ancestor
  walk in the hook: walking up to the window took 13 ms median and up to 65 ms.
- Importing comtypes and generating the UIA module took about one second; the
  first client in a process another ~70 ms before its first answer, later ones
  ~6 ms. `Recorder.start` therefore prepares and warms the lookup, and each
  thread creates its own client, since COM objects belong to their thread.
- UIA waits 2 s to connect and 20 s for an answer by default — long enough for
  a hung application to get the hook removed. Against a window that blocks on
  `WM_GETOBJECT` (`tests/_hung_window.py`), the lookup took 18 s with the
  default timeouts and 243 ms, returning `None`, with them at 250 ms. A Win32
  button whose thread merely sleeps does not test this: Windows reads its text
  without asking the thread, and the lookup answered in 5 ms.

**Alternatives rejected.**

- *pywinauto.* Found the identical element at 672 of 672 points and was no
  faster (4.5 ms); it adds pywin32, which the Windows backend avoids by using
  ctypes. Worth reconsidering for the replay side, where finding elements again
  is the job.
- *uiautomation (yinkaisheng).* Same answers, same speed, Windows-only, and a
  10,000-line module for one call.
- *A cross-platform library.* None could answer "what is under this point" on
  every platform: xa11y has no hit test, pyautoassist's recorder hit-tests on
  Windows only, terminator supports Windows only.
- *AT-SPI on Linux, now.* Measured on XFCE: fast (2–6 ms), but GTK3's
  `get_accessible_at_point` stops at notebook containers and SWT panels, Chrome
  exposed only its frame, and Qt applications and Thunderbird were not on the
  bus. Suspended until there is a Linux target that needs it.

**Ancestors, read in the hook as well.** A selector that survives a moved
window needs the chain of containers above the element, and the plan was to
walk it off the hook thread. Measured on the VM against a dialog in another
process, that cannot work: from an element whose window has closed, the walk
returns an empty chain without raising — so it would silently lose exactly the
clicks that close a dialog (OK, Save, Cancel). Caching the ancestors with the
element is not possible either: a cache request with `TreeScope_Ancestors`
fails with E_INVALIDARG. So the walk runs in the hook, right after the element,
one `GetParentElementBuildCache` per level in the control view, stopping at
the desktop (not stored). It takes 3-9 ms on a plain dialog (the first walk in
a process took 54 ms once, so the warm-up does one); on CAD interfaces this
morning's grid measured 13 ms median and up to ~65 ms. A 150 ms budget stops
it from starting further calls; a chain cut short is marked
`ancestors_complete: false`.

End to end on the VM, real hooks and an injected click on an OK button that
destroys its dialog: the recorded element is "OK" with the dialog as its one
ancestor. The whole click handler took 325-425 ms per click, of which
`element_at` with the walk was 19-22 ms; the screen grab (62-98 ms) and the PNG
save (241-334 ms) take the rest, and they take the same in a documentation
recording (301-501 ms). That cost was already inside the hook before this
change.

**Not covered yet.** Double-click and drag, clipboard, the state expected
after each step, any user interface for choosing the mode, and the replay
engine. The walk has not been timed end to end on a CAD. SolidWorks' CommandManager buttons and its graphics area expose no
element of their own, so OCR or image matching stays necessary there.

## 2026-10-16 — Screenshots are saved off the input hook; a slow ancestor walk is finished there too

**Decision.** The click handler grabs the screen and reads the element, then
hands the event to a writer thread (`SessionWriter.submit`, thread
`multycapture-writer`), which saves the PNG and appends the line to
`events.jsonl`, in order. The ancestor walk gets 50 ms inside the hook; a chain
cut short carries `ElementInfo.resume_walk`, which the writer thread runs before
the line is written, with up to 1 s more. The tray's "discard the last click"
first waits for the queue (outside the recorder's lock).

**Rationale.** Measured on the VM, a click spent 300-500 ms inside the hook,
two thirds of it saving the PNG (entry of 2026-10-15) — a third of the second
after which Windows drops the hook, before any slow element lookup. With the
save moved out, the same three-dialog script measured 46-108 ms per click in a
test recording (element 11-17 ms, grab 35-92 ms) and 49-97 ms in a
documentation one; the save, 156-275 ms, now runs on the writer thread.

The walk budget comes from the CAD VM (Inventor 2025 and SolidWorks 2025, the
336-point grid twice). With the walk wholly in the hook (150 ms budget) the
handler peaked at 227-231 ms on Inventor and left 6-7 chains incomplete per
pass. Each container of Inventor's ribbon (`Semplificazione`, `id_TabAssemble`,
`Assembly`, `Ribbon`) costs 30-40 ms to cross, against about 1.5 ms for a
Win32 level; the raw view costs the same. With 50 ms in the hook and the rest
on the writer thread: hook median 11.6-12.2 ms, p95 about 91 ms, maximum
125.7-130.5 ms; 29-30 Inventor points per pass needed the resume (median about
58 ms, at most 108 ms), and all 672 chains came out complete. A walk that meets
a missing parent before the desktop — the window has closed — is now marked
incomplete rather than complete.

**Alternatives rejected.**

- *Faster PNG compression in the hook.* On a 1920×976 shot, level 6 took 86 ms
  (370 KB), level 1 61 ms (401 KB), level 0 41 ms: about 30% saved, with the
  save still in the hook.

**Costs accepted.**

- If the process dies, the events still in the queue are lost; the lines
  already written stay valid (`events.jsonl` is still appended line by line).
- The queue has no bound: each waiting event holds its grabbed image, about
  6 MB for a full-HD screen. Clicks faster than one save every ~200 ms for a
  long time would grow it; not seen in use.

**Not covered yet.** The grab itself stays in the hook (35-206 ms measured on
the VM). The whole click — hooks, grab and element together — has not been run
on the CAD VM, which has no pynput or mss installed.

## 2026-10-16 — The recording mode is chosen in the tray

**Decision.** A "Recording mode" submenu offers *Documentation* (the default)
and *Test*; the choice is stored under `capture_mode` with the other tray
settings and passed to the recorder, which writes it into `session.json`. The
submenu is disabled from Start (countdown included) until the recording is over,
because the mode holds for the whole session. `mc record --mode` does the same
from the command line. An unknown stored value falls back to documentation.

**Rationale.** The tray started every recording with the default
configuration, so test recordings could only be made from the tests. A test
recording still produces the document, as any other (covered by a test).

**Linux.** The choice is offered there too, although `element_at` returns
nothing on Linux yet: the AT-SPI lookup is the next step (limits measured
2026-10-16: jeepney over D-Bus rather than gi, X11 for the window on top, a
walk of our own instead of GTK's hit test, accessibility switched on before
the application starts). Until then the user guide says so.


---

## 2026-10-16 — A click records the keys held down with it

**Decision.** `ClickDetail.keys` (schema 0.3) lists the keys down at the
moment of the click: the modifiers the recorder already tracked, then any other
key still held. The document says "Ctrl+click …" and draws the keys as caps
under the mouse glyph; a run of clicks is merged only when the keys match too.
A letter still held at the click belongs to the click: it is taken off the end
of the pending text, so it is not also a "Type" step.

**Rationale.** A Ctrl+click and a click do different things, and the step said
"Click" for both. Measured on the user's desktop first (input probe, 2026-10-16):
Ctrl and Shift arrive during clicks and drags with every button, and a held
letter autorepeats as more presses with one release, so held keys are a set
keyed by `Listener.canonical()`, not a count of presses. Ctrl+B with Ctrl
released first reports `'b'` both ways on X11, and `'\x02'` then `'b'` on
Windows, which `canonical()` maps to the same key — no key is left stuck.

**Not covered.** A letter tapped just before a click (the WebGL viewer's `b`,
which toggles a bounding box) stays a "Type “b”" step: the recorder cannot tell
an application shortcut from text. Keys held at a release with `capture_on` =
up are recorded the same way. Pillow's floor rises to 10.1 for
`ImageFont.load_default(size=...)`, the font of the key caps.

---

## 2026-12-05 — A finished recording can be handed to another program

**Decision.** `--on-finish PROGRAM` (tray, `mc tray`, `mc record`) starts
`PROGRAM` once a recording is over, with the path of a manifest written into
the session folder, `finish.json`, as its only argument; `--context FILE`
passes a JSON object through it untouched. The tray hands the recording over
after the automatic document, with its path, and at once when no document is
built. The tray's two ways of stopping (the menu, the hotkey seen by the poll)
now share one path, `_recording_over`, which does the notification, the
document and the hand-over. The format is in `CAPTURE_SPEC.md` §10.

**Rationale.** OmniaSolutions wants its programs to let users report a problem
by recording it: the open part (this program) manages the recording, a closed
program of theirs sends it and opens a support ticket — by web service when
the product has an activation code, by a mail to support otherwise (Matteo,
2026-12-05). The same reporting program is also to be started from the error
dialogs of those products, so it cannot live inside MultyCapture anyway.

**Alternatives rejected.**

- *A Python function loaded in-process (entry point or plugin folder).* The
  frozen build cannot import a package installed beside it, a crash in the
  plugin would take the recorder down, and a closed plugin loaded into this
  GPL program would form one work with it; a separate program started with a
  file is at arm's length. Matteo agreed on the separate program, built with
  Nuitka.
- *A command line with arguments in place of a program path.* Quoting differs
  between platforms and a shell would be one more thing to escape; everything
  the program needs goes into the manifest or the context instead.
- *Sending mail from MultyCapture or the customer's machine over SMTP.* It
  would need credentials shipped inside a binary, and outgoing mail ports are
  often closed; how to send is the reporting program's business.
- *Skipping the hand-over for an empty recording.* The program may have more
  to report than the steps (the error a product showed), so it is told and
  decides; `event_count` says there is nothing recorded.

**Not covered yet.** A mode in which another program starts a recording and
gets it back without the tray menu (`mc report`), and the dialog asking the
user to describe the problem, come next. The hand-over is tested on Linux;
the Windows flags (`DETACHED_PROCESS`, a `.bat` as the program in the test)
have not run on Windows yet.

---

## 2026-12-05 — `mc report`: the tray, in a mode of its own, for one report

**Decision.** `mc report --on-finish PROGRAM [--context FILE]` (and
`mc-tray --report …`) starts the tray in report mode: the recording starts by
itself after the start delay, the menu shows only "Stop and describe the
problem" and "Cancel the report", a click on the icon only stops, and when the
recording is over a dialog asks the user to describe the problem. Send builds
the document on a blank page, without AI and without opening it, hands it to
the finish action with the description (`description` in `finish.json`), and
quits. Cancel — in the dialog or the menu — hands nothing over and quits; the
recording is kept. Report mode changes no stored setting. It refuses to start
without `--on-finish`.

**Rationale.** A program that lets its users report a problem (Client2019,
CoreBom, OmniaConfigurator3, from their error dialogs) needs one recording and
then the hand-over, with no choices on the way: the template chooser, the AI
confirmation and an editor opening on the document would all be questions the
user cannot answer about a report for somebody else.

**Alternatives rejected.**

- *A second application or window just for reports.* The tray already has the
  countdown, the icon states, the stop hotkey, its own clicks kept out of the
  recording and the document job; a copy of them would be the same function
  written twice.
- *Asking for the description before the recording.* The user knows what to
  say once they have reproduced the problem, not before.
- *Treating a cancelled description as an empty one.* Cancel means the user
  changed their mind; sending anyway would be the one thing they did not want.
- *Counting the document's steps in the dialog.* The dialog says how many
  actions were recorded (events); the steps are condensed only when the
  document is built, after it.

**Not covered yet.** Run on Linux only (offscreen and Xvfb); a recording made
from a real product's error dialog, on Windows, has not been tried.

---

## 2026-12-14 — `mc report --description`: the text written before the recording

**Decision.** `mc report` takes `--description TEXT`, what the user already
wrote about the problem in the program that starts the report. The dialog at
the end shows it in its field and asks to confirm or complete it; what is in
the field at Send is the whole `description` of `finish.json`.

**Rationale.** OmniaSolutions' report form now asks for a description before
it offers the recording, since a report may also go without one (Matteo,
2026-12-14). Asking the same question again on an empty field made the user
write it twice. The question still comes at the end, for the reason given on
2026-12-05: the user knows what to say once they have reproduced the problem.

**Alternatives rejected.**

- *Reading `description` from the `--context` object.* The context is the
  other program's and MultyCapture never reads it (CAPTURE_SPEC, section 10).
- *Not asking at the end when there is a text already.* What the recording
  showed could not be added, and the dialog also says what is sent.
