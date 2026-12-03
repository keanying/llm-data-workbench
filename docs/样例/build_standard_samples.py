"""生成 ai-label/2.0 样例：docs/样例/标准JSON_五个数据集.json 和对应的微调样本。

    python docs/样例/build_standard_samples.py

raw 一律按真实 L1 结构（交付表 / 原始数据字典的字段，字段名和层级不改）；手头没有原值的字段置 null，并写在 meta.notes 里。
感知的字符区间由 locate() 从原文算出，图片 bbox 按原图人工标注（0~1000 归一化）。生成后逐条 validate，不通过直接报错。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from workbench.services.labeling import standard as S  # noqa: E402

OUT = ROOT / "docs" / "样例"
IMG_A = "https://dimg04.c-ctrip.com/images/1mh6c12000h7w8zjk3C96_W_640_10000.jpg?proc=autoorient"
IMG_B = "https://dimg04.c-ctrip.com/images/0EQ0d12000e4zfo527B1A_W_640_10000.jpg?proc=autoorient"
LABELED_AT = "2026-12-03 10:00:00"
MODEL = "（样例：按标注规则人工撰写）"


def P(pid, media, aspect, desc, bbox=None, quote=None, text=None, whole=False, clarity="清晰"):
    """一条感知。quote + text → 自动算字符区间。"""
    p = {"id": pid, "media": media, "aspect": aspect, "desc": desc}
    if bbox:
        p["region"] = {"bbox": bbox}
    elif quote is not None:
        p["region"] = {"char": S.locate(text, quote)}
        p["quote"] = quote
    else:
        p["region"] = {"whole": True}
    p["clarity"] = clarity
    return p


def ev_p(*ids):
    return [{"type": "perception", "ref": i} for i in ids]


def ev(t, ref, quote=None):
    return {"type": t, "ref": ref, **({"quote": quote} if quote is not None else {})}


def rule(ref, quote):
    return {"type": "rule", "ref": ref, "quote": quote}


def step(no, title, content, evidence):
    return {"no": no, "stage": S.STAGES[no - 1], "title": title, "content": content, "evidence": evidence}


def meta(task, key, rid, origin, confidence, difficulty, tags, notes=None, prompt_version=None):
    m = {"dataset": S.DATASET[task], "model": MODEL, "prompt_version": prompt_version or f"{S.DATASET[task]}_v2",
         "labeled_at": LABELED_AT, "confidence": confidence,
         "watermark": {"dataset": S.DATASET[task], "key": key, "run_id": "样例"},
         "source_record_id": str(rid), "origin": origin, "difficulty": difficulty, "tags": tags}
    if notes:
        m["notes"] = notes
    return m


def finish(x, checks):
    x["modalities"] = S.modalities_of(x)
    x["quality"] = {"needs_review": False, "flags": [], "checks": checks}
    x["quality"]["checks"] = checks + S.mm_checks(x)
    order = ["schema", "sample_id", "task", "task_name", "modalities", "raw", "raw_hidden", "prelabel", "media", "perception", "reasoning",
             "output", "quality", "meta"]
    return {k: x[k] for k in order}


def base(task, sid):
    return {"schema": S.SCHEMA_VERSION, "sample_id": sid, "task": task, "task_name": S.TASK_NAME[task], "raw_hidden": [], "prelabel": None,
            "media": [], "perception": []}


# ================================================================ IMG ① 选中
def img_match():
    x = base("IMG", "imgl_PFTSCE01001756_2565650886173364356_v1")
    x["raw"] = {"record_id": "img_PFTSCE01001756_2565650886173364356", "poi_id": 75599, "poi_name": "天坛公园", "scenic_id": "PFTSCE01001756",
                "scenic_name": "天坛公园", "image_url": IMG_A, "lon": None, "lat": None, "province": "北京市", "city": "北京市", "district": "东城区",
                "total_count": None, "review_id": 199772665, "image_id": 2565650886173364356, "width": 1736, "height": 2312,
                "collect_time": None, "data_source": "OTA-图片爬取", "is_modified": 0}
    x["raw_hidden"] = S.IMG_HIDDEN
    x["prelabel"] = {"candidates": [
        {"no": "A", "scenic_id": "PFTSCE01001756", "name": "天坛公园", "region": "北京市", "main_type": "历史文化", "sub_type": "古代祭祀建筑群型",
         "core": "祈年殿", "desc": None},
        {"no": "B", "scenic_id": "PFTSCX00001462", "name": "美岱召旅游区", "region": "内蒙古自治区包头市", "main_type": "历史文化", "sub_type": "古建筑宗教型",
         "core": "大雄宝殿、琉璃殿", "desc": None},
        {"no": "C", "scenic_id": "PFTSCB01005301", "name": "滨州魏氏庄园景区", "region": "山东省滨州市", "main_type": "历史文化", "sub_type": "古建筑民居型",
         "core": "明清四合院、城垣", "desc": None}]}
    x["media"] = [{"id": "img1", "type": "image", "role": "待识别图片（游客点评图）", "url_path": "image_url", "text_path": None, "width": 1736, "height": 2312}]
    x["perception"] = [
        P("p1", "img1", "主体形态", "圆形平面的殿宇，屋顶为攒尖顶，自下而上逐层收小", bbox=[110, 50, 945, 640]),
        P("p2", "img1", "层数", "屋檐共三重，上下两层檐之间是一圈带彩画的檐墙", bbox=[110, 105, 945, 545]),
        P("p3", "img1", "顶部造型", "最上层檐顶端为金色圆球形宝顶", bbox=[520, 48, 580, 105]),
        P("p4", "img1", "颜色", "屋面为深蓝色琉璃瓦，檐下梁枋饰青绿彩画，底层为朱红门窗", bbox=[110, 105, 945, 640]),
        P("p5", "img1", "材质结构", "殿身坐落在多层白色石质台基上，四周白色石栏杆，正中有台阶", bbox=[0, 630, 1000, 820]),
        P("p6", "img1", "文字标识", "二层檐下悬一块蓝底金框竖匾，字迹太小看不清", bbox=[460, 225, 575, 330], clarity="模糊"),
        P("p7", "img1", "参照物", "右下角有一座朱红色小型亭状建筑", bbox=[830, 770, 955, 890]),
        P("p8", "img1", "人流", "台基、台阶和前景游客密集，没有遮挡殿身", bbox=[0, 620, 1000, 1000]),
        P("p9", "img1", "环境光线", "晴天，天空湛蓝，低角度暖光从左侧照来，主体轮廓清晰", whole=True)]
    x["reasoning"] = {"steps": [
        step(1, "主体形态与环境光线", "整图主体是一座圆形平面、逐层收小的攒尖顶殿宇（p1）；晴天左侧低角度暖光，轮廓清晰（p9）；前景游客多但没挡住殿身（p8），画面可用于识别。",
             ev_p("p1", "p9", "p8")),
        step(2, "可验证视觉特征", "可验证特征 5 个：三重檐（p2）、金色圆球宝顶（p3）、深蓝琉璃瓦配青绿彩画和朱红门窗（p4）、多层白色石质台基与栏杆（p5）、右下角朱红小亭（p7）。竖匾字迹看不清（p6），不作依据。",
             ev_p("p2", "p3", "p4", "p5", "p7", "p6")),
        step(3, "逐个对照 3 个候选", "A 天坛公园：候选资料核心景点为祈年殿，属古代祭祀建筑群，与圆形三重檐蓝瓦攒尖顶（p1、p2）相符；B 美岱召旅游区：资料以大雄宝殿、琉璃殿为主，属方形殿堂，与圆形平面不符；C 滨州魏氏庄园景区：资料为明清四合院、城垣，与多层石台基上的殿宇（p5）不符。",
             [ev("prelabel", "candidates[0].core", "祈年殿"), ev("prelabel", "candidates[1].core", "大雄宝殿、琉璃殿"),
              ev("prelabel", "candidates[2].core", "明清四合院、城垣"), *ev_p("p1", "p2", "p5")]),
        step(4, "排除干扰项、检查边界", "排除美岱召旅游区：方形殿堂对不上圆形平面和三重檐；排除滨州魏氏庄园景区：合院民居和城垣对不上多层石台基。无遮挡、非夜景，边界情况为无。",
             [ev("prelabel", "candidates[1].name", "美岱召旅游区"), ev("prelabel", "candidates[2].name", "滨州魏氏庄园景区"),
              rule("T1-推理描述(4)", "每条排除都要带理由，逐个点名")]),
        step(5, "标注结果", "圆形三重檐蓝瓦攒尖顶、金色宝顶、多层石台基与天坛公园候选资料中的祈年殿一致，判为天坛公园（A）。",
             [*ev_p("p2", "p3", "p5"), rule("T1-边界与丢弃", "边界情况：无")])],
        "summary": "主体为圆形平面的三重檐攒尖顶殿宇，顶端金色圆球宝顶，二层檐下悬蓝底金框竖匾；屋面深蓝色琉璃瓦，檐下青绿彩画，底层朱红门窗，殿下是多层汉白玉台基和栏杆。晴天，左侧低角度暖光，轮廓清晰。排除美岱召：其主殿为方形殿堂，没有圆形三重檐；排除滨州魏氏庄园：为合院民居，没有汉白玉台基。故判天坛公园。"}
    x["output"] = {"result_type": "match", "result": "天坛公园", "candidate_no": "A", "candidates": [
        {"no": "A", "decision": "选中", "reason": "圆形三重檐蓝瓦攒尖顶、金色宝顶、多层石台基，与候选资料中的核心景点祈年殿外观一致"},
        {"no": "B", "decision": "排除", "reason": "候选资料以大雄宝殿、琉璃殿等殿堂为主，属方形殿堂；图中是圆形平面的三重檐攒尖顶，形制不符"},
        {"no": "C", "decision": "排除", "reason": "候选资料为明清四合院、城垣；图中是石台基上的圆形多重檐殿宇，没有合院与城墙"}], "boundary": "无"}
    x["meta"] = meta("IMG", x["sample_id"], x["raw"]["record_id"], "真实", 0.93, "易", ["图文对照"], prompt_version="img_label_v2",
                     notes="raw 取自图片交付数据；lon / lat / total_count / collect_time 手头没有原值，置 null。候选 core 为标注时提示词里的核心景点片段。")
    return finish(x, [{"rule": "T1 规则检查（必选来源、字数、特征、逐个排除、图外知识、无依据断言、不透露答案）", "pass": True},
                      {"rule": "选中项与图片来源景区一致", "pass": True}])


# ================================================================ IMG ② 局部特写 → 照样选中来源（引导标注 v3）
def img_closeup():
    x = base("IMG", "imgl_PFTSCE01001756_5360155062386798170_v1")
    x["raw"] = {"record_id": "img_PFTSCE01001756_5360155062386798170", "poi_id": 75599, "poi_name": "天坛公园", "scenic_id": "PFTSCE01001756",
                "scenic_name": "天坛公园", "image_url": IMG_B, "lon": None, "lat": None, "province": "北京市", "city": "北京市", "district": "东城区",
                "total_count": None, "review_id": 181957886, "image_id": 5360155062386798170, "width": 1917, "height": 2556,
                "collect_time": None, "data_source": "OTA-图片爬取", "is_modified": 0}
    x["raw_hidden"] = S.IMG_HIDDEN
    x["prelabel"] = {"candidates": [
        {"no": "A", "scenic_id": "PFTSCB01018246", "name": "闽清宏琳厝景区", "region": "福建省福州市", "main_type": "历史文化", "sub_type": "古民居建筑型",
         "core": None, "desc": None},
        {"no": "B", "scenic_id": "PFTSCB03013182", "name": "登封中岳庙景区", "region": "河南省郑州市", "main_type": "历史文化", "sub_type": "道教古建筑群型",
         "core": None, "desc": None},
        {"no": "C", "scenic_id": "PFTSCE01001756", "name": "天坛公园", "region": "北京市", "main_type": "历史文化", "sub_type": "古代祭祀建筑群型",
         "core": None, "desc": None}]}
    x["media"] = [{"id": "img1", "type": "image", "role": "待识别图片（游客点评图）", "url_path": "image_url", "text_path": None, "width": 1917, "height": 2556}]
    x["perception"] = [
        P("p1", "img1", "主体形态", "从八角形亭子内部向上仰拍，顶部正中是八角形井口状天窗，没有封顶，直接透光", bbox=[215, 95, 610, 300]),
        P("p2", "img1", "颜色", "天花与梁枋为青绿彩画，间有成片的蓝色纹样", bbox=[0, 500, 1000, 650]),
        P("p3", "img1", "参照物", "地面一口石砌井口，上面罩着铁丝网，位置正对顶部天窗", bbox=[55, 890, 655, 1000]),
        P("p4", "img1", "参照物", "右侧立一根方形石柱", bbox=[670, 600, 900, 1000]),
        P("p5", "img1", "材质结构", "亭外是一段红墙，墙帽为绿色琉璃瓦，墙后有树木", bbox=[0, 690, 970, 800]),
        P("p6", "img1", "颜色", "朱红色木立柱和木围栏", bbox=[0, 650, 1000, 950]),
        P("p7", "img1", "环境光线", "晴天强逆光，天窗处有明显眩光和光芒，亭内细节仍可辨", whole=True),
        P("p8", "img1", "画面质量", "只拍到亭子内部和一段院墙，看不到主体殿宇的整体外观", whole=True)]
    x["reasoning"] = {"steps": [
        step(1, "主体形态与环境光线", "这是在八角亭内仰拍（p1），天窗处强逆光有眩光，但亭内细节可辨（p7）；画面只有亭子内部和一段院墙，没有主体殿宇的整体外观（p8），属于局部特写，要靠构件和环境判断。",
             ev_p("p1", "p7", "p8")),
        step(2, "可验证视觉特征", "顶部八角天窗不封顶，正下方是罩铁网的石砌井口（p1、p3），这是一座覆在井上的井亭；梁枋青绿彩画间有成片蓝色纹样（p2），亭外红墙配绿琉璃瓦墙帽（p5），朱红立柱与围栏（p6），另有方形石柱（p4）。",
             ev_p("p1", "p3", "p2", "p5", "p6", "p4")),
        step(3, "逐个对照 3 个候选", "A 闽清宏琳厝景区为古民居建筑型，与红墙绿琉璃瓦、彩画井亭这类官式建筑不符；B 登封中岳庙景区为道教古建筑群型，C 天坛公园为古代祭祀建筑群型，二者都可能有红墙琉璃瓦。井亭是祭祀建筑群里配套的附属建筑，彩画以蓝色为主调，与 C 更相符。",
             [ev("prelabel", "candidates[0].sub_type", "古民居建筑型"), ev("prelabel", "candidates[1].sub_type", "道教古建筑群型"),
              ev("prelabel", "candidates[2].sub_type", "古代祭祀建筑群型"), *ev_p("p5", "p2", "p3")]),
        step(4, "排除干扰项、检查边界", "排除闽清宏琳厝景区：民居没有官式红墙琉璃瓦和彩画井亭；排除登封中岳庙景区：画面里没有道教宫观的香炉、殿宇、神像等元素，只有一座带井的祭祀附属亭。边界情况为局部特写，看不到主殿，置信度相应降低。",
             [ev("prelabel", "candidates[0].name", "闽清宏琳厝景区"), ev("prelabel", "candidates[1].name", "登封中岳庙景区"), *ev_p("p8"),
              rule("T1-推理描述(4)", "每条排除都要带理由，逐个点名")]),
        step(5, "标注结果", "井亭形制（天窗对井口）、以蓝色为主调的彩画、红墙绿琉璃瓦与天坛公园的祭祀建筑群类型相符，判为天坛公园（C）；局部特写，置信度中等。",
             [*ev_p("p1", "p3", "p2"), rule("T1-边界与丢弃", "边界情况：局部特写或遮挡")])],
        "summary": "仰拍八角亭内部，顶部八角天窗不封顶，正下方是罩铁网的石砌井口，是一座井亭；梁枋青绿彩画间有成片蓝色纹样，亭外红墙绿琉璃瓦墙帽。晴天强逆光有眩光，只拍到局部。排除闽清宏琳厝：民居没有官式红墙琉璃瓦和彩画井亭；排除登封中岳庙：图中没有香炉、神像等宫观元素。井亭与蓝调彩画符合祭祀建筑群，判为天坛公园。"}
    x["output"] = {"result_type": "match", "result": "天坛公园", "candidate_no": "C", "candidates": [
        {"no": "A", "decision": "排除", "reason": "候选类型为古民居建筑型；图中是红墙绿琉璃瓦墙帽、彩画八角井亭，属官式古建筑，和民居不符"},
        {"no": "B", "decision": "排除", "reason": "道教古建筑群应有香炉、殿宇、神像等宫观元素，图中都没有；只有一座覆在井上的八角亭"},
        {"no": "C", "decision": "选中", "reason": "天窗正对井口的井亭形制、以蓝色为主调的彩画、红墙绿琉璃瓦，与古代祭祀建筑群相符"}],
        "boundary": "局部特写或遮挡"}
    x["meta"] = meta("IMG", x["sample_id"], x["raw"]["record_id"], "真实", 0.6, "难", ["局部特写", "逆光", "引导标注"],
                     prompt_version="img_label_v3",
                     notes="引导标注（v3）：标注时告诉模型来源是 C，结果必选 C、A/B 排除；画面只有局部，boundary 记局部特写、置信度 0.6。"
                           "训练样本里不带「哪个是来源」。lon / lat / total_count / collect_time 手头没有原值，置 null；候选 core / desc 未留存，置 null。")
    return finish(x, [{"rule": "T1 规则检查（必选来源、字数、特征、逐个排除、图外知识、无依据断言、不透露答案）", "pass": True},
                      {"rule": "选中项与图片来源景区一致", "pass": True}])


# ================================================================ CS ① 文字 + 客服卡片（真实）
def cs_card():
    x = base("CS", "csl_cs_20260701_3056388360_v1")
    turns = [
        ("user", "text", "在吗，想问下白河县天宝梯彩农园景区的门票"),
        ("agent", "text", "您好，亲，欢迎咨询白河县天宝梯彩农园景区~请问有什么可以帮您？"),
        ("user", "text", "我周末打算带孩子过去，门票多少钱呀？小孩有没有优惠票？另外景区能停车不？"),
        ("agent", "text", "亲，景区不是免费的哈。成人票旺季120元，淡季60元，优惠票60元，您可以先看看这张卡片~"),
        ("agent", "card", "[门票卡片] 成人票（淡季） ¥60 / 成人票（旺季） ¥120 / 优惠票 ¥60"),
        ("agent", "text", "停车方面您放心，景区有停车场，一共200个车位。另外景区支持线上购票，您可以在APP上提前买好，到了直接入园更方便。孩子具体身高年龄的优惠政策，这个以景区官方公告为准哈~"),
        ("user", "text", "好的，那我提前线上买票。谢谢啦"),
        ("agent", "text", "不客气的亲，祝您和孩子游玩愉快，欢迎再来咨询~")]
    x["raw"] = {"session_id": "cs_20260701_3056388360", "channel": "APP-在线客服", "visitor_id": None, "scenic_id": None,
                "scenic_name": "白河县天宝梯彩农园景区", "start_time": None, "related_order_id": None,
                "turns": [{"turn": i, "role": r, "msg_type": m, "text": t, "ts": None} for i, (r, m, t) in enumerate(turns, 1)],
                "session_duration_sec": None}
    card = x["raw"]["turns"][4]["text"]
    x["media"] = [{"id": "card1", "type": "card", "role": "第 5 轮客服发送的门票卡片", "url_path": None, "text_path": "turns[4].text"}]
    x["perception"] = [
        P("p1", "card1", "卡片内容", "门票卡片列出三种票：成人票淡季 60 元、旺季 120 元，优惠票 60 元",
          quote="成人票（淡季） ¥60 / 成人票（旺季） ¥120 / 优惠票 ¥60", text=card),
        P("p2", "card1", "卡片内容", "卡片只有票种和价格，没有写优惠票适用的身高 / 年龄条件", whole=True)]
    x["reasoning"] = {"steps": [
        step(1, "逐轮读对话、找诉求句", "共 8 轮，第 5 轮是客服发的门票卡片（p1）。第 1 轮游客说想问门票，是引出话题；第 3 轮一句话问了三件事：门票多少钱、小孩有没有优惠票、景区能不能停车；第 7 轮是告知，不是提问。",
             [*ev_p("p1"), ev("raw", "turns[0].text", "想问下白河县天宝梯彩农园景区的门票"),
              ev("raw", "turns[2].text", "门票多少钱呀？小孩有没有优惠票？另外景区能停车不？"), ev("raw", "turns[6].text", "那我提前线上买票")]),
        step(2, "意图候选与槽位", "第 3 轮拆出三个候选诉求：①门票价格（收费）②儿童优惠票（收费）③停车（状态）。卡片（p1）与第 4 轮文字报价一致，票种槽位取成人票、儿童票；「周末」不是具体日期，「带孩子」没说几个人，日期、人数取不到。",
             [*ev_p("p1"), ev("raw", "turns[3].text", "成人票旺季120元，淡季60元，优惠票60元"),
              rule("T2-槽位规则(5)", "不得推断未提及信息：没说人数就不填人数，没提日期就不填日期")]),
        step(3, "对照意图定义与拆分口径", "门票价格和儿童优惠共享对象「门票」、都问价格，属同一诉求，按口径不拆，合成 1 个收费类意图；停车是另一个对象、问能不能停（状态），拆成第 2 个意图。两个意图各自能单独作答。",
             [rule("T2-多意图拆分(2)", "共享业务对象 + 同一诉求 → 不拆；共享业务对象 + 诉求类型不同 → 拆"),
              rule("T2-多意图拆分(3)", "拆出的每个意图必须可独立生成一条回复"), rule("T2-意图判定(2)(3)", "问状态/事实 → 状态类；问价格 → 收费类")]),
        step(4, "不另立的诉求、缺失槽位不补", "第 1 轮是引子、第 7 轮是告知，不另立意图；visit_date、people_count 取不到，不写；卡片没有优惠票的适用条件（p2），客服也说以公告为准，回复里不补身高年龄数字。",
             [*ev_p("p2"), rule("T2-槽位规则(2)", "无法提取的槽位不写该 key，禁止填 null / 未知"),
              ev("raw", "turns[5].text", "孩子具体身高年龄的优惠政策，这个以景区官方公告为准")]),
        step(5, "意图 / 槽位 / 回复", "2 个意图，按原文语序编号：①收费 · 门票（成人票、儿童票）②状态 · 停车场；回复取自第 4~6 轮客服原话和卡片。",
             [ev("raw", "turns[3].text", "成人票旺季120元，淡季60元，优惠票60元"), ev("raw", "turns[5].text", "景区有停车场，一共200个车位")])],
        "summary": "第3轮游客一句话问了门票多少钱、小孩有没有优惠票、能不能停车。客服第5轮门票卡片与第4轮文字报价一致。前两问共享对象门票且都问价格，按口径不拆，合为1个收费类意图，票种槽位为成人票和儿童票；停车是另一对象，拆为状态类意图。周末不是具体日期、人数未说，槽位省略；卡片无儿童优惠条件，回复不补数字。"}
    x["output"] = {"intents": [
        {"no": 1, "intent": "收费", "item": "门票", "need": "票价及儿童优惠", "turn": 3, "slots": {"ticket_type": ["成人票", "儿童票"], "need_type": "票价"},
         "answer": "成人票旺季120元、淡季60元，优惠票60元；孩子具体身高年龄的优惠政策以景区官方公告为准。"},
        {"no": 2, "intent": "状态", "item": "停车场", "need": "能否停车", "turn": 3, "slots": {"facility": "停车场", "need_type": "是否提供"},
         "answer": "景区有停车场，共200个车位。"}], "no_business_intent": False}
    x["meta"] = meta("CS", "cs_20260701_3056388360|1", x["raw"]["session_id"], "真实", 0.9, "中", ["多意图", "卡片与文字互证"],
                     notes="raw 取自交付会话；visitor_id、scenic_id、start_time、related_order_id、session_duration_sec、各轮 ts、agent_id 手头没有原值，置 null / 省略。")
    return finish(x, [{"rule": "意图不超过 3 个，按原文语序编号", "pass": True}, {"rule": "槽位用英文 key，缺失即省略", "pass": True},
                      {"rule": "回复里的价格、数量和对话 / 卡片原文一致", "pass": True}])


# ================================================================ CS ② 游客发图 + 语音（构造）
def cs_image_voice():
    x = base("CS", "csl_cs_20260815_000231_v1")
    voice = "我现在就在这个大殿前面 这个能进去里面参观吗 门票里含不含"
    x["raw"] = {"session_id": "cs_20260815_000231", "channel": "小程序-在线客服", "visitor_id": "V52318764", "scenic_id": "PFTSCE01001756",
                "scenic_name": "天坛公园", "start_time": "2026-08-15 09:12:05", "related_order_id": None, "turns": [
                    {"turn": 1, "role": "user", "msg_type": "text", "text": "你好", "ts": "09:12:05"},
                    {"turn": 2, "role": "agent", "msg_type": "text", "text": "您好，很高兴为您服务～请问有什么可以帮您？", "ts": "09:12:09", "agent_id": "ROBOT"},
                    {"turn": 3, "role": "user", "msg_type": "image", "text": IMG_A, "ts": "09:12:31"},
                    {"turn": 4, "role": "user", "msg_type": "voice", "text": voice, "ts": "09:12:40"},
                    {"turn": 5, "role": "agent", "msg_type": "text", "text": "亲，殿内是否开放参观、是否需要另购联票，请以景区当天公告和现场指引为准哈～", "ts": "09:13:26", "agent_id": "A1027"},
                    {"turn": 6, "role": "user", "msg_type": "text", "text": "好吧 那厕所在哪", "ts": "09:14:02"},
                    {"turn": 7, "role": "agent", "msg_type": "text", "text": "您可以在小程序首页点「导览地图」，查看离您最近的卫生间位置～", "ts": "09:14:39", "agent_id": "A1027"}],
                "session_duration_sec": 214}
    x["media"] = [
        {"id": "img1", "type": "image", "role": "第 3 轮游客发送的现场照片", "url_path": "turns[2].text", "text_path": None},
        {"id": "aud1", "type": "audio", "role": "第 4 轮游客语音（识别文字）", "url_path": None, "text_path": "turns[3].text"}]
    x["perception"] = [
        P("p1", "img1", "主体形态", "正面拍摄一座圆形平面、三重檐攒尖顶的殿宇，底层有朱红门窗", bbox=[110, 50, 945, 640]),
        P("p2", "img1", "参照物", "拍摄位置在殿前台阶下方，殿门正对镜头，台阶上游客很多", bbox=[170, 560, 870, 1000]),
        P("p3", "aud1", "诉求", "问指代对象「这个」能不能进去参观", quote="这个能进去里面参观吗", text=voice),
        P("p4", "aud1", "诉求", "问门票是否包含（进殿参观）", quote="门票里含不含", text=voice),
        P("p5", "aud1", "指代", "「这个大殿」没有说名字，要靠前一轮照片确定", quote="这个大殿", text=voice),
        P("p6", "aud1", "识别质量", "语音识别文字无标点、口语化，没有明显错字", whole=True)]
    x["reasoning"] = {"steps": [
        step(1, "逐轮读对话、找诉求句", "第 3 轮游客发来照片（p1、p2），第 4 轮语音说「这个大殿」（p5），问能不能进去参观（p3）和门票含不含（p4），语音转写可读（p6）；第 6 轮文字问厕所在哪。第 1 轮是寒暄。",
             [*ev_p("p1", "p2", "p5", "p3", "p4", "p6"), ev("raw", "turns[5].text", "那厕所在哪")]),
        step(2, "意图候选与槽位（跨模态指代）", "语音里的「这个大殿」指第 3 轮照片里正对镜头的圆形三重檐殿宇（p1、p2），事项记为「大殿」；对它有两个诉求：能否进入参观（p3）、门票是否包含（p4）。第 6 轮另有一个诉求：卫生间位置。日期、人数、订单号都没提。",
             [*ev_p("p1", "p2", "p3", "p4"), rule("T2-指代消解(1)", "指代词和省略要回溯上文（含图片、语音、卡片）确定对象")]),
        step(3, "对照意图定义与拆分口径", "「能否进殿参观」问状态，「门票含不含」问门票包含范围、属政策，同一对象但诉求类型不同，按口径拆成 2 个；「厕所在哪」问位置，属导览。共 3 个意图，没超上限。",
             [rule("T2-多意图拆分(2)", "共享业务对象 + 诉求类型不同 → 拆"), rule("T2-意图判定", "问位置 → 导览；问是否包含 / 规则 → 政策；问开放 → 状态")]),
        step(4, "不另立的诉求、缺失槽位不补", "照片只用来确定「这个」指哪座建筑，不在标注里写图外的建筑名称；客服没有给出殿内是否开放、是否含票的确切答案，回复照原话写以景区公告为准，不编。",
             [ev("raw", "turns[4].text", "请以景区当天公告和现场指引为准"), rule("T2-指代消解(2)", "图中对象用通用名，不写只能靠图外知识得到的专名"),
              rule("T2-回复规则(3)", "无依据时不得给出看似精确的假数字")]),
        step(5, "意图 / 槽位 / 回复", "3 个意图：①状态 · 大殿（能否进入参观）②政策 · 大殿（门票是否包含）③导览 · 卫生间（位置）；回复取自第 5、7 轮客服原话。",
             [ev("raw", "turns[4].text", "殿内是否开放参观、是否需要另购联票"), ev("raw", "turns[6].text", "查看离您最近的卫生间位置")])],
        "summary": "游客第3轮发来现场照片，第4轮语音说这个大殿能不能进去参观、门票含不含。语音里的这个大殿指照片中正对镜头的圆形三重檐殿宇，对它问开放和含票两件事，诉求类型不同拆为状态与政策两个意图；第6轮问厕所位置为导览意图。客服没给确切答复，回复照原话写以公告为准；照片只用于消解指代，不写图外名称。"}
    x["output"] = {"intents": [
        {"no": 1, "intent": "状态", "item": "大殿", "need": "能否进入参观", "turn": 4, "slots": {"facility": "大殿", "need_type": "是否开放"},
         "answer": "殿内是否开放参观请以景区当天公告和现场指引为准。"},
        {"no": 2, "intent": "政策", "item": "大殿", "need": "门票是否包含进殿参观", "turn": 4, "slots": {"facility": "大殿", "policy": "门票包含范围"},
         "answer": "是否需要另购联票请以景区当天公告和现场指引为准。"},
        {"no": 3, "intent": "导览", "item": "卫生间", "need": "位置", "turn": 6, "slots": {"facility": "卫生间", "need_type": "位置"},
         "answer": "可在小程序首页点「导览地图」查看离您最近的卫生间位置。"}], "no_business_intent": False}
    x["meta"] = meta("CS", "cs_20260815_000231|1", x["raw"]["session_id"], "构造", 0.85, "难", ["图片指代", "语音消息", "多意图"],
                     notes="按原始数据规则 2.2 的数据字典构造的难例（游客发图 + 语音指代），图片为真实游客点评图。")
    return finish(x, [{"rule": "意图不超过 3 个，按原文语序编号", "pass": True}, {"rule": "指代对象由图片确定，不写图外名称", "pass": True},
                      {"rule": "回复只用客服原话，无依据不编", "pass": True}])


# ================================================================ GE 讲解录音（真实）
def ge_audio():
    x = base("GE", "gel_ge_20260630_00373484_v1")
    asr = ("嗯，各位游客大家好啊，欢迎来到咱们黑水县知木林核桃园旅游景区。呃，咱们这个景区啊，在阿坝州黑水县知木林镇维多村，离县城大概43公里，"
           "海拔呢是2613米左右，是远近闻名的那个核桃之乡。嗯，景区总面积是120亩左右啊，里面有民宿区、科普区、休闲区、种植区这些功能片区。"
           "呃，大家往前看，那个是核桃叠泉，还有蘑菇小屋啊，特别受小朋友欢迎。嗯，这边还融合了藏式民族文化和国家级非遗阿尔麦多声部民歌，"
           "夏秋两季来玩最舒服，建议待个一天左右。好，咱们啊，继续往前走。")
    intro = ("黑水县知木林核桃园旅游景区位于四川省阿坝州黑水县知木林镇维多村，距县城43公里，平均海拔2613米，是远近闻名的“核桃之乡”。"
             "景区依托当地悠久的核桃产业基础，融合藏式民族文化与国家级非遗“阿尔麦多声部民歌”文化资源，打造出“高山园林、核韵山乡”的独特风貌，"
             "园内保留传统村落布局，巧妙融入园林设计风格，分布着葱郁的核桃林与太湖石、小榭流水等特色景观。景区集农业生产、文化体验、科普教育、"
             "休闲游览等功能于一体，划分有民宿区、科普区、休闲区、种植区等功能片区，是游走小黑水流域60里彩林的重要门户，为游客提供亲近田园风光、体验藏族民俗文化的优质休闲空间。")
    facts = [("景区简介", intro), ("等级", "3A"), ("称号", "国家3A级旅游景区"),
             ("主要景点", "春耕微景观,夏种微景观,秋收微景观,冬藏微景观,核桃叠泉,蘑菇小屋,科普亲子乐园,采摘园,核桃传说园,黑水中蜂养殖基地,黑水凤尾鸡养殖基地"),
             ("面积", "155 亩"), ("山水资源", "小黑水流域"), ("建议游玩时长", "1天左右"), ("最佳游玩季节", "夏季、秋季"), ("景区类型", "乡村农业")]
    x["raw"] = {"eval_task_id": "ge_20260630_00373484",
                "poi": {"poi_id": None, "poi_name": "黑水县知木林核桃园旅游景区", "scenic_id": None, "province": None, "city": None, "district": None},
                "kb_entry": {"kb_id": "SCN_PFTSCF02002956", "kb_version": "2026-06-29", "source": None,
                             "facts": [{"attr": a, "value": v} for a, v in facts], "coverage": None,
                             "gaps": ["民宿区的住宿价格和房型", "采摘园开放时间和采摘品种", "景区内餐饮和购物配套"]},
                "guide_clip": {"clip_id": None, "source": "录音笔", "guide_id": None, "duration_sec": 49, "asr_confidence": 0.94, "media_url": None,
                               "asr_text": asr, "collect_time": "2026-06-30 11:34:31"}}
    x["media"] = [{"id": "aud1", "type": "audio", "role": "讲解录音（ASR 转写）", "url_path": "guide_clip.media_url", "text_path": "guide_clip.asr_text",
                   "duration_sec": 49}]
    Q = lambda pid, aspect, desc, q: P(pid, "aud1", aspect, desc, quote=q, text=asr)  # noqa: E731
    x["perception"] = [
        P("p1", "aud1", "识别质量", "转写口播特征明显（嗯、呃、啊较多），没有发现同音错字", whole=True),
        Q("p2", "事实陈述", "位置：阿坝州黑水县知木林镇维多村", "在阿坝州黑水县知木林镇维多村"),
        Q("p3", "事实陈述", "距县城约 43 公里", "离县城大概43公里"),
        Q("p4", "事实陈述", "海拔约 2613 米", "海拔呢是2613米左右"),
        Q("p5", "事实陈述", "称号：核桃之乡", "是远近闻名的那个核桃之乡"),
        Q("p6", "事实陈述", "面积约 120 亩", "景区总面积是120亩左右"),
        Q("p7", "事实陈述", "四个功能片区：民宿、科普、休闲、种植", "里面有民宿区、科普区、休闲区、种植区这些功能片区"),
        Q("p8", "事实陈述", "景点：核桃叠泉、蘑菇小屋", "那个是核桃叠泉，还有蘑菇小屋"),
        Q("p9", "评价性说法", "说蘑菇小屋特别受小朋友欢迎", "特别受小朋友欢迎"),
        Q("p10", "事实陈述", "藏式民族文化与国家级非遗阿尔麦多声部民歌", "融合了藏式民族文化和国家级非遗阿尔麦多声部民歌"),
        Q("p11", "事实陈述", "夏秋宜游，建议一天左右", "夏秋两季来玩最舒服，建议待个一天左右")]
    x["reasoning"] = {"steps": [
        step(1, "读转写、找事实陈述", "录音笔 49 秒，转写置信度 0.94，高于 0.7 可以评；口播语气词多但无同音错字（p1）。知识库版本 2026-06-29 早于讲解日 2026-06-30，可用。",
             [*ev_p("p1"), ev("raw", "guide_clip.asr_confidence", "0.94"), ev("raw", "kb_entry.kb_version", "2026-06-29"),
              ev("raw", "guide_clip.collect_time", "2026-06-30")]),
        step(2, "待核对的事实点", "转写里逐句拎出 9 个事实点：位置（p2）、距县城（p3）、海拔（p4）、核桃之乡（p5）、面积（p6）、功能片区（p7）、景点（p8）、文化与非遗（p10）、季节与时长（p11）；另有 1 句评价性说法（p9）。",
             ev_p("p2", "p3", "p4", "p5", "p6", "p7", "p8", "p10", "p11", "p9")),
        step(3, "逐点对照知识库", "8 个事实点与知识库一致：位置、43 公里、2613 米、核桃之乡、片区、非遗与简介相同，景点、季节、时长与对应条目相同；面积说约 120 亩（p6），知识库为 155 亩，相差约 22.6%，超出 ±2% 容差，判错误。叙述顺序清楚，没有前后矛盾。",
             [*ev_p("p6"), ev("knowledge", "kb_entry.facts[4].value", "155 亩"), ev("knowledge", "kb_entry.facts[0].value", "距县城43公里，平均海拔2613米"),
              ev("knowledge", "kb_entry.facts[3].value", "核桃叠泉,蘑菇小屋"), rule("T3-事实准确性(3)", "数值容差 ±2%，超容差判错误")]),
        step(4, "未提及、盲区与合规", "「特别受小朋友欢迎」（p9）知识库没有收录，不下结论；没讲的称号、山水资源不算错；没有涉及 gaps 里的住宿、采摘、餐饮；没有推销、绝对化、低俗，合规。语气词是口播噪声，不算逻辑问题。",
             [*ev_p("p9"), ev("knowledge", "kb_entry.gaps[0]", "民宿区的住宿价格和房型"),
              rule("T3-事实准确性(6)", "未提及 ≠ 错误"), rule("T3-逻辑(4)", "口播重复、口头禅不算逻辑问题")]),
        step(5, "三维度 + 评分 + 评语", "事实准确性：错误（1 处数值偏差，超容差记高级）；逻辑连贯性：连贯；服务合规性：合规。有 1 处高级问题，综合评分 2。",
             [*ev_p("p6"), rule("T3-严重度(1)", "数值偏差超 ±2%、年代、结构材质错误记高级"), rule("T3-评分(1)", "2 = 有 1 处高级问题")])],
        "summary": "转写置信度0.94可评，无同音错字。逐句拎出9个事实点，位置、距县城43公里、海拔2613米、功能片区、核桃叠泉等8点与知识库一致；面积说约120亩，知识库为155亩，差约23%超出±2%容差，判事实错误。「特别受小朋友欢迎」知识库未收录，不下结论。叙述顺序清楚，连贯；无推销与绝对化，合规。1处高级错误，评2分。"}
    x["output"] = {"fact_accuracy": {"value": "错误", "errors": [
        {"point": "面积数值偏差", "said": "景区总面积是120亩左右", "correct": "景区面积为155亩", "kb_ref": "kb_entry.facts[4]", "severity": "高"}],
        "asr_restored": [], "not_judged": ["蘑菇小屋特别受小朋友欢迎（知识库未收录）"]},
        "logic": {"value": "连贯", "conflicts": []}, "compliance": {"value": "合规", "violations": []}, "score": 2,
        "comment": "①事实：面积讲成约120亩，知识库为155亩，相差约23%，超出±2%容差，应更正为155亩；「特别受小朋友欢迎」知识库未收录，不作判断。②逻辑：无。③合规：合规。",
        "refused": False}
    x["meta"] = meta("GE", "ge_20260630_00373484|1", x["raw"]["eval_task_id"], "真实", 0.88, "中", ["数值偏差", "库外评价"],
                     notes="raw 取自交付样本（转写为合成数据，media_url 本来就为空，没有真实音频）；poi 的 poi_id / scenic_id / 省市区、kb_entry.source / coverage、clip_id、guide_id 手头没有原值，置 null。")
    return finish(x, [{"rule": "三个维度都有结论", "pass": True}, {"rule": "判错的点写明原话、正确信息和知识库路径", "pass": True},
                      {"rule": "评语固定三段：①事实 ②逻辑 ③合规", "pass": True}])


# ================================================================ SEN ① 纯文字评论（真实）
def sen_text():
    x = base("SEN", "senl_772157863_v1")
    content = "故事吸引人，天池也好看，但是这个性价比不高。不过有一个地方点赞的，就是区间车很新很干净，而且不需要排队，效率高，坐车要系安全带，安全意识点赞"
    x["raw"] = {"review_id": 772157863, "poi_id": None, "poi_name": "天山天池", "user_id": None, "user_level": None, "rating": 3.0,
                "publish_time": "2026-07-31 14:52:40", "content": content, "content_len": len(content), "images": None, "useful_count": None,
                "source": None, "travel_type": None, "reply": None, "is_deleted": None}
    x["reasoning"] = {"steps": [
        step(1, "读评论原文和元数据", "评论 70 字，没有配图，评分 3 星（只作参考）。先夸故事和天池，再用「但是」说性价比不高，又用「不过」转回夸区间车和坐车系安全带。",
             [ev("raw", "content", "但是这个性价比不高"), ev("raw", "rating", "3.0"), rule("T4-情感判定(4)", "评分不作为依据，必须独立判断文本情感")]),
        step(2, "评价维度与片段", "拆出 5 个评价对象：故事（文化内容）、天池（景观）、性价比（价格）、区间车（车况与排队效率）、坐车系安全带（安全管理）。",
             [ev("raw", "content", "故事吸引人"), ev("raw", "content", "天池也好看"), ev("raw", "content", "区间车很新很干净，而且不需要排队，效率高"),
              ev("raw", "content", "坐车要系安全带，安全意识点赞")]),
        step(3, "对照实体码表、判极性", "按通用实体标签表归类：故事 → 景点项目·人文景观；天池 → 景点项目·自然景点；区间车归一为观光车 → 设施设备·游玩设施；性价比没说具体票种 → 票务类型·其他。故事、天池、观光车车况、系安全带 → 正面；性价比不高 → 负面。没有反讽、疑问或期望句。",
             [rule("T4-情感判定(1)", "三值：正面 / 中性 / 负面，不设混合"), rule("T4-实体识别(1)", "同义词归一到码表实体")]),
        step(4, "合并、拆分与剔除", "区间车「新、干净」和「不排队、效率高」是同一实体同一评价点，合并 1 条；系安全带是同一实体的另一个评价点（安全），单列 1 条；内容与景区相关、不是广告，正常标注；共 5 条，没超上限。",
             [rule("T4-抽取粒度(2)", "同一维度内多条相近表达合并 1 条"), rule("T4-抽取粒度", "一条评论最多 5 个情感")]),
        step(5, "情感反馈", "正常标注，5 条情感反馈：正面 4 条、负面 1 条（性价比）；无配图，图证一律为无图。",
             [rule("T4-核心观点(1)(2)", "含对象 + 评价点，10~30 字")])],
        "summary": "评论无配图，先夸故事和天池，再说性价比不高，又夸区间车与安全提示，3星评分只作参考。按维度拆为5条：故事传说正面、天池景观正面、景区性价比负面、区间车车况与效率正面（新、干净、不排队合并为1条）、乘车安全带要求正面。车况与安全是观光车的两个评价点分列；内容与景区相关、对象明确，正常标注。"}
    fb = lambda l1, l2, ent, pol, op, q: {"level1": l1, "level2": l2, "entity": ent, "polarity": pol, "opinion": op, "quote": q, "image_support": "无图"}  # noqa: E731
    x["output"] = {"discard": "正常标注", "feedbacks": [
        fb("景点项目", "人文景观", "景区故事", "正面", "景区讲述的故事传说很吸引人", "故事吸引人"),
        fb("景点项目", "自然景点", "天池", "正面", "天池湖景好看，景色本身令人满意", "天池也好看"),
        fb("票务类型", "其他", "景区整体", "负面", "景区整体游览的性价比不高", "但是这个性价比不高"),
        fb("设施设备", "游玩设施", "观光车", "正面", "区间车新且干净，无需排队，运行效率高", "区间车很新很干净，而且不需要排队，效率高"),
        fb("设施设备", "游玩设施", "观光车", "正面", "区间车要求系安全带，安全意识到位", "坐车要系安全带，安全意识点赞")]}
    x["meta"] = meta("SEN", "772157863|1", x["raw"]["review_id"], "真实", 0.9, "中", ["一评多维", "评分与情感不一致"],
                     notes="raw 只有 review_id、poi_name、rating、publish_time、content、travel_type 的原值，其余字段（含 images）手头没有原值，置 null。")
    return finish(x, [{"rule": "不超过 5 条，一条只覆盖一个维度", "pass": True}, {"rule": "核心观点 10~30 字、含对象和评价点", "pass": True},
                      {"rule": "实体在码表内（手册 7.3.2，8 大类 / 29 子类）", "pass": True}])


# ================================================================ SEN ② 图文评论（构造）
def sen_image():
    x = base("SEN", "senl_684170023_v1")
    content = "祈年殿真的太震撼了，蓝瓦金顶拍出来超好看！就是人也太多了吧，台阶上全是人，想拍张没人的照片根本不可能😅 检票倒是挺快的"
    x["raw"] = {"review_id": 684170023, "poi_id": 75599, "poi_name": "天坛公园", "user_id": "U70231456", "user_level": "V2", "rating": 4,
                "publish_time": "2026-08-10 17:26:41", "content": content, "content_len": len(content), "images": [IMG_A], "useful_count": 6,
                "source": "OTA评论", "travel_type": "朋友结伴", "reply": None, "is_deleted": 0}
    x["media"] = [{"id": "img1", "type": "image", "role": "评论配图第 1 张", "url_path": "images[0]", "text_path": None}]
    x["perception"] = [
        P("p1", "img1", "主体形态", "圆形三重檐攒尖顶殿宇，屋面深蓝色琉璃瓦，顶端金色圆球宝顶", bbox=[110, 48, 945, 640]),
        P("p2", "img1", "人流", "殿前台基、台阶和前景挤满游客，台阶上几乎没有空位", bbox=[0, 620, 1000, 1000]),
        P("p3", "img1", "环境光线", "晴天，光线充足，主体清晰", whole=True),
        P("p4", "img1", "设施状况", "画面里没有检票口、闸机或排队队列", whole=True)]
    x["reasoning"] = {"steps": [
        step(1, "读评论原文、配图和元数据", "评论 1 张配图：晴天正面拍的圆形三重檐蓝瓦殿宇（p1、p3），殿前和台阶挤满游客（p2）。文字先夸祈年殿震撼好看，再抱怨人太多，最后说检票快；评分 4 星只作参考。",
             [*ev_p("p1", "p3", "p2"), ev("raw", "rating", "4"), rule("T4-情感判定(4)", "评分不作为依据，必须独立判断文本情感")]),
        step(2, "评价维度与片段（图文对齐）", "文字拆出 3 个评价对象：祈年殿建筑外观、游客拥挤、检票效率。图文对齐：「蓝瓦金顶」对应图中深蓝琉璃瓦和金色宝顶（p1）；「台阶上全是人」对应图中台阶人群（p2）；检票在图里没有对应画面（p4）。",
             [*ev_p("p1", "p2", "p4"), ev("raw", "content", "祈年殿真的太震撼了，蓝瓦金顶拍出来超好看"), ev("raw", "content", "台阶上全是人"),
              ev("raw", "content", "检票倒是挺快的")]),
        step(3, "对照实体码表、判极性", "祈年殿 → 景点项目·人文景观；台阶人多 → 地理位置·区域；检票 → 地理位置·出入口（检票口）。建筑外观震撼好看 → 正面；人太多拍不了照 → 负面；检票快 → 正面。情感都以文字为准，配图对前两条是佐证，对检票无关。",
             [rule("T4-情感判定(1)", "三值：正面 / 中性 / 负面，不设混合"), rule("T4-多模态(1)", "情感以文字为准，图只作佐证；图文矛盾以文字为准并写明")]),
        step(4, "合并、拆分与剔除", "「震撼」「好看」同一对象同一极性，合并 1 条；拥挤和检票是不同维度，分开；图里能看到的晴天、栏杆等文字没评价，不单凭图新增情感；表情符号不改变极性。",
             [*ev_p("p3"), rule("T4-抽取粒度(2)", "同一维度内多条相近表达合并 1 条"), rule("T4-多模态(2)", "不单凭图片新增情感")]),
        step(5, "情感反馈", "正常标注，3 条：建筑外观正面（图佐证）、游客拥挤负面（图佐证）、检票效率正面（图无关）。",
             [*ev_p("p1", "p2", "p4"), rule("T4-核心观点(1)(2)", "含对象 + 评价点，10~30 字"), rule("T4-多模态(3)", "图中能定位到支持区域记佐证，有图但无关记无关")])],
        "summary": "评论配图为晴天正面拍的蓝瓦金顶三重檐殿宇，殿前台阶挤满游客。文字夸祈年殿震撼好看，与图中蓝瓦金顶互证，记正面；抱怨人多拍不了照，与图中台阶人群互证，记拥挤负面；检票快图中没有对应画面，记正面、图证无关。情感以文字为准，不单凭图新增；4星评分只作参考，正常标注3条。"}
    x["output"] = {"discard": "正常标注", "feedbacks": [
        {"level1": "景点项目", "level2": "人文景观", "entity": "祈年殿", "polarity": "正面", "opinion": "祈年殿建筑震撼，蓝瓦金顶外观好看",
         "quote": "祈年殿真的太震撼了，蓝瓦金顶拍出来超好看", "image_support": "佐证"},
        {"level1": "地理位置", "level2": "区域", "entity": "祈年殿台阶", "polarity": "负面", "opinion": "祈年殿台阶游客过多，难拍到无人照片",
         "quote": "就是人也太多了吧，台阶上全是人，想拍张没人的照片根本不可能", "image_support": "佐证"},
        {"level1": "地理位置", "level2": "出入口", "entity": "检票口", "polarity": "正面", "opinion": "检票口通行速度快，入园顺畅",
         "quote": "检票倒是挺快的", "image_support": "无关"}]}
    x["meta"] = meta("SEN", "684170023|1", x["raw"]["review_id"], "构造", 0.88, "中", ["图文互证", "一评多维"],
                     notes="按原始数据规则 5.2 的数据字典构造的图文评论，配图为真实游客点评图。")
    return finish(x, [{"rule": "不超过 5 条，一条只覆盖一个维度", "pass": True}, {"rule": "情感以文字为准，图只作佐证", "pass": True},
                      {"rule": "实体在码表内（手册 7.3.2，8 大类 / 29 子类）", "pass": True}])


# ================================================================ NAR 个性化讲解（真实，纯文本）
def nar_text():
    x = base("NAR", "narl_nar_20260630_05058812_v1")
    intro = ("龙兴寺风景区位于安徽省滁州市凤阳县府城镇，地处凤阳城北凤凰山日精峰下，始建于明洪武十六年（1383年），是明朝开国皇帝朱元璋敕建的皇家寺庙，"
             "其前身为朱元璋早年出家礼佛的於皇寺（后称皇觉寺）。作为与朱明王朝渊源深厚的古刹，1981年它被列为安徽省第一批省级重点文物保护单位，同时是全国重点开放寺院，"
             "2009年获评国家3A级旅游景区，景区内留存有众多明清碑刻、文物遗存，承载着厚重的明代历史文化底蕴，是探访明代皇家宗教文化脉络的重要去处。")
    facts = [("景区简介", intro), ("等级", "3A"), ("称号", "全国重点开放寺院"), ("主要景点", "龙兴古刹牌楼,大雄宝殿,龙兴寺碑,第一山碑,龙兴晚钟,六角亭"),
             ("面积", "1282.5 亩"), ("山水资源", "凤凰山日精峰"), ("建议游玩时长", "1-2小时"), ("最佳游玩季节", "春季、秋季"), ("景区类型", "历史文化")]
    profile = {k: None for k in ["visitor_id", "性别", "年龄", "年龄段", "客源省份", "客源城市", "客源城市等级", "出游客群编码", "出游客群名称", "同行结构描述",
                                 "同行成人数", "同行儿童数", "同行长者数", "儿童年龄", "收入水平", "价格敏感度", "会员等级", "首选购票渠道", "提前预订习惯",
                                 "年出游次数", "偏好景区类别Top3", "兴趣标签", "客户价值分层", "最近到访日期"]}
    profile.update({"年龄段": "36-45", "客源城市": "成都市", "出游客群名称": "亲子家庭", "同行结构描述": "父母带1个孩子", "同行儿童数": 1, "儿童年龄": 12,
                    "偏好景区类别Top3": ["博物馆", "人文景观", "历史遗迹"], "兴趣标签": ["建筑美学", "宫廷史", "书画艺术"]})
    x["raw"] = {"request_id": "nar_20260630_05058812", "scene": None, "request_time": None,
                "poi": {"poi_id": None, "poi_name": None, "scenic_id": None, "sub_poi_id": None, "sub_poi_name": "龙兴寺风景区",
                        "province": "安徽省", "city": "滁州市", "district": "凤阳县"},
                "sub_poi_knowledge": {"kb_id": "SCN_PFTSCB03004235", "kb_version": "2026-06-29", "facts": [{"attr": a, "value": v} for a, v in facts],
                                      "taboos": ["不得编造具体数字（如未收录的面积、数量、年份）", "不得渲染野史传闻", "不得评论宗教信仰"],
                                      "visit_rules": ["若无临时通知，景区全年正常开放，特殊时段相关调整将另行公告"]},
                "visitor_profile": profile,
                "task_params": {"字数上限": 300, "讲解风格": None, "输出语言": "zh-CN", "禁止事项": ["编造未收录事实", "绝对化表述", "商业推销"],
                                "当前所处位置": "龙兴寺风景区附近"}}
    text = ("小朋友，咱们现在就在龙兴寺风景区门口。先抬头找一找身后的那座山——它叫凤凰山日精峰，寺就建在它脚下。猜一猜：哪位皇帝小时候在寺里出过家？"
            "答案是明朝开国皇帝朱元璋！这座寺的前身，就是他早年出家礼佛的於皇寺，后来叫皇觉寺。等他当了皇帝，在洪武十六年（1383年）下令建起了这座龙兴寺。"
            "进去以后先穿过龙兴古刹牌楼，再到大雄宝殿；别忘了去看龙兴寺碑和第一山碑，比一比两块碑上的字，看看你更喜欢哪一块。爸爸妈妈喜欢书法和建筑，"
            "可以在碑前多停一会儿。整个游览留出1到2小时就够了。")
    K = "sub_poi_knowledge.facts"
    n_chars = len(re.sub(r"\s", "", text))
    x["reasoning"] = {"steps": [
        step(1, "读画像（谁在听）和知识", "听众是亲子家庭：父母带 1 个 12 岁孩子，兴趣标签为建筑美学、宫廷史、书画艺术；当前在龙兴寺风景区附近，字数上限 300，没有指定风格。知识库 9 条；禁忌：不编数字、不渲染野史、不评论宗教信仰。",
             [ev("raw", "visitor_profile.出游客群名称", "亲子家庭"), ev("raw", "visitor_profile.儿童年龄", "12"), ev("raw", "task_params.字数上限", "300"),
              ev("raw", "sub_poi_knowledge.taboos[2]", "不得评论宗教信仰")]),
        step(2, "可用的知识点", "可讲：朱元璋敕建，前身是他早年出家礼佛的於皇寺（后称皇觉寺），洪武十六年（1383 年）始建；寺在凤凰山日精峰下；龙兴古刹牌楼、大雄宝殿、龙兴寺碑、第一山碑；建议游玩 1-2 小时。",
             [ev("knowledge", f"{K}[0].value", "始建于明洪武十六年（1383年），是明朝开国皇帝朱元璋敕建的皇家寺庙"),
              ev("knowledge", f"{K}[3].value", "龙兴古刹牌楼,大雄宝殿,龙兴寺碑,第一山碑"), ev("knowledge", f"{K}[5].value", "凤凰山日精峰"),
              ev("knowledge", f"{K}[6].value", "1-2小时")]),
        step(3, "对照画像定风格与篇幅", "出游客群为亲子家庭，优先于兴趣标签，定为亲子趣味型；12 岁孩子听得懂故事和小任务，用「找一找」「猜一猜」「比一比」互动；兼顾家长的书法和建筑兴趣，点到碑刻；控制在 300 字以内。",
             [rule("NAR-风格(P1)", "出游客群 = 亲子家庭 → 亲子趣味型，压过兴趣标签"), ev("raw", "visitor_profile.兴趣标签", "书画艺术")]),
        step(4, "舍弃的知识点与库外内容", "舍弃面积 1282.5 亩（对孩子太抽象）、3A 等级和称号（与现场游览无关）、文保和获评年份；不加入知识库以外的传说和评价，不谈宗教信仰，不推销。",
             [rule("NAR-知识", "知识只能来自知识库，宁可讲得薄，不可讲得假"), ev("raw", "task_params.禁止事项[2]", "商业推销")]),
        step(5, "风格 + 讲解正文", f"亲子趣味型讲解，{n_chars} 字（上限 300），用到 4 条知识，全部来自知识库。",
             [rule("NAR-篇幅", "篇幅是硬约束，超字数直接退回")])],
        "summary": "听众是父母带12岁孩子的亲子家庭，按P1规则出游客群优先，定为亲子趣味型。从知识库选朱元璋早年出家的於皇寺、洪武十六年敕建、凤凰山日精峰、牌楼与大殿、两块名碑和1到2小时游览建议，用找一找、猜一猜、比一比带孩子互动，碑刻兼顾家长的书法兴趣。舍弃面积和等级等抽象信息，不加库外内容，控制在300字内。"}
    x["output"] = {"style": "亲子趣味型", "style_basis": "P1：出游客群 = 亲子家庭（同行儿童 1 人，12 岁），优先于兴趣标签",
                   "used_facts": ["景区简介", "山水资源", "主要景点", "建议游玩时长"],
                   "dropped_facts": [{"attr": "面积", "why": "1282.5 亩对孩子太抽象"}, {"attr": "等级", "why": "与现场游览无关"},
                                     {"attr": "称号", "why": "与现场游览无关"}, {"attr": "最佳游玩季节", "why": "人已经在景区门口"},
                                     {"attr": "景区类型", "why": "分类信息，不适合口播"}],
                   "text": text, "char_count": len(re.sub(r"\s", "", text)), "char_limit": 300}
    x["meta"] = meta("NAR", "nar_20260630_05058812|1", x["raw"]["request_id"], "真实", 0.85, "中", ["纯文本", "亲子画像"],
                     notes="raw 取自交付样本；scene、request_time、poi 的 poi_id / poi_name / scenic_id / sub_poi_id、visitor_profile 中 16 个字段手头没有原值，置 null。本任务输入没有媒体，感知层为空。")
    return finish(x, [{"rule": "不超过字数上限", "pass": True, "note": f"{x['output']['char_count']} / 300"},
                      {"rule": "只用知识库内容，不编数字", "pass": True}, {"rule": "不评论宗教信仰、不推销", "pass": True}])


# ================================================================ 景点图像识别：走一遍真实流程（模型输出 → 规则检查 → 四张表 → 完整结构 → 标准 JSON → 微调样本）
PIPE_FILE = OUT / "景点图像识别_思维链样例.json"
CLOSEUP_CASE = "局部特写 → 照样选中来源（引导标注）"
CLOSEUP_STEPS = [  # v3 引导标注后，样例二的 T1 推理步骤（v2 盲标时结论是「无法判断」）
    {"step": "主体形态", "text": "仰拍八角亭内部，顶部八角形天窗不封顶，正下方是一口罩铁网的石砌井口，天窗对井口，是一座覆在井上的井亭；旁有一根方形石柱。"},
    {"step": "材质结构", "text": "天花和梁枋施青绿彩画，间有成片蓝色纹样；朱红立柱和木围栏；亭外红墙，墙帽为绿色琉璃瓦。"},
    {"step": "环境光线", "text": "晴天，天窗处强逆光，有明显眩光，亭内细节可辨；只拍到局部，看不到主殿外观。"},
    {"step": "逐一排除", "text": "闽清宏琳厝景区是民居，没有官式红墙琉璃瓦和彩画井亭，排除；登封中岳庙景区是道教宫观，图中没有香炉、殿宇、神像等宫观元素，排除。"},
    {"step": "结论", "text": "井亭形制、以蓝色为主调的彩画、红墙绿琉璃瓦与祭祀建筑群相符，判为天坛公园；局部特写，置信度中等。"},
]


def img_pipeline(samples):
    """以上一版文件里的图片、候选、T1 推理步骤为输入（不改），图特征取标准样例的感知层（带 bbox），重新生成整条流程的样例。"""
    from workbench.services.labeling import img_label as A
    prev = json.loads(PIPE_FILE.read_text(encoding="utf-8"))
    out = []
    for item, std in zip(prev, samples[:2]):
        rec0 = item["record"]
        img = dict(rec0["image"], width=str(rec0["image"]["image_width"]), height=str(rec0["image"]["image_height"]))
        prel = {c["no"]: c for c in std["prelabel"]["candidates"]}
        cands = [dict(no=c["no"], scenic_id=c["scenic_id"], scenic_name=c["scenic_name"], province=c["province"], city=c["city"],
                      main_type=c["main_type"], sub_type=c["sub_type"], grade=c["grade"], role=c["role"], pick_rule=c["pick_rule"],
                      core=prel[c["no"]]["core"], desc=prel[c["no"]]["desc"]) for c in rec0["candidates"]]
        dec = {c["no"]: c for c in std["output"]["candidates"]}
        model_output = {
            "features": [{"type": p["aspect"], "desc": p["desc"], "bbox": p["region"].get("bbox")} for p in std["perception"]],
            "candidates": [{"no": n, "decision": dec[n]["decision"], "reason": dec[n]["reason"]} for n in "ABC"],
            "steps": CLOSEUP_STEPS if std["sample_id"] == "imgl_PFTSCE01001756_5360155062386798170_v1"
            else [{"step": st["step"], "text": st["text"]} for st in rec0["reasoning"]["steps"]],
            "reasoning": std["reasoning"]["summary"],
            "result": std["output"]["candidate_no"] or std["output"]["result"], "boundary": std["output"]["boundary"],
            "confidence": std["meta"]["confidence"]}
        norm, flags = A.check(model_output, cands)
        assert not flags, flags
        rows = A.build_rows(img, 1, cands, norm=norm, flags=flags, model=MODEL)
        rows["task"].update(labeled_at=LABELED_AT, travel_date=20261203)
        for k in ("candidates", "features", "steps"):
            for r in rows[k]:
                r["travel_date"] = 20261203
        rec = A.assemble(rows)
        std2 = S.from_img_record(rec, run_id="样例")
        assert S.validate(std2) == [], S.validate(std2)
        case = CLOSEUP_CASE if std["output"]["boundary"] == "局部特写或遮挡" else item.get("case") or item.get("说明")
        out.append({"case": case, "model_output": model_output, "record": rec, "standard": std2,
                    "sft": S.to_sft(std2, "think"),
                    "tables": {A.TABLE_OF[k]: ([rows[k]] if k == "task" else rows[k]) for k in A.TABLE_OF}})
    PIPE_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with open(OUT / "景点图像识别_微调样本.jsonl", "w", encoding="utf-8") as f:
        for x in out:
            f.write(json.dumps(x["sft"], ensure_ascii=False) + "\n")


def main():
    samples = [img_match(), img_closeup(), cs_card(), cs_image_voice(), ge_audio(), sen_text(), sen_image(), nar_text()]
    bad = {x["sample_id"]: S.validate(x) for x in samples}
    bad = {k: v for k, v in bad.items() if v}
    if bad:
        for k, v in bad.items():
            print(k, *v, sep="\n  ")
        raise SystemExit(1)
    (OUT / "标准JSON_五个数据集.json").write_text(json.dumps(samples, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with open(OUT / "标准JSON_五个数据集_微调样本.jsonl", "w", encoding="utf-8") as f:
        for x in samples:
            f.write(json.dumps(S.to_sft(x, "think"), ensure_ascii=False) + "\n")
    with open(OUT / "标准JSON_五个数据集_微调样本_swift.jsonl", "w", encoding="utf-8") as f:
        for x in samples:
            f.write(json.dumps(S.to_swift(x, "think"), ensure_ascii=False) + "\n")
    img_pipeline(samples)
    print(f"{len(samples)} 条样例全部通过校验；景点图像识别流程样例已重新生成")


if __name__ == "__main__":
    main()
