# ContextMD Cue entries

These ContextMD Cue entries point to AgentsMD procedures whose moment has no
trigger words, such as research or grilling. ContextMD's Cue scores each
entry's `name: applies` text against the conversation at every user message
and tool call. An entry that fires is served with its `applies` line first,
then a pointer to its `target`. Each `target` is relative to this folder, so
it resolves in whichever AgentsMD clone serves it.

Cue reads only the top-level cards. The tests pin the training texts for
`q4b-cloud-step64` separately from the four revised cards in `v2/`.
For the next training run (toolboxmd/contextmd#4), replace the top-level
entries by ID with their v2 counterparts in the training data. Keep serving
this folder alone until the retrained adapter is deployed. Registering
both folders would load duplicate IDs.

To serve them on a machine, add this folder to the `cue` list in
`~/.config/contextmd/serving.json`, with the Cue service URL:

```json
{"cue": ["~/dev/toolboxmd/agentsmd/contextmd-cue"], "cue_url": "http://100.116.0.2:8710"}
```

Keep this folder out of the `exact_keys` list. ContextMD skips this README.
