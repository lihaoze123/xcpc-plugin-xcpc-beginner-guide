# xcpc-plugin-xcpc-beginner-guide

XCPC Workstation 官方离线知识包插件：**【打破信息差】XCPC 萌新入门指南**（纯声明式 `knowledge_pack`，零 JavaScript、免信任弹窗）。

## 安装方式

在 XCPC Workstation 桌面端打开 **扩展（Extensions）**，搜索并安装 **XCPC 萌新入门指南**，启用后自动建立离线章节导航与全文索引，在 **资讯 → 百科** 中即可离线阅读。

## 内容来源与许可

- **上游仓库**：[NullResot/XCPC-Beginner-Guide](https://github.com/NullResot/XCPC-Beginner-Guide)
- **原作者**：Resot
- **内容许可**：非商业性转载（原作者声明开放非商业性转载权限，严禁用于任何形式的商业用途）
- **打包脚本许可**：MIT License

本插件打包时按二级标题自动将单篇 `README.md` 拆分为多章文档并生成导航目录，不修改原文正文与配图，并在每章页脚保留原作者署名与原仓链接。

## 本地构建与校验

```bash
python3 scripts/build.py --xcpc-bin /path/to/xcpc
```
