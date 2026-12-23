/**
 * About Harbor markdown content. Inlined to avoid raw-loader dependency
 * (Turbopack cannot resolve raw-loader for .md imports).
 */
import { APP_VERSION } from "@/version";

export const aboutMarkdown = `# Harbor 内容港 ${APP_VERSION}

Harbor 是一个面向内容运营与自动发布的智能体平台：选题、写作、配图、审核、发布和互动都可以编排成定时或事件触发的任务，由带技能、记忆和沙箱的 Agent 持续执行。

---

## 核心能力

* **Agent 运行时**：LangGraph 驱动的多 Agent 编排，支持子 Agent、上下文压缩和长期记忆。
* **定时任务**：once / cron / interval，任务与运行记录持久化，重启后可恢复。
* **技能系统**：深度研究、数据分析、图表、图片/PPT/视频生成、前端设计，以及博客园发布等可扩展技能。
* **沙箱与 MCP**：隔离执行代码，支持 stdio / SSE / HTTP 方式的 MCP 工具。
* **浏览器控制**：可选的 Playwright 浏览器工具与 Workspace Browser Live，适合需要登录态的发布和互动。
* **国内 IM 渠道**：飞书、企业微信、钉钉、QQ、微信。

---

## 仓库与反馈

- GitHub：[github.com/badhope/harbor](https://github.com/badhope/harbor)
- 问题反馈：[github.com/badhope/harbor/issues](https://github.com/badhope/harbor/issues)

## 来源与许可证

Harbor 基于 ByteDance 开源的 DeerFlow 2.0 重构，采用 MIT 许可证。原始版权声明保留在仓库的 LICENSE 文件中。

---

## 致谢

感谢 LangChain、LangGraph、Next.js、Storybook、shadcn/ui 与 StoneX 等开源项目及贡献者。

`;
