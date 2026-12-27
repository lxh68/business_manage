"""客户画像四维字典与匹配权重。

来源：KULON 营销系统 app/core/dicts.py 白名单 + profile_templates.py 中文名。
权重按 KULON 三条电源产品线（明伟 MEAN WELL / 金升阳 MORNSUN / 英飞特 Inventronics）标注。
n8n 可开发客户推送只提供 industryKey / industryLabel，其余维度由人工建档或后续扩展字段提供。
"""

# 一、目标行业（11 项）
TARGET_INDUSTRIES = [
    "道路及公共照明",
    "室内及商业照明",
    "景观及亮化工程",
    "标示与显示设备",
    "LED应用",
    "智慧建筑及智能家居",
    "工业自动化",
    "太阳能发电工程",
    "新能源汽车应用",
    "医疗仪器及设备",
    "其他行业",
]

INDUSTRY_WEIGHT = {
    "道路及公共照明": 100,
    "室内及商业照明": 100,
    "景观及亮化工程": 95,
    "标示与显示设备": 95,
    "LED应用": 100,
    "智慧建筑及智能家居": 80,
    "工业自动化": 80,
    "太阳能发电工程": 75,
    "新能源汽车应用": 55,
    "医疗仪器及设备": 62,
    "其他行业": 40,
}

# 行业评级上限：工业/医疗等按“中高质量”定位，避免互动次数把评级推到 A
INDUSTRY_RATING_CAP = {
    "道路及公共照明": 97,
    "室内及商业照明": 97,
    "景观及亮化工程": 97,
    "标示与显示设备": 97,
    "LED应用": 97,
    "智慧建筑及智能家居": 84,
    "工业自动化": 84,
    "太阳能发电工程": 78,
    "新能源汽车应用": 72,
    "医疗仪器及设备": 80,
    "其他行业": 66,
}

# 二、目标企业类型（8 项）
COMPANY_TYPES = ["生产商", "制造商", "工程商", "贸易商", "分销商", "经销商", "零售商", "技术设计公司"]

COMPANY_TYPE_WEIGHT = {
    "生产商": 100,
    "制造商": 100,
    "分销商": 90,
    "经销商": 85,
    "工程商": 75,
    "贸易商": 75,
    "技术设计公司": 70,
    "零售商": 55,
}

# 三、目标产品（18 项，客户经营的产品线）
TARGET_PRODUCTS = [
    "LED电源", "开关电源", "电源配件",
    "低压电器", "低压电气", "断路器", "连接器", "KNX产品",
    "信号隔离变送器", "传感器", "工业控制器", "变频器", "电机类", "工业仪表",
    "太阳能产品", "电池", "万用表", "各类配件",
]

PRODUCT_WEIGHT = {
    "LED电源": 100,
    "开关电源": 100,
    "电源配件": 95,
    "信号隔离变送器": 85,
    "低压电器": 80,
    "低压电气": 80,
    "传感器": 70,
    "工业控制器": 70,
    "断路器": 70,
    "连接器": 65,
    "KNX产品": 65,
    "变频器": 65,
    "工业仪表": 65,
    "电机类": 60,
    "太阳能产品": 60,
    "电池": 50,
    "各类配件": 50,
    "万用表": 45,
}

# 四、目标应用场景（12 项）
APPLICATION_SCENARIOS = [
    "户外LED", "商业LED", "景观照明LED", "植物生长灯LED", "显示屏LED", "表盘LED",
    "电子设备制造", "工业自动化", "生产流水线", "医疗设备", "美容仪器", "机器人",
]

SCENARIO_WEIGHT = {
    "户外LED": 100,
    "商业LED": 100,
    "景观照明LED": 95,
    "植物生长灯LED": 90,
    "显示屏LED": 90,
    "表盘LED": 85,
    "电子设备制造": 75,
    "工业自动化": 75,
    "生产流水线": 70,
    "机器人": 60,
    "医疗设备": 55,
    "美容仪器": 50,
}

# ---------- n8n industryKey / industryLabel → 11 类目标行业 ----------
_INDUSTRY_KEYWORDS = [
    ("other-led", "LED应用"),
    ("led", "LED应用"),
    ("light", "室内及商业照明"),
    ("lamp", "室内及商业照明"),
    ("outdoor", "道路及公共照明"),
    ("public", "道路及公共照明"),
    ("landscape", "景观及亮化工程"),
    ("sign", "标示与显示设备"),
    ("display", "标示与显示设备"),
    ("smart-building", "智慧建筑及智能家居"),
    ("building", "智慧建筑及智能家居"),
    ("home", "智慧建筑及智能家居"),
    ("knx", "智慧建筑及智能家居"),
    ("automation", "工业自动化"),
    ("industrial", "工业自动化"),
    ("solar", "太阳能发电工程"),
    ("photovoltaic", "太阳能发电工程"),
    ("ev", "新能源汽车应用"),
    ("vehicle", "新能源汽车应用"),
    ("charging", "新能源汽车应用"),
    ("medical", "医疗仪器及设备"),
    ("health", "医疗仪器及设备"),
    ("other", "其他行业"),
]

_CN_INDUSTRY_KEYWORDS = [
    ("道路", "道路及公共照明"),
    ("公共照明", "道路及公共照明"),
    ("路灯", "道路及公共照明"),
    ("商业照明", "室内及商业照明"),
    ("室内照明", "室内及商业照明"),
    ("照明", "LED应用"),
    ("景观", "景观及亮化工程"),
    ("亮化", "景观及亮化工程"),
    ("显示", "标示与显示设备"),
    ("标示", "标示与显示设备"),
    ("标识", "标示与显示设备"),
    ("LED", "LED应用"),
    ("智能家居", "智慧建筑及智能家居"),
    ("智慧建筑", "智慧建筑及智能家居"),
    ("楼宇", "智慧建筑及智能家居"),
    ("工业自动化", "工业自动化"),
    ("自动化", "工业自动化"),
    ("太阳能", "太阳能发电工程"),
    ("光伏", "太阳能发电工程"),
    ("新能源", "新能源汽车应用"),
    ("汽车", "新能源汽车应用"),
    ("充电", "新能源汽车应用"),
    ("医疗", "医疗仪器及设备"),
    ("仪器", "医疗仪器及设备"),
]


def match_industry(industry: str = "", industry_key: str = "") -> str:
    """把 n8n / 手工行业的原始值归一到 11 类目标行业。"""
    key = (industry_key or "").strip().lower()
    text = (industry or "").strip()
    if key:
        for token, name in _INDUSTRY_KEYWORDS:
            if token in key:
                return name
    for token, name in _CN_INDUSTRY_KEYWORDS:
        if token in text:
            return name
    low = text.lower()
    for token, name in _INDUSTRY_KEYWORDS:
        if token in low:
            return name
    return "其他行业"


# 没有人工画像时，按行业推断典型企业类型 / 产品线 / 场景（仅用于评分，不写回客户档案）
def infer_profile(industry_name: str) -> dict:
    if industry_name in ("道路及公共照明", "室内及商业照明", "景观及亮化工程", "标示与显示设备", "LED应用"):
        return {
            "company_type": "生产商",
            "products": ["LED电源", "开关电源"],
            "scenarios": ["户外LED", "商业LED"] if industry_name != "标示与显示设备" else ["显示屏LED"],
        }
    if industry_name == "智慧建筑及智能家居":
        return {"company_type": "分销商", "products": ["KNX产品", "开关电源", "低压电器"], "scenarios": ["商业LED"]}
    if industry_name == "工业自动化":
        return {"company_type": "生产商", "products": ["开关电源", "信号隔离变送器", "工业控制器"], "scenarios": ["工业自动化", "生产流水线"]}
    if industry_name == "太阳能发电工程":
        return {"company_type": "工程商", "products": ["太阳能产品", "开关电源"], "scenarios": ["电子设备制造"]}
    if industry_name == "新能源汽车应用":
        return {"company_type": "制造商", "products": ["开关电源", "连接器"], "scenarios": ["电子设备制造"]}
    if industry_name == "医疗仪器及设备":
        return {"company_type": "生产商", "products": ["开关电源", "电源配件"], "scenarios": ["医疗设备"]}
    return {"company_type": "贸易商", "products": ["各类配件"], "scenarios": ["电子设备制造"]}
