'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const syntax = require('../web/game-text.js');
const rows = require('./game-rules.json');

test('visible numerical rules retain their operands, inclusivity and line', () => {
  for (const [source,good,bad] of rows) {
    const left=syntax.scan(source), review=s=>syntax.meaningChanged(left,syntax.scan(s,left));
    assert.equal(review(good),false,source);
    assert.equal(review(bad) || syntax.numbersChanged(left,syntax.scan(bad,left)),true,bad);
  }
  const compare=(a,b)=>syntax.meaningChanged(syntax.scan(a),syntax.scan(b));
  assert.equal(compare('合計22点以上','总和超过22点'),true);
  assert.equal(compare('金額の表示は{1:N2}と\\V[99]','显示金额 {1:N2} 和\\V[99]'),false);
  assert.equal(compare('合計17点未満','总计17点'),true);
  assert.equal(compare('扉が1つ','一扇门'),false);
});

test('standalone languages and ordered Latin annotations distinguish game syntax and explicit terms', () => {
  const compare=(a,b,dict={})=>syntax.nameChanged(syntax.scan(a),syntax.scan(b),syntax.dictionary(dict));
  assert.equal(compare('日本語','中文'),'日本語');
  assert.equal(compare('简体中文\n繁體中文','简体中文\n繁体中文'),'繁體中文');
  assert.equal(compare('日本語を読む','阅读日语'),'');
  assert.equal(compare('ミナ（Mina）','米娜（Mia）'),'Mina');
  assert.equal(compare('ミナ（Mina）','米娜 (Mina)'),'');
  assert.equal(compare('ミナ（Mina）','米娜（Mia）',{Mina:['Mia','','lock']}),'');
  assert.equal(compare('ミナ（Mina）とレイ（Ray）','米娜（Ray）和蕾（Mina）'),'Ray');
  assert.equal(compare('文字 ${f("（Mina）")}','文字 ${f("（Mina）")}'),'');
  assert.equal(compare('王子（Black Jack）','王子（Black jack）'),'Black Jack');
});

test('a bad rule cannot be reused even when both rows contain identical digits', () => {
  for (const [source,good,bad] of rows) {
    const left=syntax.scan(source);
    assert.equal(syntax.meaningChanged(left,syntax.scan(good,left),true),false,source);
    assert.equal(syntax.meaningChanged(left,syntax.scan(bad,left),true),true,bad);
  }
  assert.equal(syntax.numbersChanged(syntax.scan('9-11点'),syntax.scan('9至11点')),false);
});

test('an alias label is useful even on the first occurrence, bad alignments offer no guess', () => {
  const terms=require('../web/term-review.js').collector({});
  terms.add('ミナ（Mina）','米娜（Mina）',1);
  terms.add('レイ（Ray）','蕾伊（Rey）',2);
  terms.add('音声("ユイ（Yui）")','音声("ユイ（Yui）")',3);
  terms.add('カイ（Kai）','凯（Kai）',4);
  terms.add('カイ（Kai）','恺（Kai）',5);
  const {items}=terms.finish();
  assert.equal(items.length,3);
  assert.equal(items.find(t=>t.source==='ミナ').target,'米娜');
  assert.equal(items.find(t=>t.source==='レイ').target,'');
  assert.equal(items[0].source,'カイ');
  assert.equal(items[0].choices.length,2);
  assert.equal(items[0].target,'');
});

test('memory reuse and review agree on aliases and bounds',()=>{
  const review=require('../web/review.js'), check=review.checker({});
  assert.deepEqual(check('合計22点以上','总计超过22点').flags,['meaning']);
  assert.deepEqual(check('ミナ（Mina）','米娜（Mia）').flags,['name']);
  assert.deepEqual(check('日本語','中文').flags,['name']);
  const prior={'合計22点以上':'总计超过22点','ミナ（Mina）':'米娜（Mia）',
    '简体中文':'繁体中文','合計17点未満':'总计不到17点','成功率30%':'成功率30'};
  const plan=review.memory(Object.fromEntries(Object.keys(prior).map(k=>[k,''])),prior);
  assert.equal(plan.blocked,4);
  assert.equal(plan.entries[0].after,'总计不到17点');
});
