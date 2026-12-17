# 生成式 AI 学习助手的使用、核验与隐私

> 适用边界：面向使用 AI 学习助手的学生与自学者，讨论提问、核验、学术诚信、隐私与资料整理。本文是通用知识整理，不涉及具体后端接口、模型实现或视频识别功能；各机构规则与各服务商政策可能不同，使用前应以本校/本机构与所使用服务的现行说明为准。  
> 来源标注：关键结论以 [编号] 对应文末参考来源；实践建议与证据强度不足处单独说明。

## 目录

1. 核心原则
2. 好的提问结构
3. 让 AI 拆解学习计划时需要提供的上下文
4. 生成与事实：幻觉、引用与核验
5. 用本地知识库/原始资料增强回答
6. 学术诚信
7. 隐私与数据最小化
8. 对话记录与知识库文档的保存边界
9. 人工复核、纠错与追问方法
10. 课表/笔记/错题到任务的通用工作流
11. 术语与要点小结
12. 参考来源

## 1. 核心原则

- 生成式 AI 输出是概率性生成的文本，不自动等同于事实或权威结论；重要判断需要回到原始资料核验。[6]
- 人应保留最终判断权：从 UNESCO 的教育使用指南与 NIST 的 AI 风险管理框架来看，讨论 AI 辅助学习时都应考虑人的监督、透明度、隐私与公平使用，而不是把决策完全交给模型。[1][2][3]
- 对学习助手来说，最好的用途通常是：帮助梳理思路、生成练习、解释难懂概念、辅助整理资料；高风险事项（医疗、法律、财务、成绩评定）不应只依赖 AI 输出。

## 2. 好的提问结构

**结论**：给 AI 的请求越明确，越容易得到可检查的结果。常见的结构是“背景/目标/约束/输出格式”，但这属于提示实践，并非唯一标准格式。[4][5]

一个通用模板（应用建议）：

1. **背景**：我是谁、当前在学什么、已有哪些材料（只写必要信息，不写敏感信息）。
2. **目标**：希望 AI 完成什么（解释、出题、制定计划、检查逻辑、整理任务）。
3. **约束**：时间、字数、难度、必须依据的资料、不能做什么。
4. **输出格式**：表格、分步骤、先给问题清单、要求列出不确定项。
5. **核验要求**：要求标明依据、区分事实与推测、对不确定内容写“待确认”。

OpenAI 与 Anthropic 的提示文档都强调清晰说明任务、提供必要背景、给出示例/格式，并在需要时要求模型指出不确定性；这些是厂商实践文档，不能当作独立的实验效果证明。[4][5]

## 3. 让 AI 拆解学习计划时需要提供的上下文

**结论**：目标设定研究支持“具体、有一定难度且可反馈调整”的目标；把长期目标拆成可执行任务时，AI 只能基于你提供的信息工作，信息缺失会得到看似合理但不可执行的计划。[12]

建议至少提供：

- 你的基础/当前进度与薄弱点；
- 截止日期、每天可用时间、不可用时段；
- 课程的硬性要求（考试范围、作业形式、评分规则）；
- 任务偏好（每天几次、每次多久、需要休息日）；
- 优先级与不能妥协的约束；
- 希望的产出形式（任务清单、周计划、复习安排、检查表）。

执行原则（应用建议，不是“AI 自动可靠”）：

1. 先让 AI 列出它理解到的约束和需要确认的问题；
2. 要求把目标拆成“可在一个时间块内完成”的任务，并标注预计时长与依赖；
3. 用第 5、6 节的核验与学术诚信规则检查；
4. 最终由你确认计划，并根据实际执行情况调整。

## 4. 生成与事实：幻觉、引用与核验

**结论**：生成式语言模型可能生成看似流畅但与事实不符、或引用不存在的来源，这被称为“幻觉”；这是当前生成式 AI 的普遍问题，不能靠“看起来很专业”来判断正确。[6]

核验方法：

- 对事实性结论要求给出**可核验来源**（作者、标题、机构、链接或页码）；不要只接受“有研究表明”。
- 对 AI 给出的文献/链接/数据，**逐条打开原始来源核对**；AI 生成的文献引用可能是拼凑或伪造的，不能直接放进作业。[6]
- 把“生成内容”和“事实断言”分开；对于无法找到来源的内容，标注“待确认”，不要写成定论。
- 对数值、日期、法条、医学建议等高影响内容，使用多个独立来源交叉核对。
- 要求 AI 区分“资料中写明的内容”和“我的推测”，并列出假设与不确定性。

## 5. 用本地知识库/原始资料增强回答

**结论**：检索增强生成（RAG）先把与问题相关的原文片段检索出来，再让模型基于这些片段回答；它有助于减少凭空回答，但**不等于消除幻觉**，仍需要核对原文。[7][6]

使用本地知识库时的做法（通用建议）：

1. 先确认检索到的是哪份文档、哪一章节、哪一段；
2. 要求回答“只依据给出的片段”，并附来源/片段；资料中找不到就明确说“未找到”；
3. 打开原文档核对上下文，避免片段被断章取义；
4. 对版本、日期敏感的内容确认文档是否最新；
5. 不要把知识库文档中的个人信息、账号、密钥混入可共享文档。关于“本地”的隐私判断，还要看模型调用是否将问题与片段发送给外部服务，不能仅凭“文件在本地”推断全程离线。[2][11]

> 说明：检索词/语义检索、分块方式与阈值属于实现细节，本文不展开；“本地知识库”也无法自动保证内容正确，来源质量仍需人工筛选。

## 6. 学术诚信

**结论**：使用 AI 辅助学习是否允许、如何披露，取决于课程与学校规定；学术诚信的核心价值通常包括诚实、信任、公平、尊重与责任。[8]

- 使用前先查课程大纲、学校学术诚信页面与任课教师要求；不同学校/课程对 AI 工具的允许范围差别很大。[9][10]
- 允许的常见辅助：理解概念、生成练习题、检查语法、整理思路、查找资料线索（仍需核对）——具体是否允许以课程规定为准。[9]
- 通常需要避免或必须事先确认：把 AI 生成内容当作自己的原创提交、伪造引用、代替独立完成的考试/作业、绕过引用与致谢要求。[8][9]
- 若课程要求披露 AI 使用，应记录工具名称、用途、提示要点、输出如何修改与核验；不要隐瞒使用。
- AI 可能给出错误或带有偏见的解释；引用/使用前按第 4 节核验。[6]

## 7. 隐私与数据最小化

**结论**：只提供完成任务所必需的信息；不要把账号密码、API key、身份证号、银行卡号、健康隐私、他人未公开信息等输入到 AI 对话或知识库中。[11][2]

- 数据最小化原则：个人数据应限于必要范围（GDPR 第 5 条的数据最小化原则是一个可参考的规范框架；具体适用法域以你的所在地/学校规定为准）。[11]
- 输入前做脱敏：去掉姓名、学号、联系方式、住址、照片中的证件与人脸（除非任务确实需要且已获同意）。
- 不把密钥/令牌/密码粘贴给助手；如果已经输入，停止继续分享、按服务/系统流程删除或轮换。
- 了解服务商的数据使用与保留政策：是否用于训练、保留多久、是否人工审核、能否关闭；不同厂商和套餐可能不同，需查当前政策，不要仅凭“本地安装客户端”判断。[2]
- 本地知识库文档也要设权限；共享电脑/公共设备上的对话记录和文档需要退出账号或清理。

## 8. 对话记录与知识库文档的保存边界

- 对话可能被服务保存用于提供服务、审计或（在用户允许/政策规定时）改进模型；具体保留期限与用途要以服务当前政策为准，本文不能给出统一期限（**待确认**：各服务商的数据保留与训练使用条款）。[2]
- 建议你自行记录“哪些内容可以进入 AI、哪些不能”；对含个人信息的对话设置删除/不保存策略（如果服务提供）。
- 知识库文档：只收录你确认可以保存的资料；标注来源与更新时间；不要把个人隐私、内部未公开资料、版权受限的大段全文随意上传/共享。
- 若使用课程/学校账号，遵守学校的数据分类与 AI 使用规定。[1][9]

## 9. 人工复核、纠错与追问方法

1. **要求说明依据**：请列出结论所依赖的原文/页码/链接；没有来源的断言降级为“待确认”。[6]
2. **要求给出反例与边界**：询问“哪些情况下不适用”“最容易被误用的点是什么”。
3. **小步验证**：把复杂结论拆成可验证的小断言，逐个用原始资料检查。
4. **纠正而不是重开**：指出具体错误（例如“第 2 条把相关性说成因果”），要求只修改该点并说明修改理由。
5. **保持人类判断**：AI 的流畅表达不代表正确；对重要结论采用“AI 初稿 + 原始来源核验 + 自己重写”的流程。[2][6]

## 10. 课表/笔记/错题到任务的通用工作流

以下为通用学习流程（应用建议，不涉及任何具体接口）：

1. **采集**：准备课表、作业说明、笔记或错题图片/文字；先去掉姓名、学号、联系方式等隐私信息。
2. **让 AI 只做提取**：要求按“任务名称 / 截止日期 / 预计时长 / 所属科目 / 优先级 / 依赖条件”输出；找不到的字段写“未识别/待确认”，不要猜。
3. **人工对照原件**：检查日期、次数、章节、页码、老师要求；把识别结果与原始材料逐项对上。
4. **确认假设**：对于模糊要求（如“每天 8 次”是否含周末、截止到几点）先问清楚，再写入计划。
5. **纳入计划**：把任务拆成可执行步，安排到日历/清单；为估计留缓冲（参见“学习任务规划与时间管理”方向文档）。
6. **执行后复盘**：记录实际用时与偏差，修正下一次估计；错题按“重做—解释—间隔复习”处理（参见“阅读、记忆与主动学习”方向文档）。

## 11. 术语与要点小结

| 术语 | 含义 | 关键提醒 |
|---|---|---|
| 生成式 AI | 根据输入生成文本/图像等内容的模型系统 | 输出不是自动事实，需核验 [6] |
| 幻觉 | 模型生成不实或无法支撑的内容 | 文献、数字、引文尤其要查原来源 [6] |
| RAG | 检索相关资料后增强生成 | 帮助基于资料回答，但不保证无错 [7] |
| 提示词 | 给模型的指令与上下文 | 背景、目标、约束、格式越清楚，结果越可检查 [4][5] |
| 学术诚信 | 诚实、信任、公平、尊重、责任等学术价值 | 先查课程/学校 AI 使用规定 [8][9] |
| 数据最小化 | 只收集/提供必要的数据 | 不输入密码、密钥、敏感个人信息 [11] |

**要点小结**：把 AI 当“可质疑的助手”，不是权威；先给清楚上下文，再要求来源与不确定性；任何事实、引用、计划都回到原始资料核对；遵循课程规定与隐私边界；重要输出由你复核并负责。

## 12. 参考来源

1. UNESCO. *Guidance for generative AI in education and research*. 2023. [https://unesdoc.unesco.org/ark:/48223/pf0000386693](https://unesdoc.unesco.org/ark:/48223/pf0000386693)
2. NIST. *Artificial Intelligence Risk Management Framework: Generative Artificial Intelligence Profile* (NIST AI 600-1). 2024. [https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-generative-artificial-intelligence](https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-generative-artificial-intelligence)
3. NIST. *AI Risk Management Framework (AI RMF 1.0)*. 2023. [https://www.nist.gov/itl/ai-risk-management-framework](https://www.nist.gov/itl/ai-risk-management-framework)
4. OpenAI. *Best practices for prompt engineering with the OpenAI API*. [https://help.openai.com/en/articles/6654000-best-practices-for-prompt-engineering-with-the-openai-api](https://help.openai.com/en/articles/6654000-best-practices-for-prompt-engineering-with-the-openai-api)
5. Anthropic. *Prompt engineering overview / prompting best practices*（厂商文档，具体页面语言以站点当前版本为准）. [https://platform.claude.com/docs/zh-TW/build-with-claude/prompt-engineering/claude-prompting-best-practices](https://platform.claude.com/docs/zh-TW/build-with-claude/prompt-engineering/claude-prompting-best-practices)
6. Ji, Z. et al. Survey of Hallucination in Natural Language Generation. *ACM Computing Surveys*, 2023. DOI: [10.1145/3571730](https://doi.org/10.1145/3571730)
7. Lewis, P. et al. Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks. *NeurIPS 2020*. [https://arxiv.org/abs/2005.11401](https://arxiv.org/abs/2005.11401)
8. International Center for Academic Integrity (ICAI). *The Fundamental Values of Academic Integrity*. [https://www.academicintegrity.org/resources/fundamental-values/](https://www.academicintegrity.org/resources/fundamental-values/)
9. The University of Sydney. *Artificial intelligence and academic integrity*. [https://www.sydney.edu.au/students/academic-integrity/artificial-intelligence.html](https://www.sydney.edu.au/students/academic-integrity/artificial-intelligence.html)
10. Harvard University, Faculty of Arts and Sciences. *Generative AI Guidance*. [https://oue.fas.harvard.edu/faculty-resources/generative-ai-guidance/](https://oue.fas.harvard.edu/faculty-resources/generative-ai-guidance/)
11. European Union. *Regulation (EU) 2016/679 (GDPR)*, Article 5（数据最小化等原则）. [https://eur-lex.europa.eu/eli/reg/2016/679/oj](https://eur-lex.europa.eu/eli/reg/2016/679/oj)
12. Locke, E. A., & Latham, G. P. Building a Practically Useful Theory of Goal Setting and Task Motivation: A 35-Year Odyssey. *American Psychologist*, 57(9), 705–717, 2002. DOI: [10.1037/0003-066X.57.9.705](https://doi.org/10.1037/0003-066X.57.9.705)
