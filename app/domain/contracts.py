PROFILE = {
    "title": "枫骨扇样室·双语扇面样稿寻图",
    "summary": "折扇工坊以师傅汉字术语、拼音写法和外籍学徒英文昵称归并找图，按语义标签返回可借阅参考图编号。",
    "direction": "双语短语归一与词表覆盖",
    "object": "折扇样稿的纹样、版式和可借阅影像",
    "outcome": "原样图编号、命中术语与词表补录线索",
    "workflow": [
        "08:30 工坊档案员装载纹样、扇面布局、用纸材质和图版借阅范围。",
        "09:00 学徒以  tuán huā  或团花发起参考搜索，系统返回同一规范术语。",
        "09:15 使用描金、留边等限制词时，明确命中的最长保留短语和未识别词。",
        "10:00 教学组筛掉有借阅限制的图像，只给符合可复刻范围的编号。",
        "11:30 志愿者登记查询中的未覆盖词形，保留待审补词线索。",
        "15:00 档案员审定新别称时检查冲突，版本切换后重新验证借阅检索。",
    ],
}

RECORDS = [
    {"id": "FS-100", "type": "image", "title": "夹纱纸团花折扇", "image": "REF-TF-100-03",
     "motifs": ["round-floral", "reserved-edge"], "paper": "gauze", "status": "teaching"},
    {"id": "FS-110", "type": "image", "title": "渔樵斜折扇面", "image": "REF-YQ-110-02",
     "motifs": ["angler-woodcutter", "diagonal"], "paper": "cotton", "status": "teaching"},
    {"id": "FS-130", "type": "image", "title": "描金流水边", "image": "REF-LS-130-07",
     "motifs": ["gold-outline", "flowing-water"], "paper": "coated", "status": "teaching"},
    {"id": "FS-140", "type": "image", "title": "不对称团花金骨外借底稿", "image": "REF-RS-140-18",
     "motifs": ["round-floral", "gold-outline", "broken-symmetry"], "paper": "coated", "status": "restricted"},
    {"id": "FS-180", "type": "image", "title": "流水留边棉纸扇样", "image": "REF-LS-180-11",
     "motifs": ["flowing-water", "reserved-edge"], "paper": "cotton", "status": "teaching"},
]
TERMS = {
    "round-floral": ["团花", "tuan hua", "round floral"],
    "reserved-edge": ["留边", "预留边", "liu bian", "reserved edge"],
    "angler-woodcutter": ["渔樵", "yu qiao", "angler woodcutter"],
    "diagonal": ["斜折", "xie zhe", "diagonal"],
    "gold-outline": ["描金", "miao jin", "gold outline", "gold tracing"],
    "flowing-water": ["流水", "liu shui", "flowing water"],
    "broken-symmetry": ["不对称", "bu dui chen", "broken symmetry"],
}
POLICY = {"terms": TERMS, "min_match": 1, "required_status": "teaching"}
OTHER_POLICY = {**POLICY, "min_match": 2}
COMMANDS = {"record_lookup": "登记一次课堂找图及未识别词形",
            "approve_alias": "审定一个规范纹样的新别称"}
DEMOS = [
    ({"text": "tuán huā 留边"}, "FS-100"),
    ({"text": "gold outline liú shuǐ"}, "FS-130"),
    ({"text": "斜折 渔樵", "paper": "cotton"}, "FS-110"),
    ({"text": "dust spiral"}, None),
]
