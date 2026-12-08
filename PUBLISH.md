# 上传 GitHub：操作步骤

这个文件夹（`release_github/`）已经是一个可以**直接推上去的干净仓库**：代码、文档、简历条目都在，赛题数据和提交答案都不在里面。

## 0. 先确认三件事

1. **仓库名**：建议 `table-lift` 或 `complex-table-understanding`。别用 `competition-submission` 这类名字，容易被认为只是交作业。
2. **公开还是私有**：简历里放链接就选 Public；只想给面试官看就 Private，面试时发链接。
3. **License**：已经放了 MIT，`LICENSE` 里的 `Copyright (c) 2026 [your name]` 改成你的名字。

> `resume/` 里是简历条目和面试问答，属于个人材料。仓库设为 **Public** 时建议把它删掉或挪到私有仓库，代码仓库只留 `README + docs + src` 更像一个开源项目。

## 1. 本地初始化并提交

在 `release_github` 目录下执行（PowerShell）：

```powershell
cd E:\Excel.use\release_github
git init
git add .
git commit -m "feat: six-stage complex table understanding pipeline"
git branch -M main
```

如果本机还没配过 git 身份：

```powershell
git config --global user.name  "你的名字"
git config --global user.email "你的邮箱"
```

## 2. 建远程仓库并推送

**方式 A：网页建仓（最稳）**

1. 打开 github.com → New repository
2. 名字填 `table-lift`，选 Public/Private，**不要**勾 "Add a README"（本地已有）
3. 复制仓库地址，然后：

```powershell
git remote add origin https://github.com/<你的用户名>/table-lift.git
git push -u origin main
```

**方式 B：GitHub CLI**

```powershell
gh auth login
gh repo create table-lift --public --source . --remote origin --push
```

## 3. 推之前自查（很重要）

```powershell
# 不该出现的东西：数据集、提交答案、密钥、本机绝对路径
git status
git grep -n "E:\\"                      # 应只剩注释里没有
git grep -n "DASHSCOPE_API_KEY"         # 只应出现在文档/环境变量读取处
```

另外确认 `data/`、`out/`、`cache/` 没有被 add（`.gitignore` 已经挡住）。

## 4. 仓库页面装修（10 分钟，收益很大）

- **About**：填一句 `Six-stage pipeline for complex table understanding (908 questions, 90 documents)`，加 topics：`table-structure-recognition`、`document-ai`、`ocr`、`python`。
- **README 首屏**：现在的 README 已经带架构图和数据；可以再加一张流程图（`docs/` 里放 png 更直观）。
- **Release**：打一个 `v0.1.0` tag，附一句"908-question benchmark, 77.3/100"。

## 5. 简历里怎么放

- 项目条目右侧放仓库链接，标题写 `GitHub`，别写"源码"（显得像作业）。
- 如果仓库是 Private，简历里写 `GitHub (private repo, link on request)`。

## 6. 后续维护建议

- 每加一个能力簇，就在 `docs/ARCHITECTURE.md` 补一段，并在 commit message 里写清"改的是哪一层"；
- 不要在公开仓库里提交 `submission.xlsx` 或任何赛题原件；
- 若之后要做成通用产品，把 `docs/METHOD.md` 的口径表抽成 `answer_policy.yaml`，这是最容易被面试官追问"可配置性"的点。
