# 试卷讲评工坊

整理英语试题时，我希望点一下解析就能回到支持答案的那句原文。遇到照片缺字，也希望看得出哪道题还能作答、哪道题需要补看原卷。这个工具把题目、原文和引文放进一份可编辑的 JSON，检查它们的对应关系，再生成可以离线打开的 HTML。

**[在线打开借伞记录示例](https://lance-stardust.github.io/exam-review-workbench/)** · [查看示例数据](examples/demo/exam.json) · [单文件 HTML](docs/index.html)

示例是一张新写的图书馆记录卡。中午架上有 12 把伞，其中 4 把在晾干。展开第一题，点「定位原句」，算出 8 把所需的两句话会在原文中高亮。第二题问下午三点可借多少把，记录里恰好缺了这个数字。页面保留缺口，答案栏显示「答案待核」。

这来自一次实际整理中的取舍。两张试卷照片上有 28 道题的题面完整。另有一道招聘广告阅读题，工作时长被手写笔迹遮住，无法判断该选项是否符合广告要求。讲评里保留了能读出的文字，答案留空。公开示例沿用了这个处理方式。

## 在本地运行

下载仓库后可直接打开 `docs/index.html`。要从数据重新生成页面，在仓库根目录用 Python 3.10 或更高版本运行下面两条命令。脚本只用 Python 标准库。

```sh
python scripts/validate.py examples/demo/exam.json
python scripts/export_standalone.py --exam examples/demo/exam.json --out build/demo.html
```

第一条命令会报告 0 个错误，并提醒第二题答案为空、状态待核。第二条生成的 `build/demo.html` 可用浏览器直接打开。

要换成自己的材料，可以从 [示例 JSON](examples/demo/exam.json) 开始填写原文、题目、解析和依据。有 Word 原稿时，`python scripts/intake.py my-paper.docx --out build/intake` 可以先提取段落及格式，生成 `exam.draft.json`。照片需要先转录，再核对题号、图表和被遮挡的文字。

## 怎样检查一条解释是否还能对上原文

示例第一题的 `evidence` 同时保存段落编号和连续引文。可以复制一份示例 JSON，只把 `R-noon` 段落 `text` 中的 `twelve` 改为 `eleven`，再对副本运行校验。报告会指出旧引文在原段中找不到了，旧下划线记录对应的也是修改前的文字。如果引用的段落编号不存在，构建会停止。答案推理是否成立仍需对照原文判断。

这个例子和 DOCX 格式提取都可以用以下命令复核。测试会临时生成一份带有居中段落和局部斜体的文档，检查提取后哪些字保留了斜体。

```sh
python -m unittest discover -s tests -v
```

[数据校验](scripts/validate.py) · [Word 格式提取与映射](scripts/source_format.py) · [运行示例和检查用例](tests/test_pipeline.py)
