<!-- generated from plugin by factory-tools export, do not edit -->

# Rules OpenCode cannot enforce

`opencode.json` and the agent files deny what a permission rule can see: one tool call, matched
by glob. These rules of the factory guard stay outside that reach. CI exam integrity, the merge
gate and the reviewer hold them.

- Secret values in output: a permission rule does not read content. Never print, commit or
  test with a secret; verify by behaviour.
- Exam and code in one commit: a rule sees one call, not the whole commit. Exam integrity
  refuses such a commit in CI.
- A force push through `git -C` or inside a compound command: the glob rules match the leading
  words of a command only.
- Shell writes to protected paths: the edit rules cover the edit tool, not `sed -i`, redirects
  or `tee` in the shell.
- The config itself: the pass can edit `opencode.json` and the agent files. Review the diff of
  these files.
