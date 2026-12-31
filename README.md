# Harbor · 内容港

Harbor 是一个面向内容运营与自动发布的智能体平台：把选题、写作、配图、审核、发布和互动拆成可编排的任务，交给带技能、记忆和沙箱的 Agent 持续执行。

本项目基于 ByteDance 开源的 [DeerFlow 2.0](https://github.com/bytedance/deer-flow)（MIT）重构而来，保留了其 Agent 运行时、定时调度、技能系统、沙箱与多渠道接入能力，并逐步替换为 Harbor 品牌、国内平台适配与内容发布能力。原始版权声明见 [LICENSE](LICENSE)。

## 当前能力

- **Agent 运行时**：Python 3.12 + LangGraph，支持主子 Agent、工具调用、上下文压缩与长期记忆。
- **技能系统**：`skills/public/` 下内置深度研究、数据分析、图表、图片/PPT/视频生成、前端设计，以及 `cnblogs-publish`（博客园发布/更新/上传图片）等技能，可继续扩展。
- **定时任务**：支持 once / cron / interval，任务与运行记录持久化，服务重启后可恢复。
- **沙箱与 MCP**：本地/远程沙箱隔离执行代码；MCP 支持 stdio、SSE、HTTP。
- **IM 渠道**：飞书、企业微信、钉钉、QQ、微信等国内渠道。
- **浏览器控制**：可选 Playwright 浏览器工具组，包含 Workspace Browser Live 画面与操作入口，用于需要页面登录态的发布、采集和互动场景。
- **部署**：Docker Compose 与 Helm，默认只绑定 `127.0.0.1`。

## 快速开始

```bash
git clone https://github.com/badhope/harbor.git
cd harbor
make setup          # 交互式生成 config.yaml 与 .env
```

Docker 启动（推荐）：

```bash
make docker-init    # 首次或沙箱镜像更新时执行
make docker-start
```

本地开发：

```bash
make check          # 检查 Node.js 22+、pnpm、uv、nginx
make install
make dev
```

启动后打开 <http://localhost:2026>。

更多配置与部署说明见 [docs/guide/configuration.md](docs/guide/configuration.md) 和 [docs/guide/deployment.md](docs/guide/deployment.md)。对外暴露服务前请先读 [docs/guide/security.md](docs/guide/security.md)。

## 目录

- `backend/`：Gateway、调度器、IM 渠道，以及 `packages/harness/harbor/` Agent harness
- `frontend/`：Next.js 16 + React 19 工作台与落地页
- `skills/public/`：内置技能
- `docker/`、`deploy/helm/harbor/`：部署文件
- `docs/`：使用与开发文档
- `scripts/`：启动、检查与维护脚本

## 开发校验

```bash
cd backend && make test && make test-blocking-io
cd backend && make lint
cd frontend && pnpm check && pnpm test
make check-agent-guidance
```

## 内容发布能力

Harbor 已内置完整的内容发布工作台（`/workspace/publishing`，接口前缀 `/api/publishing`）：

- **四个平台**：博客园、CSDN、掘金、MetaWeblog（WordPress / Typecho / Halo 等自建博客），均实现账号检查、选项读取、预检、发布、发布后回读校验。
- **写稿与版本**：Markdown 稿件、平台字段、版本历史与回滚、预检、媒体库、封面生成、模板、标题候选、协作审核与分发矩阵。
- **自动化**：每日定时发布、AI 写作与批量初稿（模型回退、用量账本）、规范与审核门禁、发布队列的跨进程并发控制与退避。
- **互动与运营**：互动收件箱、每日互动巡检、流量复盘与低流量改写、运营复盘与 Markdown 报告导出。
- **账号治理**：浏览器会话导入、凭据加密保存、账号限流暂停、页面结构漂移告警与人工确认、远端草稿列表/更新/删除。
- **命令行与 Agent 工具**：`python -m app.publishing.cli` 提供平台能力查询与预检/发布/校验/远端草稿命令，`publishing_platform` 等只读智能体工具已注册。
- **批量与风险控制**：批量稿件预检/发布/删除、严格预检、失败不自动重发、回读校验与错误分类。

发布步骤默认只使用平台自带图床或接口，不把 Git 仓库当图床或备份盘。博客园内置 `skills/public/cnblogs-publish` 技能仍可用于对话式发布。

## License

MIT。基于 DeerFlow 的原始版权与许可声明保留在 [LICENSE](LICENSE) 中。
