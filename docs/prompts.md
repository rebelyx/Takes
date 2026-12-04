# Takes — prompts

## 现场会拿到什么 / What the interview is likely to give us

推测：从零开始的现场题，会给一份 HTTP API 的说明，包括 base URL、JSON 接口约定，以及"生成是异步任务、靠轮询拿状态"的语义；音频和封面是远程 URL。所以我们练的 app 代码，就是对着真接口写的代码：URLSession、Codable、远程媒体 URL。我们用一个 fake server 扮演这个接口，它挂在 HTTP 层；换成真接口时，只改 base URL、不再安装 fake server。
Our guess: a from-scratch exercise comes with an HTTP API description (base URL, JSON contract, async jobs read by polling) and remote media URLs. So the app code we rehearse is the code we would write against the real API: URLSession, Codable, remote media URLs. A fake server plays that API at the HTTP layer; switching to the real API means changing the base URL and leaving the fake server uninstalled.

音频交给 AVPlayer 时只是一个 URL。fake server 给出的是包内文件的 URL，现场给的是 https URL，播放代码是同一份。
Audio reaches AVPlayer as a plain URL. The fake server hands out URLs to bundled files; on site they are https URLs; the playback code is the same.

## 架构 / Architecture

一个本地 SPM 包 `Packages/TakesKit`，按层分模块，依赖只朝一个方向；app target 只做组合根。边界由编译器保证：每个模块只能看见它依赖的模块。
One local SPM package, `Packages/TakesKit`, split into modules by layer, with dependencies pointing one way; the app target is only the composition root. The compiler enforces the boundaries: each module sees only what it depends on.

| Module | Holds | Depends on |
|---|---|---|
| `TakesDomain` | Works, takes, the take status state machine, service protocols | Foundation |
| `TakesNetworking` | The HTTP client for the generation API: transport, wire DTOs, mapping to domain types, error mapping | TakesDomain |
| `TakesFakeBackend` | The fake generation server: its state, its timeline, its own wire types, the bundled audio and covers | Foundation |
| `TakesTestSupport` | Shared test helpers (a manual test clock) | Foundation |
| `TakesStore` (Prompt 2) | The client-side store and the poller | TakesDomain |
| `TakesFeatures` (Prompt 3) | SwiftUI screens and their view models | TakesDomain, TakesStore |
| `TakesPlayback` (Prompt 4) | The AVPlayer-backed playback controller | TakesDomain |
| App target | Composition root: builds every object once and injects it | all of the above |

`TakesFakeBackend` 只认识接口约定，就像一个真的服务端只认识它自己的 API；它和客户端只在 app target 里相遇。
`TakesFakeBackend` knows only the wire contract, as a real server knows only its own API; it meets the client only in the app target.

## 切分 / How the prompts are split

每一步是一个按工程边界划出来的闭环，交付一组能独立构建、独立测试的模块：
1. 契约：fake server 和 HTTP 客户端，用测试证明两边各自符合接口约定，并且能连起来工作。
2. 客户端如何跟踪异步生成：store、状态机的应用、轮询。
3. 界面。
4. 播放，包括边生成边播放。

Each step is a closed loop drawn along an engineering boundary and delivers modules that build and test on their own: (1) the contract: the fake server and the HTTP client, each proven against the contract and proven to work together; (2) how the client tracks async generation: the store, applying the state machine, polling; (3) the screens; (4) playback, including play-while-generating.

开局：Xcode 新建的 iOS App 模板（SwiftUI、Swift Testing，Product Name `Takes`）已经在仓库根目录。素材在 `Assets/`。
Starting point: the Xcode iOS App template (SwiftUI, Swift Testing, product name `Takes`) sits at the repo root. Assets are in `Assets/`.

---

## Prompt 1 — The contract: fake server and HTTP client

为什么这样写：先把模块骨架和接口约定定下来，后面三步都长在这上面。接口按异步任务 API 的行业形状来设计：创建立即返回 202，状态靠批量轮询，每个快照带单调递增的 revision，错误统一用 JSON 返回。fake server 自己掌握生成进度，所以客户端面对的是真实的异步行为：延迟、失败、乱序。测试分三层：fake server 对照接口约定测；客户端对照固定的 JSON 样本测，判断对错的依据独立于 fake server；最后把两者连起来测一遍。
Why: fix the module skeleton and the contract first; the next three steps grow on them. The API takes the industry shape of an async-job service: create returns 202 at once, status comes from batched polling, every snapshot carries a monotonic revision, every error is JSON. The fake server owns generation progress, so the client meets real async behavior: latency, failures, reordering. Tests come in three layers: the fake server against the contract; the client against fixed JSON fixtures, an oracle independent of the fake; then both together.

```text
# Task: the module skeleton, the generation API contract, the fake server, and the HTTP client.

## Product context
An iOS app for AI-generated music versions. A user submits a creation request (a text prompt
plus optional style tags); the backend generates asynchronously; every job yields two takes.
A complete take can be the parent of a new job (extend or vary), so a work's takes form a
tree. Takes are versions of a work; their musical content is opaque to the app.

## Standards for every prompt
- SwiftUI, Swift 6 language mode, iOS 26, Swift Testing, Apple frameworks only.
- Architecture as in docs/prompts.md: one local SPM package `Packages/TakesKit`, modules by
  layer, dependencies one way, the app target as the single composition root. The app target
  links the package products.
- MVVM with @Observable. Long-lived objects are created once at the composition root and
  injected.
- Each non-obvious decision has a comment at that code with the reason and the alternative
  it beat. Repo-wide rules and environment facts live in CLAUDE.md.
- Tests are written with the behavior they specify, red then green: each test is seen
  failing before the code that satisfies it exists. A bug fix comes with a regression test
  that fails before the fix. UI behavior is proven by an observed simulator run. The final
  reply lists each Done item with its proof, and anything left unproven with the reason.

## This step builds
TakesDomain, TakesNetworking, TakesFakeBackend, TakesTestSupport, and the app's composition
root that installs the fake server and creates the client.

## The contract (https://api.takes.test, JSON, snake_case)
- POST /v1/generations {prompt, tags, parent_take_id?, mode: original|extend|vary}
  -> 202 {job_id, takes: [Take, Take]}
- GET /v1/works -> [Work], newest first, each with all its takes
- GET /v1/takes?ids=a,b,c -> [Take]   (the polling endpoint)
- POST /v1/takes/{id}/retry -> 202 Take
- Take: id, work_id, parent_take_id, mode, label, status (queued | generating | playable |
  complete | failed), progress, available_seconds, duration, revision, cover_url,
  audio_url (once playable), error (when failed).
- Errors: {error: {code, message}}. 404 for an unknown id; 409 for deriving from a take that
  is not complete, or retrying one that has not failed.
- Covers: https://cdn.takes.test/covers/<name>.jpg.

## Domain
- Work, Take, GenerationJob, and a creation request whose source (original / extend(parent)
  / vary(parent)) makes every valid combination expressible and only those.
- Take status is a state machine: queued -> generating -> playable -> complete, with failed
  reachable from every non-terminal status, and retry taking failed back to queued. The
  transition function is pure and lives in TakesDomain.
- A GenerationService protocol describes the operations above in domain types.

## Networking
- HTTPGenerationService implements GenerationService with URLSession and Codable.
- Wire DTOs map to domain types inside the module; callers receive domain types and one
  typed error whose cases tell a caller what to do next: transient (retry later), conflict,
  not found, rejected request, invalid response, cancelled.

## Fake backend
- An actor served through a URLProtocol, installed into a URLSessionConfiguration. Time
  comes from an injected Clock; randomness is seeded.
- Each take follows a schedule fixed when it is created or retried: queued, then generating,
  then playable as its audio renders progressively, then complete. With an injectable
  probability (default 0.15) a take fails at a point in its life drawn from the whole span,
  so failures happen while queued, while generating, and while playable.
- Requests have injectable latency and an injectable failure rate. A response is computed
  when the request arrives and delivered after its latency, so overlapping polls can arrive
  in the opposite order to the one they were answered in, as on a real network. Latency
  suspends on the clock.
- The 17 audio files and 17 covers move from Assets/ into this module's resources. Covers
  are served over the CDN host; audio URLs point at the bundled files.
- Launch content: a work with an extended branch, a work with a failed take, and a work
  still generating. New jobs take unused assets first, then reuse them in order.

## Decisions for you
Type names, file layout inside each module, timing ranges, the label scheme, the fake
server's internal structure.

## Done
Fake backend, through URLSession with a test clock:
- A job yields two takes that pass through queued, generating, playable, complete in order;
  revision rises exactly when a take's snapshot changes.
- Failure probability 1 over a seeded batch: failures occur in each of queued, generating,
  and playable; retry returns a take to queued with the same id and a higher revision, and
  it completes afterwards.
- Two overlapping polls are delivered in the reverse order of being answered: the client
  receives an older snapshot after a newer one.
- Many concurrent requests wait out their latency together on the test clock.
- Launch content and asset reuse follow the rules above.
Networking, against fixed JSON fixtures served by a fixture URLProtocol:
- Each endpoint's fixture decodes into the expected domain values.
- Error mapping, one case each: 400, 404, 409, 500 with an HTML body, 503 with a JSON body,
  a dropped connection, a cancelled request, and a 200 whose take has an unknown status.
End to end, client plus fake server:
- Create, poll to complete; derive from a take that is not complete gives the conflict error.
Structure:
- Package.swift shows the dependency table above; the app builds and launches.

## Scope
This step ends at the data layer. The store and polling come in Prompt 2, screens in Prompt 3,
playback in Prompt 4.
```

---

## Prompt 2 — The store: tracking async generation

为什么这样写：客户端的核心是"把异步、乱序、会失败的快照，变成一份始终一致的状态"。store 是唯一的数据源；每个快照经过状态机和 revision 检查后才被接收；轮询只覆盖还在生成的版本，网络失败时退避，屏幕上保持最后一次已知的状态。Prompt 1 已经证明乱序真的会发生，这一步证明 store 能正确处理它。
Why: the heart of the client is turning async, reordered, failing snapshots into one consistent state. The store is the single source of truth; each snapshot is accepted only after the state machine and the revision check; polling covers only takes still generating, backs off on failure, and keeps the last known state on screen. Prompt 1 proved that reordering really happens; this step proves the store handles it.

```text
# Task: the TakesStore module: the client-side store and the poller.
Prerequisite: Prompt 1 done. Standards: as in Prompt 1; tests go red then green as they are written.

## Build
- One @Observable store owns all works and takes and is the single source of truth for every
  screen. Screens read it and send it actions: create, extend, vary, retry, select current
  take.
- Every incoming snapshot goes through the domain state machine and is accepted only when its
  revision is newer than the one held.
- One poller covers all non-terminal takes in a single batched request. It runs while any take
  is generating, stops when none is, restarts when a new job arrives, backs off after a failed
  request, and pauses while the app is in the background.
- Create and derive add the returned takes to the store at once; polling carries them forward.
- The app's placeholder list from Prompt 1 reads the store, so takes advance on screen in the
  running app.

## Decisions for you
The store's API, polling interval and backoff numbers, how the poller learns which takes are
active.

## Done
- With the fake server delivering polls out of order, every take's state on the client only
  moves forward and ends at the server's final state.
- An out-of-order transition (e.g. complete -> generating) leaves the take as it was.
- When every take is terminal, the poller is idle; a new job wakes it.
- Request failure rate 0.5: every take reaches its final status.
- Background pauses polling; foreground resumes it and catches up in one request.
- In the running app, the launch work that is still generating advances to its final status
  on screen without a refresh.

## Scope
This step ends at the store. Screens come in Prompt 3.
```

---

## Prompt 3 — Screens: Library, Create, Work detail

为什么这样写：界面只读 store、只发 action。要做好的是"条目在原地变化"：正在生成的版本每秒都在变，每一行只随自己的数据刷新，列表保持稳定；请求失败时，用户的输入原样保留。版本树放在 push 进去的详情页里，用基于值的导航；依赖通过 environment 注入；每个页面都有 Preview，用一份内存里的固定数据驱动。
Why: screens only read the store and send actions. What they do well is items changing in place: generating takes change every second, each row refreshes from its own data, the list stays steady; when a request fails, the user's input is kept as typed. The version tree lives in a pushed detail screen with value-based navigation; dependencies arrive through the environment; every screen has a Preview driven by fixed in-memory data.

```text
# Task: the TakesFeatures module: Library, Create, and Work detail.
Prerequisite: Prompt 2 done. Standards: as in Prompt 1; tests go red then green as they are written.

## Product
- Library: one row per work (cover, title, current take's status), newest first. Rows update
  in place as their takes progress.
- Create: a sheet with a prompt field, a few style tags, and Generate. On success the new work
  appears at the top. On failure the sheet stays open with the input as typed, shows the
  error, and Generate can be tapped again.
- Work detail, pushed from Library: the take tree with children indented under their parent;
  each take shows label, mode, status, and progress while generating. Per take: make current;
  Extend and Vary on complete takes; Retry on failed takes.

## Key design
- NavigationStack with value-based navigation (navigationDestination(for:)).
- The store reaches screens through the environment, injected at the composition root.
- Previews run on an in-memory GenerationService with fixed works in every status.
- VoiceOver reads each take's status and progress; every action has a label.

## Decisions for you
Row and tree layout, status presentation, empty and error states.

## Done
- Generate: the new work shows two queued takes that advance on screen while the list stays
  steady and other rows keep their identity.
- Create with request failure rate 1: the error shows, the text stays, Generate works again
  once the rate is back to 0.
- Extend a complete take: two new takes appear under it. Extend and Vary appear on complete
  takes only.
- Retry a failed take: it returns to queued and advances.
- Leave and reopen a detail while takes generate: it shows the current status.
- Every screen renders in its Preview.

## Human checks
List steadiness while many takes generate; tree readability; a VoiceOver pass.

## Scope
This step ends at the screens. Playback comes in Prompt 4.
```

---

## Prompt 4 — Playback, including play-while-generating

为什么这样写："可播"和"完成"是两个状态：生成到一半就能听，能听到的是已经生成的部分。可播的边界由服务端的状态决定，播放器读 store 里的 available_seconds：播到边界就进入等待，内容增加后自动续播，拖动停在边界上。用 AVPlayer，因为现场的音频是远程 URL，渐进式播放正是它的本职。
Why: playable and complete are two states: a take can be heard halfway through generation, up to what has been generated. The server's status defines the playable edge, and the player reads available_seconds from the store: at the edge it waits, resumes as more arrives, and seeking stops at the edge. AVPlayer, because on site the audio is a remote URL and progressive playback is its job.

```text
# Task: the TakesPlayback module and the mini player, including takes still generating.
Prerequisite: Prompt 3 done. Standards: as in Prompt 1; tests go red then green as they are written.

## Product
- A mini player bar on every screen: cover, take label, a play/pause button that shows the
  action a tap performs, and progress.
- Any playable or complete take plays from the detail screen.
- A playable take plays up to available_seconds; at that edge it shows "generating..." and
  resumes by itself when more is available; seeking past the edge lands on the edge.
- When the playing take completes, playback carries on without a gap.
- One take plays at a time. An audio session interruption pauses; when it ends, playback
  resumes if it was active before.

## Key design
- One playback controller wrapping AVPlayer, behind a protocol in TakesDomain, created once
  and injected through the environment. Its state is an explicit state machine published as
  one value.
- The playable edge comes from the store.

## Decisions for you
The player's state transition table, how the edge is enforced, the mini player layout.

## Done
- Play a playable take: it stops at the edge, shows waiting, and resumes on its own; a seek
  beyond the edge lands on the edge.
- Play one take, then another: the first stops and the mini player shows the second.
- The playing take fails mid-playback: playback stops and shows the reason.
- Navigating between screens keeps playback going.
- Whole-app run on the simulator: create, watch both takes advance, play one while it
  generates, extend it, retry a failed take. Record what you observed at each step.

## Human checks
Waiting-at-the-edge feel and resume latency; on a device: an interruption, headphones.

## Scope
This step completes the app. Lock-screen controls, background playback and downloads are
later work.
```
