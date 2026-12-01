<!-- generated from plugin by factory-tools export, do not edit -->

# Rules OpenCode cannot enforce

`opencode.json` and the agent files deny what a permission rule can see: one tool call, matched
by glob, the last matching rule winning. Compound commands are not a gap: each parsed command is
checked on its own. These rules of the factory guard stay outside that reach. CI exam integrity,
the merge gate and the reviewer hold them.

- `bash -c`, `sh -c` and `eval`: the glob sees the wrapper, not the command inside it.
- An environment variable in front of the command (`FOO=1 git push ...`) hides the command from
  the glob.
- `git -C <dir> push ...`: the rules match `git push` only.
- A quoted refspec (`git push origin "+main"`) is not matched by the `+` rule.
- `git push --all`, `git push --mirror`, and a bare push while on main: the branch is not in
  the command.
- Combined short flags such as `-fu` are not matched by the force-flag rules.
- Shell writes to protected paths: the edit rules cover the edit tool, not `sed -i`, redirects
  or `tee` in the shell.
- Secret values in output: a permission rule does not read content. Never print, commit or
  test with a secret; verify by behaviour.
- Exam and code in one commit: a rule sees one call, not the whole commit. Exam integrity
  refuses such a commit in CI.
- The config itself: the pass can edit `opencode.json` and the agent files. Review the diff of
  these files.

Not carried over from the plugin:

- `isolation: worktree` is not carried over: OpenCode has no such field. The manager creates
  the worktree itself before it dispatches an agent.

- `model` is not carried over: every agent runs on the model OpenCode is configured with. The
  manager picks it when it starts the pass.
