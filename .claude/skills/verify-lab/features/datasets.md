# 数据集页：一条记录的文件单独打开，看提交时的版本

侧栏不再有"原始数据"：文件跟着"实验与原始数据""数据处理"走。一批文件（数据集）仍有自己的页面，从"提交时的数据版本"、全站搜索的"数据集 / 数据文件"结果和旧链接打开：显示文件、当前版本码、某个提交时的版本（之后上传的标"提交后新增"）、打包下载 ZIP（看版本时只含那个版本），"被引用处"列出持有它的记录和引用它的数据处理、周报。旧的 `/datasets` 地址跳到"实验与原始数据"。

## Sub-features

- `datasets-deleted` 打开数据集的编辑框，在另一个标签页删除它所属的实验草稿，再保存。提示记录不存在，重新打开仍然查不到。

- `datasets-redirect`：打开 `/datasets?project=1`，地址变成 `/experiments?project=1`，侧栏"实验与原始数据"高亮。
- `datasets-version`：从已提交记录的"提交时的数据版本"（或地址 `/datasets/<id>?version=<版本码>`）进入，文件表上方写"提交时的版本 xxxxxxxxxxxx"，之后上传的标"提交后新增"；卡片头的"打包下载这一版本 ZIP"只含那个版本的文件。
- `datasets-empty-version` 先提交没有原始数据的实验，再上传文件。打开提交时的版本，能看到“提交后新增”，页头没有“打包下载这一版本 ZIP”。打开不带版本号的同一数据集，仍能打包下载当前文件。
- `datasets-references`：实验原始数据的数据集页，"被引用处"列出那条实验，以及引用它的数据处理（标"引用"）和旧周报（造法见[周报](./reports.md)的「旧周报」）。
- `datasets-download`：下载链接返回的内容 SHA256 与页面显示、本地文件一致。
- `datasets-preview` 预览首行是单个标题、下一行有三列的 CSV，确认「列 2」「列 3」和对应数据可见。预览 21 列 TSV 时，表格标明只显示前 20 列，切换到「原文」后能看到第 21 列。
- `datasets-isolation`：别人草稿的数据集地址，看到"记录不存在或无权查看"；接口和下载链接都返回 404。
- `datasets-edit` 本人在两个标签页打开同一份数据集的编辑框。一页只改说明，另一页只改名称，刷新后两项都在。清空说明也能保存。
- `datasets-member-numbers`：学生甲的实验提交后又传了一个文件。学生乙（项目成员）打开它的数据集页，"文件"写的是提交时的个数和大小，"当前版本"是提交时的版本码，文件表里没有后传的文件；学生甲和导师看到的是全部文件的数字。学生甲提交时还没有文件、之后才传的实验，学生乙看到"0 个，共 0 B"，没有"打包下载 ZIP"按钮。

## How to get to it (user POV)

- 已提交的记录里"早期关联的数据集"/"提交时的数据版本"的链接；全站搜索结果；旧书签。
- 详情页卡片头：返回、"打包下载 ZIP"、"编辑数据集"（本人）、"删除数据集"（本人、空且没被引用）。

## Driving it with chrome-devtools MCP

前提：按 `experiments.md` 走到"关联项目并提交"，有一条已提交的实验，原始数据里有 `wave_001.csv`，提交后又传了 `wave_002.csv`。用 query.sh 查出它的数据集 id 和版本码：`query.sh 'from research.models import Experiment; e = Experiment.objects.get(); print(e.dataset_id, e.data_versions)'`。证据目录：`backend/var/verify-evidence/<日期>-datasets/`。

步骤：

- **旧地址跳转。** 以 `s_a` 登录，`navigate_page` 到 `http://127.0.0.1:5273/datasets?project=1`，地址变成 `/experiments?project=1`。
- **版本视图。** 打开 `/datasets/<id>?version=<版本码>`。文件表上方写"提交时的版本"，`wave_002.csv` 标"提交后新增"，`wave_001.csv` 没有。用 `evaluate_script` 取 link "打包下载这一版本 ZIP" 的内容，ZIP 里是提交时的两个文件 `wave_001.csv` 和 `采集/ch1/a.csv`，没有 `wave_002.csv`。截图存证。
- **被引用处。** 同一页"被引用处"列出"实验与原始数据（1）"那条实验；按 `runs.md` 建过引用它的数据处理后，"数据处理"一组里有它，标"引用"。
- **下载比对。** 用 `evaluate_script` 执行 `async () => { const r = await fetch('/api/files/1/download/'); const b = await r.arrayBuffer(); const h = await crypto.subtle.digest('SHA-256', b); return { status: r.status, sha256: [...new Uint8Array(h)].map(x => x.toString(16).padStart(2, '0')).join('') } }`，`status` 为 200，`sha256` 与页面显示一致。
- **隔离。** `s_a` 新建一条草稿并上传一个文件，`s_b` 打开它的数据集地址，看到"记录不存在或无权查看"，页面上有 button "返回实验与原始数据"；`evaluate_script` 请求 `/api/datasets/<id>/` 和那个文件的下载地址，都是 404。
- **项目成员看到的数字。** 新开 `isolatedContext` 为 `s_b` 的页面登录，打开 `/datasets/<id>`（不带 `version`）。按前提走下来，提交时的版本里有 `wave_001.csv` 和 `采集/ch1/a.csv` 两个文件，提交后又传了 `wave_002.csv`。所以"文件"一行写"2 个，共 X"，X 等于文件表里这两行"大小"之和，"当前版本"是前提里查出的版本码的前 12 位，文件表里是那两个文件，没有 `wave_002.csv`。`s_a` 打开同一地址是"3 个，共 Y"，Y 等于三行之和，比 X 多出 `wave_002.csv` 的 27 B，版本码不同，文件表里多一行 `wave_002.csv`（这个不带 `?version=` 的页面不标"提交后新增"，那个标记在上一步的版本视图里看）。两边各截一张图。

## Gotchas

- 数据集 id 依赖刚启动的空库；以 query.sh 读出的为准。
- 看版本时的 ZIP 只含那个版本；不带 `?version=` 时是全部文件。
