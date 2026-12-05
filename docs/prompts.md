# Takes — prompts

## 笔记：领域知识、设计、工程判断（随 review 更新）

### 音频文件本身
- **PCM / WAV**：未压缩的采样点。大小 = 采样率 × 位深 × 声道数。我们的素材是 22.05 kHz、16 bit、单声道，约 44 KB/s，即 2.6 MB/分钟；CD 音质（44.1 kHz、立体声）约 10 MB/分钟。
- **AAC / MP3**：有损压缩，128 kbps 约 1 MB/分钟，线上分发几乎都是它们。WAV 适合本地素材和逐帧处理，不适合网络分发。
- **一句话判断**：远程播放用压缩格式；要在内存里按帧切片、混音、做效果时才碰 PCM。

### 三个播放 API，各管一件事
- **AVPlayer**：播放一个 URL（本地或远程），自带缓冲、边下边播、seek、HLS。本项目选它，因为现场给的是远程 URL。
- **AVAudioPlayer**：只播本地完整文件或内存数据，简单，但不支持流。
- **AVAudioEngine**：节点图（播放节点 → 效果 → 混音 → 输出），处理 PCM buffer，用来做实时处理、拼接、可视化。门槛最高，播一首歌用不上。

### "边生成边播"在业界怎么做
- **渐进式下载（progressive）**：一个完整文件的 URL，边下边播。前提是文件已经完整存在于服务器上。
- **HLS**：一份播放列表（`.m3u8`），加上一串几秒长的分段。**EVENT 类型的播放列表会一直追加新分段**，生成结束时追加 `#EXT-X-ENDLIST`。AVPlayer 会定期重新拉取列表，播到末尾就自己等待，有新分段就自己续播，"可播 → 完成"也无缝衔接，因为一直是同一个 item。这是"生成中可播"最自然的工业做法。
- **我们的 fake**：给的是包内完整 WAV 的 URL，用 store 里的 `available_seconds` 人为划出"可播边界"，播放器自己在边界上停住、等待、续播。练的是同一套状态机，只是边界从哪来不同。
- **工程判断**：现场如果给的是 HLS 或流式 URL，"等待"来自 AVPlayer 自己的缓冲；如果给的是完整文件加进度字段，"等待"来自边界。所以播放器状态机两种来源都要接住（见 Prompt 4 Key design）。

### AVPlayer 必须认识的几个状态
- `AVPlayerItem.status`：`readyToPlay` 或 `failed`，表示这个 item 能不能播。
- `timeControlStatus`：`paused` / `waitingToPlayAtSpecifiedRate` / `playing`。用户点了播放，但缓冲不够时就是 waiting，`reasonForWaitingToPlay` 说明原因。UI 上的"加载中"应该读它，而不是自己猜。
- `loadedTimeRanges`（已缓冲的范围）、`seekableTimeRanges`（能 seek 到的范围）。
- 时间观察：`addPeriodicTimeObserver` 用来驱动进度条；`addBoundaryTimeObserver` 在播到某个时间点时回调，正好用来"播到边界就停"。
- seek 默认不精确（会对齐到附近的关键帧），要精确停在边界上，就用 `seek(to:toleranceBefore: .zero, toleranceAfter: .zero)`。

### 播放器的设计（Prompt 4 的实现）
- **守住边界用 `forwardPlaybackEndTime`**：在 item 上设一个"播到这里就停"的时间，AVPlayer 会精确停住，并发出播放结束的通知。边界前移后再 play，就接着播；完成时去掉这个限制，还是同一个 item，所以没有间断。boundary observer 是越过边界之后才回调，会多播出几帧。
- **全 app 只有一个播放器**：在组合根创建一次，通过 environment 注入。"一次只播一首"由结构保证：播新的就是替换 item，根本没有第二个播放器需要去停。
- **状态机是纯函数**：(当前状态, 事件) → 下一个状态，和 take 的状态机同一种写法。外面包一层 controller，把 AVPlayer 的回调、store 的快照、系统通知翻译成事件，再把状态翻译成 play/pause 命令。规则都集中在纯函数里，可以单独测。
- **"被打断"和"用户暂停"是两个状态**：只有被打断的，打断结束时才自动续播，用户自己按的暂停要一直保持。
- **"在边界等"和"在缓冲"也是两个状态**：在边界等时，要让播放器停住；缓冲时，要让播放器保持播放意图，数据一到就自己开始。
- **用一个驱动协议把 AVPlayer 隔开**：controller 的规则对着一个假播放器测，几毫秒就跑完。包 AVPlayer 的那一层薄到没有判断，不写单元测试，靠模拟器里真跑来验证。这个做法叫 humble object：把难测的外部对象压到最薄，薄到不需要测。
- **Swift 6 的坑**：KVO 回调在改值的那个线程上触发。闭包如果被推断成 main actor 隔离，被别的线程调用时就会崩溃。所以要显式标 `@Sendable`，再切回 main actor。
- **fake 和现实的差距**：fake 生成 4–11 分钟的音频只要 10–20 秒，比播放快 20–40 倍，正常播放根本碰不到边界。真实服务大致与播放速度同量级，"在边界等"是常态。所以启动内容里放一个渲染比播放慢的 take，在 app 里就能看到边界。

### 异步代码怎么测
- **把"做决定"和"等待"分开**：状态机、快照接不接收、该轮询哪些 take、下次隔多久、播放器的状态转移，全是同步的纯函数，输入什么、输出什么。"等待"的代码（轮询循环、观察、AVPlayer 包装层）只负责等和转发，薄到不需要测。这个做法叫 functional core, imperative shell。
- **测试只 await 自己调用的那一个函数**：调用、拿到结果、断言。测试从不拨时钟去唤醒后台任务，也从不等后台循环、Observation、播放器"追上来"。一个测试需要"等"，说明它在测"等待"的那层壳，该把决定抽出来。
- **注入的是"现在几点"，不是"能睡的时钟"**：fake server 里一个 take 在某一时刻的状态，是它的时间表和 `now` 的纯函数。测试直接把 `now` 设到第 60 秒，再请求，拿到的就是第 60 秒的状态，不用等。app 里 `now` 就是真实时间，延迟就是真的 sleep。
- **乱序是网络的性质，不用造网络来测**：store 能不能扛住乱序，把新旧快照倒着直接喂给它就能测，几毫秒、确定。
- **本项目的教训**：Prompt 1 让 fake server 在一个手动时钟上"睡"，再隔着 URLSession，测试拨完时钟后，只能去猜别的线程上的活什么时候干完。从 `settle()` 里睡几毫秒，到数挂起任务的个数、写条件轮询、加屏障、再补"真实时间"的例外，换了五种等法，每一种都没问过"测试为什么要等"。根子在结构，不在等法。

### AVAudioSession：app 和系统的音频关系
- **Category**：音乐 app 用 `.playback`，静音开关下也出声，也是后台播放的前提。
- **Interruption（打断）**：来电、闹钟会发出 began / ended 通知。ended 带一个 `shouldResume` 选项，只有它为真、并且之前在播放时才续播。
- **Route change（线路变化）**：拔掉耳机时，原因是 `oldDeviceUnavailable`，惯例是暂停，免得外放出声。
- **后台、锁屏控制**：需要 `UIBackgroundModes: audio`、`MPNowPlayingInfoCenter` 和 `MPRemoteCommandCenter`，本项目放在范围之外。

### 产品词：版本（take）
- **Take / version**：同一个创作请求的一次生成结果，一次请求出两个，让用户挑。
- **Extend**：从某个 take 的结尾接着往下生成，结果是它的子 take，树就是这样长出来的。
- **Vary / remix**：同样的意图，重新演绎一版。
- **Current take**：作品对外展示、默认播放的那一个。规则是"第一个完成的成为当前，之后不自动换，直到用户自己选"。自动跳换会打断用户正在听的内容。
- **工程判断**：真实产品里，"当前版本"是用户的选择，应该存在服务端，多设备同步。我们放在客户端 store 里，重启后从列表顺序重新推一遍。面试时讲清这个取舍即可。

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

为什么这样写：先把模块骨架和接口约定定下来，后面三步都长在这上面。接口按异步任务 API 的行业形状来设计：创建立即返回 202，状态靠批量轮询，每个快照带单调递增的 revision，错误统一用 JSON 返回。fake server 自己掌握生成进度：每个 take 的状态是它的时间表和"现在几点"的纯函数，所以测试设定时间就能拿到任意时刻的状态，不用等；app 里用真实时间，再加上随机延迟，客户端就面对真实的异步行为：延迟、失败、乱序。测试分三层：fake server 的逻辑直接调用来测；客户端对照固定的 JSON 样本测，判断对错的依据独立于 fake server；最后把两者连起来测一遍。
Why: fix the module skeleton and the contract first; the next three steps grow on them. The API takes the industry shape of an async-job service: create returns 202 at once, status comes from batched polling, every snapshot carries a monotonic revision, every error is JSON. The fake server owns generation progress: a take's status is a pure function of its schedule and the current time, so a test sets the time and reads any moment without waiting; in the app, real time plus random latency gives the client real async behavior: latency, failures, reordering. Tests come in three layers: the fake server's logic called directly; the client against fixed JSON fixtures, an oracle independent of the fake; then both together.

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
- Code that decides is separate from code that waits. Decisions (state machines, snapshot
  acceptance, which takes to poll, the next poll delay, the player's transitions) are
  synchronous functions that unit tests call directly. Code that only waits and forwards (a
  poll loop, observation wiring, the AVPlayer wrapper) holds no decisions and is proven by
  running the app.
- A test awaits only the call it makes. No test advances a clock to wake background work or
  waits for a loop, an observation or the media player to catch up; a test that needs to
  wait is testing the waiting shell, so extract the decision and test that.
- Logic that depends on time reads an injected `now`, which a test sets. Production code
  waits with the real clock.
- A bug fix comes with a test that fails before the fix. UI behavior is proven by an observed
  simulator run. The final reply lists each Done item with its proof, and anything left
  unproven with the reason.

## This step builds
TakesDomain, TakesNetworking, TakesFakeBackend, and the app's composition root that installs
the fake server and creates the client.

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
- An actor served through a URLProtocol, installed into a URLSessionConfiguration. It reads
  the time through an injected `now` (real time in the app, a value the test sets in
  tests); randomness is seeded.
- Each take follows a schedule fixed when it is created or retried: queued, then generating,
  then playable as its audio renders progressively, then complete. Its snapshot at any
  moment is a pure function of the schedule and `now`. With an injectable probability
  (default 0.15) a take fails at a point in its life drawn from the whole span, so failures
  happen while queued, while generating, and while playable.
- Requests have an injectable latency range and failure rate. A response is computed when
  the request arrives and delivered after its latency, a plain real-time sleep, so in the
  app overlapping polls can arrive in the opposite order to the one they were answered in,
  as on a real network. Tests use zero latency.
- The 17 audio files and 17 covers move from Assets/ into this module's resources. Covers
  are served over the CDN host; audio URLs point at the bundled files.
- Launch content: a work with an extended branch, a work with a failed take, and a work
  still generating. New jobs take unused assets first, then reuse them in order.

## Decisions for you
Type names, file layout inside each module, timing ranges, the label scheme, the fake
server's internal structure.

## Done
Fake backend, its logic called directly with `now` set by the test:
- A job yields two takes whose snapshots, read at rising times, pass through queued,
  generating, playable, complete in order; revision rises exactly when a snapshot changes.
- Failure probability 1 over a seeded batch: failures occur in each of queued, generating,
  and playable; retry returns a take to queued with the same id and a higher revision, and
  it completes afterwards.
- Launch content and asset reuse follow the rules above.
Networking, against fixed JSON fixtures served by a fixture URLProtocol:
- Each endpoint's fixture decodes into the expected domain values.
- Error mapping, one case each: 400, 404, 409, 500 with an HTML body, 503 with a JSON body,
  a dropped connection, a cancelled request, and a 200 whose take has an unknown status.
End to end, client plus fake server through URLSession, zero latency, `now` set by the test:
- Create; set `now` past the takes' schedule; one poll returns them complete. Derive from a
  take that is not complete gives the conflict error.
Structure:
- Package.swift shows the dependency table above; the app builds and launches.

## Scope
This step ends at the data layer. The store and polling come in Prompt 2, screens in Prompt 3,
playback in Prompt 4.
```

---

## Prompt 2 — The store: tracking async generation

为什么这样写：客户端的核心是"把异步、乱序、会失败的快照，变成一份始终一致的状态"。store 是唯一的数据源；每个快照经过状态机和 revision 检查后才被接收；轮询只覆盖还在生成的版本，网络失败时退避，屏幕上保持最后一次已知的状态。乱序是网络的性质，测试不造网络：把新旧快照倒着直接喂给 store。"轮询哪些、隔多久"是纯函数，直接测；轮询循环本身只是"取、喂、睡"，靠 app 真跑来证明。
Why: the heart of the client is turning async, reordered, failing snapshots into one consistent state. The store is the single source of truth; each snapshot is accepted only after the state machine and the revision check; polling covers only takes still generating, backs off on failure, and keeps the last known state on screen. Reordering is a property of the network, so tests feed the store old and new snapshots in reverse order directly. Which takes to poll and how long to wait are pure functions tested directly; the loop itself only fetches, applies and sleeps, and the running app proves it.

```text
# Task: the TakesStore module: the client-side store and the poller.
Prerequisite: Prompt 1 done. Standards: as in Prompt 1.

## Build
- One @Observable store owns all works and takes and is the single source of truth for every
  screen. Screens read it and send it actions: create, extend, vary, retry, select current
  take.
- Every incoming snapshot goes through the domain state machine and is accepted only when its
  revision is newer than the one held.
- One poller covers all non-terminal takes in a single batched request. It runs while any take
  is generating, stops when none is, restarts when a new job arrives, backs off after a failed
  request, and pauses while the app is in the background. Which takes to poll and the delay
  before the next poll are pure functions of the store's state and the recent failures; one
  poll (fetch, then apply) is a method a test can await.
- Store tests use a stub GenerationService that returns what the test gives it; the HTTP
  client and the fake server are not in them.
- Create and derive add the returned takes to the store at once; polling carries them forward.
- The app's placeholder list from Prompt 1 reads the store, so takes advance on screen in the
  running app.

## Decisions for you
The store's API, polling interval and backoff numbers, how the poller learns which takes are
active.

## Done
- A take's snapshots applied newest first, then older ones: the take keeps the newest state.
- An out-of-order transition (e.g. complete -> generating) leaves the take as it was.
- The takes to poll are exactly the non-terminal ones; with every take terminal there are
  none; create adds the new takes.
- The delay after consecutive failures grows to a cap and returns to the base interval after
  a success.
- One poll whose request fails leaves every take as it was and counts the failure.
- In the running app: the launch work still generating advances to its final status on
  screen without a refresh; polling stops in the background and catches up on return.

## Scope
This step ends at the store. Screens come in Prompt 3.
```

---

## Prompt 3 — Screens: Library, Create, Work detail

为什么这样写：界面只读 store、只发 action。要做好的是"条目在原地变化"：正在生成的版本每秒都在变，每一行只随自己的数据刷新，列表保持稳定；请求失败时，用户的输入原样保留。版本树放在 push 进去的详情页里，用基于值的导航；依赖通过 environment 注入；每个页面都有 Preview，用一份内存里的固定数据驱动。
Why: screens only read the store and send actions. What they do well is items changing in place: generating takes change every second, each row refreshes from its own data, the list stays steady; when a request fails, the user's input is kept as typed. The version tree lives in a pushed detail screen with value-based navigation; dependencies arrive through the environment; every screen has a Preview driven by fixed in-memory data.

```text
# Task: the TakesFeatures module: Library, Create, and Work detail.
Prerequisite: Prompt 2 done. Standards: as in Prompt 1.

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
Prerequisite: Prompt 3 done. Standards: as in Prompt 1.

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
- The playable edge comes from the store. Waiting has two sources and the state machine takes
  both: the edge, and AVPlayer's own buffering (timeControlStatus waiting), which is what a
  streamed URL produces on its own.
- The transition table is a pure function in TakesDomain. The controller turns each input
  (a user action, a take snapshot, a player report, a session notification) into an event
  through a synchronous method and sends the resulting commands to a player driver; tests
  call those methods with a fake driver. The AVPlayer driver and the observation wiring hold
  no decisions and are proven by the simulator run.
- Launch content gains a take whose audio renders slower than it plays, so the edge shows in
  the running app.

## Decisions for you
The player's state transition table, how the edge is enforced, the mini player layout.

## Done
Called directly (transition table, then controller with a fake driver):
- Playing a playable take reaches the edge and waits; a snapshot with more audio resumes it;
  a seek beyond the edge lands on the edge; the take completing keeps the same item playing.
- Play one take, then another: the first stops and the state shows the second.
- The playing take fails mid-playback: playback stops with the reason.
- An interruption pauses; its end resumes only if playback was active; a user pause stays.
Simulator run, recording what you observed at each step:
- Create, watch both takes advance, play one while it generates, extend it, retry a failed
  take; play the slow launch take to its edge, see it wait and resume; navigate between
  screens while playing.

## Human checks
Waiting-at-the-edge feel and resume latency; on a device: an interruption, headphones.

## Scope
This step completes the app. Lock-screen controls, background playback and downloads are
later work.
```
