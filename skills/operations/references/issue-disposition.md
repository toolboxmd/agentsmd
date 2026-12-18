# Issue disposition

File Issues for actionable work. Put information-only material in the
project's docs or Library. If an Issue only holds information, move the
material there before closing the Issue.

When you file or find an Issue for work the user wants done, or stop work on
one, continue any work that can proceed or leave that turn with a real owner: a
running worker you started within your authority, or a named agent that has
accepted the handoff, message sent and acknowledged. "X will pick it up" or
"free to start", with no handoff, is not an owner. A thread already working on
the Issue, such as your parent, is an owner. An instruction to leave the Issue
open does not forbid starting a worker. Name the owner in the report to the user.

If no work can proceed, or you are not allowed to start it, record what prevents
it before ending the turn:

- When only the user can decide or act, apply `needs-user` and put the exact
  question or action in the Human summary's **So what**.
- When a date or a third party's reply or action prevents progress, state the
  specific cause and the next recheck time in the Human summary before applying
  `waiting`. Continue any work that can proceed.
- For a dependency on another Issue in the user's repositories, follow
  [PR stacks](pr-stacks.md). Use neither label for the dependency itself.

Create a missing label in the Issue's repository on first use. Verify the
Issue's labels and summary before handoff. Remove a label when its condition
clears, including removing `waiting` when work resumes.
