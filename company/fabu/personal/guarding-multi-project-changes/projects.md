# 工程登记簿

条目字段：规则文件 | 技术栈 | 测试框架与布局 | 自检命令（lint/test/coverage/build）| CI 门禁 | 发布路径 | 暴露的接口 | 消费的接口 | 红线 | 埋点（待补，非硬性）。
新工程进入 code 目录：先加条目再改代码。条目只写仓库里能核实的事实，"埋点"列放需要用户补充的信息（对端负责人、审批流程、契约文档）。

## psa-ahtfms/fms-server（Java，Spring Cloud 微服务集合）

- 部署域/客户环境：**PSA 域（tuas）**，单客户域，一域一套代码（napier/dagang 在 `np-fms/` 分叉仓）。域内代码默认只被 PSA 环境执行 → 铁律 0.5 判"直接修"，除非 grep 证明别的域也消费其产物（proto/镜像）。

- 规则文件：`CLAUDE.md`、`AGENTS.md`（编码规则、模块依赖方向、命名、日志、异常、测试）；`JOINT-DEBUG.md`（联调环境红线）；技能 `/pre-commit-check`、`/jacoco-coverage`、`/mr`、`/deploy`、`/new-flyway-migration`。
- 技术栈：JDK 17、Spring Boot 3.2.5、MyBatis-Plus、gRPC 1.59 / protobuf 3.21.1、Oracle + ClickHouse + Redis + Solace。模块：common/core/gateway/system/diagnostic/jobflow/recorder/data。
- 测试框架：JUnit 5 + Mockito（`@ExtendWith(MockitoExtension.class)`），禁止 Spock/TestNG；集成测试 `@SpringBootTest` + Testcontainers/H2，禁连真实库；测试类目录镜像 SUT，类名 = 被测类 + `Test`。
- 自检：`mvn test -pl <module>`；覆盖率 `/jacoco-coverage`；提交前 `/pre-commit-check`（敏感信息 + 改动模块测试 + 鉴权/JWT 两处同步）。
- CI/发布：镜像 `docker.fabu.ai:5000/psa/<module>`；GitOps 改 `fabu-deploy` `fms-k8s/global-<env>.yaml`，ArgoCD 同步；ConfigMap 改动需 `kubectl rollout restart`。
- 传输上限（消费者视角）：hdmap `GetStaticMap` 经 fms-core `HdmapEcsGrpcManager`（grpc-spring `@GrpcClient("hdmap-ecs")`）读取，`fms-system/src/main/resources/application.yml` `grpc.client.hdmap-ecs` **未配置 `max-inbound-message-size`，默认 4 MiB（4194304 B）**，整条回复（车道等约 50 KB + 场景元素）必须小于它；2026-09-17 曾因场景元素 5.05 MB 触发 `RESOURCE_EXHAUSTED`。fms-jobflow / fms-diagnostic 同样有 `hdmap-ecs` 客户端，上限相同。
- 暴露的接口：REST `/fabu-api/system/**`（返回 `Result<T>`）；WebSocket `/fabu-api/system/websocket` protobuf `WsFrame`（`WebsocketPushTask` 每秒广播）；gRPC server fms-jobflow:30202；Solace 发布。
- 消费的接口：gRPC `hdmap-ecs`（`HdmapEcsGrpcManager`，`GetStaticMap` 原样转发给前端）、`grpc-routing`、`buffer-schedule`；fms-protocol `1.0.2-SNAPSHOT`（私服 Nexus 192.168.3.110:8081）。
- 红线：proto 只能在 fms-protocol 仓改，禁止本仓 fork/改生成代码；禁止 JPA、WebFlux 业务代码；REST 必须 `Result<T>`；禁止 `@Autowired` 字段注入；`INSTANCE_ID="port-tuas"` 四处硬编码。
- 埋点：发布审批流程；Solace topic 对端负责人。

## psa-ahtfms/fms-display（React 19 + three.js 前端）

- 部署域/客户环境：**PSA 域（tuas）**，单客户域；napier 的前端是 `np-fms/fms-display` 分叉仓。铁律 0.5 判"直接修"。

- 规则文件：`../JOINT-DEBUG.md`（pnpm 必须 8，禁止本地 `pnpm build`，子模块纪律）；无 CLAUDE.md；`.prettierrc`、`.editorconfig`、husky。
- 技术栈：Vite 8、TS、Redux Toolkit、antd 5、three.js、protobufjs 反射（`src/reflections/proto_reflection.json` 由 `pnpm reflection` 生成）。
- 测试框架：**vitest 4.1.0**（package.json devDependencies 已声明并安装，README 提到 `vitest.config.ts`），但仓内尚无 config、无 `test` 脚本、0 个测试文件，husky 只跑 tsc + oxlint。规则：单测用 vitest，不引入别的框架；首次落地要补 `vitest.config.ts`（独立于 vite.config.ts，避免 glsl/react-compiler 插件）和 `"test": "vitest run"`，布局建议就近 `src/**/*.test.ts`，并把 `vitest run` 接进 husky pre-commit——这三项改动先向用户确认一次，之后按此执行；不接进钩子的测试不算门禁。
- 自检：`pnpm tsc`、`pnpm lint`（oxlint）、`pnpm format`；新逻辑至少做类型检查 + 视觉验证截图；涉及渲染的改动在主页与回放页各验一次。
- 消费的接口：REST `/fabu-api`（axios 拦截 `code===200` 解 `data`）；WebSocket protobuf（`useDeviceSocket.ts`，MapRequest 每 60 s，IndexedDB 缓存 24 h）；proto 子模块 `src/submodules/fms-protocol`（gitlink 必须等于外层记录的提交）。
- 红线：非 TTY 用 `~/.nvm/versions/node/v24.20.0/bin/pnpm`；`.env.local` 不提交；不复制/软链子模块。
- 埋点：视觉验收标准；前端发布方式（仓内无 Dockerfile，由 fabu-deploy 管）。

## psa-ahtfms/fms-protocol（proto 契约仓）

- 部署域/客户环境：**PSA 域**；但 proto 消息与 hdmap_service `src/proto/rpc/hdmapecs.proto` 副本同构，hdmap 是多场景共用服务 → 字段改动按"含其他客户环境"处理（只增不删、optional）。

- 规则文件：无 README/CI；提交风格 `feat: <中文说明>`。
- 技术栈：Maven，`ai.fabu:fms-protocol:1.0.2-SNAPSHOT`，protobuf-maven-plugin。
- 自检：`mvn -q clean install -DskipTests`（用插件固定的 protoc，不用本机 protoc）；`protoc -I proto -o /dev/null <file>` 只做语法检查。
- 消费者（tuas 部署域）：fms-server（Nexus SNAPSHOT，`HdmapEcsGrpcManager` 透传）、fms-display（git 子模块 + pbjs 反射 `proto_reflection.json`）、hdmap_service（自有副本 `src/proto/rpc/hdmapecs.proto`，与本仓相差数百行，改动按消息级同步）、psa vmos-fe 反射 JSON。
- 其他部署域副本（只登记不改）：np-fms/fms-protocol、np-fms/fms-display、fms-simulate（自带 hdmapecs 子集，不含 SceneElementProperty）、port-cloud-platform 内 TS 类型。
- 红线：字段号只增不改；不删字段；多副本必须同步。
- 埋点：SNAPSHOT 发布到 Nexus 的权限与流程。

## hdmap_service（Python 3.8 gRPC 地图服务）

- 部署域/客户环境：**多场景共用服务**。同一份 `src/` 代码被所有场景执行：`data/conf/hdmap_lib/{city, city_xixigu, port_beisan, port_dagang, port_luojing, port_lvsi, port_meibei, port_meishan, port_napier, port_tuas, port_yongzhou}`；`test` 分支同时发 tuas + napier + dagang。规则：`src/` 任何行为变化 = 含其他客户环境（开关/场景分支）；`data/conf/hdmap_lib/<scene>/*` 与 `tools/<scene>_*/` 只属于该场景 = 直接改。

- 规则文件：`AGENTS.md`、`.ai/agent-contract.yaml`（`require_new_or_updated_tests: true`、forbidden_paths；它列的 required_jobs 含 `proto_drift`，但 `.gitlab-ci.yml` 里**没有**这个 job，proto 副本漂移目前靠人工比对）、`.gitlab-ci.yml`（`CI_SAFE_UNIT_TEST_PATHS` 是 CI 实际跑的清单）。
- 技术栈：Python 3.8（uv 管理）、grpcio、libhdmap C++ 扩展（Linux x86_64 .so，本机 Mac 不能加载）、shapely。
- 测试框架：pytest + pytest-cov，测试放 `tests/unit/<模块>/test_*.py`（tools 脚本的测试放 `tests/unit/scripts/` 或工具目录自带 `tests/`，参照 `tools/napier_yard_bay/tests/`）；风格 black（120 列）+ isort（profile black）+ mypy，与 pre-commit 一致。
- 自检：`python -m compileall -q src tests scripts`；`uv run python -m pytest <路径> -ra -v --tb=short -o addopts=`（CI 就是这样跑的，`-o addopts=` 意味着 `--cov-fail-under=70` **在 CI 未生效**，覆盖率要本地对改动模块单独跑 `--cov=src/helpers/<module>` 贴数字）；proto 改动 `bash scripts/build_proto.sh`；新测试必须加入 `CI_SAFE_UNIT_TEST_PATHS`。
- 格式/lint 实操：venv 里没有 black/isort/flake8，用 `~/.local/bin/uvx black --line-length 120 <文件>`、`uvx isort --profile black <文件>`、`uvx flake8 --max-line-length 120 <文件>` 只查改动文件（CI 的 black/isort 是 advisory，不会红，但本地必须过）；uv 在 `~/.local/bin/uv`，不在 PATH。
- 本机环境：libhdmap 是 Linux x86_64 .so，Mac 上任何 import 它的测试都会失败或被 importorskip 跳过；只依赖 pb2/纯 Python 的测试可用 `uv python install 3.8 && uv sync --frozen` 跑；要真正执行 helper 级测试需 Linux 容器：`colima start` 后 `docker run --rm -v $PWD:/w -w /w docker.fabu.ai:5000/ai-swe/hdmap-service-python3.8-ci:dev bash -c 'uv sync --frozen && uv run python -m pytest <路径> -o addopts='`。镜像拉不下来就是阻塞，报告用户。
- CI/发布：push `test`/`master` 自动 check → build_scene_images → image_build → `bump_fms_hdmap_image.py` 改 fabu-deploy → ArgoCD。`test` 分支发 tuas fms 集群 + napier + dagang；`master` 发 fms-test。
- 暴露的接口：gRPC `HdmapEcs`（50051），`GetStaticMap` 的 `MapElements`（含 `scene_elements`，来源 `data/conf/hdmap_lib/<scene>/scene_element.json` + POI/停车位逻辑）。
- 数据契约：`data/conf/hdmap_lib/<scene>/*`（scene_element.json、tracks.json、dock_scale.json…）进镜像；`data/map-assets.yaml` 管 map.bin。
- 体量门禁：`tests/unit/hdmapecs/test_port_tuas_scene_elements.py::test_scene_elements_serialized_size_within_consumer_budget` 按 `BaseElement.ByteSize()` 累加卡 3 MiB（fms-server 默认 4 MiB 入站减底图与余量）；重生成 `scene_element.json` 后必须跑；增元素先减点数（`glyph_boxes.GLYPH_SIMPLIFY_M`、闭合环不膨胀）再谈调消费者上限。
- 红线：不动 `hdmap_ecs_go/`、`src/externals/libhdmap/`、`port_box_map/`；不提交生成物；离线工具放 `tools/<场景>_<主题>/`，运行时不引用。
- 埋点：地图组对端；场景配置变更审批。

## cad_visualizer（Go 后端 + Go 几何工具 + React 前端）

- 部署域/客户环境：**共用工具链**。`go_processor/cmd/dxf2raw` 的 JSONL 同时被 hdmap_service `tools/napier_yard_bay/cad_extract` 与 `tools/tuas_cad_markers/cad_extract` 消费（napier、tuas 两个客户环境）→ 读取/输出行为变化必须开关化（现有开关：`--split-embedded-objects`）。前端/后端服务为公司内部单实例工具，无客户环境之分 → 直接修。

- 规则文件：`CLAUDE.md` → `AGENTS.md`；前端 `frontend/STYLE_GUIDE.md`；手册 `docs/manual/README.md`。
- 测试框架：Go 标准 `testing`（`*_test.go` 同包）；前端 `npm test`（package.json 定义的框架）。
- 自检：`cd go_processor && go test ./...`；`cd backend && go test ./...`；前端 `npm run typecheck && npm test && npm run build`；`make manual-test`。
- 暴露的接口：`dxf2raw` JSONL（`CadEntity` 字段：entity_type/layer/handle/color/true_color/geometry/visible_by_default/block_name）被 hdmap_service `tools/*/cad_extract` 消费；DWG→DXF 走 ODA 转换器镜像。
- 已知契约点：`dxf2raw --split-embedded-objects`（`dxf.ReaderOptions{SplitEmbeddedObjects}`）默认关；关闭时输出与历史版本逐字节一致（napier 链路依赖此默认），tuas 链路显式开启（AutoCAD 2018+ MTEXT `101 Embedded Object` 分栏段会覆盖 `text_height`/`text_attachment_point`）。改读取器前先看 `docs/change-risk-assessment-dxf-embedded-object-tags.md`。
- 说明：`/Users/wa/fabu/code/cad_geojson_export` 是一次性验证原型，不是工程，不纳入登记簿；其识别逻辑迁入 hdmap_service `tools/tuas_cad_markers/` 后按 hdmap_service 规范维护。
- 红线：前端不得 ad-hoc 样式；UI 改动同步手册。

## go_hdmap_visualizer（Go 后端 + React 前端，地图平台 map.fabu.ai:8010「高精地图可视化」）

- 规则文件：`AGENTS.md`（唯一权威；`CLAUDE.md` 只指向它）。开发 AI-first，学到非显而易见的事要回写 AGENTS.md。
- 部署域/客户环境：**公司内部单实例工具**（fabumap 主机，镜像 `docker.fabu.ai:5000/hdmap/hdmap-visualizer:<branch>-<commit8>`，推到 `192.168.3.100:5000`），可连任意 hdmap-ecs 实例（`ecs_address` / `ecs_business_scene` 深链，书签配置）。不在 tuas/napier 运行链路上，只是验证/标注工具 → 铁律 0.5 判"直接修"；但它经子模块 `third_party/hdmap_ecs_go`（`go_hdmap_service.git`）持有 hdmapecs proto 的第三份副本，proto 字段改动要一并核对漂移（Go protobuf 保留未知字段，不识别 `group` 不影响渲染）。
- 技术栈/依赖：Go 1.25（cgo，HD-map SDK 来自 OCI 镜像 `HDMAP_GO_SDK_IMAGE`，`make` 解包到 `.docker-build/hdmap-go-sdk`）；前端 React + deck.gl，渲染库子模块 `third_party/map-viz`（`map_viz_package.git`，预构建 dist，改它要先改上游再更新指针）。子模块须 `git submodule update --init --recursive`。
- 测试框架：后端 Go `testing`；前端 vitest 4 + `node --test`（`scripts/i18n-literal-audit`）；`scripts/` 用 stdlib unittest（不用 pytest）。
- 自检：`make test`（= go test ./... + 前端测试 + scripts 测试；`make test-backend` 不等于 `make test`）；`make lint-backend`（go vet）；前端 `corepack pnpm tsc`、`pnpm lint`（biome）。CI：check → review_gate → image；CI 用 `Dockerfile.artifacts`，运行镜像改动必须同时改 `Dockerfile` 与 `Dockerfile.artifacts`。
- 暴露/消费的接口：REST `/api/v1/map/*`、`/api/v1/ground/mesh`、`/api/v1/osm/extract`、`/api/v1/projections/:code/proj4`；WebSocket `hdmapecs.*` 会话（connect → FetchMap → subscribe → 动态轮询），instance_id 取 `businessScene`（与 ecs resolveSceneID 语义一致）；**drawn-shapes GeoJSON 导入/导出**（`properties.annotation`：kind line/polygon/text，text 只认 `text/textSizeM/rotation/style`，无宽度系数；导入时弹"恢复为可编辑标注 / 作为图层"），ECS 场景元素标签用 `sceneElementProperty.labelSize/labelColor`，TextLayer 锚点 middle/center，**不按 heading 旋转**，像素夹紧 8–40。
- 红线：不在 monorepo 根提交；渲染库改动先改 `map_viz_package`；`HDMAP_REVIEW_DIR` 等持久化目录容器内要挂载。
- 埋点：无。

## np-fms/fms-server（Java，NP/DG 部署域，与 psa 同源但已分叉）

- 部署域/客户环境：**NP/DG 域（napier、dagang）**，与 PSA 域完全分仓，域内直接修；不得把 psa 改动回灌（见红线）。

- 规则文件：`CLAUDE.md`、`AGENTS.md`（JDK 17 锁定；提交前 `mvn test -pl <module>` 全绿）。
- 测试框架：JUnit 5 + Mockito，目录镜像 SUT，类名 + `Test`（同 psa）。
- 自检：`JAVA_HOME=$(/usr/libexec/java_home -v17) mvn -s ci/settings.xml test -pl <module>`；依赖 `ai.fabu:fms-protocol-np:1.0.0-SNAPSHOT`（Nexus 192.168.3.110，需内网），本机 Maven 默认解析到高版本 JDK 会失败，这是环境问题不是"flaky"。
- CI：`.gitlab-ci.yml` 只有 build:images / deploy:gitops，**没有测试和覆盖率 job** → 本地测试是唯一门禁。
- 接口：REST `/fabu-api/system/map/version`（np-fms/fms-display 消费）；`instanceId` 由 `hdmap.instance-id` 配置决定（COM-86），与 psa 的请求参数模式不同。
- 红线：不要把 psa 的代码"复制过来"——两边 `MapServiceImpl` 每个方法都不同；不把 psa 的 `Constant.INSTANCE_ID` / 请求参数 instanceId 回灌。
- 埋点：NP/DG 环境发布审批。

## fms-display-i18n-ext（Chrome MV3 插件，PSA 云控中文化）

- 部署域/客户环境：**仅国内团队本机浏览器**，不部署到任何客户环境；对 fms-display 零改动（只读 `git show test:<path>`）。铁律 0.5 判“直接改”。
- 规则文件：`CLAUDE.md`（目录、工作流、术语表、已知限制）。
- 技术栈：原生 JS（无构建）、Chrome Extension Manifest V3；工具脚本 Node ESM + Playwright（本机 Chrome）。
- 测试框架：无单元测试框架；验收用 `node tools/check-coverage.mjs`（真实页面注入内容脚本，输出 `build/coverage.json` 与中文截图）。新增单测前先向用户确认框架。
- 自检：`node tools/extract-strings.mjs --branch test`（字典与分支差异）→ 补译 → `node tools/check-coverage.mjs`（`untranslated` 只剩数据/枚举即通过）。
- 暴露/消费的接口：无服务接口；消费 fms-display `test` 分支源码字面量（契约是“英文文案原文”，源码改句式需同步 `patterns`）。
- 红线：不进 fms-display 仓、不改其构建；字典术语与 `_analysis/psa-fms-user-manual` 保持一致；`/debug/*` 不翻译；不读取浏览器保存的密码。
- 埋点：是否随手册一起分发给现场；是否需要 zh-TW/英中对照模式。

## fms/ones-issue-analysis（Claude Code 技能仓 + Cursor 控制台 + dsh 版工单控制台）

- 部署域/客户环境：**研发团队内部工具**，不部署到任何客户环境。技能在研发机或 dev13–16 的 portman 账号下由 Claude Code 运行。车端技能覆盖 CPYF9，FMS 技能覆盖 CPYF10（PSA）。铁律 0.5 判"直接改"。另外，`.claude/skills/*` 是团队共用流程，改动前先和维护者对齐。
- 分支与检出（2026-10-14 核对）：`cursor-console` 分支是已上线的 Cursor 控制台（`consoles/cursor/`、`core/`、`harness/`）；**dsh 版只在 `dsh-console` 分支的 `dsh/` 目录**，不是单独的工程。本机检出在 `fabu/code/fms/ones-issue-analysis`。dev14 上有两个检出：用户的 `…/workspace/fms/ones-issue-analysis` 停在 `cursor-console`，Cursor 版在用，只读；`…/workspace/fms/ones-issue-analysis-dsh` 是同一仓库的第二个检出，停在 `dsh-console`，dsh 远端服务从这里跑。
- 规则文件：仓库根目录无 CLAUDE.md、AGENTS.md 和 CI。技能各自有 `SKILL.md`、`README.md` 与 `reference.md`。dsh 版的规则看 `dsh/CLAUDE.md` 和最新的 `docs/handoff/*-handoff.md`（与 Cursor 控制台完全解耦，只改 `dsh/`）；设计稿是 `docs/specs/2026-10-13-dsh-console-v2-design.md`，插件用法看 `dsh/plugin/README.md`。
- 技术栈：技能脚本用 Python 3.8+，FMS 侧另需 PyYAML。`dsh/` 用 Node ≥ 20：插件为 ESM，客户端是 React createElement 写法，无构建；开发机侧 `dsh/remote/` 加 `dsh/engine/` 是 Node 和 Python 3。
- 测试框架：技能侧在脚本目录下运行 `python3 -m unittest discover -p "test_*.py"`。dsh 版：`cd dsh/remote && node --test`；`cd dsh/plugin && node --test`；`cd dsh/engine/js && node --test`；`python3 dsh/engine/core/test_orchestrator.py`。界面冒烟用 `dsh/plugin/scripts/smoke.mjs`（playwright-core 加本机 Chrome，playwright-core 装在临时目录）。
- 自检：上面四组测试全部通过，并且 `bash dsh/tools/check-decoupled.sh` 输出 `OK`。插件只装进 `ones-v2` profile，`install.sh` 拒绝装进 `web`、`desktop`、`mm-canary`、`ones-trial`；3080 端口那个 dsh 不能碰。
- 暴露/消费的接口：
  - 技能消费 ONES（dataplatform token 与 GraphQL/REST）、MR 平台、fms-platform MCP；
  - dsh 插件对本机暴露 `/ones-console/devview`、`/ones-console/file` 和 WS `/ones-console/ws`；
  - 插件经 ssh stdio 连开发机的 `dsh/remote/attach.js`，协议是 JSON Lines（`dsh/remote/protocol.js`，PROTO=1）。开发机由 profile `cordis.patch.yml` 的 `hosts` 显式配置，插件没有内置开发机。
- 红线：
  - `issues/` 不入库；
  - dev14 共享账号：不碰 `~/.claude*`、`~/.cursor-server`；用户检出只读；dsh 只写自己检出下的 `.dsh-console/`、`issues-dsh/`（已加入 `.git/info/exclude`）；
  - 插件出错绝不能让 dsh 本体打不开。
- 埋点：`cursor-console` 分支的 `console/gate.py` 守门钩子和 dsh 会话目录自带的 `gate.py` 是两份副本，合并前需要评估。

## dsh-presets（DSH agent 预设 bundle，装进本机 desktop profile）

- 部署域/客户环境：**本机 DSH desktop profile**（`~/.dsh/profiles/desktop`，由 Electron 应用独管），研发团队内部工具，不部署到任何客户环境 → 铁律 0.5 判"直接修"。

- 规则文件：`dsh-presets/README.md`（结构、安装红线、预设选中模型、钩子写法、自检、踩过的坑——动预设前通读）；每个预设自己的 `docs/DETAIL.md`、`README.md`；官方口径用会话里的 `dsh-doc` 技能查（`references/compositions.md`、`plugin-development.md`、`host-plugin.md`），以安装版本的文档为准。
- 技术栈：Cordis YAML patch（`cordis.patch.yml` 一条 `insert` 的 `@deepseek-ai/dsh-agent-preset` 声明）；插件代码 Node ESM（Host 是 Electron 内置 Node 24）；技能脚本纯标准库 Python ≥ 3.9（Host 进程里 `/usr/bin/python3` 是 3.9.6）；无构建、无第三方依赖。
- 测试框架与布局：一目录一预设（`<id>/`：`package.json`、`cordis.patch.yml`、`locale/`、`icon.svg`、`docs/DETAIL.md`，可选 `src/`、`skills/<name>/SKILL.md`、`config/`）；无单测框架，靠脚本干跑 + 临时 node 断言。
- 自检：`node --check src/*.js`；`python3 -m py_compile`；YAML（js-yaml，`!!js` 注册 `tag:yaml.org,2002:js`）/ JSON 校验；安装看 `plugin_manager` 返回 `application: applied` 且 `list_plugins` 里 `include:preset-<id>` 行 active；钩子注入 / 守卫等运行时行为只能由用户新开会话验证（GUI URL 带鉴权 token，Chrome 打不开；`~/Library/Logs/DeepSeek Harness/` 为空）。
- CI/发布：无 CI、无 GitOps；`plugin_manager install_bundle`（target = 目录绝对路径）以 pnpm link 装进 desktop profile，影响该 profile 全部会话的预设列表；改 `cordis.patch.yml` / `package.json` 后重装同目录。
- 暴露的接口：预设 `preset-<id>`（预设栏可选，按会话生效，profile 级）；预设可直接用 Host 级 MCP（profile patch 里的 psa-diagnose / psa-sit-logs / magpie-artifacts）与 dsh-chrome-use 工具。
- 消费的接口：ONES（`dataplatform.fabu.ai` 换 token、`ones.fabu.ai` GraphQL / REST，ones-analyst 用）；本地各仓 `origin/<分支>`（git archive 快照，不动工作区）；`@deepseek-ai/dsh-*` 包（`peerDependencies` 声明，Host 解析层路由到安装目录）。
- 红线：**禁止用 CLI 装 / 读 desktop profile**（`dsh plugin --profile desktop`、`dsh --profile desktop`，Electron 独管必拒）；不手写 `~/.dsh/profiles/desktop/package.json` / `cordis.patch.yml`，不在 `~/.dsh` 下建包、跑 pnpm；安装需 full access 或逐次审批；`peerDependencies` 版本范围要覆盖当前 dsh 版本；钩子失败只打日志、不影响会话；当前版本（0.2.2-rc.5）没有 Claude Code hooks.json 桥接包，只用原生事件钩子。
- 埋点：Desktop Host 日志的实际落点（`~/Library/Logs/DeepSeek Harness/` 目前为空）。（已办：2026-12-07 建 `~/.dsh/AGENTS.md` 软链到 `~/.claude/CLAUDE.md`，全局门禁对 DSH 会话生效。）

## 未登记（进入前先登记；登记时必须填"部署域/客户环境"行）

np-fms 其余子项（fms-display、fms-protocol、vmos-*、ecn4-simulate、fms-deploy）、fms-e2e-platform、port-cloud-platform/*、psa-ahtfms 下 fms-client / fms-scheduling / fms-simulate / vmos-* / esb_bridge / ntrip-relay / ns-calibration-display。
