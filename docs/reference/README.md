# Harbor 开源参考与对标学习

这里记录 Harbor 对外部开源项目的学习台账。参考项目只克隆到项目根目录的 `reference/`（不在本仓库内），本目录只保存结论、映射与落地进度。

- 总计划：[`PLAN.md`](PLAN.md)
- 进度看板：[`PROGRESS.md`](PROGRESS.md)
- 能力覆盖矩阵：[`CAPABILITY-MATRIX.md`](CAPABILITY-MATRIX.md)
- 审计记录：[`AUDIT.md`](AUDIT.md)
- 参考项目：
  - [`Wechatsync/`](Wechatsync/analysis.md) —— 多平台文章同步、平台适配器、内容预处理、图片上传（GPL-3.0，只学思路）
  - [`Postiz/`](Postiz/analysis.md) —— 发布队列、状态机、错误分类、幂等边界（AGPL-3.0，只学思路）
  - [`Mixpost/`](Mixpost/analysis.md) —— 一条内容多账号投递、日历、标签、版本（AGPL-3.0，只学思路）
  - [`social-auto-upload/`](social-auto-upload/analysis.md) —— Python/Playwright 多平台发布、账号会话绑定、验证与模块拆分（MIT）

## 工作约束

1. 先读参考实现并记录文件级映射，不把参考项目代码改名搬进 Harbor。
2. 许可证与 Harbor 不兼容的项目（GPL/AGPL）只借设计、状态模型、交互与验收方式；MIT 项目也要按 Harbor 架构重写并注明参考出处。
3. 每个参考项目的 `gap.md` 按 P0/P1/P2 记录 Harbor 缺口与落地状态；P0 先做小、可测试、可回读的改动。
4. 改动前先补测试，独立提交并同步 GitHub/Gitee/GitCode 三端；不在参考仓里改代码。
5. 仓库/服务器私有配置、API Key、会话 cookie 永不写入本目录或公开仓。