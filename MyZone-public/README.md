# MyZone

**MyZone** is a local-first workbench for LLM character roleplay. Everything runs on your own machine:
characters, storybooks, a director mode for improv scenes, a community news board, and a long-form
writing desk — each living inside its own isolated "region" (world).

- Bring your own model: local Ollama, any OpenAI-compatible API, or a GGUF file.
- Regions keep worlds apart. Export or import a whole world as one zip; model keys never travel with it.
- Every prompt goes through a content gate: restricted by default, unlocked per region.
- 281 offline tests, no network required.

> Interface and prompts are Chinese for now. Prompts are plain `.txt` files in `prompts/`, so a
> translation PR is mostly copying that folder and swapping text.

![MyZone 工作台](docs/screenshot.png)

中文说明见下。

LLM 角色对话终端（"公寓"设定）。原先是纯终端程序，现已拆成
**服务层 + CLI + FastAPI 后端** 三层，两套入口共用同一份业务实现。

0.3.0 起新增 **多元宇宙 · 故事书**：导入一段事件文本，模型提炼出核心逻辑成书；
再选人物进入事件，用"旁白 + 角色台词"把故事不断扩展。

0.4.0 起新增 **多元宇宙 · 导演**：玩家自己写世界观，挑 1-3 个已有角色当主人公，
决定自己是否参演，然后像导演一样"喊 action / 放手 free / 随时 cut"地现场编戏。

0.5.0 起新增 **社区 · 玩法新闻**：拿角色库里现成的角色自动编三条新闻，劲爆程度四档可调，
点开才写千字记者稿，点赞 / 不喜欢会调这类话题下次出现的频率。

0.7.0 起新增 **世界管理者**：数据按「区域」隔离，可新建 / 切换 / 删除 / 导入 / 导出，
每个区域各自拥有角色、故事书、世界观、稿件与模型配置，互不越界；未通过成年认证的区域
会给所有提示词追加内容边界，认证按区域记录。另加了一个常驻搜索框，只在当前区域内搜。

0.6.0 起新增 **社区 · 写稿**：挑 1-3 个角色当写稿对象，可导入故事书 / 世界观 / 自粘贴文本当参考，
指定字数（500 / 1000 / 2000 / 5000）让模型分段写成长故事；写完能打回按新需求重写、手改、保存。

## 目录结构

代码和数据分开放：`src/` 只放代码，`data/` 放运行时数据，`prompts/` 放提示词模板。
（0.6 之前三者都在 `src/` 里，一改 `MYZONE_HOME` 就找不到模板，所有玩法全部报错。）

```
src/
├─ myzone/               # 业务核心（不依赖 FastAPI，可单独复用）
│  ├─ config.py          # Settings：data/ 与 prompts/ 两个路径，支持 MYZONE_HOME / MYZONE_PROMPTS
│  ├─ models.py          # Pydantic 模型（配置 / 角色 / 会话 / 故事书 / 世界观 / 导演会话）
│  ├─ errors.py          # 统一业务异常（自带 HTTP status_code）
│  ├─ llm.py             # api / ollama / gguf 三种后端 + 连通性测试
│  ├─ client.py          # LLM 客户端缓存（五个玩法共用一份，GGUF 只加载一次）
│  ├─ context.py         # 发给模型的历史裁剪（内存留全量，请求只带最近若干字）
│  ├─ textutil.py        # 名字洗成文件名、从回答里抠 JSON（各玩法共用一份）
│  ├─ configstore.py     # 配置的保存 / 列出 / 激活 / 删除
│  ├─ characters.py      # 角色卡 CRUD（一个角色一个 JSON）
│  ├─ prompts.py         # 提示词模板组装（公寓 / 故事书 / 导演 / 社区 / 写稿）
│  ├─ chat.py            # 会话服务（多轮对话）
│  ├─ stories.py         # 故事书：提炼 / 书架管理 / 开书会话
│  ├─ director.py        # 导演模式：世界观书架 + 群像演出会话（player / action / free / cut）
│  ├─ community.py       # 社区新闻：三条版面 / 千字详情 / 话题偏好（点赞踩调频率）
│  ├─ manuscript.py      # 写稿：分段计划 / 大纲 / 逐段写 / 打回重写 / 手改 / 落盘
│  ├─ regions.py         # 区域：新建 / 切换 / 删除 / 导出 zip / 导入 zip
│  ├─ guardian.py        # 内容门禁：授权口令（只存摘要）+ 未认证时的内容边界
│  └─ search.py          # 区域内搜索：角色 / 故事 / 世界观 / 稿件
├─ api/                  # FastAPI 协议层
│  ├─ app.py             # create_app() / app
│  ├─ deps.py            # 服务容器（五个玩法共用一个客户端缓存）
│  └─ routers/           # system / regions / config / characters / chat / stories / director / community / manuscript
├─ mainBack.py           # CLI 主菜单
├─ configMain.py         # CLI 配置
├─ playMain.py           # CLI 玩法（含多元宇宙入口）
├─ chatSystem.py         # CLI 对话（拜访 / 应邀）
├─ storySystem.py        # CLI 故事书（旁白式扩展）
├─ directorSystem.py     # CLI 导演模式（世界观 + 群像演出）
├─ communitySystem.py    # CLI 社区（刷新三条 / 详情 / 点赞 / 不喜欢 / 话题偏好 / 写稿入口）
└─ manuscriptSystem.py   # CLI 写稿（挑角色 / 参考 / 字数 / 分段写 / 打回 / 手改 / 保存）

prompts/                 # 提示词模板（属于代码，跟代码一起走）
data/                    # 区域库根（可用 MYZONE_HOME 整体搬走）
├─ regions.json          # 有哪些区域、当前在哪个、各区域是否通过成年认证
└─ regions/
   ├─ 默认区域/           # 一个区域 = 玩家全部的 data
   │  ├─ config/         # LLM 配置（含密钥，已 gitignore）
   │  ├─ characters/     # 角色卡
   │  ├─ stories/        # 故事书
   │  ├─ worldviews/     # 世界观
   │  ├─ community/      # 话题偏好 taste.json
   │  └─ manuscripts/    # 已保存稿件
   └─ 另一个世界/         # 结构同上，互不可见

web/
└─ index.html           # 工作台面板（单文件，无外部依赖，离线可用）
```

## 快速开始

```powershell
# 0. 最省事：双击项目根目录的 start.bat
#    它会先检测环境（Python / 依赖 / 模板 / 数据 / 端口 / Ollama），再启动，关窗口即停服务

# 1. 安装依赖（在项目根目录）
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. 启动后端
.\.venv\Scripts\python.exe -m uvicorn --app-dir src api.app:app --host 127.0.0.1 --port 8000

# 3. 打开交互式文档或验证面板
#    http://127.0.0.1:8000/docs
#    http://127.0.0.1:8000/ui/

# 4. 原终端玩法照旧
.\.venv\Scripts\python.exe .\src\mainBack.py
```

`start.bat` 支持几个开关：

| 命令 | 作用 |
| --- | --- |
| `start.bat` | 检测并启动，2 秒后自动开浏览器 |
| `start.bat -nobrowser` | 同上，但不开浏览器 |
| `start.bat -check` | 只做检测不启动；正常退出码 0，有问题 2 |
| `start.bat -install` | 没有 `.venv` 就建一个，缺依赖就 `pip install -r requirements.txt` |
| `start.bat -port 8100` | 指定端口（默认从 8000 起自动找空闲） |

检测结果会同时写进 `logs/startup.log`，出问题可以直接把这个文件发出来。

数据目录默认是项目根的 `data/`，可以用环境变量整体搬走（只搬数据，模板还在 `prompts/`）：

```powershell
$env:MYZONE_HOME = "D:\myzone-data"      # 角色 / 故事 / 稿件 / 配置 都去这儿
$env:MYZONE_PROMPTS = "D:\templates"     # 一般不用设；要改模板位置才设
```

面板顶部是三段式：品牌 + 健康状态、API 地址与常驻搜索框、以及一排锚点导航（世界 / 模型 / 角色 /
故事书 / 导演 / 社区 / 对话 / 日志），点一下就跳到对应区块，滚动时导航会跟着高亮。窄屏（<980px）自动单列。

`/api/health` 会回 `data_home` / `region` / `region_adult` / `data_dir` / `prompts_dir` / `prompts_ready`，搬家或切区域后先看这几个字段。

老版本（数据直接摊在 `data/` 下）第一次启动会自动搬进 `data/regions/默认区域/`，不用手动迁移。

## 默认区域里有什么

仓库自带一个**内置角色**：世界管理员吉泽斯——那位把公寓交给你打理的朋友。内置角色的
面板上没有删除按钮，后端也会直接拒绝删除请求；你可以改它的台词和事件，但保护标记不会掉。

故事书、世界观、稿件默认都是空的，等你自己填：

- **故事书**：在「03 多元宇宙 · 故事书」里贴一段事件描述，模型会把它提炼成一本书的骨架；
- **世界观**：在「04 多元宇宙 · 导演」里写一段设定，挑 1-3 个角色就能开幕；
- **稿件**：在「05 社区」的写稿区挑角色、定字数，模型分段写成长故事。

想再开一个世界就点「00 世界管理者」里的【新建区域】，两个世界的数据互不可见。
要真的跑模型，先在第 01 节配一个。

## 玩法

### 世界管理者吉泽斯（区域与内容模式）

面板最上面那一块，管的是"你在哪个世界"：

1. **新建区域**：一个区域 = 一整套数据（角色 / 故事书 / 世界观 / 稿件 / 模型配置）。
   换一个区域就是换一个世界，之前世界的东西不会出现在这里。勾上「继承当前区域的模型配置」
   就不用重新配一遍模型。
2. **切换区域**：点区域卡片上的【切换到这里】。切换会清空内存里的会话、草稿与新闻版面
   （数据本身留在原区域），避免 A 世界的角色跑到 B 世界的对话里。
3. **删除区域**：正在使用的区域不能删。删除只是把整个目录**改名搬进** `data/regions/.trash/`，
   面板下方有「回收站」，可以恢复或彻底删除。恢复时认证状态会被重置。
   删除**只做改名**，不做复制：目录被别的程序占着时直接返回 409 并告诉你先关掉谁，
   绝不会出现"报错了但文件已经少了"的情况。
4. **导出区域**：下载 `<区域名>.zip`，里面是该区域的角色 / 故事书 / 世界观 / 稿件 + 一份 `region.json`。
   **模型配置（含 API Key）不随包导出**，所以把包发给别人不会泄露密钥。
5. **导入区域**：选一个 zip 上传，重名会自动加 `-2` 后缀。导入**不会带来任何模型配置**
   （旧包里的 `config/*.json` 会被丢掉），切过去后需要重新配模型；**认证状态一律重置**。
6. **搜索框**：顶部常驻，只搜当前区域的角色 / 故事书 / 世界观 / 已保存稿件，
   点结果跳到对应板块。
7. **内容模式**：默认「受限」。受限区域里，**所有玩法**组装出的提示词末尾都会追加一段
   内容边界（不写性、不写血腥细节、不涉违法操作、角色一律成年人、越界就淡出转场）。
   解锁后提示词恢复原样。认证状态按区域记录，换区域需要重新解锁。

> 默认区域自带一个**内置角色**「世界管理员吉泽斯」：面板上没有删除按钮，后端也会直接拒绝
> 删除请求；台词和事件可以改，但覆盖保存不会去掉内置标记。别的区域想有内置角色，
> 把角色卡里的 `"内置": true` 带上再导入即可。

> 解锁需要授权口令。口令不在本文档、不在界面提示里出现，也无法从代码里直接读出来——
> 代码里只存了它的摘要，且连续试错会冷却。要解锁请直接找开发者要。

### 公寓（原有）

- **拜访**：主角先开口，与角色在公寓里聊。
- **应邀**：角色借自己的事件主动切入，先开口。

### 多元宇宙 · 故事书（对应"拜访"的进入式玩法）

1. **新建故事**：导入一段事件描述，例如
   "冬泳是人们在冬天去水里游泳，能让人强身健体，但怕冷的人有些难以接受。"
2. **提炼核心逻辑**：模型只回一份骨架——书名、核心逻辑、事件规则、可能阶段、叙事基调，
   落盘为 `data/stories/<书名>.json`（一个故事一本书，可随时改）。
3. **打开故事书**：选定一个人物进入事件。系统提示词把"事件逻辑 + 人物卡"绑在一起，
   模型同时担任叙事者与角色本人。
4. **每轮扩展**：用户输入的是主角的语言和动作；模型按固定格式输出

   ```
   旁白：湖面冒着白气，风把芦苇吹得哗哗响。
   吉泽斯：反正闲着也是闲着，要不去水里游游？
   ```

   面板按"旁白：/角色名："前缀拆成旁白与对话气泡，终端直接原样打印。
5. **人物与故事一起生长**：开过书的人物记进 `登场人物`，同一本书可以反复进入，
   不同人物带来不同的走法；故事不是一次性的对话记录，而是可持续扩展的骨架。
6. **书架管理**：列表 / 查看详情（原文、核心逻辑、规则、阶段）/ 改名（文件名同步搬移）/ 删除。

### 多元宇宙 · 导演（挑几个角色当主人公，现场编戏）

1. **建世界观**：自己写一段世界设定（可留名字，留空就取设定开头），落盘成
   `data/worldviews/<名字>.json`，存名称 / 设定 / 叙事基调；书架可列表、查看、改（改名会同步
   搬移文件）、删。
2. **点人上场**：从已有角色里勾 **1-3 个**当主人公，再决定**自己是否参演**（参演就扮演「主角」，
   场上有一个由玩家驱动的主角；不参演就是纯导演，场上没有主角）。
3. **开幕**：世界观 + 每张角色卡 → 模型写出第一个画面：先是「旁白：」交代地点、时间、在场的人，
   再给每个主人公一行登场反应。
4. **循环推进**：
   - **玩家操作**：导演可以宣读背景、推进时间、指定某个角色做一个动作；参演时直接写「主角」的
     台词和动作。输入自带「导演：」「旁白：」前缀时原样发给模型；不参演时自动补「导演：」，
     参演时自动补「主角：」——存进会话的也是带标签的文本，面板和终端都能自解释。
   - **action**：点一个主人公，只让 TA 自行行动一次（模型漏写「角色名：」前缀时自动补上）。
   - **free**：几个角色按顺序自己演，一轮接一轮往下推，**随时 Cut** 收回操作权（轮次计数保留）。
   - 处于 free 时再发玩家操作，会先自动 cut 回待机，再执行这条指令。
5. **示例**（一场「卡通世界」的戏）：

   ```
   世界观：这是一个由卡通构成的世界。
   玩家操作：主角和吉泽斯晚上正在家里打游戏，两人睡着后来到这个神秘卡通世界，此时吉泽斯看到一只卡通兔子。
   action 吉泽斯：吉泽斯：（抓住那只兔子）我没吃过，你觉得这会好吃吗？
   玩家操作：……
   ```

6. **存哪儿**：演出会话存在进程内存（重启即散，和公寓 / 故事会话一致）；
   世界观落盘，下次开新戏还能再挑。

### 社区 · 玩法新闻（角色自己上新闻）

1. **三条版面**：固定三个新闻栏，点【刷新新闻】让模型拿角色库现成的角色自己编三条——
   标题 + 一句导语 + 话题（如「个人作品」「直播」「收视大战」）+ 上场角色（1-2 个）。
2. **劲爆调节器**四档：`平常 → 劲爆 → 猎奇 → 疯狂`。档位写进提示词，只放大"离奇荒诞"，
   不写色情、血腥、违法犯罪，也不涉及真实人物与真实机构。
3. **点开才写正文**：点标题，模型以记者口吻写约 1000 字的稿子（人物、现场、引语、收尾），
   首次点开才生成、之后缓存在当前版面上，不重复花 token。
4. **点赞 / 不喜欢**：每条可点赞或点不喜欢，记录进 `data/community/taste.json`
   （`{"话题": {"个人作品": {"点赞": 0, "不喜欢": 1}}}`），分数决定这类话题下次出现频率：
   `>=3 频繁 / >=1 略多 / 0 正常 / >=-2 降低 / 否则 尽量避开`。同一条重复点同一反应不重复计分。
5. **示例**（角色库里有吉泽斯、小帅、小美，档位「平常」刷新）：
   「小帅个人新专辑发布」「小美和小帅同台直播」「小帅与吉泽斯一同跑马拉松」，
   点开任一条看记者稿；给「个人作品」点不喜欢，下次这类新闻就会少。
6. **存哪儿**：版面只在进程内存里（重启即散），话题偏好落盘 `data/community/taste.json`；
   角色库为空时刷新直接报错"先建至少一个角色，社区才有新闻可写"。

### 社区 · 写稿（挑角色写长故事）

1. **选写稿对象**：从角色库勾 **1-3 个**角色（勾谁就写谁，角色卡里的性格、口头禅会带进提示词）。
2. **劲爆调节器**：跟新闻共用同一颗四档调节器（`平常 / 劲爆 / 猎奇 / 疯狂`），档位决定故事的调子。
3. **初稿**：
   - **参考来源**四选一：`不用参考` / `故事书`（取书名、核心逻辑、规则、阶段、基调与原文）/
     `世界观`（取设定与基调）/ `自己粘贴`（直接贴一段设定或梗概）。参考统一截到 1600 字。
   - **字数**四档：500 / 1000 / 2000 / 5000。长文**按段生成**（每段上限 700 字，500→1 段、
     1000→2 段、2000→3 段、5000→8 段），先出「标题 + 分段大纲」，再逐段写，
     界面实时显示「正在写第 k/N 段」，避免一次请求写几千字把本地模型上下文撑爆。
     模型偶尔写超（本地模型不太听字数），超过目标 1.35 倍的那一段会自动补一次「压字」，
     压不动就保留原样，不会硬截断。
4. **打回**：写完后输入新的需求（例如「结尾加一个反转：记账的猫其实早就认识吉泽斯」），
   原文按空行切块后**逐段重写**，进度同样显示 k/N；重写全部完成才整体替换正文，中途失败不毁原稿。
5. **手动修改**：正文是普通文本框，随时可改；保存时以文本框里的内容为准。
6. **保存 / 丢弃**：保存落盘 `data/manuscripts/<标题>.json`（标题 / 角色 / 劲爆等级 / 字数 /
   参考来源 / 正文 / 打回次数 / 时间），同名覆盖、改标题会搬移文件；**草稿只存在进程内存，
   不保存就默认丢掉**（重启也不留）。
7. **已保存列表**：可查看、可删除；标题重复且不是同一次改名会返回 409。

## 接口一览
| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 状态：配置是否可用、当前区域、角色 / 会话 / 故事书 / 世界观 / 导演会话 / 新闻版面 / 写稿草稿与已存稿件数量 |
| GET | `/api/regions` | 区域列表：当前区域、各区域统计与认证状态 |
| POST | `/api/regions` | 新建区域 `{name}`（重名 409） |
| POST | `/api/regions/{name}/activate` | 切换区域（清空上一区域的内存会话） |
| DELETE | `/api/regions/{name}` | 删除区域（当前区域 400）；实际是移进回收站。目录被占用时 409，数据原样不动 |
| GET | `/api/regions/trash` | 回收站列表：最近删除的区域 |
| POST | `/api/regions/trash/{id}/restore` | 从回收站恢复（认证状态重置） |
| DELETE | `/api/regions/trash/{id}` | 彻底删除回收站里的一项 |
| GET | `/api/regions/{name}/export` | 导出为 zip（`application/zip`），不含模型配置与密钥 |
| POST | `/api/regions/import?name=` | 导入区域，请求体就是 zip 二进制；丢掉配置、重置认证 |
| GET | `/api/guardian` | 当前区域的内容模式与冷却剩余秒数 |
| POST | `/api/guardian/verify` | 提交授权口令 `{code}`，成功即解锁当前区域 |
| GET | `/api/search?q=&limit=` | 只搜当前区域的角色 / 故事 / 世界观 / 稿件 |
| GET | `/api/config` | 已保存配置列表（`api_key` 脱敏） |
| GET | `/api/config/status` | 当前激活配置是否可用 |
| GET | `/api/config/active` | 读取激活配置 |
| POST | `/api/config?test=true&activate=true` | 保存配置（可先测连通、可立即激活） |
| POST | `/api/config/test` | 只测连通性，不落盘 |
| POST | `/api/config/activate/{filename}?test=true` | 测试后激活历史配置 |
| DELETE | `/api/config/{filename}` | 删除配置 |
| GET | `/api/config/ollama/models` | 列出本地 Ollama 模型 |
| GET | `/api/characters` | 角色名列表 |
| POST | `/api/characters` | 新建角色（重复 409） |
| GET | `/api/characters/{name}` | 读取角色卡 |
| PUT | `/api/characters/{name}` | 整卡覆盖 |
| DELETE | `/api/characters/{name}` | 删除角色（内置角色返回 409） |
| POST | `/api/chat/sessions` | 新建会话 `{character, mode: visit/invite}` |
| GET | `/api/chat/sessions` | 会话摘要列表 |
| GET | `/api/chat/sessions/{id}` | 完整会话（含 system 提示词） |
| POST | `/api/chat/sessions/{id}/messages` | 发送一轮，返回角色回复 |
| DELETE | `/api/chat/sessions/{id}` | 删除会话 |
| POST | `/api/chat/completions` | 无状态补全，直接透传 messages |
| GET | `/api/stories` | 书架：故事书摘要列表 |
| POST | `/api/stories?test=true` | 导入事件文本，提炼核心逻辑成书 |
| GET | `/api/stories/{name}` | 读整本书（原文 / 核心逻辑 / 规则 / 阶段 / 登场人物） |
| PUT | `/api/stories/{name}` | 整本覆盖；书名改变时文件随之搬移 |
| DELETE | `/api/stories/{name}` | 删除故事书 |
| POST | `/api/story/sessions` | 打开故事书 `{story, character}`，返回旁白开场 |
| GET | `/api/story/sessions` | 进行中的故事会话 |
| GET | `/api/story/sessions/{id}` | 完整故事会话 |
| POST | `/api/story/sessions/{id}/messages` | 主角给出一轮语言 / 动作，返回旁白与角色台词 |
| DELETE | `/api/story/sessions/{id}` | 合上故事书 |
| GET | `/api/worldviews` | 世界观书架：摘要列表 |
| POST | `/api/worldviews` | 新建世界观（名字可留空，自动取设定开头） |
| GET | `/api/worldviews/{name}` | 读一个世界观的完整设定 |
| PUT | `/api/worldviews/{name}` | 整份覆盖；改名时文件随之搬移 |
| DELETE | `/api/worldviews/{name}` | 删除世界观 |
| POST | `/api/director/sessions?test=true` | 开幕 `{worldview, cast[1-3], participant}`，返回开场旁白与台词 |
| GET | `/api/director/sessions` | 进行中的导演会话 |
| GET | `/api/director/sessions/{id}` | 完整导演会话（含 system 提示词与全部轮次） |
| POST | `/api/director/sessions/{id}/player` | 玩家操作：导演指令 / 参演时的主角台词 |
| POST | `/api/director/sessions/{id}/action` | action：指定一个主人公自行行动一次 |
| POST | `/api/director/sessions/{id}/free-step` | free：全体主人公自行演一轮（前端循环调用） |
| POST | `/api/director/sessions/{id}/cut` | cut：跳出自由演绎，收回操作权 |
| DELETE | `/api/director/sessions/{id}` | 落幕（结束演出） |
| GET | `/api/community/news` | 当前版面条与话题偏好、四档劲爆等级 |
| POST | `/api/community/news/refresh?test=true` | 刷新三条 `{intensity: normal/hot/weird/mad}` |
| GET | `/api/community/news/{news_id}` | 点开一条，首次生成约千字记者稿 |
| POST | `/api/community/news/{news_id}/feedback` | 点赞 / 不喜欢 `{reaction: like/dislike}`，返回话题频率 |
| GET | `/api/community/manuscripts` | 写稿首页：草稿列表、已存稿件、字数档、劲爆档、参考来源（故事书 / 世界观） |
| GET | `/api/community/manuscripts/saved` | 已保存稿件摘要列表 |
| GET | `/api/community/manuscripts/saved/{name}` | 读一篇已存稿件（中文名需 URL 编码） |
| DELETE | `/api/community/manuscripts/saved/{name}` | 删除已存稿件 |
| POST | `/api/community/manuscripts/start?test=true` | 开新稿 `{characters[1-3], intensity, length, reference_kind, reference_name/text}`，先出标题与大纲 |
| GET | `/api/community/manuscripts/{draft_id}` | 当前草稿（含进度、正文、是否在重写） |
| POST | `/api/community/manuscripts/{draft_id}/next` | 写下一段 / 重写下一段（一次一段，前端循环调用） |
| POST | `/api/community/manuscripts/{draft_id}/rewrite` | 打回 `{requirement, body?}`，按新需求重写 |
| PUT | `/api/community/manuscripts/{draft_id}/body` | 手动修改正文 `{body}` |
| POST | `/api/community/manuscripts/{draft_id}/save` | 保存 `{name, body?}`，返回稿件与草稿 |
| DELETE | `/api/community/manuscripts/{draft_id}` | 丢弃草稿（等于"不保存"） |
| GET | `/ui/` | 内置验证面板（静态页，随后端托管） |
| GET | `/` | 服务信息（含 `docs` / `ui` 地址） |

约定：

- 错误统一返回 `{"detail": "..."}`，状态码 400/404/409/422/502 各自对应业务语义。
- 角色、故事、世界观接口对外用英文字段，磁盘文件用中文字段，两种写法都接受（`populate_by_name`）。
- 会话（公寓 / 故事书 / 导演）保存在进程内存中，重启即清空；故事书与世界观本体落盘，重启不丢。
- 区域隔离是硬的：五个玩法只读写 `Settings.root`（当前区域目录）；切区域会重建 `root`、
  清空客户端缓存，并清掉五个玩法在内存里的会话 / 草稿 / 版面。导入区域不继承认证状态。
- 导出永远不带 `config/`：模型配置里有 API Key，分享区域不能顺带把密钥送出去；导入时也会丢掉
  旧包里的 `config/*.json`，避免用上别人的密钥（既漏隐私又烧别人的钱）。
- 删除区域 = 移进 `data/regions/.trash/<时间>__<名字>/`，不是 rmtree；恢复时认证状态重置。
- `regions.json` 原子写并留一份 `regions.json.bak`；清单坏了会先回退到 bak，bak 也坏了就按
  磁盘上的目录重建清单（坏文件改名成 `regions.json.bad-<时间>` 留档），不会因为一个坏 JSON
  让所有区域消失。
- 内容门禁默认开启：所有提示词组装都过 `guardian.guard_suffix()`，未认证区域追加内容边界，
  已认证区域返回空串。公寓 / 故事书 / 导演 / 社区 / 写稿十几条提示词都吃这一层。
- 客户端缓存只有一份，五个玩法共用：`gguf` 后端不会每个玩法各加载一遍权重；换激活配置时一次 reset 全部生效。
- 发给模型的历史按字符预算裁剪（默认 4000 字，`MYZONE_HISTORY_CHARS` 可调）：system 全留、最新的必定保留、
  截断处插一句提示；**内存里仍保留全量会话**，面板照样能翻完整记录。
- 故事书提炼做了容错：模型不守 JSON 时，会按"书名：/核心逻辑：/规则：/阶段：/叙事基调："分节解析；
  两者都解析不出来才把原文兜底为核心逻辑，保证"导入一次就能成书"。
- 主角输入在发给模型时会加上"主角："前缀，避免模型把主角的动作写到角色头上。
  导演模式的玩家输入同理：不参演补"导演："，参演补"主角："，自带前缀则原样发送。
- 导演模式的 cast 上限 3 个、按首次出现顺序去重；世界观名字会把 `\/:*?"<>|` 与换行换成下划线并截到 64 字。
- 社区版面（三条新闻与正文）只在进程内存里，刷新一次换一批；话题偏好 `data/community/taste.json` 落盘不丢。
- 社区刷新时模型给的角色不在角色库就直接丢弃，用角色库轮换补 1-2 个；只给一两条时补占位新闻，
  保证版面永远是三个新闻栏。
- 写稿草稿只在进程内存里，**不保存就等于删了**；落盘走 `data/manuscripts/<标题>.json`，中文键与接口英文字段互相兼容。
- 写稿字数由"分段计划 + 提示词 + 压字兜底"三层配合：计划决定每段写多少，提示词要求 ±10%，
  真写超了再多花一次调用压回目标（压字结果明显短于原文且落在目标 55% 以上才采用，否则留原样）。
- 写稿参考来源与角色都做校验：1-3 个角色、角色必须在角色库里（否则 404）、选了来源却没指定名字或粘贴为空（400）、
  字数不在 500/1000/2000/5000 里（422）、保存标题重名（409）。
- 写稿逐段生成时会把「上一段的结尾」带进提示，模型容易连提示一起抄回来；服务层会剥掉这类标签行、
  把回显的参考原文丢掉，并对跨段重复的句子按相似度去重，避免打回后正文翻倍。
- 写稿的模型调用在服务锁之外：写一篇 5000 字的那几分钟里，其它稿件的列表 / 读取 / 保存照常可用；
  同一篇重复点【下一段】会被挡回（400「这一段还在写」），不会写出重复段落。
- 为方便用 `file://` 直接打开面板，后端放开了 CORS（`allow_origins=["*"]`）；这仅适用于本机调试，对外部署时要收紧。

## 测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

- `tests/test_core.py`：服务层（配置校验、角色库、会话、提示词）
- `tests/test_api.py`：HTTP 接口（TestClient，假模型）、`/ui/` 托管、CORS 预检、故事书全链路
- `tests/test_cli.py`：CLI 菜单口径、角色录入、多元宇宙书架
- `tests/test_stories.py`：故事书提炼解析（JSON / 分节文本 / 兜底）、仓库 CRUD 与改名、开书会话、旁白续写
- `tests/test_director.py`：世界观仓库（CRUD / 改名 / 中文键落盘 / 坏 JSON）、导演会话
  （开幕 / player 前缀规则 / action 兜底补前缀 / free 轮次 / cut / 参演与否）、导演 API 全链路与错误码
- `tests/test_community.py`：话题偏好读写与频率映射、新闻解析（JSON / 分节文本 / 围栏 / 加粗）、
  三条版面与 cast 兜底、千字详情缓存、点赞踩调频率、空角色库报错、社区 API 全链路与错误码
- `tests/test_manuscript.py`：分段计划（500/1000/2000/5000 → 段数与每段字数）、大纲解析（JSON / 分节 / 兜底）、
  角色与参考来源校验、逐段写与进度、写超自动压字（短段不压）、打回切块与整段重写、提示回显与跨段重复清理、
  手改、保存 / 重名 409 / 改名搬移、已存稿件读写删、写稿 API 全链路与错误码
- `tests/test_regions.py`：区域新建 / 切换 / 删除 / 导出 / 导入（路径穿越与坏包拒绝）、
  区域间数据与会话隔离、老布局自动迁移、搜索只在当前区域、认证（口令错误无提示、冷却、按区域记录、
  导入重置）、受限与已认证时提示词的差异；导出不含配置与密钥、旧包带密钥导入被剔除、
  删除进回收站与恢复（恢复重置认证）、彻底删除、清单坏掉时从 bak / 目录自愈、Windows 保留名处理、
  删除/彻底删除遇到目录被占用时报 409 且不动数据、目录不可读时标记 readable=false
- `tests/test_context.py`：历史裁剪（预算 / system 保留 / 最新一条不被裁 / dict 与对象两种入参）、五个玩法共用一个客户端缓存、MYZONE_HOME 不影响模板、写稿并发（写的时候别的操作不卡、同一篇不许连点）

共 **281 个用例**，全部离线执行（模型调用一律走假客户端）。

## 已验证

- 真实 Ollama（`dolphin3:latest`）经 `/api/chat/sessions/{id}/messages` 完成多轮对话。
- 真实 Ollama 跑通故事书全链路：导入冬泳文本 → 提炼出"核心逻辑 / 2 条规则 / 5 个阶段 / 基调" →
  选吉泽斯开书 → 主角输入"我把外套一脱，先伸一只脚试了试水温" → 模型续写旁白与吉泽斯台词。
- 真实 Ollama 跑通导演全链路：建「卡通世界」→ 选吉泽斯 + 阿岚 → 不参演开幕 →
  玩家操作（自动补「导演：」）→ action（自动补角色名前缀）→ free 两轮（mode=free、轮次 1→2）→
  cut（回 idle、轮次保留）→ 参演会话（无前缀补「主角：」，带「导演：」前缀的原样发送）；
  非主人公 action 400、缺世界观 404、空 cast 422 均按预期。
- 导演提示词修正过一次：v1 模板把「角色名：」当字面格式，弱模型会原样吐出"角色名：吉泽斯："；
  改成「名字：」并显式禁止写"角色名"三个字后，实测输出只剩「旁白：/各角色原名：」。
- Ollama 调用已传 `options.num_ctx`（默认 4096）与 `keep_alive`，避免默认 65536 上下文撑爆显存后换页
  （此前实测 0.5 tok/s，限制上下文后 59 tok/s）。
- `/ui/` 在真实浏览器（Edge headless）渲染通过：健康状态、书架、角色列表均正常拉取，
  故事书与导演板块可见；导演板块实点过"建世界观 → 选世界观 → 勾两个主人公 → 开幕 → 玩家操作"，
  action / free / cut 走的是同一批接口，在真实服务上逐一验证。
- 真实 Ollama 跑通社区全链路（`dolphin3:latest`）：平常档刷出「吉泽斯开启房地产新篇章 / 小帅新专辑曝光 /
  小美直播综艺赛」三条，点开首条生成 1011 字记者稿；给「商业合作」点不喜欢、「日常轶事」点点赞后，
  猎奇档再刷，商业合作话题消失、日常轶事仍在，`/api/health` 的 `news_count=3`、`topic_count=2` 同步变化。
- 默认模型 `aion-rescue-chat:latest` 也能出三条（劲爆档 85 秒），导语偏长但结构完整、cast 全部落在角色库内。
- 用户在真实浏览器（内置浏览器）打开 `/ui/` 已见社区板块：劲爆调节器停在当前版面档位、
  三条新闻卡片与话题偏好行正常渲染，请求日志里 `/api/community/news` 200。
- CLI 社区菜单实跑：刷新（选平常）→ 出三条 → 点赞第 1 条 → 话题偏好显示「个人作品 略多（赞 1 / 踩 0，评分 1）」→ 返回。
- 真实模型（`aion-rescue-chat`）跑通写稿：1000 字、猎奇档、粘贴参考 → 开稿出标题与 2 段大纲 →
  第 1 段 16 秒 / 756 字、第 2 段 13 秒 / 1308 字 → 打回「记账的猫其实早就认识吉泽斯」逐段重写（3 段）→
  手改 +30 字 → 保存《夜间便利店2》→ 读回 1727 字且末句是手改那句，`/api/health` 的 `draft_count` /
  `manuscript_count` 同步。
- 真实模型定点验字数：500 字档单段实得 462 字（-8%）、2000 字档三段实得 583 / 765 / 539（合计 1891，-5%），
  压字兜底生效、正文无提示回显。
- 写稿真机跑测暴露并修掉的问题：模型把提示里的「上一段的结尾：…」整段抄进正文（改成整行剥标签 +
  参考回显过滤 + 跨段相似句去重）、打回进度显示「3/2 段」（`total` 改取原文段数，重写后按真实段长重算）、
  逐段重写时每段都写一遍结局（重写提示词显式标注「不是最后一段」/「这是最后一段」）、
  单独一行的 `---` 分隔线。
- CLI 与 API 使用同一份服务实现，不会出现"菜单显示可玩、点进去说没配置"。

## 换代码后要重启

`uvicorn` 不带 `--reload` 时不会自己捡新代码。`start.bat` 现在会在 8000 被占用时**明确提示**
"端口 8000 被占用，本次用 80xx"，不会悄悄连到旧实例上——所以看到这行提示，多半是上次的窗口
还没关，先在任务管理器或那个窗口里停掉它，再重新运行。

改了 `src/` 里的代码一定要重跑 `start.bat`，否则会出现"接口文档里没有新路由、`/api/health`
缺新字段"的假象。

## 协议

MIT。见 [LICENSE](LICENSE)。
