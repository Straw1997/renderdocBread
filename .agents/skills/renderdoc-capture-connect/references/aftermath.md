# After it exits: reading the aftermath

A title that accepts a module and then leaves is the most common failure, and the least
informative one: there is no dialog, no error, sometimes not even a crash report. The temptation is
to change the route. Before doing that, work out which of four things happened, because each has a
different fix and three of them look identical from outside.

Read the evidence in this order. Stop at the first answer that explains what you saw.

## 1. Did it ever render?

If a frame was captured, the module attached and the device was reached; whatever happened next is
unrelated to the connection. Check the capture before anything else — a capture with real draw
calls and resources means the work was already done, and the exit is the title shutting down for
its own reasons.

If no frame arrived but the process lived for a while, the module attached without reaching the
renderer. Go to `connection-routes.md`: the attach point was wrong, not early and not late.

If the process lived only a few seconds and no frame arrived, continue below.

## 2. Did it exit by itself, or was it stopped?

The difference matters and is usually visible:

- an orderly exit leaves logs, a window that disappears cleanly, and a normal exit code
- an abrupt stop leaves no log entry at the point of death, and the title's own log ends mid-line

`survey_process_neighbourhood` again a moment after the exit tells you whether the process is gone
or merely renamed into a helper. If the launcher's own process is still alive and the title is not,
the title chose to stop.

## 3. Was the module still beside it?

A module copied next to the executable stays there. The next launch sees it before anything else
does, so a second attempt inherits the first attempt's state — including whatever made the title
stop. This is the single most common reason a retry behaves exactly like the first try.

```
inspect_connection_aftermath(<exe path>)
```

It answers two questions at once. Whether the target still has our module mapped — which matters
for understanding what happened, and cannot be changed from outside the process. And what is left
on disk: the module beside the executable, the marker recording it, the cached build, the backup of
the original.

Nothing is removed or even offered for removal unless it can be identified as something this
product created; a file belonging to the target is named in `notes` and left alone.

When `disk` holds something you recognise as yours, clear it before trying again:

```
clear_connection_traces(<exe path>)
```

A retry after clearing is a genuinely different attempt. A retry without clearing is the same
attempt with extra steps.

What clearing does not reach, stated plainly so you do not promise otherwise: a module already
mapped into a running process stays mapped until that process exits. There is no user-mode way to
unmap it from outside, and no import-table repair that runs from outside either. Those are not
problems to solve — they are the reason a retry has to start from a fresh process.

## 4. What did it see before it stopped?

If clearing did not change the outcome, the title is reacting to something the module does rather
than to its presence. Two things are worth separating:

- the module's name and location: a second load from a directory the title already uses is a
  cheap variation to try, and `connection-routes.md` covers choosing one
- the module's behaviour: if the title stops only after the module starts recording, no rename
  helps and the route or the timing has to change

There is no setting that hides a module from a title that inspects its own memory. When the
evidence points that way, the answer is a different attach point, not a quieter one.

## What clearing does not cover

Removing files on disk cannot undo what already happened in memory. A module that was unloaded
leaves nothing to read, but a module that is still mapped is visible until the process ends.
`clear_connection_traces` handles the disk side only: the module copy, its marker, its cache, and
optionally the captures and the saved routes.

It never removes the target's own files, never touches a module whose hash it did not build, and
reports what it skipped with the reason. If a file cannot be removed because the title still holds
it open, close the title and run the call again — the failure list names the file.

## When to stop

Two attempts that fail the same way after clearing is evidence, not bad luck. At that point the
useful move is sideways: a different start method, a different process, or telling the operator
what the title appears to be checking and letting them decide. Repeating a route that already
failed twice is the pattern that turns a short task into a long one.
