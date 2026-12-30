# Remark

[Download the latest release for macOS and Linux](https://github.com/Mentigen/remark/releases/latest)

| Platform | Download |
| --- | --- |
| macOS 14+ on Apple Silicon | `Remark-Desktop-…-macOS-arm64.zip` |
| Arch / CachyOS x86_64 | `.pkg.tar.zst` |
| Debian / Ubuntu x86_64 | `.deb` |
| Fedora x86_64 | `.rpm` |

Use the installer or archive, not its detached `.sig`. Both platforms use the same local Parakeet model, Qt editor and formatting rules. Personal settings and vocabulary stay on the device. This is an independent project, not the original macOS Remark

## macOS

Unzip, place `Remark Desktop.app` in Applications and open it. On first Record, confirm the one-time model download (about 640 MiB), then press Record again and grant microphone access. Stop, review and copy the result. Escape cancels recording in this editor. The original Remark can stay installed. In the packaged app, choose Right Option or F8 for this session after testing Record. Grant Input Monitoring for key state and Accessibility for direct field insertion. Keep the editor open in the background. Right Option is disabled while the original Remark is running. Unsupported fields, changed focus or rejected insertions return text to the editor for manual copy. A session is limited to five minutes

Use the update button to download a newer signed Mac archive to a folder you choose. This checks the signed manifest with the bundled release key, never replaces the running application and never bypasses Gatekeeper. Keep the previous app for rollback

In the text settings, export or import a JSON profile with only the vocabulary and three text switches. CDMS transfer requires an explicit action and a paired peer, and does not apply the received file automatically

The Apple Silicon bundle is ad hoc signed, not Apple-notarized. Gatekeeper may block it. Verify the archive signature against a trusted copy of `allowed_signers` or build from source. The release signature is separate from Apple signing

To build on arm64 macOS in a Python 3.12 virtual environment:

```sh
python -m pip install 'onnx-asr[cpu,hub]==0.12.0' PyQt6==6.12.2 pyinstaller==6.22.3
packaging/build-mac ../mac-output
```

## Linux

## Standalone editor

On x86_64 Linux with Python 3.11+, venv, PulseAudio utilities (or PipeWire with Pulse compatibility), Qt system libraries and Zenity, run `./install-desktop` from the extracted sources as a normal user. It creates a private environment, installs PyQt6 and ONNX ASR, and downloads the Parakeet TDT 0.6B v3 int8 model. Model and dependency licenses apply separately. For packaged installs, run `remark-desktop` after installing the package and confirm the first-run download. No root access is needed for model setup

Open Remark from the launcher. Select a microphone, record up to five minutes, stop, review the text and click Copy. Escape cancels inside the editor. Select the system default to follow default device changes between recordings. No global keyboard hooks or automatic paste in this mode. `remark-desktop --wav FILE` accepts mono 16 kHz PCM16. Recognition runs offline. On GNOME and KDE the editor uses standard Qt interfaces; those desktops have not been independently tested

## Hyprland adapter

The panel shows the source app icon and microphone levels. Before pasting, the guard compares the window address, PID and class. If the target changed or disappeared, an actionable notification offers manual copy instead. Tabs and fields in the same window cannot be distinguished. Normal paste uses the system clipboard, so clipboard managers may retain text. Dismissing the notification discards the manual copy option

## Supported setup

CachyOS, Hyprland 0.57.2, Quickshell (`qs`), Python 3, GNU patch, coreutils, wl-clipboard, notify-send and a notification daemon supporting actions. Start with a working hyprwhspr 1.39.0-1 setup in `toggle` mode with auto-submit disabled and your own hotkey. Other recording modes are not supported. The upstream files must match `upstream.sha256`. The patch uses the MIT-licensed upstream code, see `LICENSE.hyprwhspr`

This distribution uses a procedural panel. No macOS assets, extracted formatter, personal vocabulary, recordings, model weights or personal shortcuts are included. Recognition and punctuation depend on your existing backend and hooks

## Build and preview

Run in the release directory as your desktop user. The build copies the installed engine without modifying system files. Each version is built once. `use` switches a symlink, not running services

```sh
python3 -m unittest discover -s tests -v
./release build
./release use 2.1.0
root="${XDG_DATA_HOME:-$HOME/.local/share}/remark-linux"
REMARK_SIMULATE=1 qs -n -p "$root/current/panel/shell.qml"
```

## Run and roll back

For a foreground trial, stop any existing dictation engine and panel first, outside a recording. Run these commands in separate terminals in the same graphical session

```sh
"${XDG_DATA_HOME:-$HOME/.local/share}/remark-linux/current/bin/hyprwhspr"
```

```sh
qs -n -p "${XDG_DATA_HOME:-$HOME/.local/share}/remark-linux/current/panel/shell.qml"
```

To upgrade, stop both processes, build the new tag, select its version with `./release use X.Y.Z`, then start both processes again. To roll back, stop both processes, run `./release use 0.1.0` and start both again. Keep older builds. Switching versions does not restore backend packages, settings or vocabulary. To return to the original installation, stop the trial and restart the original services

## Recovery

The engine retains upstream device reconnect and resume handling. A fresh zero-volume signal displays a warning for five seconds. For optional recall, start the engine with `REMARK_RECALL=1`. Bind `python3 ~/.local/share/remark-linux/current/lib/src/recall.py` to a free shortcut to copy the last eligible result within five minutes. Adjust the prefix for custom XDG_DATA_HOME. The recall buffer lives in the engine process, not on disk. Any process of the same desktop user can request a copy. This does not disable upstream history or clipboard managers

## Timing

Set `REMARK_TIMING=1` for the duration of the paste stage only, with no text in timing output. `REMARK_FAST_PASTE=1` replaces the fixed wait with clipboard readback. A mismatch after the wait budget triggers manual copy instead. Leave this off with unreliable clipboard providers. `python3 bench.py` simulates an 18 ms clipboard delay, not speech recognition or a desktop benchmark

## Local text preferences

Optional `~/.config/remark-linux/preferences.json` (or under XDG_CONFIG_HOME), read per utterance. Keep it private. Exact Hyprland classes come from `hyprctl activewindow -j`. Literal mode skips all added formatting, not upstream processing. Prose uses conservative Russian punctuation heuristics and may get questions wrong. Chat removes a trailing period after a lowercase Cyrillic letter. Other apps use vocabulary only

```json
{
  "vocabulary": {"гит хаб": "GitHub"},
  "apps": {"kitty": "literal", "org.telegram.desktop": "chat", "writer": "prose"}
}
```

### Russian technical names

The existing **Технические термины** switch (`"technical": true`, on by default in Desktop) recognizes Russian pronunciations such as «гит хаб экшнс» → `GitHub Actions` and «эс эс эйч» → `SSH`. Matching is local, uses the longest phrase, and gives personal replacements priority. Literal mode skips formatting. Quotes, URLs, paths and command-like input can suppress the built-in dictionary for the whole utterance. Use literal mode for shells.

Ambiguous names need a cue in the same sentence: «скрипт на питоне» → `скрипт на Python`, but «питон в зоопарке» stays unchanged. For follow-up requests like «обнови питон», Remark can also use a small set of known product IDs from the last four minutes. These hints stay in memory, not in the profile. On Hyprland they come from successful pastes and reset on a different target; Desktop keeps hints within its editor, not in external hold mode or command-line transcription. This feature does not capture edits, record audio or save transcripts.

To add a shared name, edit `technical-ru.txt` (`Name|spoken form|another form`). Lines starting with `@` list abbreviations whose spoken letter names are generated. Run `python3 -m unittest discover -s tests` to check aliases and conflicts.

## Spoken edits

Recognition placeholders (`<unk>`) are discarded before formatting, including in literal mode. Missing words are not guessed. The built-in dictionary matches explicit aliases, not phonetic lookalikes: «постоянно» and «класть» stay Russian, while «постман» maps to `Postman` when technical names are enabled.

Add `"commands": true` to preferences for «ремарк новый абзац», «ремарк с большой буквы слово» or «ремарк удали последнее предложение». The last command removes only the preceding sentence from the current utterance, never existing document text. Set `"corrections": true` separately to collapse a repeated preposition pattern such as «в пятницу, ой, в четверг». This also handles short explicit restarts in the same take: «Можешь открыть. Ой, не так. Можешь сохранить?» → «Можешь сохранить?» and «Я хочу, чтобы было два, нет, нет, не так, чтобы было три» → «Я хочу, чтобы было три». It does not interpret a bare «нет» as a deletion. Disable both for verbatim dictation. Avoid command mode for shells. Undo inserted text using the target editor's undo function

## Optional history

Set both `REMARK_RECALL=1` and `REMARK_HISTORY=5` on the engine to retain up to five recent results for five minutes each. The limit is capped at 20. Run `recall.py` through Python with `--copy 2` for the second newest or `--clear` to empty this buffer. This does not clear other programs, pending manual copy notifications or the system clipboard

## Edit a selection

With PyQt6 and wl-clipboard installed, select text in a Wayland client supporting primary selection, then run `python3 edit_selection.py` via a shortcut. Review the original and draft. Copying needs explicit confirmation and never types into an app. Default cleanup collapses repeated words and spaces before punctuation. Use `--model NAME` only with a trusted offline Ollama server on loopback port 11434 and a locally installed model, optionally with `--instruction '...'`. Configure the server itself for offline operation. No model is included. Model quality depends on the selected offline model

## Translation and explicit dictionary exchange

`python3 edit_selection.py --model NAME --translate English` previews a translation of the selected text using the same offline setup. It does not automatically translate all speech

`python3 vocabulary.py --send PEER` previews the number of terms. Add `--apply` only for a trusted paired CDMS device with file reception enabled. Only vocabulary is sent as `remark-vocabulary.json`. On the recipient inspect this file, then run `python3 vocabulary.py --merge PATH` and repeat with `--apply` to import. Existing conflicting terms abort the merge. Save or move `preferences.json.bak` before another import. This exchanges the public app's preferences, not the native macOS app database. Tests mock transport and model output

## Switching existing services

On Linux, if both `hyprwhspr.service` and `remark-linux-panel.service` are already active under systemd user, run `./release build` once per version and `./switch 1.0.0` to activate a built version. Select an older build with the same command or run `./switch original` to remove only managed service overrides. Original restores the service commands, not the standalone `current` link or preferences. The switch refuses active recordings and attempts to restore prior overrides on restart failure. It checks service status, not speech quality. New installations can use the foreground instructions above

Set `"technical": true` in preferences to repair a narrow set of Russian misrecognitions around spoken Git commands. It is not a global replacement

## Local appearance

Before building, optionally set `REMARK_THEME_DIR` to a trusted local directory with `background.png` (432 x 88 recommended) and optionally `profiles.json` (2 to 500 arrays of 26 numeric heights). Profiles assume the idle dots are part of the background. These assets stay in the local build. Leave the variable unset for the built-in procedural style

## 1.0 compatibility

This version targets the pinned upstream package and Hyprland setup above. ASR, model downloads, optional desktop shortcuts and the external CDMS client remain separate. Use the existing toggle binding. Before changing versions, stop dictation, keep the previous build and check your application settings. A successful service restart is not proof the destination accepted a paste

## Idle operation

On Linux the panel waits on filesystem events while idle, rechecking once a second. It still samples at 30 Hz during recording. Missing runtime directories use a short polling fallback. Optional external realtime servers are not required for local ONNX mode

## Early recognition

Set `early` to true in preferences for local ONNX only. After a quiet pause the same recognizer processes a snapshot in memory. A changed prefix or resumed speech triggers a full decode. This is speculative decoding, not token streaming. It may add CPU time during long pauses. Default off

## Learn one correction

`python3 vocabulary.py --learn --apply` compares two phrases typed into the prompt, shows one short replacement and asks before saving. It does not monitor keystrokes or read other windows

## Cursor context

`context_apps` is an optional list of exact editor classes. With system Python, GI and AT-SPI available, the formatter requests one character before the caret to adjust spacing and capitalization. Empty by default. Literal profiles skip context. Unsupported fields, selections, password roles and timeouts fall back to ordinary text

## Cancel and retry

Use `python3 lib/src/actions.py cancel` from the built directory in a recording-only shortcut. Avoid binding plain Escape globally. Optional `replay: true` retains one recording of up to 60 seconds in memory for 60 seconds or until the next successful recording start. Use the recognizer Python environment to run `lib/src/actions.py replay [cached-model]` for a local int8 ONNX preview. Only confirmation copies the text. Same-user processes can access the runtime socket while the sample is available

## Settings

Run `python3 preferences.py` to open a Zenity checklist. Optional preview shows partial text during pauses using a local user socket. Leave it off when sharing the screen. It does not replace the original recording panel

## Signed updates

Run `./update` in a built release to check GitHub. Schedule `./update --apply` in a user timer for automatic same-major updates. The pinned OpenSSH signer verifies the version-specific archive before extraction. No downgrade or cross-major upgrade happens automatically. Keep `REMARK_THEME_DIR` set for local themes. Use `./switch 1.0.0` to return to a retained build, and pause the timer before a manual rollback

## Repository migration

The installed adapter up to 2.1.0 pins the old GitHub release URL. If you missed 2.1.1, download `remark-linux-2.1.1.tar.gz` and its `.sig` from the 2.1.1 release, then run in a new directory containing only those downloads. Use the existing trusted key, not a key downloaded alongside the archive. Keep your local `REMARK_THEME_DIR` set for a custom theme. Applies only to a pre-2.1.1 adapter, not package installations

```bash
set -eu
root=${XDG_DATA_HOME:-$HOME/.local/share}/remark-linux
file=remark-linux-2.1.1.tar.gz
ssh-keygen -Y verify -f "$root/current/allowed_signers" -I release -n remark-linux-2.1.1 -s "$file.sig" < "$file"
tar -xzf "$file"
cd remark-linux-2.1.1
./release build
./switch 2.1.1
```


## Kitty paste discovery (Hyprland adapter)

Kitty users can rebind `paste_from_clipboard` or `kitten smart_paste.py` in the standard Kitty configuration. Remark asks Kitty to load its merged default configuration before each insertion. Reload Kitty itself after editing. Explicit per-application paste rules and global paste modes take priority. Unsupported keys, conditional bindings, custom profiles supplied only on the command line and temporary runtime remaps may require a manual rule. Other applications use their existing resolver
