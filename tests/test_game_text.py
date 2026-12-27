"""Game syntax, proper names and bounded dialogue history across workbench and CLI."""

from pathlib import Path
import json
import re
import unittest
from unittest.mock import Mock, patch

from Mtool import main, translator
from Mtool.context import Window
from Mtool.game_text import signature, needs_translation, visible, tokens
from Mtool.glossary import Glossary, Protection


def config(**settings):
    return main.build_config({"retries": 0, **settings}, use_env=False)


def reply(value):
    response = Mock(status_code=200)
    response.json.return_value = {"choices": [{"message": {"content": value}}]}
    return response


class TextTests(unittest.TestCase):
    def test_outer_quote_repair_respects_markup_and_does_not_guess_nested_lines(self):
        for original, result, expected in [
            ('「行こう」', '"走吧', '「走吧」'),
            ('『本当？』', '“真的？”', '『真的？』'),
            (' 「本当？」 ', ' "真的？" ', ' 「真的？」 '),
            ('「本当？」', '真的？', '真的？'),
            ('ミカ「本当？」', '美嘉“真的？”', '美嘉“真的？”'),
            ('「彼が『猫』と」', '“他说『猫』”', '“他说『猫』”'),
            ('「一\n二」', '“一\n二”', '“一\n二”'),
            ('「猫」', '“他说“好”', '“他说“好”'),
            ('「${fn("名前")}だよ」', '"控制符【1】哦"', '「${fn("名前")}哦」'),
        ]:
            with self.subTest(original=original):
                self.assertEqual(Protection(original, Glossary()).restore(result), expected)

    def test_common_corpus(self):
        cases = json.loads(Path(__file__).with_name("game-syntax.json").read_text("utf-8"))
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(signature(source), expected)
                self.assertEqual(Protection(source, Glossary()).restore(Protection(source, Glossary()).masked), source)

    def test_skip_code_but_translate_template_text(self):
        for source in ['`show("効果")`', '${actor.name("星乃")}', '\\C[1]\\N[ミカ]', 'img/星.png',
                       'fn(`日文${i}`)', '```js\nsay("森")\n```', "★♡"]:
            self.assertFalse(needs_translation(source),source)
        self.assertTrue(needs_translation('`月が綺麗だね、${person()}`'))
        self.assertNotIn("秘密",visible('森${f("秘密")}の鍵'))

    def test_quoted_localized_call_is_hidden_but_not_ordinary_prose(self):
        terms = Glossary.from_dict({"オリオ":["错误","","lock"]})
        cmd = '音声?.再生?.("オリオ", f(`月${id}`))'
        self.assertFalse(needs_translation(cmd))
        plan = Protection("ミカ、" + cmd + "を聞いて。", terms)
        self.assertEqual(plan.masked, "ミカ、控制符【1】を聞いて。")
        self.assertEqual(plan.restore("美嘉，听控制符【1】。"), "美嘉，听" + cmd + "。")
        with self.assertRaises(ValueError):
            Protection('音声("オリオ"', terms)
        self.assertTrue(needs_translation("装備(武器)"))

    def test_latin_pin_is_still_display_text_and_cannot_become_a_script(self):
        terms = Glossary.from_dict({"星乃": ["Hoshino", "角色", "lock"]})
        plan = Protection("`星乃`", terms)
        self.assertEqual(plan.expand_source(plan.masked), "`星乃`")
        self.assertEqual(plan.restore(plan.masked), "`Hoshino`")
        self.assertFalse(needs_translation("`Hoshino`"))
        with self.assertRaises(ValueError):
            plan.restore(plan.masked.replace("控制符【2】", "fn(控制符【2】)"))

    def test_nested_script_hides_its_own_terms_and_line_breaks(self):
        source = '星乃「`残り${actors.map(a => `月${a.id}`).join(",")}人`」\r\n地図'
        plan = Protection(source, Glossary.from_dict({"月": ["月亮", "", "lock"]}))
        self.assertEqual(plan.notes, {})
        self.assertNotIn("actors", plan.masked)
        self.assertIn("残り", plan.masked)
        self.assertEqual(plan.restore(plan.masked.replace("残り", "剩下")), source.replace("残り", "剩下"))
        self.assertFalse(needs_translation('String.raw`名前${fn(1)}`'))
        self.assertFalse(needs_translation('table["星乃"].get?.(`月${x}`)'))
        self.assertTrue(needs_translation('薬草の価格が1.200'))

    def test_numbered_placeholders_cannot_be_reordered_dropped_or_injected(self):
        text = '星乃「`foo("花")`を${actor.name()}へ♡」'
        plan = Protection(text, Glossary.from_dict({"星乃":["星野","女主","lock"]}))
        self.assertEqual(len(plan.mapping),4)
        for bad in [plan.masked.replace('【1】','【2】'),plan.masked.replace('控制符【1】',''),
                    plan.masked+'控制符【100】',plan.masked+'${f(1)}',plan.masked+'`bad']:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                plan.restore(bad)
        self.assertEqual(plan.restore(plan.masked.replace("を","交给").replace("へ","了")),
                         '星野「`foo("花")`交给${actor.name()}了♡」')
        plan = Protection('控制符【1】の鍵♡', Glossary())
        self.assertNotIn("控制符【1】",plan.masked)
        self.assertEqual(plan.restore(plan.masked),"控制符【1】の鍵♡")

    def test_opaque_parts_do_not_take_part_in_term_matching(self):
        terms = Glossary.from_dict({"星":"小星", "星乃":"星野", "魔法":"法术","魔法使い":"魔法师",
                                    "鍵":"钥匙","HP":"生命值","ミカ":"美嘉"})
        text = '星乃は魔法使いで`obj.get("鍵")`と${f("星")}とPHPを調べる。ﾐｶ'
        self.assertEqual(terms.prompt(text), "星乃->星野\n魔法使い->魔法师\nミカ->美嘉")
        self.assertEqual(terms.prompt("星乃と星"),"星乃->星野\n星->小星")
        self.assertEqual(terms.prompt("ＨＰを回復"),"HP->生命值")
        self.assertEqual(terms.prompt("\\N[星乃]と<link=\"鍵\">星</link>"),"星->小星")
        self.assertIn("鍵->钥匙", terms.prompt("海",True))

    def test_control_arguments_are_not_display_text(self):
        for code in (r"\N<係員>", r"\N[ﾐｶ]", r"\FX(受付)", "￥N<商人>", "\x1bN<村長>",
                     r"\FX[\N<係員>]", "<link=注文>"):
            with self.subTest(code=code):
                plan = Protection(code + "出発！", Glossary())
                self.assertEqual(plan.masked, "控制符【1】出発！")
                self.assertEqual(plan.restore("控制符【1】出发！"), code + "出发！")
        plain = r"\C[2]\N[1]出発！\C[0]"
        self.assertEqual(Protection(plain, Glossary()).masked, plain)

    @patch("Mtool.translator.requests.Session.post")
    def test_speaker_and_variable_are_hidden_in_source_and_history(self, post):
        prefix = r"\N<係員>\V[40]"
        data = {prefix + "のレベルが上がった！": "", "「次は？」": ""}
        post.side_effect = [reply("控制符【1】控制符【2】的等级提升了！"), reply("「接下来呢？」")]
        cfg = config(model_type="sakura2", context_size=3, context_mode="smart")
        self.assertEqual(main.run_data(data, cfg), 0)
        self.assertEqual(list(data.values()), [prefix + "的等级提升了！", "「接下来呢？」"])
        self.assertNotIn("係員", repr(post.call_args_list))
        first, second = [c.kwargs["json"]["messages"] for c in post.call_args_list]
        self.assertTrue(first[-1]["content"].endswith("控制符【1】控制符【2】のレベルが上がった！"))
        self.assertEqual([m["content"] for m in second[:-1]], ["のレベルが上がった！", "的等级提升了！"])

    @patch("Mtool.translator.requests.Session.post")
    def test_control_batch_numbering_and_rejection(self, post):
        data = {r"\N<係員>こんにちは！": "", r"\N<村長>さようなら！": ""}
        post.return_value = reply("控制符【1】你好！\n控制符【2】再见！")
        self.assertEqual(main.run_data(data, config(batch_size=2)), 0)
        self.assertEqual(list(data.values()), [r"\N<係員>你好！", r"\N<村長>再见！"])
        post.assert_called_once()
        self.assertNotIn("係員", repr(post.call_args_list))
        self.assertNotIn("村長", repr(post.call_args_list))
        for bad in (r"\N<工作人员>你好！", "你好！", "控制符【1】控制符【1】你好！"):
            post.return_value = reply(bad)
            with self.subTest(bad=bad), self.assertRaises(translator.InvalidOutput):
                translator.translate_text(r"\N<係員>こんにちは！", config())

    def test_invalid_lock_never_injects_controls_or_line_breaks(self):
        for value in [["\\C[2]星","女","lock"],["星","女","LOCK"],["星","備考\n换行"],
                      ["`call()`","","lock"],["星","","lock","extra"],"",[]]:
            with self.assertRaises(ValueError):
                Glossary.from_dict({"星乃":value})

    @patch("Mtool.translator.requests.Session.post")
    def test_code_only_and_exact_name_never_reach_model(self, post):
        data = {"星乃":"",'`show("花")`':"", '${f("月")}':'', '「星乃♡」':None}
        self.assertEqual(main.run_data(data,config(use_dict=True,dict={"星乃":["星野","角色","lock"]},batch_size=4)),0)
        self.assertEqual(data,{"星乃":"星野",'`show("花")`':'`show("花")`','${f("月")}':'${f("月")}','「星乃♡」':'「星野♡」'})
        post.assert_not_called()

    @patch("Mtool.translator.requests.Session.post")
    def test_malformed_expression_is_not_cached_or_sent(self, post):
        for source in ('朝${f("月")', '星`broken',r'夜\C[\V[2]'):
            with self.subTest(source=source), self.assertRaises(translator.TranslationError):
                translator.translate_text(source,config())
        post.assert_not_called()

    @patch("Mtool.translator.requests.Session.post")
    def test_names_and_scripts_are_restored_without_sending_bodies(self, post):
        source = '`星乃の鍵は${secret(`月${x}`)}だ♡`'
        def model(url, json, **kwargs):
            prompt = json["messages"][-1]["content"]
            self.assertNotIn("secret",prompt)
            self.assertNotIn("${",prompt)
            self.assertIn("星野",prompt)
            self.assertIn("女主角",prompt)
            return reply(prompt.splitlines()[-1].replace('の鍵は','的钥匙是').replace('だ',''))
        post.side_effect = model
        cfg = config(use_dict=True,dict={"星乃":["星野","女主角","lock"]})
        self.assertEqual(translator.translate_text(source,cfg),'`星野的钥匙是${secret(`月${x}`)}♡`')

    @patch("Mtool.translator.requests.Session.post")
    def test_no_multiline_code_leaks_or_line_ending_changes(self, post):
        source = '夜だ\r\n```js\nfn("星乃");\n```\r朝だ'
        post.side_effect = [reply("夜晚"),reply("早晨")]
        self.assertEqual(translator.translate_text(source,config(context_size=3)),source.replace("夜だ","夜晚").replace("朝だ","早晨"))
        self.assertNotIn("星乃",str(post.call_args_list))


class HistoryTests(unittest.TestCase):
    def test_hard_bound_dedup_no_code_invalid_or_current(self):
        window = Window(4,"all",16)
        window.add("昔だ","很早很早很早很早很早很早很早以前")
        window.add("雨だ","下雨")
        window.add("雨だ","下雨")
        window.add('月${fn("秘")}だ','月亮${fn("秘")}')
        window.add("森{0}","林")
        window.add("食事","<think>草稿")
        window.add("花","花朵")
        self.assertEqual(window.for_text("花"),(("雨だ","下雨"),("月 だ","月亮")))
        self.assertNotIn("秘",repr(window.entries))
        self.assertFalse(Window(0).for_text("花"))

    def test_smart_ignores_menus_keeps_speaker_then_resets_scene(self):
        win = Window(3,"smart",512)
        win.add("星乃「おはよう！」","星野「早啊！」")
        win.add("設定","设置")
        win.add("img/朝.png","img/朝.png")
        self.assertFalse(win.for_text("設定"))
        self.assertEqual(len(win.for_text("「行こう！」")),1)
        win.add("#scene 2",None)
        self.assertFalse(win.for_text("「行こう！」"))

    @patch("Mtool.translator.requests.Session.post")
    def test_story_does_not_split_at_workers_or_consume_menu_slots(self, post):
        calls = {}
        def model(url,json,**kwargs):
            prompt = json["messages"][-1]["content"]
            last = prompt.splitlines()[-1]
            calls[last] = prompt
            return reply(last.replace("朝","早晨").replace("夜","夜晚").replace("夢","梦境"))
        post.side_effect = model
        data = {"「朝」":"", "設定":"设置", "画像":"图像", "img/山.png":"", "「夜」":"",
                "#scene 2":"", "「夢」":""}
        self.assertEqual(main.run_data(data,config(context_size=1,context_mode="smart",max_workers=3)),0)
        self.assertIn("历史翻译：「早晨」",calls["「夜」"])
        self.assertNotIn("历史翻译",calls["「夢」"])

    def test_invalid_context_configuration(self):
        for opts in ({"context_mode":"bad"},{"context_chars":-3},{"context_chars":65535}):
            with self.assertRaises(ValueError):
                config(**opts)
