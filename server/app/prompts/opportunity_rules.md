# 商机判断准则 · 产品体系与判定规则

> 日期：2026-12-01（修订：新增 A/B/C/D 硬性分级）　｜　适用范围：客户邮件回复、WhatsApp 聊天、询盘表单

## 零、最高优先级：客户意向分级（必须严格执行）

**只采信两类内容**：客户来信正文、客户在 WhatsApp 里的发言。
业务员单方面发出的开发信、产品目录、报价推送，**不构成客户意向**，不能作为判级依据。

### A 类（高意向 / 准成单）
命中任意 2 条即可：明确采购数量；明确交期/物流/运费；索要 PI/付款条件/银行信息；确认具体型号规格并问是否有现货。

### B 类（中高意向 / 潜在商机）
有采购需求但在比价/评估/测试阶段：明确要买但先看价格；说明具体应用场景；询问技术细节、认证（CE/UL）、规格书；提及竞争对手。

### C 类（低意向 / 过路询价）
没有购买动作：只问价格，无数量、无交期、无场景；群发模板询盘；邮件只有一句话；只要目录/价格表。

### D 类（无效 / 垃圾）
垃圾/钓鱼邮件；完全无关行业；明确拒绝（not interested / no need / remove me）；离职、退信、系统自动回复（out of office / auto reply）；同行反向推销（we supply / add us to your supplier list）；SEO、建站、广告推销。

**硬规则**：
0. **双向互动**：必须同时存在"客户发言"和"我方回应"（WhatsApp 或邮件任一渠道）；只有客户单方面发消息、我方从未回复的，**不是商机**。
1. 客户来信只有自动回复/休假/退订 → **D**。
2. 只有"请发目录/价格表" → **C**。
3. 老客户（有历史订单）由系统固定为 A，不参与本判定。
4. 判定为 D 时，`nextAction` 必须是 `archive`，`score` 低于 20。

---

> 目的：从客户原话里判断「有没有真实商机」，并要求客户明确**产品种类 / 型号 / 参数 / 数量**四类信息。
> 数据来源：当前系统真实报价库与行业映射（`src/lib/price-catalog.mjs`、`src/lib/industry-products.mjs`、`src/lib/industry-map.mjs`），非外部资料。

---

## 一、本系统的产品体系（真实数据）

### 1.1 规模

| 项 | 数值 |
|---|---|
| 报价型号 | **1334 个** |
| 系列前缀 | **196 个** |
| 库存状态 | **1334 / 1334 全部 In Stock**（报价库口径，非实时库存） |
| 报价日期 | 2026-08-29（数据源 `.local_docs/pricing/Kulon最新报价_20260829.md`） |
| 行业分类 | **17 类**（英文 key + 英文 label） |
| 每个型号的字段 | `model` 型号、`family` 系列、`sourcePrice`/`costPrice`/`marketingPrice` 价格、`currency`、`emailPrice` 邮件外币价、`quoteDate` 报价日、`availability` 库存标记 |

> ⚠️ **重要事实**：系统内**只存了型号 + 价格 + 库存标记，没有结构化的产品参数**（功率、电压、IP 等级等都没有单独字段）。判断商机时要的参数，只能靠**型号命名规则解析**，或让客户自己说明。

### 1.2 型号命名规则（判断商机的核心工具）

MEAN WELL 型号自带信息，看懂命名就能从客户随口一句型号里提取参数：

```
系列 - 功率 - 输出电压 [后缀]
```

| 实例 | 拆解 | 可读出 |
|---|---|---|
| `LRS-350-24` | LRS / 350 / 24 | 机壳型工业电源，350W，24V 输出 |
| `HLG-240H-48A` | HLG / 240H / 48 / A | 防水 LED 驱动，240W，48V，A=三合一调光 |
| `ELG-100-24AB` | ELG / 100 / 24 / AB | 恒压恒流 LED 驱动，100W，24V，AB=调光+辅助输出 |
| `XLG-100-24-A` | XLG / 100 / 24 / A | 经济型 LED 驱动，100W，24V，A=调光 |
| `IRM-30-12` | IRM / 30 / 12 | 开放式板载电源，30W，12V |
| `GST60A12-P1M` | GST / 60 / A / 12 / P1M | 桌面适配器，60W，12V，P1M=DC 插头规格 |
| `PWM-120-24DA2` | PWM / 120 / 24 / DA2 | 恒流调光驱动，120W，24V，DA2=DALI/推按调光 |
| `KNX-20E-640` | KNX / 20E / 640 | KNX 总线电源，**640mA** 总线电流 |
| `DRDN20-24` | DRDN / 20 / 24 | 冗余二极管模块，20A，24V |
| `DUPS20` | DUPS / 20 | 直流 UPS，20A |
| `NPB-1200-24` | NPB / 1200 / 24 | 电池充电器，1200W，24V |

**关键后缀含义**：

| 后缀 | 含义 | 对商机的意义 |
|---|---|---|
| `A` / `AB` / `D` / `DA` / `DA2` | 调光方式（三合一 / 辅助输出 / DALI） | 客户提到调光 → 项目确定性高 |
| `N`（如 `HDR-100-12N`） | 窄面宽机型 | 机柜空间受限的项目 |
| `IP67` / `IP65` | 防护等级（HLG/XLG 系列） | 户外照明项目 |
| `-P1M` / `-R7B` | DC 插头规格 | 适配器替换单 |
| `H`（如 `HLG-240H`） | 高压/高功率版本 | 区分具体规格 |

### 1.3 六大品类（按报价库 `FAMILY_RULES` 归类）

| # | 品类 | 代表系列 | 典型参数维度 |
|---|---|---|---|
| 1 | **机壳型工业电源（Enclosed）** | LRS、RSP、HRP、MSP、CSP、ERP、SE | 功率 15–3000W、输出电压 5/12/15/24/27/36/48V、单路/多路、PFC、效率 |
| 2 | **导轨电源（DIN Rail）** | HDR、NDR、MDR、XDR、SDR、EDR、DRP、DRS、DRC、DRH、DRDN | 功率 15–960W、35mm 导轨、冗余/缓冲模块、DC-UPS |
| 3 | **LED 驱动（LED Driver）** | HLG、ELG、XLG、HBG、HVG、HVGC、NPF、LPF、LPV、PWM、LCM、PLC、PLN、LDH、PCD、XLC、XLN、LDDS | 功率 6–1500W、恒压(CV)/恒流(CC)、调光（0-10V/PWM/DALI/推按）、IP65/IP67、效率 |
| 4 | **适配器（Adapter）** | GST、GSM、AD、APC、APV、GS | 功率 18–280W、输出电压、DC 插头型号、桌面式/插墙式 |
| 5 | **开放式板载电源（Open Frame）** | IRM、MPM、MFM、EPP、EPS、MPS、PMP、RPS、LOP | 功率 1–1000W、PCB 安装、低纹波、医疗认证（2×MOPP） |
| 6 | **UPS / 备电 / 充电** | DUPS、DPU、DBU、DBUF、NPB、DR-UPS | 电流或功率、电池组电压、充电曲线 |

**另有专门品类**（量少但存在）：

| 品类 | 系列 | 说明 |
|---|---|---|
| DC-DC 转换器 | SD、RSD、RSDW、DDR、DDRH、WDR、NTS、SKM、SKMW、SPBW、DKMW | 宽输入范围、隔离/非隔离 |
| KNX 总线电源 | **KNX-20E-640、KNX-40E-1280**（仅 2 个型号） | 必须与导轨电源搭配报价，否则卡片太空 |
| 逆变器 | TS、NTS、TN | 离网/车载 |
| 太阳能 | SPV、SPU、SPAN | 光伏配套 |

> ⚠️ **PLC 陷阱（务必写进规则）**：MEAN WELL 的 **`PLC` 系列是 LED 驱动电源**，不是工业 PLC 可编程控制器。客户问 "PLC power supply" 可能指两种东西——按型号判断：`PLC-30-24` / `PLC-100-24` 是 LED 驱动；客户说 "PLC controller / Siemens / Mitsubishi PLC" 则是工业控制器，不在我方主推范围（但可作为 system-integrator 行业的搭配线索）。

### 1.4 参数清单：哪些能解析、哪些必须问客户

| 参数 | 能否从型号读出 | 判断商机时怎么处理 |
|---|---|---|
| **型号** | ✅ 直接 | 最高价值信号，命中报价库即可报价 |
| **功率（W）** | ✅ 型号中段数字 | `LRS-350` → 350W |
| **输出电压（V）/ 电流（mA）** | ✅ 型号末段 | `-24` → 24V；KNX 为 mA |
| **恒压 / 恒流** | ⚠️ 部分（系列决定，如 HLG 支持 CV+CC） | 需按系列知识判断 |
| **调光方式** | ✅ 后缀（A/AB/D/DA） | 影响选型，是项目信号 |
| **防护等级 IP** | ⚠️ 系列决定（HLG/XLG=IP67） | 客户说"户外/防水"即视为匹配 |
| **输入电压范围** | ❌ 需规格书 | 让客户说明 AC/DC、单相/三相、电压 |
| **认证要求** | ❌ 需规格书 | 客户提到 UL/CE/ENEC/CB/医疗认证 = 强信号 |
| **工作温度** | ❌ 需规格书 | 客户提到高温/低温环境 = 项目信号 |
| **尺寸 / 安装方式** | ⚠️ 部分（N 后缀=窄面宽） | 客户提到机柜空间 = 项目信号 |
| **数量 / MOQ** | ❌ 必须问 | 商机分级的核心变量 |

### 1.5 17 个行业 → 重点推荐系列

| # | 行业（英文 key） | 重点系列 | 该行业最常问的参数 |
|---|---|---|---|
| 1 | Military & defense（**排除自动发送**） | SD/RSD/DDR/RSP/UHP | 仅保守场景 |
| 2 | Medical instruments & equipment | RPS/MPM/MFM/MSP/EPP/LOP/IRM/NGE | 漏电流、2×MOPP 认证、体积 |
| 3 | Signage & display | LPV/LPF/NPF/APV/APC/XLC/PCD | 12V/24V 恒压、超薄、单价 |
| 4 | Road & public lighting | HLG/XLG/HBG/HVG/ELG | IP67、防雷、寿命 |
| 5 | Landscape & architectural lighting | HLG/HEP/HVGC/ELG/XLG/XBG/LDDS | 高防护、宽功率、调光 |
| 6 | Indoor & commercial lighting | ELG/LPF/XLC/XLN/LCM/LDH/PCD | 无频闪调光、超薄 |
| 7 | Other LED applications | ELG/HLG/PWM/LCM/XLC/XLN/PLD | 调光方式、输出模式 |
| 8 | Solar power engineering | NTS/SPV/SD/RSD/UHP/HEP/NPB/TS | 逆变、DC-DC、高效率 |
| 9 | New energy vehicles | NPB/NTS/SD/RSD/DDR/NCP | 充电、DC 转换 |
| 10 | Telecom & transmission | RSP/UHP/SD/RSD/DDR/WDR/SDR/NTS | 宽直流输入、效率 |
| 11 | Security & surveillance | LRS/RS/HDR/NDR/GST/LPV/APV/NPB | 稳定 12V/24V、导轨 |
| 12 | Smart building & home automation | KNX/HDR/NDR/MDR/XDR/LRS | KNX 总线电流、导轨 |
| 13 | Test & measurement instruments | IRM/EPS/EPP/MFM/MPM/RPS/PMT/LOP | 低纹波、低噪声、小体积 |
| 14 | Machine & equipment automation | LRS/RSP/UHP/HRP/SE/SD/RD/DDR | 抗振动、宽温、稳定输出 |
| 15 | System integrators | HDR/NDR/SDR/LRS/RSP/UHP/NTS/DUPS | 品类齐全、机柜安装 |
| 16 | Industrial automation | HDR/NDR/MDR/XDR/SDR/LRS/RSP/UHP/HRP/NSP | 导轨、高效率、PFC |
| 17 | Other industries | LRS/RSP/HDR/GST/IRM/NDR/UHP | 通用可靠性 |

---

## 二、什么是商机

### 2.1 定义

> **商机 = 有采购意图 + 有具体产品指向 + 有可执行的下一步（报价/样品/技术确认）的对话。**

三者缺一不可：
- 只有"感兴趣"没产品 → 是线索，不是商机
- 有型号但明显是同行套价 → 是询价，不是商机
- 有需求但无数量无时间 → 是潜在商机（B 级），需要补信息

### 2.2 五个判定要素

| # | 要素 | 具体表现 | 缺失时的动作 |
|---|---|---|---|
| **1** | **产品/型号** | 报了具体型号（`LRS-350-24`）；或报了品类+参数（"24V 350W enclosed power supply"）；或报了应用场景（"outdoor LED driver IP67"） | 回复请客户给出型号或参数（V/W/用途） |
| **2** | **数量** | 明确台数、年用量、MOQ 询问、项目规模 | 问"预计数量 / 年用量" |
| **3** | **时间** | 交期要求、项目节点、替换现供应商、招标时间 | 问"需要什么时候到货" |
| **4** | **角色/公司** | 公司业务可对应（制造商/工程商/系统集成商/分销商），有公司域名邮箱 | 查公司官网确认身份 |
| **5** | **落地场景** | 用在什么设备/项目上（照明工程、机柜、医疗设备…） | 问应用场景以匹配行业与系列 |

### 2.3 分级与处理动作

| 级别 | 判定条件 | 分数 | 动作 |
|---|---|---|---|
| **A · 明确商机** | 有**具体型号或明确参数** + 有数量 + 有公司身份 | ≥ 70 | 24 小时内人工回复报价（含价格/交期/认证） |
| **B · 潜在商机** | 有型号或参数，但缺数量或时间 | 45–69 | 标准跟进：先给选型建议 + 索要缺失信息（数量/交期） |
| **C · 弱线索** | 只有品类兴趣（"你们做电源吗"），无型号无参数 | 20–44 | 培育：发产品目录/行业方案，标注待激活 |
| **D · 无效 / 转人工** | 命中负向信号，或信息自相矛盾 | < 20 | 不进商机池，转人工判断或直接归档 |

**硬规则（不看分数直接判 D）**：
- 求职、招聘、实习申请
- 同行/贸易商**向我方推销**产品（他们是卖家）
- 索要免费样品但拒绝提供公司与用途
- 纯广告、SEO 推广、网站建设推销
- 投诉、索赔、退订请求
- 军用/国防相关（按现行口径排除自动流程，转人工）
- 明显钓鱼（要求点击链接验证账号、付款信息异常）

---

## 三、判定信号词库

### 3.1 正向信号（按强度排序）

| 强度 | 信号 | 中/英示例 |
|---|---|---|
| **极强** | 明确型号 | "LRS-350-24"、"HLG-240H-48A"、"GST60A12-P1M"、"need 50 pcs of NDR-120-24" |
| **极强** | 数量 + 单价询问 | "price for 500 pcs"、"quotation for 200 units"、"what's your MOQ" |
| **强** | 具体参数组合 | "24V 350W enclosed"、"IP67 150W dimmable driver"、"12V 5A adapter" |
| **强** | 采购动作词 | "quotation"、"quote"、"PI"（形式发票）、"proforma"、"sample order"、"trial order"、"purchase order"、"PO" |
| **强** | 交期/项目节点 | "lead time"、"delivery by"、"need it before"、"project starts"、"tender"、"bid" |
| **中** | 替换/对标 | "replace Mean Well"、"alternative to"、"cross reference"、"currently using XXX" |
| **中** | 认证/合规要求 | "UL certified"、"CE"、"ENEC"、"CB report"、"medical 2×MOPP"、"ATEX" |
| **中** | 应用场景 | "for street lighting"、"for our control cabinet"、"for LED signage"、"for EV charger" |
| **中** | 分销/代理意向 | "distributor"、"reseller"、"stockist"、"annual volume" |
| **弱** | 泛兴趣 | "interested in"、"please send catalog"、"do you supply"、"tell me more" |

### 3.2 负向信号（命中即降级或判 D）

| 类型 | 示例 |
|---|---|
| 求职 | "looking for a job"、"resume attached"、"internship"、"hiring" |
| 反向推销 | "we supply…"、"we are a manufacturer of…"、"our factory can offer…"、"please add us to your supplier list" |
| 免费样品钓鱼 | "free samples only"、"send 10 pcs free" 且无公司与用途 |
| 广告 | "SEO services"、"website design"、"we can rank your site" |
| 投诉/索赔 | "complaint"、"damaged"、"refund"、"claim"（除非是自家订单售后，转人工） |
| 退订 | "unsubscribe"、"remove me"、"stop emailing" |
| 军用 | "military"、"defense project"、"weapon"、"armed forces" |
| 疑似诈骗 | 要求改收款账户、加密钱包、异常急迫+异常付款方式 |

### 3.3 型号识别（可直接落地为正则）

```regex
\b(HLG|ELG|XLG|HBG|HVG|HVGC|XBG|NPF|LPF|LPV|PWM|LCM|PLC|PLN|LDH|PCD|XLC|XLN|LDDS|LRS|RSP|HRP|MSP|CSP|ERP|ERPF|SE|HDR|NDR|MDR|XDR|SDR|EDR|DRP|DRS|DRC|DRDN|DRH|GST|GSM|AD|APC|APV|IRM|MPM|MFM|EPP|EPS|MPS|PMP|RPS|LOP|SD|RSD|RSDW|DDR|DDRH|WDR|NTS|NPB|TS|TN|SPV|SPU|SPAN|DUPS|DPU|DBU|DBUF|KNX|SKM|SKMW|SPBW|DKMW)\s*[-–]?\s*\d+[A-Z]?([-–]\d+(\.\d+)?)?([-–]?[A-Z0-9]+)*\b
```

命中后**必须回查报价库**：
- 命中 → 可直接报价，商机权重最高
- **未命中但系列存在** → 商机仍成立（可能是其他功率/电压规格），标注「需人工核价」
- 系列都不认识 → 让客户提供清晰型号或参数

### 3.4 数量识别

```regex
(\d{1,6})\s*(pcs|pieces|units|sets|ea|qty|台|个|只|套)
|(qty|quantity|moq)\s*[:：]?\s*(\d{1,6})
|(\d{1,6})\s*(k|K)\s*(pcs)?        # 5K = 5000
```

数量分级：`1–9` 样品/试单 → `10–99` 小批 → `100–999` 常规 → `≥1000` 大单（优先级最高）

---

## 四、评分卡（100 分制）

| 维度 | 分值 | 评分细则 |
|---|---|---|
| **产品指向** | 35 | 命中报价库具体型号 = 35；系列对但型号不全 = 25；品类+参数组合 = 18；仅品类 = 8；无产品信息 = 0 |
| **数量信息** | 25 | 明确数量 ≥1000 = 25；100–999 = 20；10–99 = 15；1–9 = 10；只问 MOQ = 8；无 = 0 |
| **时间要求** | 15 | 明确交期/项目节点 = 15；"尽快" = 8；无 = 0 |
| **角色与公司** | 15 | 公司域名邮箱 + 行业匹配 = 15；免费邮箱但公司名可查 = 10；仅个人 = 5；无法确认 = 0 |
| **场景匹配** | 10 | 明确应用场景且落在 17 行业内 = 10；模糊 = 5；无 = 0 |

**总分判定**：≥70 判 A；45–69 判 B；20–44 判 C；<20 判 D（同时检查负向信号一票否决）

---

## 五、渠道差异（邮件 vs WhatsApp）

| 维度 | 邮件回复 | WhatsApp |
|---|---|---|
| 信息密度 | 高，常有签名/公司/职位 | 低，短句、语音、图片 |
| 典型信号 | 引用原邮件型号、附件规格书、PO | "price?"、"this model"、发产品照片、语音报数量 |
| 需额外处理 | 解析引用内容与附件名 | 解析图片（型号标签/铭牌）、语音转文字 |
| 身份可信度 | 看域名 | 看是否已存联系人、国家码 |
| 判定放宽 | 按标准评分 | **产品指向可放宽 10 分**（图片/语音已指明型号），但**身份维度从严**（易被冒用） |

WhatsApp 特有正向信号：
- 发产品铭牌照片 / 现有电源照片 → 视为"明确型号"（需 OCR 或人工确认）
- 发项目现场照片（灯杆、机柜）→ 视为"场景匹配"
- 直接问 "deliver to <国家/城市>" → 视为"时间+场景"信号

---

## 六、特殊规则

| # | 规则 | 原因 |
|---|---|---|
| 1 | **PLC 歧义**：`PLC-30-24` 是 LED 驱动；客户说 "PLC controller / 西门子 / 三菱" 属工业控制器，不算我方主推型号 | 历史上误配过报价卡 |
| 2 | **军用一律不自动处理**，转人工 | 出口管制与合规 |
| 3 | **型号不在报价库**不算无效商机，标注「需人工核价」 | 报价库只覆盖 1334 个型号，MEAN WELL 实际型号远多于此 |
| 4 | **不主动报价格给陌生泛询**，先确认型号+数量 | 避免同行套价、避免价格外泄 |
| 5 | **客户提非电源品类**（连接器、断路器、PLC、HMI、变频器、传感器、电池、光伏组件）→ 记为「搭配销售线索」，商机成立但标注 `crossSell`，不承诺报价 | 系统内这些只有品类名（`lines` 字段），无型号无价格 |
| 6 | **KNX 单独报价无意义**，必须配导轨电源一起 | 报价库仅 2 个 KNX 型号 |
| 7 | **金额未知时不估总额**，只记数量与型号 | 避免虚高商机金额影响排序 |

---

## 七、输出结构（建议系统落地格式）

```json
{
  "opportunityLevel": "A | B | C | D",
  "score": 0,
  "scoreBreakdown": {
    "product": 0, "quantity": 0, "timeline": 0, "identity": 0, "scenario": 0
  },
  "signals": {
    "models": ["LRS-350-24"],
    "modelsInCatalog": ["LRS-350-24"],
    "modelsNotInCatalog": [],
    "series": ["LRS"],
    "quantity": 500,
    "quantityText": "500 pcs",
    "timeline": "by end of Q1",
    "certifications": ["UL"],
    "application": "control cabinet for packaging line",
    "industryKey": "machine-automation",
    "crossSell": [],
    "negativeSignals": []
  },
  "missingInfo": ["annual volume", "target price"],
  "nextAction": "reply_quote | ask_details | nurture | manual_review | archive",
  "reason": "客户明确型号 LRS-350-24 与 500 pcs 数量，公司域名邮箱，应用为包装线控制柜，属 machine-automation 行业，判定 A 级商机"
}
```

**字段说明**：
- `industryKey` 必须落在 17 类内（见 §1.5），否则用 `other-industry`
- `crossSell` 记录非电源品类提及（连接器/断路器/控制器等）
- `missingInfo` 直接驱动下一封回复的问句
- `nextAction` 与 §2.3 的动作表一一对应

---

## 八、判定示例

### 示例 1：A 级商机

> "Hi, we need 500 pcs of LRS-350-24 for our packaging machine project. Can you quote with UL certificate and lead time to Vietnam? Our company is ABC Automation."

判定：
- 型号命中报价库 `LRS-350-24` → 产品 35
- 数量 500 → 25
- 交期/项目 → 15
- 公司 + 行业（machine-automation）→ 15
- 场景（包装机）→ 10
- **合计 100 → A 级**；`missingInfo: ["target price"]`

### 示例 2：B 级商机

> "Do you have 24V 150W power supply for outdoor LED lighting? IP67 preferred."

判定：
- 参数组合（24V/150W/IP67/户外）→ 18
- 无数量 → 0
- 无时间 → 0
- 免费邮箱，无公司 → 5
- 场景明确（road-public-lighting / landscape）→ 10
- **合计 33 → C**，但产品指向明确，实际处理按 **B**（人工判断优先），下一封问：数量、目标市场、认证要求

> 说明：评分卡是辅助，**产品指向明确时允许人工上调一级**。

### 示例 3：D 级（无效）

> "We are a factory producing power supplies, please add us to your supplier list. We can offer better price."

判定：
- 命中负向信号「反向推销」→ 一票 **D**，转人工归档

---

## 九、与现有系统的衔接

| 现有能力 | 可直接复用 |
|---|---|
| 17 类行业归类（`industry-map.mjs`） | 商机的 `industryKey` 直接取这里，保证统计口径一致 |
| 报价库 1334 型号（`price-catalog.mjs`） | 型号命中校验 + 报价触发 + `availability` 判断能否立即报 |
| 行业→系列映射（`industry-products.mjs`） | 客户只给品类时，用它推荐 3–6 个系列作为选型建议 |
| 收件箱（`inbox.sqlite` + IMAP） | 邮件原文来源，可作为商机判定的输入 |
| 可开发客户（打开/点击库） | 商机池与"高互动客户"交叉，优先级更高 |

**建议落地方式**：把本准则转成提示词 + 输出 JSON schema，对每封客户回信 / WhatsApp 消息跑一次判定，结果落一张 `opportunities` 表（客户ID、级别、分数、型号、数量、缺失信息、下一动作、判定时间），控制台加一个商机看板按级别和行业排序。

---

## 十、一页速查

```
有型号或明确参数？
  ├─ 否 → 只有品类兴趣 → C 级，问参数
  └─ 是
      ├─ 有数量 + 有公司身份 → A 级，24h 内报价
      ├─ 缺数量或缺时间 → B 级，先给选型再问数量
      └─ 命中负向信号 → D 级，转人工/归档
```

**三句话记住**：
1. 型号是硬通货，参数是替代品，品类只是线索。
2. 没有数量的商机，永远只能算 B。
3. 反向推销、求职、军用、广告——不看分数，直接 D。
