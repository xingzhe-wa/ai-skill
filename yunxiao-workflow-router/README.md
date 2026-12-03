## 阿里云-云效路由

云效工作项（需求/任务/缺陷）→ 跨项目开发入口的智能分流器。完整能力、执行流程与安全约束见 [SKILL.md](SKILL.md)。

### 使用步骤

1.复制整个文件夹到本地.codex/.claude/.agents（可以都复制，看你本地装了几个agent）的skills目录下

2.从 `config.example.json` 复制出 `config.json`，配置云效相关配置：token，组织id，项目空间映射，本地项目位置映射，文档输出目录。`config.json` 含 token，已被 gitignore，禁止提交

### 下面是一段vibecoding的prompt：

CMSCEB-1316 拉取云效任务，梳理功能改造点，再看一下本地客户端和服务端当前的开发进度，查缺补漏
![img.png](img.png)

