# Translator++ 工作流

在 Translator++ 提取文本和回注译文，用[游戏翻译助手 v0.10.0](https://github.com/fkiliver/RPGMaker_LLM_Translator/releases/download/v0.10.0/SakuraStudio-v0.10.0-win-x64.zip)处理上文、术语和控制符。工作台内置连接服务，无需另开命令行。[图文教程](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki/Translator--部署流程)包含插件设置和回注步骤。

使用[智能助手](../docs/assistant.md)确认新词条或剧情记忆后，重启桥接服务，让下一次翻译读取新设置。

## 启动服务

1. 关闭旧代理，备份 Translator++ 工程。新版无需导入旧版 `form.jsv`。
2. 打开 **游戏翻译助手.exe → 模型接口**，配置上游模型，点 **测试翻译**。上游地址指向实际模型服务，请勿填入下方的本地地址。
3. 如需使用工程词表，先打开对应游戏或翻译文件并调整 **术语表**、**翻译策略**。进入 **Translator++**，按需勾选 **使用当前工程的词表、剧情记忆和上文设置**。
4. 点 **启动服务 → 复制地址**，粘贴到插件的 Target URL。默认地址为 `http://127.0.0.1:1500/v1/chat/completions`。窗口保持打开即可。
5. 先试译几行包含换行、特殊符号和共享路径的文本。改动模型、词表或剧情记忆后，停止并重启服务以载入新设置。退出工作台时服务也会停止。

![Translator++ 服务页](../docs/studio-bridge.png)

本地服务会保护独立的语言名称和括号英文别名，检查数值条件和控制符。详见[专名与数值条件](../docs/game-setup.md#专名与数值条件)。

### 仅在需要独立服务时使用

**单独启动**　也可在安装好 Python 的环境里，从仓库根目录运行以下 PowerShell 命令。请勿在工作台已启动服务时重复占用端口 1500。

```powershell
Set-Location 'Translator++'
python -m pip install -r requirements.txt
$env:LLM_ENDPOINT = 'http://127.0.0.1:8080/v1/chat/completions'
$env:LLM_MODEL = 'galtransl'
$env:LLM_PROMPT = 'galtransl'
python api.py
```

在另一窗口打开 [健康检查](http://127.0.0.1:1500/health) 可确认服务模式和提示模板。这里不访问上游。要验证实际推理，请向批量接口发一条测试请求。

```powershell
$body = @{messages = @(@{role = 'user'; content = '["こんにちは","ありがとう"]'})} | ConvertTo-Json -Depth 5
$reply = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:1500/v1/chat/completions' -ContentType 'application/json' -Body ([Text.Encoding]::UTF8.GetBytes($body))
$reply.choices[0].message.content | ConvertFrom-Json
```

批量接口读取最后一条 `user` 消息。`content` 是 JSON 字符串数组的序列化结果，响应的 `choices[0].message.content` 同样是编码后的数组，顺序与输入相同。也保留了 `GET /?text=...` 单句接口，浏览器地址栏或历史记录可能保存查询文本。

## Translator++ 设置

安装 ChatGPT 插件。

![Translator++ 插件管理中的 ChatGPT 插件](https://github.com/user-attachments/assets/b77fc7e6-cb04-4efc-8488-203ac74224ac)

在自定义控制符中覆盖游戏用到的转义序列，插件会把匹配项变为 `${dat[1]}` 一类占位符。根据游戏实际格式调整规则。

![Translator++ 自定义控制符](pic/1.png)

如需把控制符后紧跟的数字也纳入同一个占位符，可用下面一行替换图中的第 2 至 4 行。末尾的英文逗号用于分隔下一条规则。

```js
/(\\[a-zA-Z0-9]+(?:\[.*?\]|<.*?>)\d*|\\[a-zA-Z{}\\$.|!<>^]\d*)+/gi,
```

**System Message Template** 留空，**Body Message Template** 只填 `${SOURCE_TEXT}`。**Target URL** 填 `http://127.0.0.1:1500/v1/chat/completions`。这是 Translator++ 服务的地址，模型上游由工作台或 `LLM_ENDPOINT` 单独配置。

![ChatGPT 插件的消息模板](pic/2.png)

**Batch Delay** 可从 1 开始。先把 **Max row per concurrent requests** 设成较小值，确认能在插件超时前完成后再逐步调高。后端每组最多并行处理 `LLM_WORKERS` 行。工作台的 `batch_size` 仅对 MTool 生效。

## 路径标记与回注

同一字符串可能既是玩家看到的对白，又是脚本引用的变量名或资源路径。右键一行选择 **Row Properties** 查看路径。

![Row Properties 的上下文路径](pic/3.png)

1. 先检查[标记脚本](根据路径添加黄绿标签.js)和[回填脚本](绿色标签添加路径翻译.js)中的正则列表。两个脚本的排除规则应保持一致。它们会改写对应标签或逐路径译文，已有手工修改请先备份。
2. 选中文件，右键 **With XX Selected → Run Automation → For Each Row**，执行标记脚本。黄色表示所有路径都应保留原文，绿色表示只有部分路径应保留。参考 [Translator++ 自动化文档](https://dreamsavior.net/docs/translator/execute-script/pin-your-automation-to-quickly-launch-from-translator/)。
3. 翻译时排除黄色，以及原工作流中由 Translator++ 标记的红色和蓝色行。核对绿色行需要翻译的语境。
4. 处理失败行并校对后，对同一批文件执行回填脚本。它会为绿色行中命中规则的路径指定原文，其他路径沿用行译文。检查结果后再回注并测试游戏。

### 控制符和多行文本

- 后端将 `${dat[1]}`、`$dat[1]`、`\C[1]`、`%1` 等识别到的控制符替换为带分隔符的占位符，避免编号与紧随的数字合并。每行校验顺序、数量及空行布局，成功后恢复原控制符和换行格式。
- `<SG説明:自由行動の説明です>` 这类 SG 标签仅翻译冒号后的值，保留标签名和外部文本。模板插值或函数参数里的 `>` 不会提前结束字段。SG 标签未闭合或互相嵌套时，服务会拒绝整批并提示行号。
- `LLM_HISTORY_MODE=smart` 且历史条数大于 0 时，按原文顺序处理同一请求中的字段和对白。菜单和控制符不占用对白条数，场景标记会清空上文。不同请求之间不共享上文。示例见[锁定词表](../docs/examples/story-terms.json)。
- `LLM_HISTORY_MODE=story` 还会按当前说话人或词条找回同场景较早的相关句。可从 `LLM_HISTORY=6`、`LLM_HISTORY_CHARS=1536` 开始。若插件每次只发送一条独立请求，则没有可回顾的前句。
- 输入格式错误会返回 HTTP 422，上游异常或结构校验多次失败会返回 HTTP 502 和出错行号。该批次不会返回错位的部分结果。请缩小批次、检查控制符或提高输出上限后重试。独立运行 `api.py` 时还可查看同目录的 `log.log`。

## 独立运行的配置

修改环境变量后重启服务。下表为直接执行 `python api.py` 时的默认值。由工作台启动时，使用页面上的设置。

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| `PORT` | `1500` | 仅监听 `127.0.0.1`。改变端口后同步修改插件的 Target URL |
| `LLM_ENDPOINT` | `http://127.0.0.1:8080/v1/chat/completions` | 上游完整 HTTP(S) 地址，避免指向服务自身 |
| `LLM_PROTOCOL` | `chat_completions` | 支持 `responses`，切换时请同时将上游地址改为对应的 `/v1/responses`。Translator++ 的 Target URL 保持原样 |
| `LLM_MODEL` | 与 `LLM_PROMPT` 相同 | 上游识别的模型 ID 或别名 |
| `LLM_PROMPT` | `galtransl` | `galtransl`、`sakura`、`sakura2`，见[模板选择](../README.md#地址模型和词典) |
| `LLM_API_KEY` | 空 | 可选的上游 Bearer 密钥 |
| `LLM_TIMEOUT` | `120` | HTTP 超时秒数 |
| `LLM_WORKERS` | `2` | 所有请求共享的翻译线程数，至少 1 |
| `LLM_HISTORY` | `3` | 本批已完成组中最多参考多少条原译文，0 关闭。批次间不共享上文 |
| `LLM_HISTORY_MODE` | `all` | `smart` 按剧情顺序处理并过滤短菜单，`story` 增加同角色和相关词条回顾（预览），两者均在章节标记处清空 |
| `LLM_HISTORY_CHARS` | `1024` | 原译合计字符上限，保留完整句对 |
| `LLM_DICT` | 脚本内的 `global_dicts` | JSON 词典，例 `{"七海":["七海","人名","lock"]}`，省略第三项则只提示译名，设为 `{}` 清空 |
| `LLM_DICT_MODE` | `Partial` | `Partial` 按原文匹配，`Full` 全量传入 |
| `LLM_TEMPERATURE` | 留空 | 可指定 0 到 2，留空使用模板值。Responses 省略采样参数 |
| `LLM_TOP_P` | 留空 | 可指定 0 到 1。Sakura 14B 可用温度 0.1、Top P 0.3 |
| `LLM_MAX_TOKENS` | `512` | 每次推理的最大输出 token 数 |
| `LLM_RETRIES` | `2` | 行结构或控制符校验的额外重试次数，0 至 9 |
| `LLM_GGUF` | 空 | 填写本地模型文件路径后改用进程内 GGUF 推理 |
| `LLM_CUDA_DEVICES` | 空 | GGUF 模式的设备编号，用逗号分隔，每项对应一个进程 |

### 可选的 GGUF 模式

旧版写死了模型路径和多卡进程列表。现在可以在 `Translator++` 目录通过环境变量选择本地 GGUF，按设备安装 [llama-cpp-python](https://llama-cpp-python.readthedocs.io/en/latest/)。以下示例使用已下载的模型。

```powershell
$env:LLM_GGUF = 'D:\Models\Galtransl-v4-4B-2601-Q5_K_S.gguf'
$env:LLM_PROMPT = 'galtransl'
$env:LLM_WORKERS = '1'
python api.py
```

默认一个进程，首次推理时加载模型。若使用多卡，可设 `$env:LLM_CUDA_DEVICES = '0,1'` 并调整并发数。每个进程会加载一份模型，请按可用显存设置。返回 HTTP 模式时执行 `Remove-Item Env:LLM_GGUF`，再启动服务。

### 手动脚本

在 `Translator++` 目录运行，沿用同一套模型配置。两个脚本的提示模板默认是 `sakura`，运行前按模型调整 `LLM_PROMPT`。

- `python manual.py` 读取 `ManualTransFile.json` 的原文键，整份重新翻译到 `TranslatedFile.json`。若要保留已有译文，使用工作台或 MTool 命令行。
- `python manual2.py` 处理 `../TransFile/*.txt` 中空译文的 `原文=` 行，跳过注释、正则规则及已有译文，结果写入 `../TranslatedFile/`，保留输入文件。
