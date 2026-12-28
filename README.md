# Sakura Studio

翻译 **RPG Maker** 游戏中的日文对白。Sakura Studio 可以从 MV / MZ 标准 JSON 提取文本、复用 MTool 旧译、分析角色和剧情，校对后导出补丁。也可直接打开 MTool JSON，或为 Translator++ 提供本地翻译服务。

**[下载 Sakura Studio v0.10.2 · Windows x64 完整包](https://github.com/fkiliver/RPGMaker_LLM_Translator/releases/download/v0.10.2/SakuraStudio-v0.10.2-win-x64.zip)**　·　[单文件 EXE](https://github.com/fkiliver/RPGMaker_LLM_Translator/releases/download/v0.10.2/SakuraStudio-v0.10.2-win-x64.exe)　·　[Release 与校验值](https://github.com/fkiliver/RPGMaker_LLM_Translator/releases/tag/v0.10.2)　·　[Wiki 教程](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki)

两个仓库提供同一款桌面程序，下载一份即可。将完整包解压到新目录，双击 **Sakura Studio.exe**。保留同级的 `packages` 文件夹可离线安装 Unity 依赖。模型服务需另备。升级前请备份原工程、词表和译文。

升级时请将旧快捷方式指向新目录中的 **Sakura Studio.exe**。工程库和默认模型预设仍从原位置读取。

## 使用智能助手

在 **模型接口** 设置翻译服务。若翻译模型只负责日中翻译，在 **智能助手 → 分析模型** 中选择独立的通用模型，确认它支持指令和 JSON 输出。无需模型的校对与检索可选择 **本地规则**。

1. 在工程库打开 MV / MZ 或 MTool 来源，或按 **Ctrl+O** 打开 JSON。在校对页选中需要分析的文本，按 **Ctrl+7**。
2. 选择 **当前选中**、**当前场景** 或 **跨场景抽样**。在任务目标中注明术语类别和校对要求，选择工具或使用 **模型规划**。
3. 检查 **预览输入**，开始分析。对照 **审核建议** 中的原文出处，确认专名、人物关系和控制符，点 **写入所选**。
4. 回到 **翻译校对 → 查看上文**，核对命中的术语和剧情记忆。批量翻译会处理整个工程的待译行。单独打开文件时请另存进度。

![智能助手的工程和文件入口](docs/assistant-home.png)

[智能助手文档](docs/assistant.md) · [模型设置与复查](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki/智能助手) · [工程备份](docs/projects.md) · [离线评测与局限](docs/assistant-eval.md)

**发送范围**　模型规划只用目标和工程统计。分析、复查或问答会用到所选范围内的相关文本、命中的词条和剧情资料。只向可信服务提交有权处理的材料。任务记录保存在本机，可从 **任务历史** 删除。

## RPG Maker 与 MTool 操作

1. **建立工程**。从 **工程库** 拖入游戏 EXE、根目录，或点 **扫描游戏库** 加入多款游戏。双击一款游戏继续。若发现多个文本来源，可在校对页右上角切换，各自保存进度。
2. **设置模型**。到 **模型接口** 填服务地址，点 **获取列表** 或填写实际模型 ID。使用 Sakura 14B 时可选 **更多 → 填入 Sakura 14B 参数**。用 **测试翻译** 核对问候语的译文，再点 **保存为默认**。临时 API 密钥不随预设保存。
3. **统一译名和上文**。在 **术语表** 填写原文与译名，按需勾选 **锁定译名**，点 **保存术语**。到 **翻译策略** 选择 **长剧情推荐值**，用单并发、每次一句开始。回到 **翻译校对**，点 **查看上文** 或 **单句翻译** 核对结果。
4. **批量和复核**。**翻译剩余** 处理所有待译条目，筛选只改变当前列表。按 **F8** 跳到下一处问题，编辑后按 **Ctrl+Enter** 确认并前进。点底部 **停止** 后，请等正在处理的请求结束再退出。
5. **选择输出**。游戏目录工程会自动保存。单独打开 JSON 时请另存进度。游戏更新后先重新提取，再点 **… → 从上一版工程复用** 逐条核对。

| 当前来源 | 在 **导出** 中选什么 | 如何使用 |
| --- | --- | --- |
| MV / MZ 原生数据 | 游戏补丁 ZIP | 先退出游戏并备份。按 ZIP 里的 `data` 或 `www/data` 相对路径，在同版本的游戏副本验证 |
| MTool | 译文 JSON | 把 `*.translated.json` 交给 MTool 加载，保留原文件 |
| 需要下次再校对 | 另存进度 JSON | 用工作台重新打开 `*.progress.json`。导出原生补丁时需重新关联游戏原始数据 |
| Unity | 校对补丁 TXT | 只导出改动的缓存行，按 [Unity 校对教程](https://github.com/fkiliver/SakuraTranslator/wiki/校对与诊断)验证 |

### 更多工作流

- [从扫描游戏库到备份与恢复](docs/projects.md) · [MV / MZ 识别范围和补丁回退](docs/game-setup.md) · [窗口与快捷键](docs/studio.md#快捷键)
- [MTool 提取与回注](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki/MTool部署流程) · [剧情翻译、专名与校对](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki/剧情翻译与校对) · [常见问题](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki/常见问题)
- [Translator++ 部署](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki/Translator--部署流程) · [独立服务配置](Translator++/README.md) · [Unity 游戏接入](https://github.com/fkiliver/SakuraTranslator/wiki/部署流程)

**Translator++ 用户**　先测试上游模型，再在左栏进入 **Translator++**，按需勾选 **使用当前工程的词表、剧情记忆和上文设置**。点 **启动服务 → 复制地址**，将其粘贴到插件的 Target URL。默认本地地址为 `http://127.0.0.1:1500/v1/chat/completions`。更改模型、词表或剧情记忆后，请停止并重新启动服务。普通桌面翻译无需启动该服务。

## 地址、模型和词典

假设模型服务运行在本机 8080 端口，可在 **模型接口** 填 `http://127.0.0.1:8080/v1`。核对服务地址后再提供密钥。**获取列表** 只查询模型，**测试翻译** 只发送固定问候语。正式翻译会发送原文、启用的上文、术语和匹配的剧情记忆。模型 ID 应与服务端列出的名称或别名一致，提示模板只决定请求格式。

![翻译模型的服务连接与推理参数](docs/studio-model.png)

工作台默认使用 Chat Completions。上游支持 [Responses](https://developers.openai.com/api/docs/guides/migrate-to-responses) 时，可切换协议并核对 `/v1/responses`。两者均为非流式。Responses 请求设置 `store=false`，只携带本地选择的上下文，不发送温度、Top P 和频率惩罚。输出上限包含推理用量。未完成、工具调用、拒绝和含思考标签的响应会被拦截。远程服务实际如何处理数据请核对其说明。

在 **模型接口 → 更多 → 填入 Sakura 14B 参数** 中可快速设置 Chat Completions、`sakura-14b-qwen3-v2.0beta1`、温度 0.1 和 Top P 0.3。切换工程时，当前窗口沿用同一模型连接。词表和翻译策略按工程保存。

通过 **导入预设** 读取 v1 或 v2 格式的模型预设，包括旧版 `model-profile.json`。确认服务地址，按需重新填写临时密钥，测试通过后点 **保存为默认**。**更多 → 导出预设** 生成 v2 格式的 JSON，不含密钥。仅标准 `/v1` 接口可保存为预设。自定义网关路径可在当前会话中手动设置。

如果还在使用 [SakuraTranslator v0.6.0](https://github.com/fkiliver/SakuraTranslator/releases/tag/v0.6.0)，请保留原来的 v1 预设。该版配置器不能导入 Sakura Studio 导出的 v2 文件。

| 模型 | MTool 的 `model_type` / `model_version` | Translator++ 的 `LLM_PROMPT` |
| --- | --- | --- |
| [GalTransl 4B v4](https://huggingface.co/SakuraLLM/GalTransl-v4-4B-2601)、[7B v3.7](https://huggingface.co/SakuraLLM/Sakura-GalTransl-7B-v3.7)、[14B v3.8](https://huggingface.co/SakuraLLM/Sakura-GalTransl-14B-v3.8) | `galtransl` / `4`、`3.7` 或 `3.8`，共用 v3 提示格式 | `galtransl` |
| [Sakura v1.0](https://github.com/SakuraLLM/SakuraLLM) | `sakura` / `1.0` | `sakura` |
| [Sakura v2.0beta1](https://huggingface.co/SakuraLLM/Sakura-14B-Qwen3-v2.0beta1-GGUF) | `sakura` / `2.0beta1`，省略 system 消息，上文按原文和译文配对 | `sakura2` |

词典以原文为键，值为译名或含译名和备注的数组。`Partial` 按本次原文匹配词条，`Full` 发送全部普通词条。用 **术语表 → 锁定译名 → 保存术语** 固定译名。手工维护 JSON 时，将条目值设为 `["译名","备注","lock"]`。匹配时优先长词，区分精确写法与全半角别名，跳过脚本与标签属性。选用远程服务时，原文、词典、启用的上文和所填密钥会发往该服务。请确认地址可信。工作台使用页面填写的配置，命令行使用下方的配置文件或环境变量。

## 手动启动

需要从源码运行时，先[下载配套双仓源码](https://github.com/fkiliver/RPGMaker_LLM_Translator/releases/download/v0.10.2/SakuraStudio-v0.10.2-source.zip)并解压。保留 `RPGMaker_LLM_Translator` 和 `SakuraTranslator` 两个相邻目录，双击其中任一 `start.cmd`。首次运行需要 Python 3.12 或 uv。若只取得 GitHub 自动生成的单仓源码包，另取 [SakuraTranslator v0.10.2](https://github.com/fkiliver/SakuraTranslator/tree/v0.10.2) 并按上述名称并排放置。

[桌面构建与测试](docs/studio.md#从源码运行与构建)包含插件构建、运行依赖、离线包校验和 `--verify-bridge` 自检。维护旧版网页工作台可单独运行 `start-web.cmd`。

## MTool 命令行

[下载 main.exe](https://github.com/fkiliver/RPGMaker_LLM_Translator/releases/download/v0.10.2/main.exe)。需要批处理时可单独使用。运行 `.\main.exe --help` 可查看帮助，不会开始翻译。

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
  "dict": {},
  "dict_mode": "Partial",
  "story_notes": {},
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
- `context_size` 为之前可参考的行数，0 关闭。建议先用 3 句。`context_mode=smart` 会过滤短菜单，按章节标记划分场景，同一场景内按批次顺序翻译。旧配置默认 `all`，并发时各分段独立保留历史。`context_chars` 限制原译合计字符数，默认 1024。`story` 会按同场景的说话人和词条查找较早的相关台词，仍受行数和字符预算约束。
- 游戏文本中的反引号、嵌套变量、函数参数及常见装饰符会原样恢复。纯脚本无需模型，模板里的可见日文仍可翻译。控制符顺序或数量异常时保留原条目。
- `max_tokens` 限制单次输出，`timeout` 单位为秒，`retries` 控制额外重试次数。
- `save_frequency` 决定累计更新多少条后保存，收尾时也会保存。部分条目失败时退出码为 1，检查报错并重新执行即可。正常译文与原文相同时，同目录的 `.mtool-progress.json` 可避免重复请求，仅在对应文件内容匹配时生效。
- `api_protocol` 选择 `chat_completions`（默认）或 `responses`，请同时填写对应接口的完整地址。可用 `LLM_PROTOCOL`、`LLM_ENDPOINT`、`LLM_MODEL`、`LLM_PROMPT`、`LLM_TIMEOUT`、`LLM_WORKERS`、`LLM_HISTORY`、`LLM_HISTORY_MODE`、`LLM_HISTORY_CHARS`、`LLM_TEMPERATURE`、`LLM_TOP_P` 覆盖命令行配置。需认证时通过环境变量 `LLM_API_KEY` 提供密钥。配置文件中的 `api_key` 会被忽略。
- Chat Completions 可设置 `temperature`（0 到 2）和 `top_p`（0 到 1）。省略或设为 `null` 时沿用模板默认值。

### 从旧版迁移

先停止旧服务，导出译文、词表并[备份工程库](docs/projects.md#本机数据与备份)。新工作台继续读取本机工程和默认模型预设。原有 MTool JSON 可直接打开，错误的旧译请单句重译或手工修改。游戏数据、工程数据库及私有密钥请勿公开分享。

`main.py` 与 `main_dev.py` 共用同一套翻译及恢复逻辑，后者额外在 `english_translations.log` 记录未出现汉字的翻译。旧的 `Sgaltransl` 拼写仍可读，MTool 保留 GalTransl 2.6 和 Sakura 0.8 / 0.9 / 0.10 的模板选择。旧配置请补填实际的 `model`。旧的 `last_processed` 游标不再决定跳过哪些条目，未保存的行会再次处理。

升级 **Translator++** 时，请停用旧代理，在工作台切换到 **Translator++**，点 **启动服务**，再点 **复制地址**。插件的 Target URL 应为 `http://127.0.0.1:1500/v1/chat/completions`。清空 System Message Template，Body Message Template 只填 `${SOURCE_TEXT}`。更改模型或术语后要重启该服务。旧版直接加载 GGUF 的用法见 [Translator++ 独立运行指南](Translator++/README.md)。

## 验证与参考

在仓库根目录运行 `python -m pip install -r tests/requirements.txt`，再运行 `python -X utf8 -m unittest discover -s tests -v`。用 `node --test tests/review.test.js tests/quality.test.js tests/model-profile.test.js tests/projects.test.js tests/rules.test.js` 检查复用、校对、专名提取和连接预设。测试使用模拟模型及本机回环服务，覆盖接口、控制符、保存恢复、停止任务与 Translator++ 子进程。真实模型的译文质量和具体游戏的显示效果仍需实机检查。

多行处理的背景见 [换行与上下文讨论](https://github.com/fkiliver/RPGMaker_LLM_Translator/issues/26)。游戏更新后复用旧译的流程可参考 [LinguaGacha FAQ](https://github.com/neavo/LinguaGacha/wiki/FAQ)。多种上游协议的社区实践见 [GalTransl 8.6.2](https://github.com/GalTransl/GalTransl/releases/tag/8.6.2)。
