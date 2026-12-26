# RPGMaker LLM Translator

在本机翻译 RPG Maker 游戏的日文文本。工作台可以试译、批量翻译和校对 MTool 文本，也能为 Translator++ 提供本地翻译服务。

**[下载 v0.5.0 工作台 · Windows x64](https://github.com/fkiliver/RPGMaker_LLM_Translator/releases/download/v0.5.0/RPGMaker-Workbench-v0.5.0-win-x64.exe)** · [版本说明与校验文件](https://github.com/fkiliver/RPGMaker_LLM_Translator/releases/tag/v0.5.0) · [图文教程](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki) · [常见问题](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki/常见问题)

Windows 用户双击工作台 EXE 即可打开浏览器，无需安装 Python。点 **打开示例** 就能预览、编辑和导出。实际翻译需要另备模型服务。游戏文本的提取和加载由 MTool 或 Translator++ 完成。

![RPGMaker 翻译工作台，可选择文件、打开示例、试译或切换到 Translator++](docs/workbench.png)

| 手上的文件或工具 | 推荐入口 | 结果保存位置 |
| --- | --- | --- |
| MTool 导出的 `ManualTransFile.json` | [本地工作台](#本地工作台) · [导出和加载教程](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki/MTool部署流程) | 浏览器下载新的 JSON，保留源文件 |
| 多份 JSON 或 Translator++ 导出的 CSV | [下载 main.exe](https://github.com/fkiliver/RPGMaker_LLM_Translator/releases/download/v0.5.0/main.exe) · [命令行配置](#mtool-命令行) | 先备份，再定期写回任务文件 |
| Translator++ 工程 | [插件设置](https://github.com/fkiliver/RPGMaker_LLM_Translator/wiki/Translator--部署流程) · [按路径排除和回注](Translator++/README.md) | 在 Translator++ 中校对并回注 |
| macOS、Linux 或需要直接加载 GGUF | [下载源码包](https://github.com/fkiliver/RPGMaker_LLM_Translator/releases/download/v0.5.0/RPGMaker_LLM_Translator-v0.5.0.zip) · [手动启动](#手动启动) | 工作台使用 HTTP，独立的 [Translator++ 后端](Translator++/README.md#可选的-gguf-模式) 可加载 GGUF |

两份 Windows EXE 均未做代码签名。可用发布页的 `SHA256SUMS.txt` 核对下载文件。若要在 Unity 游戏中直接翻译对白，请看 [SakuraTranslator](https://github.com/fkiliver/SakuraTranslator)。

## 本地工作台

1. 先启动支持 OpenAI Chat Completions 的模型服务。如果已有可用的服务，只需要它的完整接口地址及模型 ID。使用 [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) 时，可以把下面的文件名替换成本地 GGUF 路径。
   ```sh
   llama-server -m "Galtransl-v4-4B-2601-Q5_K_S.gguf" --alias galtransl --host 127.0.0.1 --port 8080 -c 4096
   ```
2. 运行 `RPGMaker-Workbench-v0.5.0-win-x64.exe`，保留启动窗口。浏览器会打开 [127.0.0.1:1510](http://127.0.0.1:1510/)。使用源码包可按[手动启动](#手动启动)操作。
3. 点 **模型设置**。以上面的命令为例，填写 `http://127.0.0.1:8080/v1/chat/completions` 和 `galtransl`，选择 GalTransl v4，点 **应用设置**。点 **试译**，输入 `北の森に行ってみよう。`，确认收到中文译文。
4. 拖入 UTF-8 编码的 MTool JSON。需要统一人名时，可在 **术语表** 中导入与 SakuraTranslator 通用的 `glossary.json`。点 **开始翻译**。中途点 **停止翻译** 后，请等待已发出的请求结束。
5. 在 **文本预览** 中搜索和校对译文。点 **导出 JSON**，将下载的 `ManualTransFile.translated.json` 导回 MTool。建议先在游戏副本上检查人名、换行和技能描述。

**工作台不会改写导入文件。** 只在内存中保留最近一个翻译任务。服务仍在运行时可以刷新页面找回任务进度。页面中的设置、术语及未提交的手工编辑请在刷新前自行保存。启动下一项任务或关闭服务前，请先导出结果。中断后可重新导入已下载的 JSON，继续处理未完成项。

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

**模型 ID** 应与上游的 `/v1/models` 返回值或 `--alias` 一致。**提示模板** 决定如何拼装词典与上文。切换模板不会替换服务已加载的模型。

| 模型 | MTool 的 `model_type` / `model_version` | Translator++ 的 `LLM_PROMPT` |
| --- | --- | --- |
| [GalTransl 4B v4](https://huggingface.co/SakuraLLM/GalTransl-v4-4B-2601)、[7B v3.7](https://huggingface.co/SakuraLLM/Sakura-GalTransl-7B-v3.7)、[14B v3.8](https://huggingface.co/SakuraLLM/Sakura-GalTransl-14B-v3.8) | `galtransl` / `4`、`3.7` 或 `3.8`，共用 v3 提示格式 | `galtransl` |
| [Sakura v1.0](https://github.com/SakuraLLM/SakuraLLM) | `sakura` / `1.0` | `sakura` |
| [Sakura v2.0beta1](https://huggingface.co/SakuraLLM/Sakura-14B-Qwen3-v2.0beta1-GGUF) | `sakura` / `2.0beta1`，省略 system 消息，上文按原文和译文配对 | `sakura2` |

词典可写成 `{"柑奈":["柑奈","女主角"],"学園":"学院"}`。`Partial` 按本次原文匹配词条，`Full` 发送全部词条。选用远程服务时，原文、词典、启用的上文和所填密钥会发往该服务。请确认地址可信。工作台使用页面填写的配置，命令行使用下方的配置文件或环境变量。

## MTool 命令行

1. 将 `main.exe`、`ManualTransFile.json` 的副本和下方的 `config.json` 放在同一个任务目录。按实际的模型服务修改 `endpoint` 和 `model`。
2. 在该目录打开 PowerShell，运行 `.\main.exe`。程序按**当前工作目录**查找配置和相对路径。使用源码时，也可以把两个 JSON 放到 `Mtool` 目录，安装 [Mtool/requirements.txt](Mtool/requirements.txt) 后，在该目录运行 `python main.py`。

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

**命令行会写回任务文件。** 首次改写前生成 `ManualTransFile.json.mtool.bak`，已有备份不会被覆盖。翻译过程中请勿使用其他工具编辑同一文件。找不到 `config.json` 时会在当前工作目录生成默认配置并立即尝试运行默认任务。

- `task_list` 可列出多份文件。JSON 为原文到译文的对象，例 `{"こんにちは":"","朝だ":"天亮了","はい":null}`。CSV 需要 `Original Text` 和 `Machine translation` 两列。已有非空且不同于原文的译文会保留。
- `max_workers` 控制并发。多个 `endpoint` 按批次轮流使用。`batch_size` 控制单次合并的相邻单行条数，两项均为 1 至 64。行数或控制符不匹配时，批次会拆开逐条重试。多行条目保留原换行符，一行失败就保留整个条目。
- `context_size` 为之前可参考的行数，0 关闭。并发时按文件顺序分段，各段独立使用历史。需要连续剧情时建议使用单线程。`max_tokens` 限制单次输出，`timeout` 单位为秒，`retries` 控制额外重试次数。
- `save_frequency` 决定累计更新多少条后保存，收尾时也会保存。部分条目失败时退出码为 1，检查报错并重新执行即可。正常译文与原文相同时，同目录的 `.mtool-progress.json` 可避免重复请求，仅在对应文件内容匹配时生效。
- 可用 `LLM_ENDPOINT`、`LLM_MODEL`、`LLM_PROMPT`、`LLM_TIMEOUT`、`LLM_WORKERS`、`LLM_HISTORY` 覆盖命令行配置。需认证时通过环境变量 `LLM_API_KEY` 提供密钥。配置文件中的 `api_key` 会被忽略。

### 从旧版迁移

`main.py` 与 `main_dev.py` 共用同一套翻译及恢复逻辑，后者额外在 `english_translations.log` 记录未出现汉字的翻译。旧的 `Sgaltransl` 拼写仍可读，MTool 保留 GalTransl 2.6 和 Sakura 0.8 / 0.9 / 0.10 的模板选择。旧配置请补填实际的 `model`。旧的 `last_processed` 游标不再决定跳过哪些条目，未保存的行会再次处理。

升级 **Translator++** 时，请停用旧代理，在工作台切换到 **Translator++**，点 **启动服务**，再点 **复制地址**。插件的 Target URL 应为 `http://127.0.0.1:1500/v1/chat/completions`。清空 System Message Template，Body Message Template 只填 `${SOURCE_TEXT}`。更改模型或术语后要重启该服务。旧版直接加载 GGUF 的用法见 [Translator++ 独立运行指南](Translator++/README.md)。

## 验证与参考

在仓库根目录运行 `python -m pip install -r tests/requirements.txt`，再运行 `python -X utf8 -m unittest discover -s tests -v`。测试使用模拟模型及本机回环服务，覆盖接口、控制符、保存恢复、停止任务与 Translator++ 子进程。真实模型的译文质量和具体游戏的显示效果仍需实机检查。

多行处理的背景见 [换行与上下文讨论](https://github.com/fkiliver/RPGMaker_LLM_Translator/issues/26)。按错误类型重试和跳过资源路径可对照 [GalTransl 8.5.2](https://github.com/GalTransl/GalTransl/releases/tag/8.5.2) 与 [8.6.1](https://github.com/GalTransl/GalTransl/releases/tag/8.6.1) 的更新说明。
