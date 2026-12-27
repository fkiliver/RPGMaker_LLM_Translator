# RPGMaker LLM Translator

翻译 RPG Maker 游戏中的日文对白，支持导入与校对 MTool 文本、在本机批量翻译，以及为 Translator++ 提供本地服务。

**[下载 v0.7.0 工作台 · Windows x64](https://github.com/fkiliver/RPGMaker_LLM_Translator/releases/download/v0.7.0/RPGMaker-Workbench-v0.7.0-win-x64.exe)** · [版本说明与校验文件](https://github.com/fkiliver/RPGMaker_LLM_Translator/releases/tag/v0.7.0) · [图文教程](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki) · [常见问题](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki/常见问题)

> **开发预览 v0.8.0-preview.2**　打开 [工程库](docs/projects.md) 扫描游戏，按进度、待复核项和备注管理每款游戏。可续译上次的文本来源，单独设置词表和剧情上文。提取 MV / MZ 对白、导入 MTool 和导出补丁见 [游戏接入指南](docs/game-setup.md)。上方下载链接仍对应已发布的 v0.7.0。

![RPG Maker 工程库、翻译进度和工程备注](docs/projects.png)

**v0.7.0**　[从对白整理专名](#从对白整理专名)时可以核对同一角色的不同译名。MTool 同时导出整段和单行时，可先译整段，再[逐行复用](#复用整段中的单行)。

想先离线试用？点 **游戏翻译 → 打开示例 → 复用分行**，或用[校对样例](docs/examples/review.json)练习[检查译文](#检查译文)。这两步都不需要模型。

快速导航　[复用旧译](#游戏更新后复用旧译)、[专名锁定与可选上文](#试用专名与上文)、[保存进度与单句校对](#保存进度与导出)。反引号中的对白可以翻译，嵌套调用会按原样还原。

Windows 用户双击工作台 EXE 即可打开浏览器，无需安装 Python。点 **打开示例** 就能预览、编辑和导出。实际翻译需要另备模型服务。v0.7.0 使用 MTool 或 Translator++ 提取和加载文本。运行预览版源码可按[启动步骤](#手动启动)操作。

![工程内查看翻译进度、复用旧译与正文编辑](docs/workbench.png)

| 手上的文件或工具 | 推荐入口 | 结果保存位置 |
| --- | --- | --- |
| MTool 导出的 `ManualTransFile.json` | [本地工作台](#本地工作台) · [导出和加载教程](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki/MTool部署流程) | 浏览器下载新的 JSON，保留源文件 |
| 多份 JSON 或 Translator++ 导出的 CSV | [下载 main.exe](https://github.com/fkiliver/RPGMaker_LLM_Translator/releases/download/v0.7.0/main.exe) · [命令行配置](#mtool-命令行) | 先备份，再定期写回任务文件 |
| Translator++ 工程 | [插件设置](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki/Translator--部署流程) · [按路径排除和回注](Translator++/README.md) | 在 Translator++ 中校对并回注 |
| macOS、Linux 或需要直接加载 GGUF | [下载源码包](https://github.com/fkiliver/RPGMaker_LLM_Translator/releases/download/v0.7.0/RPGMaker_LLM_Translator-v0.7.0.zip) · [手动启动](#手动启动) | 工作台使用 HTTP，独立的 [Translator++ 后端](Translator++/README.md#可选的-gguf-模式) 可加载 GGUF |

两份 Windows EXE 均未做代码签名。可用发布页的 `SHA256SUMS.txt` 核对下载文件。若要在 Unity 游戏中直接翻译对白，请看 [SakuraTranslator](https://github.com/fkiliver/SakuraTranslator)。

## 本地工作台

1. 先启动支持 OpenAI Chat Completions 的模型服务。如果已有可用的服务，只需要它的完整接口地址及模型 ID。使用 [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) 时，可以把下面的文件名替换成本地 GGUF 路径。
   ```sh
   llama-server -m "Galtransl-v4-4B-2601-Q5_K_S.gguf" --alias galtransl --host 127.0.0.1 --port 8080 -c 4096
   ```
2. 运行工作台 EXE 或 `python workbench.py`，保留启动窗口。浏览器会打开 [127.0.0.1:1510](http://127.0.0.1:1510/)。使用源码包可按[手动启动](#手动启动)操作。
3. 点 **模型接口**（v0.7.0 为 **模型设置**）。以上面的命令为例，填写 `http://127.0.0.1:8080/v1/chat/completions` 和 `galtransl`，选择 GalTransl v4，点 **应用并返回**。点 **试译**，输入 `北の森に行ってみよう。`，确认收到中文译文。
4. 拖入 UTF-8 编码的 MTool JSON。需要统一人名时，可在 **术语表** 中导入与 SakuraTranslator 通用的 `glossary.json`。点 **开始翻译**。中途点 **停止翻译** 后，请等待已发出的请求结束。
5. 在 **文本预览** 中搜索和校对译文。点 **导出 JSON**，将下载的 `ManualTransFile.translated.json` 导回 MTool。建议先在游戏副本上检查人名、换行和技能描述。

**工作台不会改写导入文件。** 预览版中，从游戏目录打开的工程会在本机保存译文、词表和上文偏好。项目列表显示最近使用的文本来源。直接打开 JSON 时仍需手动保存进度。只有明确保存的默认模型会在下次启动时填入，密钥需要另行设置。

### 从对白整理专名

1. **打开示例 → 术语表 → 从当前文本提取专名**。这里会显示可见的说话人和在多条原文中出现的片假名。它们可能是道具、地名或普通词，请结合例句挑选。姓名框参数、脚本和资源路径不作为人名来源。
2. 示例中的「ミカ」有「美嘉」「米卡」两个译名。选中一个或手动填写，再点 **加入词表 → 应用设置**。仅添加勾选项，保留已有词条。扫描在浏览器内完成，无需请求模型。
3. 名字有歧义时先试普通提示。勾选 **锁定** 可以固定写法。若「句首称呼需核对」提示人名可能错位，点 **重译**。对单次出现的锁定称呼，可让模型仅在本句看到这个原名与译名提示，核对后再采用。词表中的锁定保持不变。

![从同一个人的两种译名中挑选词条](docs/term-review.png)

**合并另一份词表**　想沿用系列前作或 SakuraTranslator 的词表时，点 **合并词表** 选择 JSON。默认只勾选新词。译名、备注或锁定状态不同都会列为冲突，需逐项勾选才会替换。全半角原名只有一种对应关系时沿用当前写法，有多种对应时会跳过并列出。筛选和翻页会保留勾选。确认后点 **应用设置**，需要留档时另行 **导出词表**。原来的 **导入词表** 仍用于整表替换。

先备份自己的词表。导入[示例词表](docs/examples/story-terms.json)，再合并[补充词表](docs/examples/extra-terms.json)。默认只新增「ルナ」「薬草」，保留「ミカ → 美嘉」的锁定。展开跳过的条目可查看「ｼﾛ / シロ」这组相互冲突的写法。

![合并词表时默认只选两条新增词，保留当前译名美嘉](docs/term-merge.png)

### 复用整段中的单行

MTool 有时同时导出一整段和其中的每一行。点 **打开示例 → 复用分行**，查看「橋の向こうだよ。」在整段中的出处。要尝试先翻译整段，请导入[待译分行示例](docs/examples/line-reuse.json)。

![从第 7 条对白的第 2 行复用译文，确认后才填入单行](docs/line-reuse.png)

- **整段已有译文**　按原文逐行精确匹配。查看出处和译文，核对代词、语序与省略后再勾选。冲突、格式损坏、跨行脚本或可疑分行会排除。操作后可撤销最近一次复用。
- **整段也待译**　设置模型后点 **开始翻译其余 … 条**，这一次会暂缓重复单行，先翻译包含它们的记录和其他待译项。完成后再勾选分行。未采用的仍可点 **开始翻译** 正常处理。保存进度不会把暂缓项标成已译。

待译分行示例有一条两行对白、两条重复单行、一条独立短句和一条已有译文。正常启动的范围不变。「先译整段」只调整处理顺序和范围，同一条内的换行仍由原策略处理。请求次数也取决于批量设置和重试。参见 [LinguaGacha 对 MTool 重复分行的说明](https://github.com/neavo/LinguaGacha/wiki/MToolOptimizer)。

### 检查译文

导入[示例词表](docs/examples/story-terms.json)并点 **应用设置**，再导入[十条校对样例](docs/examples/review.json)。把参考行宽设为 12 字。第 5 条的「打八折」可按语义保留，第 8 条则要把姓名框参数改回原文，保留 `\N<係員>嗯`。

- **数字或百分比变化** 按行比较数量，忽略全半角、千分位以及代码内的数字。把「20% 优惠」译成「打八折」也会得到提示，可人工保留。
- **对白引号变化** 和 **句首称呼需核对** 可以单独筛选。模型把单行最外层的「」或『』改成双引号或只保留一端时，会尝试恢复。多层引语和手工译文留给校对者处理。
- **行宽不限** 默认关闭检查。设定每行参考字数后，选 **超出参考行宽** 查看最长行。按两个半角约一字估算，忽略动态变量与字号，不会自动拆行。实际能否放进对话框仍需结合字体和窗宽判断。
- **智能剧情** 保留姓名框标记的「うん」等短答，只带入可见正文及译文，跳过常见存读档确认框。实际空行和明确的章节标记用于分隔场景，调用参数里的换行不切场。`音声("オリオ")`、嵌套函数和反引号插值按原样保护，普通的 `装備(武器)` 仍参与翻译。

### 游戏更新后复用旧译

1. 先导入新版游戏提取的 JSON，再点 **复用旧译** 选择旧版译文。只有完全相同的原文才会匹配。已有译文、已确认同文和资源路径会保留。缺失控制符、改变空行或含思考标签的候选会被拦截。
2. 预览候选，取消不适合当前剧情的条目，再点 **应用**。再次复用或开始翻译前可以 **撤销复用**，期间手工改过的译文会保留。
3. 点 **需复核** 检查控制符、换行、资源路径、残留假名和术语。点某行的 **重译** 可以对照原译并手工输入候选。只有点 **请求重译** 才会发出单句请求，使用当前术语设置。启用上文后，重译面板会在本机预览最近 5000 行中符合条件的历史，可取消勾选无关对白。确认后点 **采用译文**。

可以离线试用仓库中的两份虚构游戏文本。先打开 [forest-v2.json](docs/examples/forest-v2.json)，再复用 [forest-v1.json](docs/examples/forest-v1.json)。会出现 4 条可复用项，漏掉 `{0}` 的蓝色钥匙译文会被拦截。点 **需复核** 能找到颜色代码丢失和残留假名各一条。

![复用旧版译文前逐条核对候选](docs/reuse.png)

![筛选出控制符变化和残留假名](docs/quality.png)

### 试用专名与上文

1. 在 **术语表** 导入 [示例词表](docs/examples/story-terms.json)。在 **模型接口** 选「智能剧情」，历史条数填 3。导入 [12 条剧情示例](docs/examples/story.json)。
2. 点第 7 条 **重译**。只会看到星野和美嘉的两句对白，菜单、图片路径和上一场景不会带入。可以取消勾选其中一句。预览在本机完成，点击 **请求重译** 才会使用模型。第 12 条已经换章，上文应为空。
3. 第 10 条故意对调了两个人名。校对时可改为 `星野「美嘉，来这边！」`。人名顺序只是复核提示，脚本和控制符损坏则会阻止采用候选。

![重译时选择需要的上文](docs/story-context.png)

模板中可见的日文可以翻译，反引号和 `${…}` 内的调用保持原样。完整的脚本调用和代码块跳过模型。解析器只识别常见格式，不能推断所有自定义语法或没有标记的场景切换。建议用游戏副本先验证几段实际对白。

**控制符保护**　遇到 `\N<店主>\V[2]` 这类带日文参数的控制符时，工作台和 MTool 会先用编号代替该条文本中的控制符，只翻译正文，再按原顺序还原。无需把姓名框和变量加入词表。参数里的姓名保留原文，缺失、重复或错序的标记会阻止写入。只有数字参数的普通控制符会沿用原有格式。

### 保存进度与导出

| 操作 | 文件 | 用法 |
| --- | --- | --- |
| 保存工程（预览版） | 本机工程库 | 在当前目录和来源下续译。可使用 [备份工程库](docs/projects.md#本机数据与备份) 保留整个工作区 |
| 保存进度 | `*.progress.json` | 翻译中或校对时均可保存。保留全部原文、译文、未完成项和同文标记。用本工作台打开继续翻译 |
| 导出 JSON | `*.translated.json` | 只含原文与译文的普通映射，用于回到 MTool 加载。格式异常时请先复核 |
| 校对报告 | `*.review.json` | 供人工复核，含对应原文、译文和问题原因。不要导回游戏 |

普通 MTool 文件里，原文与译文相同的行默认视作待译。对“魔法”这类无需修改的菜单可点 **重译 → 保留原文**，之后也能 **恢复待译**。模型成功返回相同文本时，工作台同样会记录标记。工程库和进度文件都保留这些标记。以上文件都含游戏文本，请妥善保存。

### 手动启动

Windows 用户也可以解压源码包，安装 uv 或 Python 3.12 后双击 `start.cmd`。首次启动会创建 `.venv` 并联网安装依赖。导出任务后，在启动窗口按 Ctrl+C 可以结束服务。

如需手动安装，建议使用 Python 3.12，在仓库根目录创建独立环境。Windows PowerShell 下运行

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe workbench.py
```

macOS 或 Linux 下运行

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python workbench.py
```

已有环境可直接执行 `python workbench.py`，加 `--no-browser` 可关闭自动打开浏览器。以下命令假定已激活安装依赖的 Python 环境。

### 地址、模型和词典

| 用途 | 默认地址 |
| --- | --- |
| 工作台网页 | `http://127.0.0.1:1510/` |
| Translator++ ChatGPT 插件的 Target URL | `http://127.0.0.1:1500/v1/chat/completions` |
| 工作台、MTool 和 Translator++ 后端请求的上游模型 | `http://127.0.0.1:8080/v1/chat/completions` |

**模型 ID** 应与上游的 `/v1/models` 返回值或 `--alias` 一致。点 **读取模型列表** 向配置的服务发送一次查询及已填写的密钥，不发送游戏文本或词表。服务不提供列表时可手填模型 ID。**提示词模板** 决定如何拼装词典与上文。切换模板不会替换服务已加载的模型。

工作台默认使用 Chat Completions。上游支持 [Responses](https://developers.openai.com/api/docs/guides/migrate-to-responses) 时，可切换协议并核对 `/v1/responses`。两者均为非流式。Responses 请求设置 `store=false`，只携带本地选择的上下文，不发送温度、Top P 和频率惩罚。输出上限包含推理用量。未完成、工具调用、拒绝和含思考标签的响应会被拦截。远程服务实际如何处理数据请核对其说明。

在 **模型接口** 展开 **与 SakuraTranslator 共用模型预设**，可导入或导出 `model-profile.json`。有自定义采样值时导出 v2 格式。要和 [SakuraTranslator v0.6.0](https://github.com/fkiliver/SakuraTranslator/releases/tag/v0.6.0) 共用，请将温度和 Top P 都留空以导出 v1。导入时确认服务地址，按需重新填入密钥，点 **应用并返回**。自定义网关路径或带查询参数的地址需手填。

| 模型 | MTool 的 `model_type` / `model_version` | Translator++ 的 `LLM_PROMPT` |
| --- | --- | --- |
| [GalTransl 4B v4](https://huggingface.co/SakuraLLM/GalTransl-v4-4B-2601)、[7B v3.7](https://huggingface.co/SakuraLLM/Sakura-GalTransl-7B-v3.7)、[14B v3.8](https://huggingface.co/SakuraLLM/Sakura-GalTransl-14B-v3.8) | `galtransl` / `4`、`3.7` 或 `3.8`，共用 v3 提示格式 | `galtransl` |
| [Sakura v1.0](https://github.com/SakuraLLM/SakuraLLM) | `sakura` / `1.0` | `sakura` |
| [Sakura v2.0beta1](https://huggingface.co/SakuraLLM/Sakura-14B-Qwen3-v2.0beta1-GGUF) | `sakura` / `2.0beta1`，省略 system 消息，上文按原文和译文配对 | `sakura2` |

词典可写成 `{"柑奈":["柑奈","女主角"],"学園":"学院"}`。`Partial` 按本次原文匹配词条，`Full` 发送全部普通词条。用 **术语表 → 锁定译名 → 写入词表** 或 `{"星乃":["星野","角色","lock"]}` 固定译名。匹配时优先长词，区分精确写法与全半角别名，跳过脚本与标签属性。选用远程服务时，原文、词典、启用的上文和所填密钥会发往该服务。请确认地址可信。工作台使用页面填写的配置，命令行使用下方的配置文件或环境变量。

## MTool 命令行

1. 将 `main.exe`、`ManualTransFile.json` 的副本和下方的 `config.json` 放在同一个任务目录。按实际的模型服务修改 `endpoint` 和 `model`。
2. 在该目录打开 PowerShell，运行 `.\main.exe`。程序按**当前工作目录**查找配置和相对路径。使用源码时，也可以把两个 JSON 放到 `Mtool` 目录，安装 [Mtool/requirements.txt](Mtool/requirements.txt) 后，在该目录运行 `python main.py`。

```json
{
  "task_list": ["ManualTransFile.json"],
  "endpoint": ["http://127.0.0.1:8080/v1/chat/completions"],
  "api_protocol": "chat_completions",
  "model": "galtransl",
  "model_type": "galtransl",
  "model_version": "4",
  "use_dict": true,
  "dict": {"星乃": ["星野", "药师", "lock"], "森の入口": ["森林入口", "地名"]},
  "dict_mode": "Partial",
  "max_workers": 1,
  "batch_size": 1,
  "context_size": 0,
  "context_mode": "smart",
  "context_chars": 1024,
  "max_tokens": 512,
  "timeout": 120,
  "retries": 2,
  "save_frequency": 100
}
```

**命令行会写回任务文件。** 首次改写前生成 `ManualTransFile.json.mtool.bak`，已有备份不会被覆盖。翻译过程中请勿使用其他工具编辑同一文件。找不到 `config.json` 时会在当前工作目录生成默认配置并立即尝试运行默认任务。

- `task_list` 可列出多份文件。JSON 为原文到译文的对象，例 `{"こんにちは":"","朝だ":"天亮了","はい":null}`。CSV 需要 `Original Text` 和 `Machine translation` 两列。已有非空且不同于原文的译文会保留。
- `max_workers` 控制并发。多个 `endpoint` 按批次轮流使用。`batch_size` 控制单次合并的相邻单行条数，两项均为 1 至 64。行数或控制符不匹配时，批次会拆开逐条重试。多行条目保留原换行符，一行失败就保留整个条目。
- `context_size` 为之前可参考的行数，0 关闭。建议先用 3 句。`context_mode=smart` 会过滤短菜单，按章节标记划分场景，同一场景内按批次顺序翻译。旧配置默认 `all`，并发时各分段独立保留历史。`context_chars` 限制原译合计字符数，默认 1024。 预览版的 `story` 会按同场景的说话人和词条查找较早的相关台词，仍受行数和字符预算约束。
- 游戏文本中的反引号、嵌套变量、函数参数及常见装饰符会原样恢复。纯脚本无需模型，模板里的可见日文仍可翻译。控制符顺序或数量异常时保留原条目。
- `max_tokens` 限制单次输出，`timeout` 单位为秒，`retries` 控制额外重试次数。
- `save_frequency` 决定累计更新多少条后保存，收尾时也会保存。部分条目失败时退出码为 1，检查报错并重新执行即可。正常译文与原文相同时，同目录的 `.mtool-progress.json` 可避免重复请求，仅在对应文件内容匹配时生效。
- `api_protocol` 选择 `chat_completions`（默认）或 `responses`，请同时填写对应接口的完整地址。可用 `LLM_PROTOCOL`、`LLM_ENDPOINT`、`LLM_MODEL`、`LLM_PROMPT`、`LLM_TIMEOUT`、`LLM_WORKERS`、`LLM_HISTORY`、`LLM_HISTORY_MODE`、`LLM_HISTORY_CHARS`、`LLM_TEMPERATURE`、`LLM_TOP_P` 覆盖命令行配置。需认证时通过环境变量 `LLM_API_KEY` 提供密钥。配置文件中的 `api_key` 会被忽略。
- Chat Completions 可设置 `temperature`（0 到 2）和 `top_p`（0 到 1）。省略或设为 `null` 时沿用模板默认值。

### 从旧版迁移

从 v0.6.1 或更早版本升级时，先导出译文和词表，关闭旧服务，再启动新版。备份旧词表后，可移除仅为原样保留控制符而添加的临时词条。普通 MTool JSON 可以继续使用。已有的错误译文请在工作台单独重译或手工校对。

工作台的 `*.progress.json` 用于恢复校对进度，回注游戏时使用 `*.translated.json`。历史条数默认是 0，需要连贯对白时可先试 3 句智能剧情。

`main.py` 与 `main_dev.py` 共用同一套翻译及恢复逻辑，后者额外在 `english_translations.log` 记录未出现汉字的翻译。旧的 `Sgaltransl` 拼写仍可读，MTool 保留 GalTransl 2.6 和 Sakura 0.8 / 0.9 / 0.10 的模板选择。旧配置请补填实际的 `model`。旧的 `last_processed` 游标不再决定跳过哪些条目，未保存的行会再次处理。

升级 **Translator++** 时，请停用旧代理，在工作台切换到 **Translator++**，点 **启动服务**，再点 **复制地址**。插件的 Target URL 应为 `http://127.0.0.1:1500/v1/chat/completions`。清空 System Message Template，Body Message Template 只填 `${SOURCE_TEXT}`。更改模型或术语后要重启该服务。旧版直接加载 GGUF 的用法见 [Translator++ 独立运行指南](Translator++/README.md)。

## 打包 Windows 程序

在 Windows x64 的干净 Python 3.12 环境中，从仓库根目录执行以下 PowerShell 命令。脚本将工作台和 MTool 命令行分别打包，保留已存在的同名文件。指定其他目录可使用 `-Output .\dist-local`。本地 GGUF 模式仍需单独安装依赖并从源码启动。

```powershell
python -m pip install -r requirements.txt pyinstaller
.\scripts\build-windows.ps1
```

## 验证与参考

在仓库根目录运行 `python -m pip install -r tests/requirements.txt`，再运行 `python -X utf8 -m unittest discover -s tests -v`。用 `node --test tests/review.test.js tests/quality.test.js tests/model-profile.test.js` 检查复用、校对、专名提取和连接预设。测试使用模拟模型及本机回环服务，覆盖接口、控制符、保存恢复、停止任务与 Translator++ 子进程。真实模型的译文质量和具体游戏的显示效果仍需实机检查。

多行处理的背景见 [换行与上下文讨论](https://github.com/fkiliver/RPGMaker_LLM_Translator/issues/26)。游戏更新后复用旧译的流程可参考 [LinguaGacha FAQ](https://github.com/neavo/LinguaGacha/wiki/FAQ)。多种上游协议的社区实践见 [GalTransl 8.6.2](https://github.com/GalTransl/GalTransl/releases/tag/8.6.2)。
