# RPGMaker LLM Translator

在本机翻译 RPGMaker 游戏的日文文本。用 **工作台** 处理 MTool JSON、试译或启动 Translator++ 服务，也可以用 **命令行** 批量处理 JSON 和 CSV。模型单独部署，项目不附带模型权重、MTool 或 Translator++。

| 你手上的文件或工具 | 从哪里开始 |
| --- | --- |
| `ManualTransFile.json`，想预览并另存结果 | [本地工作台](#本地工作台) |
| 多份 JSON、Translator++ 导出的 CSV，需要定期保存 | [MTool 命令行](#mtool-命令行) |
| Translator++ 工程，需要按路径排除资源、翻译后回注 | [Translator++ 工作流](Translator++/README.md) |

## 本地工作台

1. 先启动支持 OpenAI Chat Completions 的模型服务。如果已有可用的服务，只需要它的完整接口地址及模型 ID。使用 [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) 时，可以把下面的文件名替换成本地 GGUF 路径。
   ```sh
   llama-server -m "GalTransl-v4-4B-2601-Q5_K_S.gguf" --alias galtransl --host 127.0.0.1 --port 8080 -c 4096
   ```
2. Windows 在安装了 uv 或 Python 的情况下，可双击 `start.cmd`。首次运行会在本目录创建 `.venv` 并联网安装依赖，之后可复用环境。浏览器会打开 [127.0.0.1:1510](http://127.0.0.1:1510/)。保留启动窗口，在窗口内按 Ctrl+C 可结束服务。
3. 在模型设置中填写 `http://127.0.0.1:8080/v1/chat/completions` 和 `galtransl`，选择匹配的提示模板。先试译一句日文，确认译文正常后再导入文件。试译会向所填地址发送实际请求。
4. 选择或拖入 UTF-8 编码的 MTool JSON，也可先点 **打开示例** 熟悉流程。添加术语后点 **开始翻译**。可在 **术语表** 中导入或导出与 SakuraTranslator 通用的 `glossary.json`。停止会等待已发出的请求结束。
5. 在文本预览中搜索原文或译文，筛选待译或已有译文的条目。校对并编辑译文后点 **导出 JSON**，将下载的文件导回 MTool。建议先在游戏副本上检查人名、换行和技能描述。

**工作台不会改写导入文件。** 只在内存中保留最近一个翻译任务。服务仍在运行时可以刷新页面找回任务进度。页面中的设置、术语及未提交的手工编辑请在刷新前自行保存。启动下一项任务或关闭服务前，请先导出结果。中断后可重新导入已下载的 JSON，继续处理未完成项。

### 手动启动

建议使用 Python 3.12。在仓库根目录创建独立环境并安装 HTTP 模式依赖。Windows PowerShell 下运行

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

**模型 ID** 应与上游的 `/v1/models` 返回值或 `--alias` 一致。**提示模板** 决定如何拼装词典与上文。切换模板不会替换服务已加载的模型。

| 模型 | MTool 的 `model_type` / `model_version` | Translator++ 的 `LLM_PROMPT` |
| --- | --- | --- |
| [GalTransl 4B v4](https://huggingface.co/SakuraLLM/GalTransl-v4-4B-2601)、[7B v3.7](https://huggingface.co/SakuraLLM/Sakura-GalTransl-7B-v3.7)、[14B v3.8](https://huggingface.co/SakuraLLM/Sakura-GalTransl-14B-v3.8) | `galtransl` / `4`、`3.7` 或 `3.8`，共用 v3 提示格式 | `galtransl` |
| [Sakura v1.0](https://github.com/SakuraLLM/SakuraLLM) | `sakura` / `1.0` | `sakura` |
| [Sakura v2.0beta1](https://huggingface.co/SakuraLLM/Sakura-14B-Qwen3-v2.0beta1-GGUF) | `sakura` / `2.0beta1`，省略 system 消息，上文按原文和译文配对 | `sakura2` |

词典可写成 `{"柑奈":["柑奈","女主角"],"学園":"学院"}`。`Partial` 按本次原文匹配词条，`Full` 发送全部词条。选用远程服务时，原文、词典、启用的上文和所填密钥会发往该服务。请确认地址可信。工作台使用页面填写的配置，命令行使用下方的配置文件或环境变量。

## MTool 命令行

在 `Mtool` 目录中放入 `ManualTransFile.json`，将下面的示例保存为同目录的 `config.json`。然后运行 `cd Mtool` 和 `python main.py`。只使用该入口时，可以仅安装 [Mtool/requirements.txt](Mtool/requirements.txt)。[项目 Wiki](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki) 可供参考旧版导出流程。

```json
{
  "task_list": ["ManualTransFile.json"],
  "endpoint": ["http://127.0.0.1:8080/v1/chat/completions"],
  "model": "galtransl",
  "model_type": "galtransl",
  "model_version": "4",
  "use_dict": true,
  "dict": {"柑奈": ["柑奈", "女主角"], "学園": "学院"},
  "dict_mode": "Partial",
  "max_workers": 1,
  "batch_size": 1,
  "context_size": 0,
  "max_tokens": 512,
  "timeout": 120,
  "retries": 2,
  "save_frequency": 100
}
```

**命令行会写回任务文件。** 首次改写前保留同名 `.mtool.bak`，通过临时文件替换保存。翻译过程中请勿使用其他工具编辑同一文件。找不到 `config.json` 时会在当前工作目录生成默认配置并尝试运行默认任务。

- `task_list` 可列出多份文件。JSON 为原文到译文的对象，例 `{"こんにちは":"","朝だ":"天亮了","はい":null}`。CSV 需要 `Original Text` 和 `Machine translation` 两列。已有非空且不同于原文的译文会保留。
- `max_workers` 控制并发。多个 `endpoint` 按批次轮流使用。`batch_size` 控制单次合并的相邻单行条数，两项均为 1 至 64。行数或控制符不匹配时，批次会拆开逐条重试。多行条目保留原换行符，一行失败就保留整个条目。
- `context_size` 为之前可参考的行数，0 关闭。并发时按文件顺序分段，各段独立使用历史。需要连续剧情时建议使用单线程。`max_tokens` 限制单次输出，`timeout` 单位为秒，`retries` 控制额外重试次数。
- `save_frequency` 决定累计更新多少条后保存，收尾时也会保存。部分条目失败时退出码为 1，检查报错并重新执行即可。正常译文与原文相同时，同目录的 `.mtool-progress.json` 可避免重复请求，仅在对应文件内容匹配时生效。
- 可用 `LLM_ENDPOINT`、`LLM_MODEL`、`LLM_PROMPT`、`LLM_TIMEOUT`、`LLM_WORKERS`、`LLM_HISTORY` 覆盖命令行配置。需认证时通过环境变量 `LLM_API_KEY` 提供密钥。配置文件中的 `api_key` 会被忽略。

### 从旧版迁移

`main.py` 与 `main_dev.py` 共用同一套翻译及恢复逻辑，后者额外在 `english_translations.log` 记录未出现汉字的翻译。旧的 `Sgaltransl` 拼写仍可读，MTool 保留 GalTransl 2.6 和 Sakura 0.8 / 0.9 / 0.10 的模板选择。旧配置请补填实际的 `model`。旧的 `last_processed` 游标不再决定跳过哪些条目，未保存的行会再次处理。

Translator++ 旧版直接加载 GGUF 的用法可通过 `LLM_GGUF` 恢复。默认后端连接 HTTP 服务，安装说明、手动脚本与回注步骤见 [Translator++ 指南](Translator++/README.md)。

## 验证与参考

在仓库根目录运行 `python -m pip install -r tests/requirements.txt`，再运行 `python -X utf8 -m unittest discover -s tests -v`。测试使用模拟模型及本机回环服务，覆盖接口、控制符、保存恢复、停止任务与 Translator++ 子进程。真实模型的译文质量和具体游戏的显示效果仍需实机检查。

多行处理的背景见 [换行与上下文讨论](https://github.com/fkiliver/RPGMaker_LLM_Translator/issues/26)。按错误类型重试和跳过资源路径可对照 [GalTransl 8.5.2](https://github.com/GalTransl/GalTransl/releases/tag/8.5.2) 与 [8.6.1](https://github.com/GalTransl/GalTransl/releases/tag/8.6.1) 的更新说明。
