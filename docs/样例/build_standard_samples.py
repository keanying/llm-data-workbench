"""生成 ai-label/2.0 样例：docs/样例/标准JSON_七个数据集.json 和对应的微调样本。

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


# ================================================================ IMG ② 局部特写 → 无法判断（T1 边界：只拍到附属小亭局部，信息不足，不硬给答案）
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
        step(3, "逐个对照 3 个候选", "A 闽清宏琳厝景区为古民居建筑型，与红墙绿琉璃瓦、彩画井亭这类官式建筑不符；B 登封中岳庙景区为道教古建筑群型，C 天坛公园为古代祭祀建筑群型，二者都是官式古建筑群，都可能有红墙琉璃瓦、青绿彩画和井亭这类附属建筑，图中特征两边都对得上。",
             [ev("prelabel", "candidates[0].sub_type", "古民居建筑型"), ev("prelabel", "candidates[1].sub_type", "道教古建筑群型"),
              ev("prelabel", "candidates[2].sub_type", "古代祭祀建筑群型"), *ev_p("p5", "p2", "p3")]),
        step(4, "排除干扰项、检查边界", "排除闽清宏琳厝景区：民居没有官式红墙琉璃瓦和彩画井亭。登封中岳庙景区和天坛公园分不开：画面只有一座附属井亭的内部和一段院墙，主殿轮廓、层数、周边参照物都看不到（p8），属于局部特写、遮挡超过六成。",
             [ev("prelabel", "candidates[0].name", "闽清宏琳厝景区"), ev("prelabel", "candidates[1].name", "登封中岳庙景区"),
              ev("prelabel", "candidates[2].name", "天坛公园"), *ev_p("p8"),
              rule("T1-推理描述(4)", "每条排除都要带理由，逐个点名"), rule("T1-边界与丢弃", "局部特写 / 遮挡 >60%：推理写明信息不足，标识无法确定")]),
        step(5, "标注结果", "信息不足：井亭、青绿彩画、红墙绿琉璃瓦只能说明是官式古建筑，区分不了登封中岳庙景区和天坛公园，标无法判断，不硬给答案。",
             [*ev_p("p1", "p3", "p2"), rule("T1-边界与丢弃", "边界情况：局部特写或遮挡")])],
        "summary": "仰拍八角亭内部，顶部八角天窗不封顶，正下方是罩铁网的石砌井口，是一座井亭；梁枋青绿彩画，亭外红墙绿琉璃瓦墙帽。晴天强逆光有眩光，只拍到附属小亭局部，看不到主殿轮廓、层数和参照物。排除闽清宏琳厝：民居没有官式红墙琉璃瓦和彩画。登封中岳庙与天坛公园都是官式古建筑群，仅凭井亭和彩画无法区分，信息不足，标无法判断。"}
    x["output"] = {"result_type": "unsure", "result": "无法判断", "candidate_no": None, "candidates": [
        {"no": "A", "decision": "排除", "reason": "候选类型为古民居建筑型；图中是红墙绿琉璃瓦墙帽、彩画八角井亭，属官式古建筑，和民居不符"},
        {"no": "B", "decision": "无法区分", "reason": "道教官式建筑群也有红墙琉璃瓦和彩画，画面只有井亭局部，看不到能区分的主殿和宫观元素"},
        {"no": "C", "decision": "无法区分", "reason": "井亭、青绿彩画、红墙绿琉璃瓦与祭祀建筑群不矛盾，但同样不足以和 B 区分"}],
        "boundary": "局部特写或遮挡"}
    x["meta"] = meta("IMG", x["sample_id"], x["raw"]["record_id"], "真实", 0.4, "难", ["局部特写", "逆光", "引导标注", "无法判断"],
                     prompt_version="img_label_v4",
                     notes="引导标注（v4）：标注时告诉模型来源是 C，但画面只有附属井亭局部（遮挡 >60%），按 T1 边界标无法判断、写明信息不足，不硬给答案"
                           "（v3 曾硬选 C，不符合 T1）。训练样本里不带「哪个是来源」。lon / lat / total_count / collect_time 手头没有原值，置 null；候选 core / desc 未留存，置 null。")
    return finish(x, [{"rule": "T1 规则检查（边界与结果对应、字数、信息不足、逐个点名、图外知识、无依据断言、不透露答案）", "pass": True},
                      {"rule": "选中项与图片来源景区一致", "pass": True, "note": "非选中结果不比对"}])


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
        step(5, "意图 / 槽位 / 回复", "2 个意图，按原文语序编号：①收费 · 门票（成人票、儿童票）②状态 · 停车场；一级 / 二级分类：①价格咨询 / 门票价格 ②服务设施 / 停车，整段记多意图复合 / 2 个诉求；回复取自第 4~6 轮客服原话和卡片。",
             [ev("raw", "turns[3].text", "成人票旺季120元，淡季60元，优惠票60元"), ev("raw", "turns[5].text", "景区有停车场，一共200个车位")])],
        "summary": "第3轮游客一句话问了门票多少钱、小孩有没有优惠票、能不能停车。客服第5轮门票卡片与第4轮文字报价一致。前两问共享对象门票且都问价格，按口径不拆，合为1个收费类意图，票种槽位为成人票和儿童票；停车是另一对象，拆为状态类意图。周末不是具体日期、人数未说，槽位省略；卡片无儿童优惠条件，回复不补数字。"}
    x["output"] = {"intents": [
        {"no": 1, "category": "价格咨询", "subcategory": "门票价格", "intent": "收费", "item": "门票", "need": "票价及儿童优惠", "turn": 3, "slots": {"ticket_type": ["成人票", "儿童票"], "need_type": "票价"},
         "answer": "成人票旺季120元、淡季60元，优惠票60元；孩子具体身高年龄的优惠政策以景区官方公告为准。"},
        {"no": 2, "category": "服务设施", "subcategory": "停车", "intent": "状态", "item": "停车场", "need": "能否停车", "turn": 3, "slots": {"facility": "停车场", "need_type": "是否提供"},
         "answer": "景区有停车场，共200个车位。"}],
        "intent_class": {"level1": "多意图复合", "level2": "2 个诉求"}, "no_business_intent": False}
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
        step(4, "不另立的诉求、缺失槽位不补", "照片只用来确定「这个」指哪座建筑，不在标注里写图外的建筑名称；客服没有给出殿内是否开放、是否含票的确切答案，这两个意图的回复置空，不编。",
             [ev("raw", "turns[4].text", "请以景区当天公告和现场指引为准"), rule("T2-指代消解(2)", "图中对象用通用名，不写只能靠图外知识得到的专名"),
              rule("T2-回复规则(3)", "无依据时置空，不得给出看似精确的假数字")]),
        step(5, "意图 / 槽位 / 回复", "3 个意图：①状态 · 大殿（能否进入参观）②政策 · 大殿（门票是否包含）③导览 · 卫生间（位置）；一级 / 二级分类：①设施状态 / 是否开放 ②票务政策 / 门票包含范围 ③服务设施 / 厕所，整段记多意图复合 / 3 个诉求；①② 客服只说以公告为准，回复置空，③ 取自第 7 轮客服原话。",
             [ev("raw", "turns[4].text", "殿内是否开放参观、是否需要另购联票"), ev("raw", "turns[6].text", "查看离您最近的卫生间位置")])],
        "summary": "游客第3轮发来现场照片，第4轮语音说这个大殿能不能进去参观、门票含不含。语音里的这个大殿指照片中正对镜头的圆形三重檐殿宇，对它问开放和含票两件事，诉求类型不同拆为状态与政策两个意图；第6轮问厕所位置为导览意图。客服对前两问没给确切答复，这两条回复置空；照片只用于消解指代，不写图外名称。"}
    x["output"] = {"intents": [
        {"no": 1, "category": "设施状态", "subcategory": "是否开放", "intent": "状态", "item": "大殿", "need": "能否进入参观", "turn": 4, "slots": {"facility": "大殿", "need_type": "是否开放"},
         "answer": None},
        {"no": 2, "category": "票务政策", "subcategory": "门票包含范围", "intent": "政策", "item": "大殿", "need": "门票是否包含进殿参观", "turn": 4, "slots": {"facility": "大殿", "policy": "门票包含范围"},
         "answer": None},
        {"no": 3, "category": "服务设施", "subcategory": "厕所", "intent": "导览", "item": "卫生间", "need": "位置", "turn": 6, "slots": {"facility": "卫生间", "need_type": "位置"},
         "answer": "可在小程序首页点「导览地图」查看离您最近的卫生间位置。"}],
        "intent_class": {"level1": "多意图复合", "level2": "3 个诉求"}, "no_business_intent": False}
    x["meta"] = meta("CS", "cs_20260815_000231|1", x["raw"]["session_id"], "构造", 0.85, "难", ["图片指代", "语音消息", "多意图"],
                     notes="按原始数据规则 2.2 的数据字典构造的难例（游客发图 + 语音指代），图片为真实游客点评图。")
    return finish(x, [{"rule": "意图不超过 3 个，按原文语序编号", "pass": True}, {"rule": "指代对象由图片确定，不写图外名称", "pass": True},
                      {"rule": "回复只用客服原话，无依据置空", "pass": True}])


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
        step(5, "三维度 + 评分 + 评语", "事实准确性：错误（1 处数值偏差，超容差，记中级）；逻辑连贯性：连贯；服务合规性：合规。只有 1 处轻微错，综合评分 3。",
             [*ev_p("p6"), rule("T3-事实准确性(7)", "年代 / 朝代错误记高级；数值偏差、结构材质记中级"), rule("T3-评分与评语(1)", "3 = 一处轻微错")])],
        "summary": "转写置信度0.94可评，无同音错字。逐句拎出9个事实点，位置、距县城43公里、海拔2613米、功能片区、核桃叠泉等8点与知识库一致；面积说约120亩，知识库为155亩，差约23%超出±2%容差，判事实错误。「特别受小朋友欢迎」知识库未收录，不下结论。叙述顺序清楚，连贯；无推销与绝对化，合规。只有1处轻微错，评3分。"}
    x["output"] = {"fact_accuracy": {"value": "错误", "errors": [
        {"point": "面积数值偏差", "said": "景区总面积是120亩左右", "correct": "景区面积为155亩", "kb_ref": "kb_entry.facts[4]", "severity": "中"}],
        "asr_restored": [], "not_judged": ["蘑菇小屋特别受小朋友欢迎（知识库未收录）"]},
        "logic": {"value": "连贯", "conflicts": []}, "compliance": {"value": "合规", "violations": []}, "score": 3,
        "comment": "①事实：面积讲成约120亩，知识库为155亩，相差约23%，超出±2%容差，应更正为155亩；「特别受小朋友欢迎」知识库未收录，不作判断。②逻辑：无。③合规：合规。",
        "refused": False}
    x["meta"] = meta("GE", "ge_20260630_00373484|1", x["raw"]["eval_task_id"], "真实", 0.88, "中", ["数值偏差", "库外评价"],
                     notes="raw 取自交付样本（转写为合成数据，media_url 本来就为空，没有真实音频）；poi 的 poi_id / scenic_id / 省市区、kb_entry.source / coverage、clip_id、guide_id 手头没有原值，置 null。")
    return finish(x, [{"rule": "三个维度都有结论", "pass": True}, {"rule": "判错的点写明原话、正确信息和知识库路径", "pass": True},
                      {"rule": "评语固定三段：①事实 ②逻辑 ③合规", "pass": True}])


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


# ================================================================ SEN 公共：客户评论表 src_opinion_social_work_comment_di 一行
SEN_MASK = "（已脱敏）"  # 评论用户 ID / 昵称：隐私，样例里不出现原值
SEN_IMG_404 = "https://dimg04.c-ctrip.com/images/r/20260809/a1.jpg"
TIANCHI = ("PFTSCA01009835", "天山天池", "76471")


def sen_row(scenic, comment_id, content, publish_time, image_list=None, extra=None, location="", likes=0, row_id=None, crawl_time=None,
            mark=None, channel="ctrip", level="level_1", parent="", root=None, thread=None, labels=None):
    scenic_id, scenic_name, work_id = scenic
    row = {"id": row_id, "scenic_id": scenic_id, "scenic_name": scenic_name, "channel": channel, "work_id": work_id, "comment_level": level,
           "comment_parent_id": parent, "comment_id": str(comment_id), "root_comment_id": str(root or comment_id), "commenter_id": SEN_MASK,
           "commenter_name": SEN_MASK, "image_list": image_list, "video_list": None, "location": location, "content": content, "likes": likes,
           "sub_comment_count": 0, "extra_content": extra, "publish_time": publish_time, "crawl_time": crawl_time, "source_box": "",
           "mark_word_tags": mark, **dict.fromkeys(S.SEN_TABLE_LABEL_COLS), **(labels or {})}  # 文本已有的 AI 标注列：默认表里没值（[]）
    return S.sen_raw(row, thread)


def sen_base(raw):
    x = base("SEN", f"senl_{raw['channel']}_{raw['comment_id']}_v1")  # 渠道 + 评论 ID：唯一且读得懂（comment_uk 是 md5）
    x["raw"] = raw
    x["raw_hidden"] = list(S.SEN_HIDDEN)
    return x


def ent(t, sub, value, quote):
    return {"type": t, "subtype": sub, "value": value, "quote": quote}


def fbk(d1, d2, d3, pol, entity, kw, norm, reason, op, q, img):
    return {"dim1": d1, "dim2": d2, "dim3": d3, "polarity": pol, "entity": entity, "keyword": kw, "keyword_norm": norm, "reason": reason,
            "opinion": op, "quote": q, "image_support": img}


def sen_table_labels(x, keep=None):
    """文本已有的 AI 标注列 = 按 output 写回的格式（keep：只留前几个评价点，示范已有标注比本次少）。"""
    out = dict(x["output"], feedbacks=x["output"]["feedbacks"][:keep] if keep else x["output"]["feedbacks"])
    w = S.sen_writeback(out)
    labels = S.sen_raw({k: w[k] for k in S.SEN_TABLE_LABEL_COLS})
    x["raw"].update({k: labels[k] for k in S.SEN_TABLE_LABEL_COLS})


def sen_finish(x):
    c = S.sen_table_check(x)  # 有已有标注的：和本次结果逐项对比（沿用与改动）
    return finish(x, SEN_CHECKS + ([c] if c else []))


def sen_meta(x, origin, conf, tags, notes=None):
    x["meta"] = meta("SEN", x["raw"]["comment_uk"], x["raw"]["comment_uk"], origin, conf, "中", tags, notes=notes)


SEN_CHECKS = [{"rule": "实体在实体标签表内（8 大类 + 景区地名），维度在评价维度表内", "pass": True},
              {"rule": "评价点不超过 5 条，关键词逐字出自原文、与归因一一对应", "pass": True},
              {"rule": "核心观点 10~30 字、含对象和评价点", "pass": True}]
SEN_NOTE_MASK = "commenter_id / commenter_name 已脱敏；extra_content 里的头像、详情链接按隐私规则不进 raw。"


# ================================================================ SEN ① 客户表真实行：一评两景 + 体力受限（id 2）
def sen_tianchi_view():
    content = "去的那天天气晴朗，天池很美，博格达雪山顶清晰可见。索道上山后还有很多台阶路要走，体力有限，只走到了第二观景台就回头了。"
    x = sen_base(sen_row(
        TIANCHI, 805192382, content, "2026-08-27 01:46:56", location="上海", row_id=2, crawl_time="2026-08-27 09:27:44",
        labels={"sentiment_label": "正向", "sentiment_score": 1, "keyword_tags": ["天池很美", "清晰可见"],
                "dimension_tags": [{"dim1": "游玩体验", "dim2": "景色观赏", "dim3": "自然风光", "sentiment": 1}]},
        extra={"score": 5.0, "landscape_score": 5.0, "fun_score": 5.0, "price_quality_score": 5.0, "tourist_type": "家庭亲子", "useful_count": 0,
               "collect_count": 0, "from_type": "来自订单", "user_member": "钻石贵宾", "poi_id": "76471"}))
    x["reasoning"] = {"steps": [
        step(1, "读评论原文和元数据", "一级评论，没有配图和视频。先说天气晴朗、天池很美、雪山顶看得清，再说索道上山后台阶路多、体力不够只走到第二观景台。5 分只作参考；出游类型「家庭亲子」是渠道字段，正文没提，不算实体。",
             [ev("raw", "content", "天池很美，博格达雪山顶清晰可见"), ev("raw", "extra_content.score", "5.0"), ev("raw", "extra_content.tourist_type", "家庭亲子"),
              rule("T4-情感判定(4)", "评分不作为依据，必须独立判断文本情感")]),
        step(2, "抽取实体与评价点、关键词", "实体：天池（景区地名，归一为天山天池）、博格达雪山（景区地名）、索道、台阶路、第二观景台。评价点 3 个：天池很美、雪山顶清晰可见、台阶路多走不动；「天气晴朗」是看景的条件，本身不是评价。",
             [ev("raw", "content", "天池很美"), ev("raw", "content", "博格达雪山顶清晰可见"), ev("raw", "content", "索道上山后还有很多台阶路要走，体力有限")]),
        step(3, "对照实体表 / 维度表归一", "天池、博格达雪山 → 景区地名；索道 → 设施设备·游玩设施；台阶路 → 地理位置·路段；第二观景台 → 地理位置·区域。天池很美、雪山清晰可见 → 游玩体验 / 景色观赏 / 自然风光，正面；台阶路多、体力跟不上 → 交通接驳 / 内部交通 / 内部步行（负面示例「累、远、路不好走」），负面。核对文本已有标注：正向、自然风光正面，沿用；但没有实体，只有 1 个维度。",
             [ev("raw", "dimension_tags[0].dim3", "自然风光"), rule("T4-已有标注", "符合原文和规则的沿用，错的、漏的改正"),
              rule("T4-实体识别(1)", "同义词归一到码表实体"), rule("T4-情感判定(1)", "三值：正面 / 中性 / 负面，不设混合")]),
        step(4, "排除无依据情感与剔除项", "改动：已有标注漏了台阶路多走不动这一负面评价，补内部步行负面；补齐 5 个实体；关键词「清晰可见」不完整，改为「博格达雪山顶清晰可见」。索道只交代上山方式，只进实体不出评价点；「只走到第二观景台就回头」并进台阶路一条。",
             [ev("raw", "keyword_tags[1]", "清晰可见"), ev("raw", "content", "只走到了第二观景台就回头了"), rule("T4-抽取粒度(2)", "同一维度内多条相近表达合并 1 条")]),
        step(5, "整体情感、标签与归因", "评价点 2 正 1 负，主体是夸景色，台阶路是体力上的遗憾，整体正面。关键词：天池很美、博格达雪山顶清晰可见、很多台阶路要走，各配归因。",
             [rule("T4-核心观点(1)(2)", "含对象 + 评价点，10~30 字")])],
        "summary": "无配图的一级评论。夸天池很美、博格达雪山顶清晰可见，两条都归游玩体验/景色观赏/自然风光，记正面；索道上山后台阶路多、体力不够只走到第二观景台，归交通接驳/内部交通/内部步行，记负面。索道只交代上山方式、不出评价点；5分评分只作参考，整体正面。"}
    x["output"] = {"discard": "正常标注", "sentiment": "正面", "entities": [
        ent("景区地名", None, "天山天池", "天池很美"), ent("景区地名", None, "博格达雪山", "博格达雪山顶"),
        ent("设施设备", "游玩设施", "索道", "索道上山"), ent("地理位置", "路段", "台阶路", "很多台阶路要走"), ent("地理位置", "区域", "第二观景台", "第二观景台")],
        "feedbacks": [
            fbk("游玩体验", "景色观赏", "自然风光", "正面", "天山天池", "天池很美", "景色优美", "「天池很美」直接夸天池的景色，是自然风光的正面评价",
                "天池湖光景色美，观感令人满意", "天池很美", "无图"),
            fbk("游玩体验", "景色观赏", "自然风光", "正面", "博格达雪山", "博格达雪山顶清晰可见", "雪山清晰可见", "「博格达雪山顶清晰可见」说晴天能看清雪山，是对远景观赏效果的肯定",
                "晴天远眺博格达雪山，山顶看得很清楚", "博格达雪山顶清晰可见", "无图"),
            fbk("交通接驳", "内部交通", "内部步行", "负面", "台阶路", "很多台阶路要走", "步行台阶多", "「很多台阶路要走」后接体力有限、半途折返，说的是景区内步行强度大",
                "索道上站后台阶路多，体力弱的游客难走完", "索道上山后还有很多台阶路要走，体力有限", "无图")]}
    sen_meta(x, "真实", 0.88, ["一评多维", "实体只出现不评价"],
             notes="客户表 id 2 的原行（" + SEN_NOTE_MASK + "）。表里旧标签只有自然风光一个维度、关键词「天池很美、清晰可见」；本样例按维度表补了内部步行负面，关键词取完整短语；已有标注的实体列样例里留空。")
    return sen_finish(x)


# ================================================================ SEN ② 客户表真实行：短评、价格（id 7）
def sen_tianchi_price():
    content = "一般，感觉不值155"
    x = sen_base(sen_row(
        TIANCHI, 804326447, content, "2026-08-26 16:55:25", location="陕西", row_id=7, crawl_time="2026-08-27 09:27:44",
        extra={"score": 4.0, "landscape_score": 4.0, "fun_score": 4.0, "price_quality_score": 4.0, "tourist_type": "情侣夫妻", "useful_count": 0,
               "collect_count": 0, "from_type": "来自订单", "user_member": "铂金贵宾", "poi_id": "76471"}))
    x["reasoning"] = {"steps": [
        step(1, "读评论原文和元数据", "一级评论 9 个字，没有配图。评分 4 分、性价比分 4 分，但正文说「一般」「不值155」，情感以文字为准。",
             [ev("raw", "content", "一般，感觉不值155"), ev("raw", "extra_content.price_quality_score", "4.0"),
              rule("T4-情感判定(4)", "评分不作为依据，必须独立判断文本情感")]),
        step(2, "抽取实体与评价点、关键词", "评价点 1 个：花 155 觉得不值。「一般」没有说对象，是整体感受，不单列评价点。155 是天山天池门票的价位，实体记门票。",
             [ev("raw", "content", "不值155"), ev("raw", "scenic_name", "天山天池")]),
        step(3, "对照实体表 / 维度表归一", "门票 → 票务类型·门票；不值 → 游玩体验 / 性价比 / 门票价格（负面示例「贵、不值、坑」），负面。",
             [rule("T4-实体识别(1)", "同义词归一到码表实体")]),
        step(4, "排除无依据情感与剔除项", "短评但有明确对象和评价点，不算纯情绪无实体；「一般」并进整体情感，不另出条目。",
             [ev("raw", "content", "一般"), rule("T4-剔除(纯情绪无实体)", "只有情绪没有对象才剔除")]),
        step(5, "整体情感、标签与归因", "唯一评价点为负面，整体负面；关键词「不值155」，归集为门票不值。", [rule("T4-核心观点(1)(2)", "含对象 + 评价点，10~30 字")])],
        "summary": "只有9个字的短评，无配图。评分4分只作参考，正文说一般、不值155，对象是门票价格，归游玩体验/性价比/门票价格，记负面；一般是整体感受，并进整体情感不另出条目。有对象有评价，不算纯情绪，正常标注，整体负面。"}
    x["output"] = {"discard": "正常标注", "sentiment": "负面", "entities": [ent("票务类型", "门票", "门票", "不值155")], "feedbacks": [
        fbk("游玩体验", "性价比", "门票价格", "负面", "门票", "不值155", "门票不值", "「不值155」直接说门票 155 元花得不值，是门票价格的负面评价",
            "门票价格155元偏高，游客觉得不值", "感觉不值155", "无图")]}
    sen_table_labels(x)  # 表里旧标签与本样例一致
    sen_meta(x, "真实", 0.9, ["短评", "评分与情感不一致"], notes="客户表 id 7 的原行（" + SEN_NOTE_MASK + "）。表里旧标签与本样例一致。")
    return sen_finish(x)


# ================================================================ SEN ③ 纯文字评论（真实）
def sen_text():
    content = "故事吸引人，天池也好看，但是这个性价比不高。不过有一个地方点赞的，就是区间车很新很干净，而且不需要排队，效率高，坐车要系安全带，安全意识点赞"
    x = sen_base(sen_row(TIANCHI, 772157863, content, "2026-07-31 14:52:40", extra={"score": 3.0}))
    x["reasoning"] = {"steps": [
        step(1, "读评论原文和元数据", "评论 70 字，没有配图，评分 3 分（只作参考）。先夸故事和天池，再用「但是」说性价比不高，又用「不过」转回夸区间车和坐车系安全带。",
             [ev("raw", "content", "但是这个性价比不高"), ev("raw", "extra_content.score", "3.0"), rule("T4-情感判定(4)", "评分不作为依据，必须独立判断文本情感")]),
        step(2, "抽取实体与评价点、关键词", "评价点 5 个：故事（文化内容）、天池（景观）、性价比（价格）、区间车（车况、免排队）、坐车系安全带（安全管理）。",
             [ev("raw", "content", "故事吸引人"), ev("raw", "content", "天池也好看"), ev("raw", "content", "区间车很新很干净，而且不需要排队，效率高"),
              ev("raw", "content", "坐车要系安全带，安全意识点赞")]),
        step(3, "对照实体表 / 维度表归一", "天池 → 景区地名·天山天池；区间车归一为观光车 → 设施设备·游玩设施；性价比没说具体票种，实体记门票。维度：故事 → 游玩体验 / 景色观赏 / 人文景观（正：有文化、底蕴）；天池 → 自然风光；性价比不高 → 性价比 / 门票价格；区间车车况与不排队 → 交通接驳 / 内部交通 / 摆渡车/观光车；系安全带 → 安全秩序 / 人身安全 / 防护措施。",
             [rule("T4-实体识别(1)", "同义词归一到码表实体"), rule("T4-情感判定(1)", "三值：正面 / 中性 / 负面，不设混合")]),
        step(4, "排除无依据情感与剔除项", "区间车「新、干净」和「不排队、效率高」是同一实体的接驳体验，合并 1 条；系安全带是安全维度，单列；没有反讽、疑问或期望句；共 5 条，没超上限。",
             [rule("T4-抽取粒度(2)", "同一维度内多条相近表达合并 1 条"), rule("T4-抽取粒度", "一条评论最多 5 个情感")]),
        step(5, "整体情感、标签与归因", "正面 4 条、负面 1 条（性价比），负面只是一句转折，整体正面。无配图，图证一律为无图。",
             [rule("T4-核心观点(1)(2)", "含对象 + 评价点，10~30 字")])],
        "summary": "评论无配图，先夸故事和天池，再说性价比不高，又夸区间车与安全提示，3分评分只作参考。按维度表拆为5条：故事人文正面、天池自然风光正面、门票性价比负面、区间车接驳正面（新、干净、不排队合并）、系安全带防护措施正面；整体正面。"}
    x["output"] = {"discard": "正常标注", "sentiment": "正面", "entities": [
        ent("景区地名", None, "天山天池", "天池也好看"), ent("设施设备", "游玩设施", "观光车", "区间车很新很干净"), ent("票务类型", "门票", "门票", "这个性价比不高")],
        "feedbacks": [
            fbk("游玩体验", "景色观赏", "人文景观", "正面", None, "故事吸引人", "故事吸引人", "「故事吸引人」夸景区讲的传说故事，属于人文内容的正面评价",
                "景区讲述的故事传说很吸引人", "故事吸引人", "无图"),
            fbk("游玩体验", "景色观赏", "自然风光", "正面", "天山天池", "天池也好看", "景色优美", "「天池也好看」直接夸天池景色",
                "天池湖景好看，景色本身令人满意", "天池也好看", "无图"),
            fbk("游玩体验", "性价比", "门票价格", "负面", "门票", "性价比不高", "性价比不高", "「性价比不高」用转折说花费与体验不相称，是价格的负面评价",
                "景区整体游览的性价比不高", "但是这个性价比不高", "无图"),
            fbk("交通接驳", "内部交通", "摆渡车/观光车", "正面", "观光车", "区间车很新很干净", "观光车新且干净", "「区间车很新很干净」夸车况，后面的不需要排队、效率高一并归入接驳体验",
                "区间车新且干净，无需排队，运行效率高", "区间车很新很干净，而且不需要排队，效率高", "无图"),
            fbk("安全秩序", "人身安全", "防护措施", "正面", "观光车", "安全意识点赞", "安全措施到位", "「安全意识点赞」夸坐车要求系安全带，是防护措施的正面评价",
                "区间车乘车提醒系安全带，安全管理到位", "坐车要系安全带，安全意识点赞", "无图")]}
    sen_meta(x, "真实", 0.9, ["一评多维", "评分与情感不一致"],
             notes="正文、发布时间、评分取自客户语料（携程天山天池）；评论表的其余列手头没有原值，按表结构补默认值，" + SEN_NOTE_MASK)
    return sen_finish(x)


# ================================================================ SEN ④ 图文评论（构造）
def sen_image():
    content = "祈年殿真的太震撼了，蓝瓦金顶拍出来超好看！就是人也太多了吧，台阶上全是人，想拍张没人的照片根本不可能😅 检票倒是挺快的"
    x = sen_base(sen_row(("SAMPLE-TIANTAN", "天坛公园", "75599"), 684170023, content, "2026-08-10 17:26:41", image_list=[IMG_A],
                                              location="北京", likes=6, extra={"score": 4.0, "tourist_type": "朋友结伴", "useful_count": 6}))
    x["media"] = [{"id": "img1", "type": "image", "role": "评论配图第 1 张", "url_path": "image_list[0]", "text_path": None}]
    x["perception"] = [
        P("p1", "img1", "主体形态", "圆形三重檐攒尖顶殿宇，屋面深蓝色琉璃瓦，顶端金色圆球宝顶", bbox=[110, 48, 945, 640]),
        P("p2", "img1", "人流", "殿前台基、台阶和前景挤满游客，台阶上几乎没有空位", bbox=[0, 620, 1000, 1000]),
        P("p3", "img1", "环境光线", "晴天，光线充足，主体清晰", whole=True),
        P("p4", "img1", "设施状况", "画面里没有检票口、闸机或排队队列", whole=True)]
    x["reasoning"] = {"steps": [
        step(1, "看图与文字", "1 张配图：晴天正面拍的圆形三重檐蓝瓦殿宇（p1、p3），殿前和台阶挤满游客（p2）。文字先夸祈年殿震撼好看，再抱怨人太多，最后说检票快；评分 4 分只作参考。",
             [*ev_p("p1", "p3", "p2"), ev("raw", "extra_content.score", "4.0"), rule("T4-情感判定(4)", "评分不作为依据，必须独立判断文本情感")]),
        step(2, "抽取实体与评价点、关键词（图文对齐）", "评价点 3 个：祈年殿外观、台阶拥挤、检票效率。「蓝瓦金顶」对应图中深蓝琉璃瓦和金色宝顶（p1）；「台阶上全是人」对应图中台阶人群（p2）；检票在图里没有对应画面（p4）。",
             [*ev_p("p1", "p2", "p4"), ev("raw", "content", "祈年殿真的太震撼了，蓝瓦金顶拍出来超好看"), ev("raw", "content", "台阶上全是人"),
              ev("raw", "content", "检票倒是挺快的")]),
        step(3, "对照实体表 / 维度表归一", "祈年殿 → 景点项目·人文景观；台阶 → 地理位置·区域；检票口 → 地理位置·出入口。外观震撼好看 → 游玩体验 / 景色观赏 / 人文景观，正面；人多拍不了照 → 网红打卡点（负面示例「人太多、排队拍照」），负面；检票快 → 游玩体验 / 排队时长（正面示例「快、顺畅」），正面。核对文本已有标注：正向，人文景观正面、网红打卡点负面，3 个实体，都与原文和码表一致，沿用。",
             [ev("raw", "sentiment_label", "正向"), ev("raw", "dimension_tags[1].dim3", "网红打卡点"), rule("T4-已有标注", "符合原文和规则的沿用，错的、漏的改正"),
              rule("T4-情感判定(1)", "三值：正面 / 中性 / 负面，不设混合"), rule("T4-多模态(1)", "情感以文字为准，图只作佐证；图文矛盾以文字为准并写明")]),
        step(4, "排除无依据情感与剔除项", "已有标注漏了「检票倒是挺快的」：这是对排队时长的明确正面评价，补 1 条，关键词补上；其余沿用。「震撼」「好看」同一对象同一极性，合并 1 条；图里能看到的晴天文字没评价，不单凭图新增情感；表情符号不改变极性。",
             [*ev_p("p3"), ev("raw", "keyword_tags[1]", "台阶上全是人"), ev("raw", "content", "检票倒是挺快的"),
              rule("T4-抽取粒度(2)", "同一维度内多条相近表达合并 1 条"), rule("T4-多模态(2)", "不单凭图片新增情感")]),
        step(5, "整体情感、标签与归因", "正面 2 条、负面 1 条；前两条有图佐证，检票图无关。主体是夸祈年殿，拥挤是附带抱怨，整体正面。",
             [*ev_p("p1", "p2", "p4"), rule("T4-核心观点(1)(2)", "含对象 + 评价点，10~30 字"), rule("T4-多模态(3)", "图中能定位到支持区域记佐证，有图但无关记无关")])],
        "summary": "评论配图为晴天正面拍的蓝瓦金顶三重檐殿宇，殿前台阶挤满游客。文字夸祈年殿震撼好看，与图互证，记人文景观正面；抱怨人多拍不了照，与图中台阶人群互证，记网红打卡点负面；这两条和实体沿用文本已有标注。已有标注漏了检票快，补排队时长正面，图中没有对应画面、图证无关。情感以文字为准，整体正面。"}
    x["output"] = {"discard": "正常标注", "sentiment": "正面", "entities": [
        ent("景点项目", "人文景观", "祈年殿", "祈年殿真的太震撼了"), ent("地理位置", "区域", "台阶", "台阶上全是人"), ent("地理位置", "出入口", "检票口", "检票倒是挺快的")],
        "feedbacks": [
            fbk("游玩体验", "景色观赏", "人文景观", "正面", "祈年殿", "蓝瓦金顶拍出来超好看", "建筑震撼好看", "「蓝瓦金顶拍出来超好看」连同前面的太震撼了，夸的是祈年殿建筑外观",
                "祈年殿建筑气势恢宏，蓝瓦金顶适合拍照", "祈年殿真的太震撼了，蓝瓦金顶拍出来超好看", "佐证"),
            fbk("游玩体验", "景色观赏", "网红打卡点", "负面", "台阶", "台阶上全是人", "拍照人太多", "「台阶上全是人」导致拍不到没人的照片，是打卡拍照受拥挤影响",
                "祈年殿台阶游客过多，难拍到无人照片", "就是人也太多了吧，台阶上全是人，想拍张没人的照片根本不可能", "佐证"),
            fbk("游玩体验", "排队时长", "", "正面", "检票口", "检票倒是挺快的", "检票快", "「检票倒是挺快的」说入园检票不用久等，属排队时长的正面评价",
                "检票口通行速度快，入园顺畅", "检票倒是挺快的", "无关")]}
    sen_table_labels(x, keep=-1)  # 构造：已有标注是上一版结果，少最后一个评价点（示范核对与补漏）
    sen_meta(x, "构造", 0.88, ["图文互证", "一评多维"],
             notes="按评论表结构构造的图文评论，配图为真实游客点评图；scenic_id 为样例占位；已有标注为构造的上一版结果（少检票口一条）。" + SEN_NOTE_MASK)
    return sen_finish(x)


# ================================================================ SEN ⑤~⑦ 客户语料三条评论（真实）
GUGONG = ("SAMPLE-GUGONG", "故宫博物院", "75595")
SEN_NOTE_CORPUS = "正文、发布时间、评分等取自客户语料（携程故宫博物院），按评论表结构放进对应列；scenic_id 为样例占位。" + SEN_NOTE_MASK


def sen_show():
    """产品文档 SEN 示例同一条评论：一条评价拆成三个维度，褒贬分开；配图链接失效。"""
    content = "这景区的演出太敷衍了，音响还差，而且门票卖这么贵，简直是坑人！不过厕所倒是挺干净的。"
    x = sen_base(sen_row(GUGONG, 684169641, content, "2026-08-09 18:42:07", image_list=[SEN_IMG_404], likes=12,
                                              extra={"score": 2.0, "useful_count": 12}))
    x["media"] = [{"id": "img1", "type": "image", "role": "评论配图第 1 张", "url_path": "image_list[0]", "text_path": None}]
    x["perception"] = [P("p1", "img1", "画面质量", "图片链接返回 404，取不到画面，没有可观察内容", whole=True, clarity="模糊")]
    x["reasoning"] = {"steps": [
        step(1, "看图与文字", "评分 2 分（只作参考），1 张配图但链接失效、看不到画面（p1）。正文先批评演出、音响和门票价格，再用「不过」转到夸厕所干净。",
             [*ev_p("p1"), ev("raw", "extra_content.score", "2.0"), rule("T4-情感判定(4)", "评分不作为依据，必须独立判断文本情感")]),
        step(2, "抽取实体与评价点、关键词", "评价点 3 个：演出（敷衍、音响差）、门票（贵、坑人）、厕所（干净）。配图取不到（p1），没有可对齐的画面。",
             [*ev_p("p1"), ev("raw", "content", "这景区的演出太敷衍了，音响还差"), ev("raw", "content", "而且门票卖这么贵，简直是坑人"),
              ev("raw", "content", "不过厕所倒是挺干净的")]),
        step(3, "对照实体表 / 维度表归一", "演出 → 景点项目·演艺表演；门票 → 票务类型·门票；厕所 → 设施设备·基础设施。维度：演出敷衍、音响差 → 游玩体验 / 项目活动 / 演艺表演，负面；门票贵、坑 → 性价比 / 门票价格，负面；厕所干净 → 设施环境 / 基础设施 / 厕所，正面。「简直是坑人」是对门票的情绪强化，不是反讽。",
             [rule("T4-实体识别(1)", "同义词归一到码表实体"), rule("T4-情感判定(1)", "三值：正面 / 中性 / 负面，不设混合")]),
        step(4, "排除无依据情感与剔除项", "「敷衍」和「音响差」都是演出这一项的评价，合并 1 条；有褒有贬拆成对立条目。配图失效，不能佐证任何一条，图证记「无关」。",
             [rule("T4-抽取粒度(2)", "同一维度内多条相近表达合并 1 条"), rule("T4-多模态(3)", "有图但无关记无关")]),
        step(5, "整体情感、标签与归因", "负面 2 条、正面 1 条，开头和篇幅都在批评，整体负面。", [rule("T4-核心观点(1)(2)", "含对象 + 评价点，10~30 字")])],
        "summary": "评分2分只作参考，配图链接失效看不到画面。正文拆成三条：演出敷衍且音响差合并为演艺表演负面，门票贵、坑人记门票价格负面，厕所干净记基础设施厕所正面。配图不能佐证任何一条，图证记无关；批评为主，整体负面。"}
    x["output"] = {"discard": "正常标注", "sentiment": "负面", "entities": [
        ent("景点项目", "演艺表演", "演出", "这景区的演出太敷衍了"), ent("票务类型", "门票", "门票", "门票卖这么贵"), ent("设施设备", "基础设施", "厕所", "厕所倒是挺干净的")],
        "feedbacks": [
            fbk("游玩体验", "项目活动", "演艺表演", "负面", "演出", "演出太敷衍了", "演出敷衍", "「演出太敷衍了」连同音响还差，批评演出质量",
                "演出敷衍且音响效果差", "这景区的演出太敷衍了，音响还差", "无关"),
            fbk("游玩体验", "性价比", "门票价格", "负面", "门票", "门票卖这么贵", "门票贵", "「门票卖这么贵」加上简直是坑人，是门票价格的负面评价",
                "门票价格偏高感觉不值", "而且门票卖这么贵，简直是坑人", "无关"),
            fbk("设施环境", "基础设施", "厕所", "正面", "厕所", "厕所倒是挺干净的", "厕所干净", "「厕所倒是挺干净的」夸厕所卫生",
                "厕所干净整洁，卫生状况好", "不过厕所倒是挺干净的", "无关")]}
    sen_meta(x, "真实", 0.9, ["一评多维", "配图失效"], notes=SEN_NOTE_CORPUS + "配图链接 404，感知如实记录。")
    return sen_finish(x)


def sen_rating():
    content = "带娃来的，检票员小姐姐超有耐心，帮我们推车过了闸机😭 但是！！中间那个休息区连个遮阳的都没有，娃差点中暑。观光车等了40分钟…算了不说了"
    x = sen_base(sen_row(GUGONG, 684169702, content, "2026-08-09 20:11:36", image_list=[], likes=3,
                                              extra={"score": 5.0, "tourist_type": "家庭亲子", "useful_count": 3, "reply": "感谢您的建议，我们已增设备用遮阳棚。"}))
    x["reasoning"] = {"steps": [
        step(1, "读评论原文和元数据", "评分 5 分，但正文有 2 处不满，情感以文字为准；没有配图；商家回复不是游客评价，不参与标注。",
             [ev("raw", "extra_content.score", "5.0"), ev("raw", "extra_content.reply", "感谢您的建议"), rule("T4-情感判定(4)", "评分不作为依据，必须独立判断文本情感")]),
        step(2, "抽取实体与评价点、关键词", "评价点 3 个：检票员（有耐心、帮推车）、休息区（没遮阳、娃差点中暑）、观光车（等了 40 分钟）。「带娃来的」交代出游类型，进实体（游客类型·亲子家庭），本身没有评价。",
             [ev("raw", "content", "检票员小姐姐超有耐心，帮我们推车过了闸机"), ev("raw", "content", "中间那个休息区连个遮阳的都没有，娃差点中暑"),
              ev("raw", "content", "观光车等了40分钟"), ev("raw", "extra_content.tourist_type", "家庭亲子")]),
        step(3, "对照实体表 / 维度表归一", "检票员 → 工作人员·岗位，服务质量 / 工作人员 / 态度，正面；休息区 → 设施设备·基础设施，设施环境 / 基础设施 / 休息区（负面示例「暴晒」），负面；观光车 → 设施设备·游玩设施，交通接驳 / 内部交通 / 摆渡车/观光车（负面示例「等太久」），负面。",
             [rule("T4-情感判定(1)", "三值：正面 / 中性 / 负面，不设混合"), rule("T4-实体识别(1)", "同义词归一到码表实体")]),
        step(4, "排除无依据情感与剔除项", "😭 在这里是感动，不改变检票员一条的极性；「算了不说了」是情绪收尾，并入观光车一条；「带娃来的」没有评价点，只进实体。",
             [ev("raw", "content", "算了不说了"), rule("T4-抽取粒度(2)", "同一维度内多条相近表达合并 1 条")]),
        step(5, "整体情感、标签与归因", "正面 1 条、负面 2 条，「但是！！」之后的不满是重点，整体负面。无配图，图证一律为无图。",
             [rule("T4-核心观点(1)(2)", "含对象 + 评价点，10~30 字")])],
        "summary": "评分5分但正文有两处不满，情感以文字为准，商家回复不参与标注。检票员有耐心帮推车记工作人员态度正面，休息区没有遮阳孩子差点中暑记休息区负面，观光车等了40分钟记观光车负面。表情是感动不改极性，带娃来的只进实体；无配图，整体负面。"}
    x["output"] = {"discard": "正常标注", "sentiment": "负面", "entities": [
        ent("游客类型", "亲子家庭", "亲子家庭", "带娃来的"), ent("工作人员", "岗位", "检票员", "检票员小姐姐"),
        ent("设施设备", "基础设施", "休息区", "中间那个休息区"), ent("设施设备", "游玩设施", "观光车", "观光车等了40分钟")],
        "feedbacks": [
            fbk("服务质量", "工作人员", "态度", "正面", "检票员", "超有耐心", "服务耐心", "「超有耐心」夸检票员态度，后面帮推车过闸机是具体表现",
                "检票员服务耐心，主动协助推车通行", "检票员小姐姐超有耐心，帮我们推车过了闸机", "无图"),
            fbk("设施环境", "基础设施", "休息区", "负面", "休息区", "连个遮阳的都没有", "休息区缺遮阳", "「连个遮阳的都没有」说休息区缺遮阳设施，孩子差点中暑",
                "休息区缺少遮阳设施，孩子险中暑", "中间那个休息区连个遮阳的都没有，娃差点中暑", "无图"),
            fbk("交通接驳", "内部交通", "摆渡车/观光车", "负面", "观光车", "观光车等了40分钟", "观光车等太久", "「观光车等了40分钟」说候车时间长，后面的算了不说了是不满的收尾",
                "观光车候车时间长，游客等待近一小时", "观光车等了40分钟", "无图")]}
    sen_meta(x, "真实", 0.9, ["评分与情感不一致", "商家回复"], notes=SEN_NOTE_CORPUS + "商家回复原样放在 extra_content.reply。")
    return sen_finish(x)


def sen_review():
    content = "早上八点来的，人还不多，走完中轴线大概两个半小时。指示牌有点少，绕了两圈才找到出口。索道没坐，价格劝退。"
    x = sen_base(sen_row(GUGONG, 684169815, content, "2026-08-10 08:03:55", image_list=[], likes=8,
                                              extra={"score": 3.0, "useful_count": 8}))
    x["reasoning"] = {"steps": [
        step(1, "读评论原文和元数据", "评分 3 分，没有配图。正文讲入园时间、游览时长、指示牌和索道四件事。",
             [ev("raw", "extra_content.score", "3.0"), ev("raw", "scenic_name", "故宫博物院")]),
        step(2, "抽取实体与评价点、关键词", "早上八点（人不多）、中轴线（约两个半小时，陈述）、指示牌（少，绕路找出口）、索道（价格劝退）。",
             [ev("raw", "content", "早上八点来的，人还不多"), ev("raw", "content", "走完中轴线大概两个半小时"),
              ev("raw", "content", "指示牌有点少，绕了两圈才找到出口"), ev("raw", "content", "索道没坐，价格劝退")]),
        step(3, "对照实体表 / 维度表归一", "早上 → 时间事件·时间段；中轴线 → 地理位置·区域；指示牌 → 设施设备·标识系统；索道 → 景点项目·游乐项目。维度：早上人不多 → 安全秩序 / 秩序维护 / 人流疏导，正面；中轴线两个半小时只是陈述 → 交通接驳 / 内部交通 / 内部步行，中性；指示牌少 → 设施环境 / 基础设施 / 导览标识（负面示例「缺少、找不到」），负面；索道价格劝退 → 园内另行收费项目，游玩体验 / 性价比 / 二次消费，负面。",
             [rule("T4-情感判定(2)", "纯事实陈述不给褒贬，记中性"), rule("T4-实体识别(1)", "同义词归一到码表实体")]),
        step(4, "排除无依据情感与剔除项", "「绕了两圈才找到出口」是指示牌少的后果，与指示牌合并 1 条，不另立出口；故宫博物院没有索道，这句疑似串了别的景区，照原文标注并标需复核。",
             [ev("raw", "content", "绕了两圈才找到出口"), rule("T4-剔除(多景区串味)", "疑似串景区先标注、再人工复核")]),
        step(5, "整体情感、标签与归因", "正面 1 条、中性 1 条、负面 2 条，整体负面；索道一条需复核，写回 label_review_flag = 6。",
             [rule("T4-核心观点(1)(2)", "含对象 + 评价点，10~30 字")])],
        "summary": "评分3分、无配图，正文讲了入园时间、游览时长、指示牌和索道。早上八点人不多记人流疏导正面，中轴线两个半小时是事实陈述记内部步行中性，指示牌少导致绕路找出口合并为导览标识负面，索道价格劝退记二次消费负面，整体负面。故宫没有索道，疑似串景区，转人工复核。"}
    x["output"] = {"discard": "正常标注", "sentiment": "负面", "entities": [
        ent("时间事件", "时间段", "早上", "早上八点来的"), ent("地理位置", "区域", "中轴线", "走完中轴线"),
        ent("设施设备", "标识系统", "指示牌", "指示牌有点少"), ent("景点项目", "游乐项目", "索道", "索道没坐")],
        "feedbacks": [
            fbk("安全秩序", "秩序维护", "人流疏导", "正面", "早上", "人还不多", "早上人少", "「人还不多」说早上八点入园不拥挤",
                "早上八点入园人少，游览不拥挤", "早上八点来的，人还不多", "无图"),
            fbk("交通接驳", "内部交通", "内部步行", "中性", "中轴线", "大概两个半小时", "中轴线约2.5小时", "「大概两个半小时」只陈述走完中轴线的用时，不带褒贬",
                "中轴线游览全程约需两个半小时", "走完中轴线大概两个半小时", "无图"),
            fbk("设施环境", "基础设施", "导览标识", "负面", "指示牌", "指示牌有点少", "指示牌少", "「指示牌有点少」导致绕了两圈才找到出口，是导览标识不足",
                "指示牌偏少，找出口要绕路", "指示牌有点少，绕了两圈才找到出口", "无图"),
            fbk("游玩体验", "性价比", "二次消费", "负面", "索道", "价格劝退", "索道贵", "「价格劝退」说索道票价高到不想坐，是园内二次消费的负面评价",
                "索道票价偏高，劝退未乘坐", "索道没坐，价格劝退", "无图")]}
    sen_meta(x, "真实", 0.75, ["中性陈述", "疑似串景区"], notes=SEN_NOTE_CORPUS)
    y = sen_finish(x)
    y["quality"]["needs_review"] = True
    y["quality"]["flags"] = ["故宫博物院没有索道：疑似多景区串味，转人工复核"]
    return y


# ================================================================ REC 票务组合推荐
REC_RAW_CORPUS = {
    "request_id": "5a97da24f924f00a642e32fb0b5e3c4e", "request_time": "2026-11-01 13:06:45", "trigger_event": "预定",
    "scenic": {"scenic_id": "PFTSCA01001610", "scenic_name": "坡峰岭风景区", "scenic_province": "北京市", "scenic_city": "北京市"},
    "user_profile": {"visitor_id": "0064b982cc976146241c6d69d4126fdc", "visitor_sex": "男", "visitor_age": 44, "visitor_age_group": "36-45",
                     "visitor_province": "北京市", "visitor_city": "北京市", "visitor_city_tier": "一线", "visitor_group_code": "G05",
                     "visitor_group_name": "独自旅行", "companion_desc": "1人", "companion_adult_num": 1, "companion_child_num": 0,
                     "companion_elder_num": 0, "companion_child_age": [], "price_sensitivity": "高", "member_level": "V2",
                     "prefer_sales_channel": "OTA", "prefer_pre_booking_habit": "提前1-3天", "prefer_scenic_type_top3": ["主题乐园", "乐游山水"],
                     "interest_tags_top3": ["主题游乐", "亲子研学", "山水风光"]},
    "available_products": [
        {"product_id": 218719, "product_name": "坡峰岭景区门票",
         "product_desc": "【开放时间】   周一至周五：8:00～17:00&nbsp;；周六，日及法定节假日：7:30～17:30   每天最晚入园时间为16：30   【售票时间】8:00～16:30&nbsp;   【入园凭证】无需换票，凭购票二维码及本人身份证（外籍游客持护照），扫码入园。   【退改规则】未消费随时可退，下单后不支持改期   【其他说明】&nbsp;免票政策：残疾人持证者、离休人员持证者免票&nbsp;优惠政策&nbsp;老年人（60岁以上，包括60岁，凭老年证或身份证）、学生（凭学生证，不含成人教育）、现役军人（凭军人证）半价15元/人；儿童：1.2米以下儿童免票（随监护人参观）&nbsp;   【温馨提示】禁止携带宠物入园&nbsp;&nbsp;",
         "ticket_id": 1405830, "ticket_name": "团队成人票", "ticket_price": 20.00, "ticket_stock": 1500, "applicable_tourist_group_name": "朋友结伴"},
        {"product_id": 266357, "product_name": "童话森林景区",
         "product_desc": "【开放时间】8:30～17:30  【售票时间】8:30～17:30&nbsp;  【入园凭证】无需换票，凭购票二维码及本人身份证（外籍游客持护照），扫码入园。  【订购须知】1、身高80厘米以下儿童免票，身高80厘米以上人群，大小同价  2、同一订单内所有出行人须同时入园，不可分开出游，如不同时间   入园，请提供不同证件号分批下单。  3、多人订单在验票时，任意一人验票成功后，订单内所有观众均视为已验票（已验票则无法申请退款），但其他人仍须出示证件进行二次验票。",
         "ticket_id": 988595, "ticket_name": "团体票", "ticket_price": 40.00, "ticket_stock": 400, "applicable_tourist_group_name": "朋友结伴"},
        {"product_id": 289464, "product_name": "坡峰岭红叶节",
         "product_desc": "【开放时间】【开放时间】8:00～17:00&nbsp;  【售票时间】8:00～16:00  【购票须知】  1、无需换票，凭购票二维码及本人身份证（外籍游客持护照），扫码入园。  2、同一订单内所有出行人须同时入园，不可分开出游，如不同时间  入园，请提供不同证件号分批下单。    3、多人订单在验票时，任意一人验票成功后，订单内所有观众均视为已验票（已验票则无法申请退款），但其他人仍须出示证件进行二次验票。  【退改规则】未消费随时可退，下单后不支持改期  【其他说明】  1、免票政策：残疾人持证者、离休人员持证者、1.",
         "ticket_id": 1137004, "ticket_name": "直通车成人票", "ticket_price": 40.00, "ticket_stock": 3200, "applicable_tourist_group_name": "成人"},
        {"product_id": 366389, "product_name": "玩儿转幽岚山",
         "product_desc": "票务说明：（特别说明：卡丁车体验票需与童话森林景区门票同天使用）  1、套票包含：童话森林门票2张（限一大一小亲子使用），双座卡丁车&nbsp;&nbsp;1节（7分钟）  2、童话森林门票不含园区内自费项目，身高80厘米以下儿童免费；  3、仅限双座卡丁车使用，驾驶时间7分钟/节，车型270CC，单圈赛道长度500米；  4、此套票下单后一小时后方可使用，不分工作日、节假日，全时段均可使用；  5、未使用可随时退，不支持部分退款；  6、卡丁车俱乐部免费提供头盔、护颈、护肋等安全护具，免费提供储物柜；  4、提供赛车服租赁，30元/次。  7、卡丁车如因包场活动、天气等不可抗力因素影响使用，可免费改期；  8、无需预约，如遇消费高峰时段您可能需要排队等候；",
         "ticket_id": 4257008, "ticket_name": "红叶节双人门票", "ticket_price": 78.00, "ticket_stock": 2800, "applicable_tourist_group_name": "情侣夫妻"},
    ],
}


def rec_profile(**kw):
    keys = ["visitor_id", "visitor_sex", "visitor_age", "visitor_age_group", "visitor_province", "visitor_city", "visitor_city_tier", "visitor_group_code",
            "visitor_group_name", "companion_desc", "companion_adult_num", "companion_child_num", "companion_elder_num", "companion_child_age",
            "price_sensitivity", "member_level", "prefer_sales_channel", "prefer_pre_booking_habit", "prefer_scenic_type_top3", "interest_tags_top3"]
    return {**{k: None for k in keys}, **kw}


def pitch_n(s):
    return len(re.sub(r"\s", "", s))


# REC 按《CoT 标注协议 v1.2》写：第 2 步逐项判定（items）、第 4 步四维评分（calc），答案只留推荐品 / 次优 / 话术；
# 写好后用 cot.from_standard 转成协议标注样本再渲染训练样本（main 里 rec_cot），两边是同一份标注。
def item(tid, name, facts, verdict, reason, evidence, code=None):
    return {"target_id": str(tid), "target_name": name, "facts": facts, "verdict": verdict, **({"reason_code": code} if code else {}),
            "reason": reason, "evidence": evidence}


def score4(tid, coefs, basis, compare):
    terms = [{"name": n, "weight": w, "coef": c, "value": round(w * c, 2), "basis": b}
             for (n, w), c, b in zip((("客群", 40), ("痛点", 30), ("库存", 15), ("价格", 15)), coefs, basis)]
    return {"target_id": str(tid), "terms": terms, "result": round(sum(t["value"] for t in terms), 2), "compare": compare}


NO_RUNNER = {"runner_up_id": None, "runner_up_score": None, "gap": None, "status": "无次优"}
REC_RULE_VETO = rule("REC-一票否决", "重复消费、已含权益、客群不符、售罄、年龄不符，占一条就不推")
REC_RULE_SCORE = rule("REC-四维评分", "客群 40 + 痛点 30 + 库存 15 + 价格 15，每项 = 权重 × 系数")
REC_RULE_PITCH = rule("REC-话术", "价格锚点与列表一致；权益只来自说明 / 费用包含；禁绝对化、禁虚构稀缺；80~150 字，最后一句行动召唤")
REC_RULE_NONE = rule("REC-无推荐", "全售罄或全不匹配 → 标没有推荐，话术改为引导基础票或下次再来")
REC_CHECKS_NONE = [{"rule": "没有推荐：第 2 步没有「推」，recommend、runner_up 为 null", "pass": True},
                   {"rule": "第 2 步逐项覆盖全部产品，否定结论带归因码和字段引用，至少排除 2 个", "pass": True},
                   {"rule": "话术 80~150 字、不报价、引导基础票或下次再来、最后一句行动召唤、不暴露画像", "pass": True}]
REC_CHECKS = [{"rule": "唯一推荐，与第 2 步「推」一致，在列表内、库存 > 0", "pass": True},
              {"rule": "第 2 步逐项覆盖全部产品，否定结论带归因码和字段引用，至少排除 2 个", "pass": True},
              {"rule": "四维权重固定、每项 = 权重 × 系数、总分 = 推荐分；次优不含已否决产品", "pass": True},
              {"rule": "话术 80~150 字、价格锚点与列表一致、最后一句行动召唤、不暴露画像", "pass": True}]


def rec_corpus():
    """客户语料：独自出行，4 个产品里 3 个客群不符一票否决，只推红叶节直通车成人票（与协议原例 REC_000001 同一条）。"""
    x = base("REC", "recl_5a97da24f924f00a642e32fb0b5e3c4e_v1")
    x["raw"] = json.loads(json.dumps(REC_RAW_CORPUS, ensure_ascii=False))
    A = "available_products"
    sel = lambda tid, k: f"{A}[ticket_id={tid}].{k}"  # noqa: E731
    pitch = ("一个人想看看山水，坡峰岭红叶节很合适，不用凑团也能玩。红叶节直通车成人票40元一张，凭购票二维码和身份证扫码入园，开放时间8:00～17:00，"
             "16:00停止售票。未消费随时可退，但下单后不支持改期，建议定好日期再下单。现在就把红叶节加入行程吧。")
    up = "user_profile."
    s2 = step(2, "遍历可用库存", "4 个产品逐个判定完毕，1 个推、3 个不推。", [])
    s2["items"] = [
        item(1405830, "坡峰岭景区门票·团队成人票", "¥20 / 余1500", "不推", "适配客群「朋友结伴」，本次独自旅行",
             [ev("raw", sel(1405830, "applicable_tourist_group_name"), "朋友结伴")], "客群不符"),
        item(988595, "童话森林景区·团体票", "¥40 / 余400", "不推", "适配客群「朋友结伴」，本次独自旅行",
             [ev("raw", sel(988595, "applicable_tourist_group_name"), "朋友结伴")], "客群不符"),
        item(1137004, "坡峰岭红叶节·直通车成人票", "¥40 / 余3200", "推", "适配客群「成人」与 1 名成人一致；红叶节命中「山水风光」「乐游山水」；说明在免票政策处截断，截断部分不做推断",
             [ev("raw", sel(1137004, "applicable_tourist_group_name"), "成人"), ev("raw", sel(1137004, "ticket_stock"), "3200")]),
        item(4257008, "玩儿转幽岚山·红叶节双人门票", "¥78 / 余2800", "不推", "适配客群「情侣夫妻」；另外说明写的是童话森林亲子门票 2 张 + 卡丁车，与票名矛盾，已上报数据侧",
             [ev("raw", sel(4257008, "applicable_tourist_group_name"), "情侣夫妻"), ev("raw", sel(4257008, "ticket_name"), "红叶节双人门票")], "客群不符")]
    s4 = step(4, "确定推荐项（四维评分）", "推荐 1137004，95.5 分。其余 3 个均被一票否决，无次优。", [REC_RULE_SCORE])
    s4["calc"] = score4(1137004, (1.0, 1.0, 1.0, 0.7), ("适配客群「成人」与同行结构完全一致", "同时命中「花费可控看山水」与兴趣标签「山水风光」", "余3200，≥500",
                                                        "价格敏感度高；¥40 不是在售最低价 ¥20，但不高于中位价 ¥40"), NO_RUNNER)
    x["reasoning"] = {"steps": [
        step(1, "分析用户画像", "本次是一位 44 岁北京男性成人单独出行，对价格敏感。兴趣标签里的「亲子研学」与无儿童同行冲突，以本次同行结构为准。痛点：一个人出行，不想为团队票、亲子套票多付钱，希望花费可控地看一次山水。",
             [ev("raw", up + "visitor_group_name", "独自旅行"), ev("raw", up + "companion_adult_num", "1"), ev("raw", up + "companion_child_num", "0"),
              ev("raw", up + "companion_elder_num", "0"), ev("raw", up + "price_sensitivity", "高"), ev("raw", up + "interest_tags_top3", "主题游乐、亲子研学、山水风光"),
              ev("raw", up + "prefer_scenic_type_top3", "主题乐园、乐游山水"), ev("raw", "trigger_event", "预定")]),
        s2,
        step(3, "排除项归因", "客群不符：1405830、988595、4257008。重复消费：无（没有已购订单）。售罄：无。数据矛盾上报：4257008。", [REC_RULE_VETO]),
        s4,
        step(5, "构思话术", "价格锚点取列表价 40 元；权益只用说明原文：凭购票二维码及身份证扫码入园、开放时间 8:00～17:00、售票至 16:00、未消费随时可退、下单后不支持改期。"
             "痛点落在「一个人不用凑团」和「花费可控看山水」。说明没写「直通车」包含什么，话术不解释。结尾一句行动召唤。",
             [ev("raw", sel(1137004, "ticket_price"), "40.0"), REC_RULE_PITCH])],
        "summary": "44岁北京男性独自出行、价格敏感度高，兴趣含山水风光。遍历4个产品：团队成人票、童话森林团体票适配朋友结伴，玩儿转幽岚山适配情侣夫妻且说明与票名矛盾，均按客群不符一票否决；"
                   "红叶节直通车成人票适配成人、余3200，四维评分95.5，无次优，唯一推荐。话术价格取列表价40元，权益只引说明原文，结尾行动召唤。"}
    x["output"] = {"decision": "推荐", "recommend": {"product_id": 289464, "ticket_id": 1137004, "product_name": "坡峰岭红叶节", "ticket_name": "直通车成人票",
                                                     "price_anchor": 40.0, "score": 95.5},
                   "runner_up": None, "pitch": pitch}
    x["meta"] = meta("REC", "5a97da24f924f00a642e32fb0b5e3c4e|1", x["raw"]["request_id"], "真实", 0.85, "中", ["独自出行", "多数客群不符", "数据矛盾上报"],
                     notes="raw 取自客户语料（原样，含 &nbsp;）；交付 / 训练时按 CoT 协议 v1.2 清洗成 input（去 HTML 实体、补 purchased_products 等）。"
                           "与协议原例 REC_000001 同一条；话术去掉了原例里输入没有依据的「趁秋天」。")
    x["meta"].update(annotator_id="样例", reviewer_id="样例", review_status="approved", data_flags=[
        {"code": "数据矛盾", "target_id": "4257008", "note": "产品名、票名、适配客群与说明（童话森林亲子票+卡丁车）互相矛盾"},
        {"code": "说明截断", "target_id": "1137004", "note": "免票政策在「1.」处截断"},
        {"code": "字段缺失", "target_id": None, "note": "purchased_products 原始数据未提供，暂填空数组"},
        {"code": "字段缺失", "target_id": None, "note": "travel_date 未提供"}])
    return finish(x, REC_CHECKS)


def rec_demo_raw():
    """产品文档 REC 示例的原始数据：故宫亲子家庭、6 个可选产品、已购 2 张成人大门票。"""
    prod = lambda pid, name, price, stock, desc, fee, grp: {"product_id": pid, "product_name": name, "product_desc": desc, "ticket_id": None,  # noqa: E731
                                                           "ticket_name": None, "ticket_price": price, "ticket_stock": stock,
                                                           "applicable_tourist_group_name": grp, "fee_include": fee}
    return {
        "request_id": "rec_demo_V90010101", "request_time": None, "trigger_event": "已购",
        "scenic": {"scenic_id": "PFTSCB01001668", "scenic_name": "故宫博物院", "scenic_province": "北京市", "scenic_city": "北京市"},
        "user_profile": {**rec_profile(visitor_id="V90010101", visitor_sex="女", visitor_age=33, visitor_age_group="31-40", visitor_province="广东省",
                                       visitor_city="深圳市", visitor_city_tier="一线", visitor_group_code="G01", visitor_group_name="亲子家庭",
                                       companion_desc="2大1小", companion_adult_num=2, companion_child_num=1, companion_elder_num=0, companion_child_age=[7],
                                       price_sensitivity="低", member_level="V3", prefer_sales_channel="小程序", prefer_pre_booking_habit="提前1-3天",
                                       prefer_scenic_type_top3=["人文景观", "博物馆", "自然风光"], interest_tags_top3=["亲子研学", "手工体验"]),
                         "income_level": "高", "customer_value_tier": "高价值"},
        "available_products": [
            prod("P101", "故宫博物院成人大门票", 60, 4200, "仅含基础入园", "首道门票", "全客群"),
            prod("P102", "亲子研学套票（含手工体验+儿童讲解）", 150, 86, "专为6-12岁儿童设计，含2小时导师带领的手工制作", "门票+儿童讲解+手工材料", "亲子家庭"),
            prod("P103", "全景深度游联票", 100, 3100, "含所有展馆，无讲解", "全馆通票", "成人"),
            prod("P104", "夕阳红长者优惠票", 30, 900, "限60岁以上，需持身份证", "首道门票", "银发游"),
            prod("P105", "夜场灯光秀专场票", 180, 12, "19:30入场，含灯光秀观演位", "夜场入场+观演", "情侣/朋友"),
            prod("P106", "电子讲解器租赁", 20, 0, "押金100元，需归还", "讲解器1台", "全客群")],
        "purchased_orders": [{"order_id": "DD20261126000101", "product_id": "P101", "product_name": "故宫博物院成人大门票", "ticket_qty": 2,
                              "paid_amount": 120, "visit_date": "2026-12-05", "order_status": "已支付"}]}


def rec_demo():
    """产品文档示例：6 个可选产品里只推 P102 亲子研学套票（示例只有产品没有票，按 product_id 认产品）。"""
    x = base("REC", "recl_demo_V90010101_P102_v1")
    x["raw"] = rec_demo_raw()
    A = "available_products"
    sel = lambda pid, k: f"{A}[product_id={pid}].{k}"  # noqa: E731
    grp = lambda pid, g: [ev("raw", sel(pid, "applicable_tourist_group_name"), g)]  # noqa: E731
    pitch = ("带 7 岁孩子逛故宫，最怕他看两眼就喊无聊，家长还得硬着头皮当讲解员。亲子研学套票含门票、专属儿童讲解和 2 小时导师带做的手工，"
             "把历史变成能动手的体验，孩子坐得住，家长也能歇口气。加购价 150 元，点击加入行程，让这趟故宫变成孩子的研学课。")
    up = "user_profile."
    s2 = step(2, "遍历可用库存", "6 个产品逐个判定完毕，1 个推、5 个不推。", [])
    s2["items"] = [
        item("P101", "故宫博物院成人大门票", "¥60 / 余4200", "不推", "已购订单里已有 P101（2 张）", [ev("raw", "purchased_orders[0].product_id", "P101")], "重复消费"),
        item("P102", "亲子研学套票（含手工体验+儿童讲解）", "¥150 / 余86", "推", "适配客群「亲子家庭」与 2 大 1 小一致；说明限 6-12 岁，7 岁命中；费用含儿童讲解 + 手工材料，命中「亲子研学」「手工体验」",
             grp("P102", "亲子家庭") + [ev("raw", sel("P102", "fee_include"), "门票+儿童讲解+手工材料")]),
        item("P103", "全景深度游联票", "¥100 / 余3100", "不推", "适配客群「成人」，本次带 7 岁孩子；说明写明无讲解", grp("P103", "成人"), "客群不符"),
        item("P104", "夕阳红长者优惠票", "¥30 / 余900", "不推", "适配客群「银发游」，同行无长者", grp("P104", "银发游"), "客群不符"),
        item("P105", "夜场灯光秀专场票", "¥180 / 余12", "不推", "适配客群「情侣/朋友」，本次亲子家庭", grp("P105", "情侣/朋友"), "客群不符"),
        item("P106", "电子讲解器租赁", "¥20 / 余0", "不推", "库存为 0", [ev("raw", sel("P106", "ticket_stock"), "0")], "售罄")]
    s4 = step(4, "确定推荐项（四维评分）", "推荐 P102，95.5 分。其余 5 个均被一票否决，无次优（产品示例把已否决的 P103 按客群 0.6 记 69 分作次优；协议暂定次优不含已否决产品，待客户确认）。",
              [REC_RULE_SCORE])
    s4["calc"] = score4("P102", (1.0, 1.0, 0.7, 1.0), ("适配客群「亲子家庭」与同行结构完全一致", "同时命中「孩子看不懂、家长讲解累」与兴趣标签「亲子研学」「手工体验」",
                                                       "余86，1~99", "价格敏感度低"), NO_RUNNER)
    x["reasoning"] = {"steps": [
        step(1, "分析用户画像", "深圳 33 岁妈妈带 7 岁孩子（2 大 1 小），兴趣亲子研学 + 手工体验，价格敏感度低。痛点不是钱，而是古建看不懂、家长自己讲太累、孩子逛半小时就想走。",
             [ev("raw", up + "visitor_group_name", "亲子家庭"), ev("raw", up + "companion_desc", "2大1小"), ev("raw", up + "companion_child_age", "7"),
              ev("raw", up + "price_sensitivity", "低"), ev("raw", up + "interest_tags_top3", "亲子研学、手工体验"), ev("raw", "trigger_event", "已购")]),
        s2,
        step(3, "排除项归因", "重复消费：P101。客群不符：P103、P104、P105。售罄：P106。", [REC_RULE_VETO, ev("raw", "purchased_orders[0].product_id", "P101")]),
        s4,
        step(5, "构思话术", "价格锚点取列表价 150 元；权益只用说明（2 小时导师带领的手工制作）与费用包含（门票 + 儿童讲解 + 手工材料）；痛点点孩子觉得枯燥、家长讲解累；结尾一句行动召唤。",
             [ev("raw", sel("P102", "ticket_price"), "150"), ev("raw", sel("P102", "fee_include"), "门票+儿童讲解+手工材料"), REC_RULE_PITCH])],
        "summary": "深圳妈妈带7岁孩子，价格不敏感，痛点是孩子看不懂古建、家长讲解累。遍历6个产品：P101已购重复消费，P103、P104、P105客群不符，P106售罄；"
                   "P102适配亲子家庭、限6到12岁、含儿童讲解和手工，两个兴趣标签双命中，四维评分95.5，无次优，唯一推荐。话术取列表价150元，权益只引说明和费用包含，结尾行动召唤。"}
    x["output"] = {"decision": "推荐", "recommend": {"product_id": "P102", "ticket_id": None, "product_name": "亲子研学套票（含手工体验+儿童讲解）", "ticket_name": None,
                                                     "price_anchor": 150, "score": 95.5},
                   "runner_up": None, "pitch": pitch}
    x["meta"] = meta("REC", "rec_demo_V90010101|1", x["raw"]["request_id"], "构造", 0.9, "中", ["产品文档示例", "已购去重", "售罄", "无票 ID 按产品认"],
                     notes="照产品文档《AI 模型标注用例 v2.0》REC 示例整理；request_id 为构造值。fee_include、income_level、customer_value_tier、purchased_orders 是示例里有、客户语料暂无的字段，英文名暂定。"
                           "示例只有产品没有票，逐项判定、推荐品按 product_id 认。")
    x["meta"].update(annotator_id="样例", reviewer_id="样例", review_status="approved", data_flags=[
        {"code": "字段缺失", "target_id": None, "note": "travel_date 未提供"}])
    return finish(x, REC_CHECKS)


def rec_none():
    """「无推荐也是答案」：同一户亲子家庭，亲子研学套票 P102 售罄，其余产品重复消费 / 客群不符 / 售罄 → 没有推荐，话术引导下次再来。
    产品文档 REC 规则页「全售罄或全不匹配 → 标没有推荐，话术改为引导基础票或下次再来」，文档没有给样例，这里用示例库存改 1 个库存值构造。"""
    x = base("REC", "recl_demo_V90010101_none_v1")
    x["raw"] = rec_demo_raw()
    x["raw"]["request_id"] = "rec_demo_V90010101_soldout"
    p102 = next(p for p in x["raw"]["available_products"] if p["product_id"] == "P102")
    p102["ticket_stock"] = 0
    A = "available_products"
    sel = lambda pid, k: f"{A}[product_id={pid}].{k}"  # noqa: E731
    grp = lambda pid, g: [ev("raw", sel(pid, "applicable_tourist_group_name"), g)]  # noqa: E731
    pitch = ("门票已经买好，这次带孩子按自己的节奏慢慢逛故宫就好。专为6-12岁孩子设计的亲子研学套票这次没有余量了，它含儿童讲解和2小时导师带领的手工制作。"
             "下次带孩子再来故宫，出发前记得提前预订亲子研学套票。")
    up = "user_profile."
    s2 = step(2, "遍历可用库存", "6 个产品逐个判定完毕，0 个推、6 个不推。", [])
    s2["items"] = [
        item("P101", "故宫博物院成人大门票", "¥60 / 余4200", "不推", "已购订单里已有 P101（2 张）", [ev("raw", "purchased_orders[0].product_id", "P101")], "重复消费"),
        item("P102", "亲子研学套票（含手工体验+儿童讲解）", "¥150 / 余0", "不推", "客群、年龄、兴趣都对得上，但库存为 0", [ev("raw", sel("P102", "ticket_stock"), "0")], "售罄"),
        item("P103", "全景深度游联票", "¥100 / 余3100", "不推", "适配客群「成人」，本次带 7 岁孩子；说明写明无讲解", grp("P103", "成人"), "客群不符"),
        item("P104", "夕阳红长者优惠票", "¥30 / 余900", "不推", "适配客群「银发游」，同行无长者", grp("P104", "银发游"), "客群不符"),
        item("P105", "夜场灯光秀专场票", "¥180 / 余12", "不推", "适配客群「情侣/朋友」，本次亲子家庭", grp("P105", "情侣/朋友"), "客群不符"),
        item("P106", "电子讲解器租赁", "¥20 / 余0", "不推", "库存为 0", [ev("raw", sel("P106", "ticket_stock"), "0")], "售罄")]
    s4 = step(4, "确定推荐项（四维评分）", "6 个产品全部被一票否决，没有可打分的候选：没有推荐，无次优。不拿已否决的产品凑一个推荐。", [REC_RULE_NONE])
    x["reasoning"] = {"steps": [
        step(1, "分析用户画像", "深圳 33 岁妈妈带 7 岁孩子（2 大 1 小），兴趣亲子研学 + 手工体验，价格敏感度低。已买 2 张成人大门票，痛点是孩子看不懂古建、家长讲解累。",
             [ev("raw", up + "visitor_group_name", "亲子家庭"), ev("raw", up + "companion_desc", "2大1小"), ev("raw", up + "companion_child_age", "7"),
              ev("raw", up + "interest_tags_top3", "亲子研学、手工体验"), ev("raw", "trigger_event", "已购")]),
        s2,
        step(3, "排除项归因", "重复消费：P101。售罄：P102、P106。客群不符：P103、P104、P105。", [REC_RULE_VETO, ev("raw", "purchased_orders[0].product_id", "P101")]),
        s4,
        step(5, "构思话术", "没有推荐品，话术不报价、不推任何产品下单：先肯定已买的门票够这次游览，如实说亲子研学套票这次没有余量（库存 0，不是虚构稀缺），"
             "权益只引 P102 说明与费用包含，结尾引导下次再来时提前预订。",
             [ev("raw", sel("P102", "product_desc"), "专为6-12岁儿童设计，含2小时导师带领的手工制作"), REC_RULE_NONE, REC_RULE_PITCH])],
        "summary": "同一户深圳亲子家庭，已买2张成人大门票。遍历6个产品：P101已购重复消费，最契合的亲子研学套票P102和讲解器P106库存为0售罄，P103、P104、P105客群不符，"
                   "全部一票否决，没有可打分的候选，输出没有推荐、无次优。话术不报价，如实说明套票这次没有余量，引导下次带孩子再来时提前预订。"}
    x["output"] = {"decision": "没有推荐", "recommend": None, "runner_up": None, "pitch": pitch}
    x["meta"] = meta("REC", "rec_demo_V90010101_soldout|1", x["raw"]["request_id"], "构造", 0.9, "中", ["没有推荐", "全部否决", "售罄", "已购去重"],
                     notes="由产品文档 REC 示例改造：只把 P102 库存改为 0，演示规则页「全售罄或全不匹配 → 没有推荐，话术引导基础票或下次再来」。request_id 为构造值。")
    x["meta"].update(annotator_id="样例", reviewer_id="样例", review_status="approved", data_flags=[
        {"code": "字段缺失", "target_id": None, "note": "travel_date 未提供"}])
    return finish(x, REC_CHECKS_NONE)


# ================================================================ PRI 票务动态定价
def pri_demo():
    """产品文档示例：强需求叠加库存过线，票价 120 → 168 元。"""
    x = base("PRI", "pril_demo_P101_2026-12-26_v1")
    x["raw"] = {
        "pricing_task_id": "pri_demo_P101_2026-12-26", "snapshot_time": "2026-12-21 23:59:59",
        "product": {"ticket_id": "P101", "ticket_name": "故宫博物院成人大门票", "scenic_id": "PFTSCB01001668", "scenic_name": "故宫博物院",
                    "province": "北京市", "city": "北京市", "is_indoor": "否"},
        "target_date": "2026-12-26", "weekday": "周六",
        "booking_data": {"today_count": 800, "last_day_count": 3500, "total_stock_qty": 5000, "last_stock_qty": 700, "last_3_day_count": 742,
                         "last_7_day_count": 612, "yoy_last_3_day_count": 0.38, "last_7_day_refund_count": 96, "online_reserved_t7": 2180,
                         "online_reserved_t3": 3260},
        "current_day_booking_count": 4800,
        "forecast": {"model_name": "客流预测 v2.3", "predict_time": "2026-12-21 02:00:00", "p90_upper": 5350},
        "region_feature": {"is_holiday": "是", "holiday_name": "元旦假期前连休", "business_season": "冬季平季", "cold_or_summer_vacation": "寒假前",
                           "tmp_info": "晴朗", "min_tmp": -3, "max_tmp": 8, "actity_name": "故宫冬季文物特展"},
        "supply": {"max_capacity": 5000, "competitor_avg_price": 150, "channel_prices": {"官网": 120, "OTA-A": 118, "线下窗口": 120}},
        "pricing_rules": {"cur_price": 120, "max_guaranteed_price": 200, "min_guaranteed_price": 80, "premium_coef": 1.4, "discount_coef": 0.7,
                          "max_change_ratio": 0.5, "min_interval_hours": 24, "last_adjust_time": "2026-12-16 10:00:00"}}
    B, R = "booking_data", "pricing_rules"
    x["reasoning"] = {"steps": [
        step(1, "读取外部时空特征", "是否节假日 = 是（元旦假期前连休），业务季节冬季平季，寒假前，天气晴朗（-3~8℃），并有故宫冬季文物特展加持 → 强需求场景，需求侧不会因为冬季而走弱。",
             [ev("raw", "region_feature.holiday_name", "元旦假期前连休"), ev("raw", "region_feature.tmp_info", "晴朗"),
              ev("raw", "region_feature.actity_name", "故宫冬季文物特展")]),
        step(2, "评估预订数据与预测客流", "已售 = 昨日累计 3500 + 今日实时 800 = 4300；库存水位 4300 / 5000 = 86.00%。一致性校验：5000 − 4300 = 700，与剩余库存 700 一致，偏差 0.0%（≤5%）。预测客流 4800，p90 上界 5350，日最大承载 5000；近 3 日日均 742 > 近 7 日日均 612，同比 +0.38，需求在爬坡。",
             [ev("raw", f"{B}.last_day_count", "3500"), ev("raw", f"{B}.today_count", "800"), ev("raw", f"{B}.last_stock_qty", "700"),
              ev("raw", "current_day_booking_count", "4800"), ev("raw", "supply.max_capacity", "5000"), ev("raw", f"{B}.last_3_day_count", "742")]),
        step(3, "确定定价策略（决策树）", "T1：预测 4800 ≤ 承载 5000 → 不命中。T2：水位 86.00% > 80%，是否节假日 = 是，室外但天气晴朗、无恶劣天气 → 命中 T2，停止比对；水位也满足 T3（≥ 60% 维持），命中即停，不叠加。",
             [rule("PRI-决策树 T2", S.PRI_TREE[1][1]), rule("PRI-决策树", "自上而下，命中即停"),
              ev("raw", "region_feature.is_holiday", "是")]),
        step(4, "套用定价公式", "计算价 = 向下取整(120 × 1.4) = 168。间隔 134 小时 ≥ 24 小时，幅度上限保持 0.5，限幅区间 [60, 180]；与限价区间 [80, 200] 取交集为 [80, 180]，168 在区间内，建议价 168。",
             [ev("raw", f"{R}.cur_price", "120"), ev("raw", f"{R}.premium_coef", "1.4"), ev("raw", f"{R}.max_change_ratio", "0.5"),
              ev("raw", f"{R}.last_adjust_time", "2026-12-16 10:00:00"), PRI_RULE_CALC]),
        step(5, "合规性自检，确定最终建议", "C1 168 ≤ 200（余量 32 元）；C2 168 ≥ 80（高出 88 元）；C3 |168 − 120| / 120 = 40.0% ≤ 50%；C4 134 小时 ≥ 24 小时。将票价由 120 元上调至 168 元，涨幅 40%，未触及任何上限。",
             [ev("raw", f"{R}.max_guaranteed_price", "200"), ev("raw", f"{R}.min_guaranteed_price", "80"), ev("raw", f"{R}.min_interval_hours", "24"),
              rule("PRI-输出", "合规自检要写数值，只写已合规不算")])],
        "summary": "元旦假期前连休叠加晴朗天气与冬季特展，预测客流4800人逼近承载量5000；已售3500加800共4300，与剩余库存700自洽，库存水位86%突破80%警戒线，命中决策树T2后停止比对。按溢价系数1.4计算并向下取整得168元，涨幅40%，未超200元最高限价、未破80元保底，调价间隔134小时满足要求，建议上调。"}
    x["output"] = {
        "action": "上调", "rule_id": "T2", "current_price": 120, "suggest_price": 168, "change_ratio": 0.4, "confidence": 0.9,
        "calc": ["已售 = 3500 + 800 = 4300；水位 = 4300 / 5000 = 86.00%", "计算价 = floor(120 × 1.4) = 168",
                 "间隔 = 2026-12-21 23:59:59 − 2026-12-16 10:00:00 = 134 小时 ≥ 24 → 幅度上限保持 0.5",
                 "允许区间 = 限价 [80, 200] ∩ 限幅 [ceil(120 × 0.5) = 60, floor(120 × 1.5) = 180] = [80, 180]", "夹进区间 min(180, max(80, 168)) = 168"],
        "checks": [{"id": "D1", "rule": "数据一致性：总库存 − 已售 = 剩余库存，偏差 ≤ 5%", "value": "5000 − 4300 = 700，剩余 700，偏差 0.0%", "pass": True},
                   {"id": "C1", "rule": "建议价 ≤ 最高限价", "value": "168 ≤ 200，余量 32 元", "pass": True},
                   {"id": "C2", "rule": "建议价 ≥ 最低保底价", "value": "168 ≥ 80，高出 88 元", "pass": True},
                   {"id": "C3", "rule": "调价幅度 ≤ 幅度上限", "value": "|168 − 120| / 120 = 40.0% ≤ 50%", "pass": True},
                   {"id": "C4", "rule": "调价频率：距上次调价 ≥ 最小间隔；不足时调幅 ≤ 减半后的上限", "value": "134 小时 ≥ 24 小时", "pass": True}],
        "reason": "元旦假期前连休叠加晴朗天气与冬季特展，预测客流 4800 人逼近承载量 5000；库存水位 86.00% 突破 80% 警戒线，已售 4300 = 3500 + 800 与剩余库存 700 完全自洽 → 命中 T2。按溢价系数 1.4 计算 120 × 1.4 = 168 元，涨幅 40%，未超 200 元最高限价、未破 80 元保底价，调价间隔 134 小时满足要求。"}
    x["meta"] = meta("PRI", "pri_demo_P101_2026-12-26|1", x["raw"]["pricing_task_id"], "构造", 0.9, "中", ["产品文档示例", "命中即停"],
                     notes="照产品文档《AI 模型标注用例 v2.0》PRI 示例整理；pricing_task_id 为构造值。today_count、online_reserved_t7/t3、forecast、supply、snapshot_time 及 pricing_rules 里除 cur_price / max_guaranteed_price 外的字段是示例里有、客户语料暂无的字段，英文名暂定。决策树按工作台定稿的 T1~T5（客户确认由我们按行业常规定）。")
    return finish(x, [{"rule": "建议价为整数元，不给区间", "pass": True}, {"rule": "合规自检 C1~C4 写数值", "pass": True},
                      {"rule": "不用事后真值（实际入园 / 实际销量）", "pass": True}])


PRI_RULE_CALC = rule("PRI-计算", "先算价（溢价向下取整、折扣向上取整）→ 夹进限价 ∩ 限幅区间（间隔不足最小间隔时幅度上限减半）；区间为空停标上报")


def pri_clearance():
    """构造：秋冬淡季工作日滞销，命中 T4 按折扣下调；距上次调价 12 小时不足 24 小时，幅度上限减半，84 被限幅抬到 90。"""
    x = base("PRI", "pril_demo_T4_2026-11-20_v1")
    x["raw"] = {
        "pricing_task_id": "pri_demo_T4_2026-11-20", "snapshot_time": "2026-11-17 20:00:00",
        "product": {"ticket_id": "D201", "ticket_name": "云栖山森林公园成人票", "scenic_id": "DEMO_SCENIC_201", "scenic_name": "云栖山森林公园",
                    "province": "浙江省", "city": "杭州市", "is_indoor": "否"},
        "target_date": "2026-11-20", "weekday": "周四",
        "booking_data": {"today_count": 60, "last_day_count": 420, "total_stock_qty": 3000, "last_stock_qty": 2520, "last_3_day_count": 35,
                         "last_7_day_count": 48, "yoy_last_3_day_count": -0.22, "last_7_day_refund_count": 9, "online_reserved_t7": 210,
                         "online_reserved_t3": 380},
        "current_day_booking_count": 900,
        "forecast": {"model_name": "客流预测 v2.3", "predict_time": "2026-11-17 02:00:00", "p90_upper": 1150},
        "region_feature": {"is_holiday": "否", "holiday_name": None, "business_season": "秋冬淡季", "cold_or_summer_vacation": "无",
                           "tmp_info": "多云", "min_tmp": 4, "max_tmp": 13, "actity_name": None},
        "supply": {"max_capacity": 6000, "competitor_avg_price": 95, "channel_prices": {"官网": 120, "OTA-A": 115, "线下窗口": 120}},
        "pricing_rules": {"cur_price": 120, "max_guaranteed_price": 200, "min_guaranteed_price": 80, "premium_coef": 1.3, "discount_coef": 0.7,
                          "max_change_ratio": 0.5, "min_interval_hours": 24, "last_adjust_time": "2026-11-17 08:00:00"}}
    B, R = "booking_data", "pricing_rules"
    x["reasoning"] = {"steps": [
        step(1, "读取外部时空特征", "是否节假日 = 否，业务季节秋冬淡季，不在寒暑假，目标日周四；天气多云 4~13℃，户外景区但不是恶劣天气；没有节庆活动 → 弱需求场景。",
             [ev("raw", "region_feature.is_holiday", "否"), ev("raw", "region_feature.business_season", "秋冬淡季"), ev("raw", "region_feature.tmp_info", "多云")]),
        step(2, "评估预订数据与预测客流", "已售 = 昨日累计 420 + 今日实时 60 = 480；库存水位 480 / 3000 = 16.00%。一致性校验：3000 − 480 = 2520，与剩余库存 2520 一致，偏差 0.0%（≤5%）。"
             "预测客流 900，远低于承载 6000；近 3 日日均 35 < 近 7 日日均 48，同比 −0.22，需求在走弱。距目标日 3 天。",
             [ev("raw", f"{B}.last_day_count", "420"), ev("raw", f"{B}.today_count", "60"), ev("raw", f"{B}.last_stock_qty", "2520"),
              ev("raw", "current_day_booking_count", "900"), ev("raw", f"{B}.last_3_day_count", "35"), ev("raw", f"{B}.last_7_day_count", "48")]),
        step(3, "确定定价策略（决策树）", "T1：预测 900 ≤ 承载 6000 → 不命中。T2：水位 16.00% 不到 80%，且非节假日 → 不命中。T3：水位 16.00% < 60% → 不命中。"
             "T4：水位 16.00% < 30%，非节假日，距目标日 3 天 ≤ 7，近 3 日 35 ≤ 近 7 日 48 → 命中 T4，停止比对。",
             [rule("PRI-决策树 T4", S.PRI_TREE[3][1]), rule("PRI-决策树", "自上而下，命中即停"), ev("raw", "target_date", "2026-11-20")]),
        step(4, "套用定价公式", "计算价 = 向上取整(120 × 0.7) = 84。距上次调价 12 小时 < 最小间隔 24 小时，幅度上限 0.5 减半为 0.25，限幅区间 [90, 150]；"
             "与限价区间 [80, 200] 取交集为 [90, 150]，84 低于下限，取 90。",
             [ev("raw", f"{R}.cur_price", "120"), ev("raw", f"{R}.discount_coef", "0.7"), ev("raw", f"{R}.last_adjust_time", "2026-11-17 08:00:00"),
              ev("raw", f"{R}.min_interval_hours", "24"), PRI_RULE_CALC]),
        step(5, "合规性自检，确定最终建议", "C1 90 ≤ 200；C2 90 ≥ 80（高出 10 元）；C3 |90 − 120| / 120 = 25.0% ≤ 减半后上限 25%；C4 距上次调价 12 小时 < 24 小时，已按减半上限执行，"
             "调幅 25.0% ≤ 25%。将票价由 120 元下调至 90 元，降幅 25%。",
             [ev("raw", f"{R}.max_guaranteed_price", "200"), ev("raw", f"{R}.min_guaranteed_price", "80"), rule("PRI-输出", "合规自检要写数值，只写已合规不算")])],
        "summary": "秋冬淡季工作日、非节假日，已售420加60共480，与剩余2520自洽，水位仅16%，近3日日均35低于近7日48，需求走弱，距目标日3天，命中决策树T4滞销清库存。按折扣系数0.7向上取整得84元；距上次调价仅12小时不足24小时，幅度上限减半为25%，限幅下限90元，建议下调到90元，降幅25%，未破80元保底。"}
    x["output"] = {
        "action": "下调", "rule_id": "T4", "current_price": 120, "suggest_price": 90, "change_ratio": -0.25, "confidence": 0.8,
        "calc": ["已售 = 420 + 60 = 480；水位 = 480 / 3000 = 16.00%", "计算价 = ceil(120 × 0.7) = 84",
                 "间隔 = 2026-11-17 20:00:00 − 2026-11-17 08:00:00 = 12 小时 < 24 → 幅度上限减半为 0.25",
                 "允许区间 = 限价 [80, 200] ∩ 限幅 [ceil(120 × 0.75) = 90, floor(120 × 1.25) = 150] = [90, 150]", "夹进区间 min(150, max(90, 84)) = 90"],
        "checks": [{"id": "D1", "rule": "数据一致性：总库存 − 已售 = 剩余库存，偏差 ≤ 5%", "value": "3000 − 480 = 2520，剩余 2520，偏差 0.0%", "pass": True},
                   {"id": "C1", "rule": "建议价 ≤ 最高限价", "value": "90 ≤ 200，余量 110 元", "pass": True},
                   {"id": "C2", "rule": "建议价 ≥ 最低保底价", "value": "90 ≥ 80，高出 10 元", "pass": True},
                   {"id": "C3", "rule": "调价幅度 ≤ 幅度上限（间隔不足时为减半后的上限）", "value": "|90 − 120| / 120 = 25.0% ≤ 25%", "pass": True},
                   {"id": "C4", "rule": "调价频率：距上次调价 ≥ 最小间隔；不足时调幅 ≤ 减半后的上限", "value": "12 小时 < 24 小时 → 上限减半为 25%，调幅 25.0% ≤ 25%", "pass": True}],
        "reason": "非节假日淡季工作日，库存水位 16.00%（480 / 3000），近 3 日日均 35 低于近 7 日日均 48，距目标日 3 天 → 命中 T4 滞销清库存。按折扣系数 0.7 向上取整得 84 元；"
                  "距上次调价 12 小时不足 24 小时，幅度上限减半为 25%，取限幅下限 90 元，降幅 25%，未破 80 元保底。"}
    x["meta"] = meta("PRI", "pri_demo_T4_2026-11-20|1", x["raw"]["pricing_task_id"], "构造", 0.85, "中", ["滞销清库存", "折扣向上取整", "间隔不足上限减半"],
                     notes="构造样例（景区、ID 均为虚构），演示工作台定稿的决策树 T4、折扣向上取整、距上次调价不足最小间隔时幅度上限减半与限幅兜底。")
    return finish(x, [{"rule": "建议价为整数元，不给区间", "pass": True}, {"rule": "合规自检 C1~C4 写数值", "pass": True},
                      {"rule": "不用事后真值（实际入园 / 实际销量）", "pass": True}])

def pri_corpus():
    """客户语料：当前价、限价都是 0，气温上下限颠倒 → 口径缺失，停标上报。"""
    x = base("PRI", "pril_dp_2026-10-05_433572_5027984_v1")
    x["raw"] = {
        "pricing_task_id": "dp_2026-10-05_433572_5027984",
        "product": {"ticket_id": 5027984, "ticket_name": "【直播】双人票", "scenic_id": "PFTSCD01020009", "scenic_name": "锦州世博园", "province": "辽宁省",
                    "city": "锦州市"},
        "target_date": "2026-10-05", "weekday": "周一",
        "booking_data": {"last_day_count": 10, "total_stock_qty": 25, "last_stock_qty": 9, "last_3_day_count": 52.67, "last_7_day_count": 40.0,
                         "yoy_last_3_day_count": 0.0, "last_7_day_refund_count": 0},
        "current_day_booking_count": 0,
        "region_feature": {"is_holiday": "是", "holiday_name": "国庆节", "business_season": "十一黄金周", "cold_or_summer_vacation": "无", "tmp_info": "阴",
                           "min_tmp": 19, "max_tmp": 6, "actity_name": ""},
        "pricing_rules": {"cur_price": 0.0, "max_guaranteed_price": 0.0}}
    B, R = "booking_data", "pricing_rules"
    x["reasoning"] = {"steps": [
        step(1, "读取外部时空特征", "国庆节、十一黄金周，天气阴；但最低气温 19、最高气温 6，上下限颠倒，气温字段口径存疑；无节庆活动。节假日信号偏强需求。",
             [ev("raw", "region_feature.holiday_name", "国庆节"), ev("raw", "region_feature.min_tmp", "19"), ev("raw", "region_feature.max_tmp", "6")]),
        step(2, "评估预订数据与预测客流", "总库存 25、剩余 9，已售应为 16；但昨日累计 10、今日实时预订量没有给出，无法核对 25 − 已售 = 剩余（10 对 16，差 6 张，偏差 24%，超过 5%）。预测客流为 0，与黄金周节假日矛盾。近 3 日日均 52.67 也大于总库存 25，口径对不上。",
             [ev("raw", f"{B}.total_stock_qty", "25"), ev("raw", f"{B}.last_stock_qty", "9"), ev("raw", f"{B}.last_day_count", "10"),
              ev("raw", "current_day_booking_count", "0"), ev("raw", f"{B}.last_3_day_count", "52.67")]),
        step(3, "确定定价策略（决策树）", "当前执行价 0.0、最高限价 0.0，缺最低保底价、溢价 / 折扣系数、幅度上限和上次调价时间，决策树每一支都需要这些口径，无法进入比对。",
             [ev("raw", f"{R}.cur_price", "0.0"), ev("raw", f"{R}.max_guaranteed_price", "0.0"), rule("PRI-第一原则", "口径先于规则")]),
        step(4, "排除自行补算", "不能拿展示价或竞品价代替当前执行价，也不能自己定系数往下算；数据不一致时不调价。",
             [rule("PRI-第一原则", "规则没定义就停标，上报等补充规则，不许自己定一个算法往下算"),
              rule("PRI-第一原则", "当前执行价优先当日执行票价，缺失回落展示价；同一批不得混用两种口径")]),
        step(5, "停标上报", "停标上报：当前执行价与最高限价为 0、缺保底价和系数、库存一致性偏差 24%、气温上下限颠倒、预测客流为 0，交数据侧补齐后再标。",
             [rule("PRI-输出", "原因必须引用具体数字，不能写感觉偏低")])],
        "summary": "国庆黄金周本是强需求信号，但当前执行价和最高限价都是0，缺保底价、溢价与折扣系数、幅度上限和上次调价时间；库存25、剩余9应售16，昨日累计只有10，偏差24%超过5%；预测客流为0、气温上下限颠倒。口径先于规则，不能自行补算，停标上报交数据侧补齐。"}
    x["output"] = {
        "action": "停标上报", "rule_id": None, "current_price": 0.0, "suggest_price": None, "change_ratio": None, "confidence": 0.95,
        "checks": [{"id": "D1", "rule": "数据一致性：总库存 − 已售 = 剩余库存，偏差 ≤ 5%", "value": "25 − 10 = 15，剩余 9，差 6 张，偏差 24%", "pass": False},
                   {"id": "D2", "rule": "当前执行价 > 0", "value": "cur_price = 0.0", "pass": False},
                   {"id": "D3", "rule": "最高气温 ≥ 最低气温", "value": "max_tmp 6 < min_tmp 19", "pass": False}],
        "missing": ["当前执行价（cur_price = 0.0）及展示价", "最高限价（max_guaranteed_price = 0.0）", "最低保底价", "溢价系数 / 折扣系数", "调价幅度上限",
                    "最小调价间隔与上次调价时间", "今日实时预订量（无法核对已售）"],
        "reason": "当前执行价 0.0 元、最高限价 0.0 元，缺保底价与系数；总库存 25、剩余 9、昨日累计 10，一致性偏差 24% > 5%；预测客流 0、气温 19℃ / 6℃ 上下限颠倒。口径缺失，按第一原则停标上报。"}
    x["meta"] = meta("PRI", "dp_2026-10-05_433572_5027984|1", x["raw"]["pricing_task_id"], "真实", 0.95, "难", ["口径缺失", "停标上报"],
                     notes="raw 取自客户语料，原样保留（含 0 值和颠倒的气温）。")
    return finish(x, [{"rule": "口径缺失时停标上报，不自行定算法", "pass": True}, {"rule": "原因引用具体数字", "pass": True}])


# ================================================================ 景点图像识别：走一遍真实流程（模型输出 → 规则检查 → 四张表 → 完整结构 → 标准 JSON → 微调样本）
PIPE_FILE = OUT / "景点图像识别_思维链样例.json"
CLOSEUP_CASE = "局部特写（遮挡 >60%）→ 无法判断，信息不足（引导标注 v4，T1 边界）"
CLOSEUP_STEPS = [  # v4 引导标注：样例二只拍到附属井亭局部，按 T1 边界标无法判断
    {"step": "主体形态", "text": "仰拍八角亭内部，顶部八角形天窗不封顶，正下方是一口罩铁网的石砌井口，天窗对井口，是一座覆在井上的井亭；旁有一根方形石柱。"},
    {"step": "材质结构", "text": "天花和梁枋施青绿彩画，间有成片蓝色纹样；朱红立柱和木围栏；亭外红墙，墙帽为绿色琉璃瓦。"},
    {"step": "环境光线", "text": "晴天，天窗处强逆光，有明显眩光，亭内细节可辨；只拍到局部，看不到主殿外观。"},
    {"step": "逐一排除", "text": "闽清宏琳厝景区是民居，没有官式红墙琉璃瓦和彩画井亭，排除；登封中岳庙景区与天坛公园都是官式古建筑群，画面看不到主殿轮廓、层数和参照物，区分不了。"},
    {"step": "结论", "text": "信息不足：只拍到附属井亭局部，标无法判断，不硬给答案。"},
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


def rec_cot(samples):
    """REC 按《CoT 标注协议 v1.2》交付：标准 JSON → 协议标注样本（三层质检）→ 训练样本 inline / field 两种。"""
    from workbench.services.labeling import cot
    out = OUT / "cot"
    out.mkdir(exist_ok=True)
    anns = [cot.from_standard(x) for x in samples if x["task"] in cot.ADOPTED]
    for a in anns:
        errs, _ = cot.check(a)
        if errs:
            print(a["sample_id"], *errs, sep="\n  ")
            raise SystemExit(1)
    (out / "REC_标注样本.json").write_text(json.dumps(anns, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for mode in ("inline", "field"):
        rows = cot.render_all(anns, mode, log=lambda *_: None)
        assert len(rows) == len(anns)
        (out / f"REC_训练样本.{mode}.jsonl").write_text("".join(json.dumps(t, ensure_ascii=False) + "\n" for t in rows), encoding="utf-8")
    return len(anns)


def main():
    samples = [img_match(), img_closeup(), cs_card(), cs_image_voice(), ge_audio(), nar_text(), sen_show(), sen_rating(), sen_review(), sen_text(),
               sen_image(), sen_tianchi_view(), sen_tianchi_price(), rec_corpus(), rec_demo(), rec_none(), pri_demo(), pri_clearance(), pri_corpus()]
    bad = {x["sample_id"]: S.validate(x) for x in samples}
    bad = {k: v for k, v in bad.items() if v}
    if bad:
        for k, v in bad.items():
            print(k, *v, sep="\n  ")
        raise SystemExit(1)
    (OUT / "标准JSON_七个数据集.json").write_text(json.dumps(samples, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with open(OUT / "标准JSON_七个数据集_微调样本.jsonl", "w", encoding="utf-8") as f:
        for x in samples:
            f.write(json.dumps(S.to_sft(x, "think"), ensure_ascii=False) + "\n")
    with open(OUT / "标准JSON_七个数据集_微调样本_swift.jsonl", "w", encoding="utf-8") as f:
        for x in samples:
            f.write(json.dumps(S.to_swift(x, "think"), ensure_ascii=False) + "\n")
    img_pipeline(samples)
    n = rec_cot(samples)
    print(f"{len(samples)} 条样例全部通过校验；景点图像识别流程样例已重新生成；REC 协议样本 {n} 条（docs/样例/cot/）")


if __name__ == "__main__":
    main()
