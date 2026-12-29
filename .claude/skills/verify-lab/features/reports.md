# 周报：每周交一个压缩包，导师在线翻看其中的 PPT

`report-appearance` 学生端核对提交区、反馈和往期周报卡。导师端切换周次，核对未读卡片和已读清单中的姓名、文字周报标记与日期。手机从周次下拉框切换，电脑也可用前后箭头。Windows 在 100% 缩放下，用实际渲染字体核对中文优先为微软雅黑 UI。查看 1920 宽的多标签页，姓名和周报类型为 15px，日期和标签为 14px。

学生每周交一个 zip、7z 或 rar，传完就算已提交，以前没交的周在自己的格子里补交。导师按周看，未看的一份接一份往下翻，评语写在旁边。压缩包满 15 天删除，预览图和评语一直保留。规则见[笔记](../../../../.agents/notes/implemented/feature/2026-12-24-weekly-report-package.md)。

## Sub-features

- `reports-hand-in`：`s_a` 在「本周周报」把压缩包拖进去或点「选择压缩包」，显示文件名、大小和「交到 <日期>」，点 button「提交」，提示「已提交」，状态为「已提交」。文件名里的日期是以前某一周时，「交到」自动换成那一周，可以改。
- `reports-formats`：zip、7z、rar 都能交。`.tar` 当场提示「只收 zip、7z 和 rar」。有密码的提示「压缩包有密码，请去掉密码再交」，截断的或分卷中的一个提示「压缩包不完整，或是分卷中的一个，请重新压缩成一个文件」。选好的文件都还在。没有 PPT、没有 `01_周报` 的照收，回执旁有提示。
- `reports-preview`：交完先是一页淡紫色的轮廓，几秒后自己变成 PPT 里「研究成果」的一页，下面是本周任务，不用刷新。
- `reports-missed`：没交的周在「以前的周报」里占一格，写「<日期>」「未提交」。点它选文件，进度和文件名显示在格子里，传完原地变成卡片并标「迟交」，上面的本周不变。上传中点「取消上传」恢复成空白格。
- `reports-replace`：回执旁和单份周报页的 button「替换」直接选文件，留在当前页，状态回到「已提交」。提交时间不变。旧包的预览请求晚到时，文件名和下载地址仍指向新包，刚发出的评语仍能看到。
- `reports-leave`：上传中点菜单，先弹出「离开这一页」。选离开后上传停止，数据库里没有这份周报。
- `reports-week-board`：`adv` 打开周报页是已到截止日的最近一周（周六换周）。顶部「还有 N 份没看」、已阅 / 未看 / 未交的进度条和未交名单。周次下拉里写着哪一周还有几份没看，这周看完后按钮直接带过去。
- `reports-read-through`：点「开始看」，标题栏写「1 / N」。翻到最后一页就变「已阅」。点「下一位 <姓名>」只走未看的，顶栏始终只有一个周报标签，最后一份是「看完了，返回」。没翻到底就返回的仍是未看。
- `reports-comment`：写评语点「发送」，提示「评语已发送」，学生在首页卡片和通知里看到。写了一半点「下一位」先问，选「留下」时文字还在，仍是未看。放大图片翻到最后一页也算看完。
- `reports-replaced-meanwhile`：导师打开后学生替换压缩包，导师翻到底，提示「<姓名>刚替换了压缩包」，页面换成新的，仍是未看。改成写评语再试一次：评语保存，周报仍是未看。
- `reports-member`：导师选一个成员，看到他每周的卡片，顶部列出没交的周。点开一份，用「返回」、标签、浏览器后退、刷新四种方式回来，成员和周次都不变。
- `reports-owing`：导师点「N 人要交」，按身份分组勾选，「其他」默认不勾。取消一个学生后，他不在未交名单、不收提醒，自己的页面没有截止天数，仍然能交。
- `reports-remind`：点「提醒这 N 人」，提示「已提醒 N 人」，按钮变「已提醒」。同一天再发，提示「今天已经提醒过这些同学」。
- `reports-template`：导师在「周报设置」里「上传周报模板」，学生页出现「下载周报模板」，下载到的文件逐字节一致。没有模板时学生页没有这个按钮。
- `reports-scope`：`s_b`、`mgr`（学生 + 管理员）看不到 `s_a` 的周报，页面图片、PPT 和压缩包的地址都是 404，没有导师的视图和名单。
- `reports-old`：改版以前写的周报仍能打开，文字、引用的记录和附件只读，引用的数据版本仍锁着不能删文件。新实例里没有旧周报，先按下面「旧周报」造一份。
- `reports-damaged`：包能打开、但里面的 PPT 坏了，照收，不久显示「无法预览」，压缩包仍能下载，后面别人交的照常出预览。
- `reports-long`：交一份超过 60 页的 PPT，学生的「提示」和导师右侧的「压缩包」都写「PPT 有 75 页，只能预览前 60 页」，下载的 PPT 是完整的。换成短的以后提示消失。
- `reports-alone`：运维只开放周报。学生能交，导师能看和设置名单，旧周报里引用的记录只留文字、没有链接。

## How to get to it (user POV)

- 左侧「周报」（或「周报组会 → 周报」）。学生看到自己的页面，导师看到按周的页面，地址都是 `/reports`。
- 单份周报是 `/reports/<编号>`，从卡片、已阅列表、通知和搜索打开。

## Driving it with chrome-devtools MCP

前提：

- 刚启动的实例。`s_a` 本周没有周报。证据目录 `backend/var/verify-evidence/<日期>-reports/`。
- 预览、7z 和 rar 要有文档预览容器：`docker build -t phase-preview infra/ai-preview`，带 `--memory 900m --cpus 1 --read-only --tmpfs /tmp:size=256m,mode=1777 -v scratch:/scratch` 运行，后端设 `PHASE_AI_PREVIEW_URL`，再另开一个进程运行 `python manage.py process_packages`。没有容器时只能验证 zip 的提交、名单和评语，卡片停在等待预览。
- 压缩包自己做：一层 `<日期>_16W_学生甲/`，下面 `01_周报/<任意名>.pptx`。文件名 `学生甲_<本周六 8 位日期>_导波检测.zip`。

步骤：

- **交。** 以 `s_a` 登录，点「周报」，`upload_file` 选压缩包，点「提交」，用 `wait_for` 等「已提交」，再等卡片上出现图片。
- **看。** `isolatedContext` 为 `adv` 的页面登录，打开 `/reports?week=<本周一>`，点「开始看」，滚到最后一页，状态变「已阅」。写一句评语，点「发送」。
- **替换。** 回到 `s_a`，点「替换」选另一个包。导师页刷新后又是未看。
- **补交。** 用 `query.sh` 把 `s_a` 的 `reports_since` 改到两周前，刷新后点空白格交一份，导师在那一周看到「迟交」。
- **第二视角。** `bash .claude/skills/verify-lab/scripts/query.sh 'from reports.models import *; r = WeeklyReport.objects.get(owner__username="s_a", week_start="<本周一>"); print(r.status, r.package.preview, r.package.pages, ReportPackage.objects.filter(report=r).count(), list(r.feedback.values_list("content", flat=True)))'`，只有一行压缩包。
- **旧周报。** 先让 `s_a` 提交一条带原始数据文件的实验，再运行 `bash .claude/skills/verify-lab/scripts/query.sh 'from datetime import date; from django.core.files.base import ContentFile; from django.db import transaction; from django.utils import timezone; from datasets.versions import pin_versions; from research.models import Experiment; from reports.models import *; e = Experiment.objects.filter(owner__username="s_a", status="submitted", dataset__isnull=False).latest("id"); r = WeeklyReport.objects.create(owner=e.owner, week_start=date(2026, 11, 2), status="submitted", submitted_at=timezone.now(), goals="旧目标", done="旧进展", findings="旧发现", next_plan="旧计划", data_versions=transaction.atomic(pin_versions)([e.dataset], e.owner)); r.experiments.add(e); r.datasets.add(e.dataset); ReportFile(report=r, name="旧附件.txt", size=3, uploaded_by=e.owner).file.save("旧附件.txt", ContentFile(b"old")); print(r.pk)'`，打开 `/reports/<编号>`。
- **到期。** 把 `uploaded_at` 改到 16 天前，运行 `python manage.py process_packages --once`，压缩包和 PPT 的下载没有了，图片还能翻。

## Gotchas

- 导师页周六才换周。周一到周五交的本周周报，要在周次下拉里选到本周才看得到。
- 新实例里的学生从当天这一周起要交，以前的周不会显示成未交。
- 「没翻到底仍是未看」要用长一点的 PPT 验证，只有一两页的一打开就到底了。
