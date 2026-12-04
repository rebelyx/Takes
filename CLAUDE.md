# Takes

Loaded into every session. It holds rules and environment facts that shape the next action;
a change that makes a line here outdated updates it in the same commit. Design reasons live
in code comments at the code they explain.

## Working with the user
- Reply in Chinese, including progress lines. Code, commit messages, prompt text and
  identifiers are in English.
- Commit messages are one line, with no attribution trailer.
- Names in the repo are our own: products, apps and companies are referred to generically.
- Code comments are study material for an interview: each non-obvious decision has one with
  the reason and the alternative it beat, and comments are kept in full.
- `docs/prompts.md` is the one maintained doc (updated on request). Status, progress and
  verification go in the reply.

## Environment
- Layout: the Xcode app project at the repo root; the local package at `Packages/TakesKit`.
- Assets: 17 mono 22.05 kHz WAVs (up to ~29 MB) and 17 JPEGs, committed so a fresh clone
  runs. They start in `Assets/` and move into the `TakesFakeBackend` module's resources.
- Package tests run on the simulator, from `Packages/TakesKit`:
  `xcodebuild test -scheme TakesKit-Package -destination 'platform=iOS Simulator,name=iPhone 17'`.
  Host-side `swift build` / `swift test` fail on this machine at the manifest step (toolchain).
  `xcodebuild` writes `** TEST FAILED **` to stderr; capture both streams when scripting it.
- The Bash sandbox blocks the CoreAudio HAL: audio tests and simulator launches run with the
  sandbox off. `xcodebuild build` builds only: `xcrun simctl install` before launching.
- Git: repo-local identity `rebelyx <4506416+rebelyx@users.noreply.github.com>`; pushes go
  through the `github-rebelyx` SSH host alias.
