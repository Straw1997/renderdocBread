# Launcher dispatch

Derive the start command from static evidence. Work down this list and stop as soon as a usable
start line appears; do not jump to driving the launcher UI.

## Read the launcher's own code first

Before spending time on trial commands, extract the strings the launcher and the title's platform
layer already contain. They answer the question directly: which protocol scheme is registered, what
the command line format is, and what the title checks before it agrees to start.

This is the highest-yield step and it costs one command per binary:

```powershell
# ASCII and UTF-16LE strings from a binary
$path = '<launcher or platform binary>'
$bytes = [IO.File]::ReadAllBytes($path)
$ascii = [Text.Encoding]::ASCII.GetString($bytes)
$utf16 = [Text.Encoding]::Unicode.GetString($bytes)
($ascii + "`n" + $utf16) -split "`r?`n" |
  Select-String -Pattern '://|--game|--reason|--session|launcher|auth|token|ticket|refus|please' |
  Select-Object -First 60
```

Worth extracting, in this order:

1. the launcher executable — protocol schemes, `--flag=%1` format strings, error text
2. the title's platform/SDK DLL (often `*SDK.dll`, `PlatformProcess.*`) — what it validates about
   its parent process or session
3. the title executable itself — the arguments it parses and the messages it shows on refusal

The error messages are the most useful output. A string like
`"The game was not launched from the launcher"` tells you the check exists and roughly what it
inspects; the strings around it usually name the mechanism.

This replaces guessing. A binary that contains `--game=%1 --reason=%2` has told you the exact
start line the vendor uses.

## Evidence order

**a) The shortcut.** Inspect the `.lnk` target and its arguments:

```powershell
(New-Object -ComObject WScript.Shell).CreateShortcut('<path>.lnk') |
  Select-Object TargetPath, Arguments, WorkingDirectory
```

Both `TargetPath` and `Arguments` often carry the full start line the vendor uses.

**b) The launcher's own configuration.** Its directory holds the title entry, install path,
region or channel flags, and sometimes the exact start arguments. Read `json`, `ini`, `xml`,
`yaml`, `vdf`, `acf`, `cfg`, `db` files and the registry keys under `HKCU\Software\<vendor>` and
`HKLM\SOFTWARE\<vendor>`.

**c) Its command line interface.** Run `<launcher> --help`, `-h`, `/?`, and check the vendor's own
documentation strings inside the binary for switches.

**d) The title executable's expected arguments.** Search the title binary for argument names it
parses (`-token`, `--session`, `-launch`, `--uid`) and check any crash or log output for the
argument list it was started with.

**e) The protocol handler.** Many launchers register a URL scheme in the registry under
`HKCU\Software\Classes`; invoking it is a single non-interactive call.


## What a shell-based storefront looks like from outside

Storefront clients spawn a short chain rather than the game directly. Knowing the shape saves a
lot of probing, and the shapes below recur across vendors.

### The chain, not the binary

A three-stage chain is common: the storefront client starts a routing helper, the helper starts a
per-title helper, and the title itself is the third process. Matching only the title's executable
name shows nothing until the last stage, which reads as "it did not start".

```
survey_process_neighbourhood(<title fragment>)
```

`chain` shows the ancestry of whatever matched, so a title that failed to launch still reveals the
helper that was supposed to launch it. Match the helper's name too and the picture completes.

The practical consequence: the helper is usually still alive after a failed start, and its window
is where the start control lives. It is also the process that holds the session the title wants,
which is why a direct start gets refused.

### Registered URI forms

Storefronts commonly register a scheme and an action format, something like
`scheme://action=<Action>&item=<id>`. The strings inside the client binary give the exact spelling:

```
<client>.exe | strings | Select-String '://|action=|--[a-z]+=%'
```

Two limits are worth knowing before spending time on this route:

- an already-running client may treat the URI as "show the page" and drop the arguments, because
  the instance was started with a different entry parameter
- the URI usually opens the title's page in the client rather than starting the title

So a URI is a way to reach the start control, not a way to skip it. When it does not start
anything, that is the expected behaviour, not a failure to debug.

### The start control is a button

When the client's own page holds the start control, the command line only exists after a click.
The sequence that works: click, then read the command line the client built, then record it. See
"Capturing the command line when a button was the only way" below. One click, recorded once, and
the next session needs no click at all.

### Creation is visible before the first check

A title that inspects itself does not do so instantly. There is an interval between process
creation and the first check, and during that interval the process is writable. This is the whole
reason a suspended start works: create, attach, then let it run.

The interval is not advertised anywhere. `survey_process_neighbourhood` gives you the way to find
it: a process that is alive but small and windowless has not run its startup code yet. Read it
twice a few seconds apart. If it grew, the check has probably run; if it did not, the window is
still open. Treat the interval as something to measure on the machine in front of you, not as a
fixed number.

## Known launcher families

| Launcher | Where the start data lives | Non-interactive start |
|---|---|---|
| Steam | `libraryfolders.vdf`, `steamapps/appmanifest_<id>.acf` (`installdir`, `StateFlags`) | `steam.exe -applaunch <appid> <args>` |
| Epic | `.item` manifests under `ProgramData/Epic/.../Manifests` | `com.epicgames.launcher://apps/<id>?action=launch` |
| WeGame | the install directory's config files | `wegame://` handler |
| Ubisoft | Ubisoft Connect settings files | `uplay://launch/<id>/0` |
| EA app | the local cache | `origin://launchgame` |
| Battle.net | `Battle.net.config` | `battlenet://<title>` |
| GOG Galaxy | `goggame-<id>.info` | `galaxy://` |
| Xbox app | the AppX manifest | `shell:AppsFolder` entry |
| Anything else | the launcher directory's config, or the title executable's own command line | run the title directly with the recorded arguments |

## Choosing between them

When the evidence gives a start line, start the title with it directly. When it gives only a
protocol URI, invoke the URI.

Only when every path above yields nothing should you consider driving the launcher. Some launchers
will not start their title any other way — the deep link merely switches pages, and the executable
refuses a direct start. In that case driving the launcher is the right move, and `SKILL.md` gives
the order to try inside it (InvokePattern first, then window messages, then synthetic input).

Whichever tier finally starts the title, the very next thing you do is capture the command line it
used. That capture is what turns a one-time click into a reusable tier-1 route.

## Record the real start line

Once the title is running, read how it was started before doing anything else:

```powershell
Get-CimInstance Win32_Process -Filter "Name=<title>.exe" |
  Select-Object ProcessId, CommandLine
```

That line is exactly what the launcher used, including its session ticket. Hand it to the Host
so the next session starts from it:

```
save_injection_profile(exe_path=<title>, action=<route>, cmd_line=<the CommandLine above>,
                       launcher_path=<launcher>, requires_admin=<true|false>,
                       notes="<what held, what must not be retried>")
```

Re-read it on each launch because the ticket is usually renewed, and update the record when it
changes.

If `CommandLine` comes back empty, subscribe to process creation first and start the title again:

```powershell
Register-CimIndicationEvent -Query "SELECT * FROM Win32_ProcessStartTrace WHERE ProcessName='<title>.exe'" -SourceIdentifier BreadGameStart
```

## When the title exits within seconds

That start path was rejected: the launcher supplies a session ticket, a region flag, or a channel
argument that the direct start omitted. Return to the launcher evidence above and recover the
missing argument. Do not keep starting the executable the same way, and do not conclude the title
is unconnectable.

## Finding the process that owns the device

Client software is often two layers: a launcher shell and a render process. The one worth
connecting holds the graphics device and usually owns the visible window.

```powershell
Get-Process | Where-Object { $_.MainWindowTitle -ne "" } |
  Select-Object Id, ProcessName, MainWindowTitle
Get-CimInstance Win32_Process -Filter "Name='<candidate>.exe'" |
  Select-Object ProcessId, ParentProcessId, CommandLine
```

Compare window ownership against the launcher parent chain. Connecting to the shell produces no
error and no capture session.

## Capturing the command line when a button was the only way

If the title only starts from a launcher button, subscribe to process creation **before** pressing
it, so the exact command line is recorded the instant the title appears:

```powershell
$q = "SELECT * FROM Win32_ProcessStartTrace WHERE ProcessName='<title>.exe'"
Register-CimIndicationEvent -Query $q -SourceIdentifier BreadGameStart
```

Press the button (tier 2 in `SKILL.md`), then read the event and the live process:

```powershell
Get-Event -SourceIdentifier BreadGameStart | Select-Object -Last 1 |
  ForEach-Object { $_.SourceEventArgs.NewEvent | Select-Object ProcessID, CommandLine }
Get-CimInstance Win32_Process -Filter "Name='<title>.exe'" |
  Select-Object ProcessId, CommandLine, ParentProcessId
Unregister-Event -SourceIdentifier BreadGameStart
```

Store what you get with `save_injection_profile`, including `launcher_path` and the arguments that
were present. The point of pressing the button once is that no later session has to press it again:
the recorded command line is a tier-1 route.

If the launcher needs a human decision (login, captcha, an account prompt), say so once in the
reply — name the button and why — with the subscription already running, then record the command
line when it appears. Asking is a legitimate tier-3 step; asking before the command line and the
protocol handler have been tried is not.

## Reading the registry without freezing the machine

`reg query <key> /s` walks every subkey recursively. Under `HKLM\SOFTWARE\Classes` or a large
vendor tree that is thousands of keys and it saturates a core for as long as it runs — visible to
the operator as a stuck `reg.exe` in Task Manager. Query the exact leaves you need instead.

Read a single value:

```powershell
Get-ItemProperty -Path 'HKCU:\Software\<vendor>\<product>' -ErrorAction SilentlyContinue |
  Select-Object <name>
Get-ItemPropertyValue -Path 'HKCU:\Software\Classes\<scheme>\shell\open\command' -Name '(default)'
```

Enumerate one level at a time, and stop as soon as the entry you need appears:

```powershell
Get-ChildItem -Path 'HKCU:\Software\Classes' -ErrorAction SilentlyContinue |
  Where-Object { $_.PSChildName -like '*<prefix>*' } | Select-Object -First 20 PSChildName
```

Avoid:

- `reg query ... /s` on `HKLM\SOFTWARE` or `HKLM\SOFTWARE\Classes`,
- `Get-ChildItem -Recurse` on a classes or uninstall tree,
- reading a whole hive to search for one string.

If a recursive scan is genuinely required, bound it and run it detached so the operator's shell is
not blocked:

```powershell
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
  CommandLine = 'powershell.exe -NoProfile -Command "Get-ChildItem ... | Out-File <file>"'
}
```

Two protocol handlers and one config file answer the launcher questions; a full hive scan does not.

## Reuse beats rediscovery

Every start route you find belongs in the saved profile, not only the ones that used a command
line. The profile is what makes the second attempt quiet.

The value is highest for the routes that disturbed the operator least. Record, in this order of
preference:

1. a command line that starts the title with no window involved,
2. a protocol URI or a launcher switch that does the same,
3. a launcher button press — together with the command line the launcher used, so the button is
   never needed twice.

The last one is the whole reason to capture the command line after a manual start. A session that
took a button press once should never take a second one.

Fields worth filling even when they look obvious:

```
launcher_path      which launcher owned the session ticket
launcher_args      the arguments that mattered (not the whole line)
cmd_line           the exact line that held
requires_admin     whether the working route needed elevation
notes              what the title refuses — this is the part that saves the next session
```

`notes` should name the refusals explicitly: "direct start exits in 4s with an auth dialog; parent
process check in U8SDK; parent spoof plus a suspended-start module load works". That sentence is worth more
than the rest of the record.
