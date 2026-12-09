"""按景区真实数据「扩展」客服对话：事实取自客户景区表（pft_ai_dim_prd_scenic_base_yr_f 的票价、开放时间、地址、电话…），
游客怎么问、客服怎么接话参考包里的真实客服对话（只学问法，不用里面的事实）。每条都能追溯到用了景区表哪一行、哪些字段、参考了哪几通真实对话。

    python run.py cs-expand --data-dir <解压后的包>/data --limit 50                       # 先试 50 条
    python run.py cs-expand --data-dir ... --scenic-city 北京市 --topics ticket,hours --variants 3
    python run.py cs-expand --data-dir ... --variants 8 --workers 32 --limit 0 --mysql    # 全量（约 100 万条，见 README）

规模 = 景区数 × 每个景区有资料的主题数 × 每个主题几版（--variants）。主题见 TOPICS：
    门票价格 / 预约购票 / 开放时间 / 交通停车 / 游玩建议 / 咨询投诉电话 / 讲解服务 / 景区介绍 / 票务政策 / 订单办理 /
    园内交通 / 设施项目 / 设施状态 / 园内导览 / 服务设施 / 投诉建议 / 无业务意图 / 综合咨询（随机 2～3 个主题）/ 综合咨询·超限（连问 4 件事）
    每条会话的意图分类（一级 / 二级，见 services/synth/cs_intents.py）写在 source.intent_class。
    景点讲解（culture）：每条讲解资料一个单元，事实来自数据目录里的景区讲解包、RedAttractionQA（见 services/synth/cs_sources.py）
景区表里某个主题的字段都是空的，这个景区就不生成这个主题（不编）。
问法参考：包里的真实客服对话 + 数据目录里的 RiSAWOZ / CrossWOZ 景点对话（只用 train；有就每条各取 1 通）。

输出（out/cs_expand_<日期>/，可断点续跑：out/ 下所有 cs_expand_* 批次的 done_keys.txt 里有的「景区 + 主题 + 第几版」都跳过，跨天也不重复）：
    dialogs.jsonl          生成的会话：目标格式 + source（generate_method=llm_expand、景区表名 / 行 ID / 用到的字段和值、参考的真实对话 ID、质检）
    scenic_extract.jsonl   用到的景区表行（整行，每个景区写一次）
    knowledge_extract.jsonl 用到的讲解资料（事实 + 出处网址，每条写一次）
    source_extract.jsonl   用到的参考对话（原表整行 + 逐轮发言，每通写一次）
    mapping.csv            session_id ↔ 景区 ↔ 主题 ↔ 参考对话 ↔ 质检
    rejected.jsonl         模型返回不合格 / 调用失败的
    --mysql 时和改写模式写同样的两张表（同一会话重跑会覆盖）。
"""
import argparse
import csv
import hashlib
import json
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from workbench.core import llm
from workbench.config import settings
from workbench.repositories import watermark
from workbench.services.labeling import cot_gen
from workbench.services.synth import cs_intents, cs_sources
from workbench.services.synth import cs_synth, refill, scenic_ctrip, scenic_qa, self_fix
from workbench.services.synth.cs_synth import CHANNELS, MONEY_RE, PERSONAS, TIME_RE, _seeded

PROMPT_VERSION = "cs_expand_v8"  # v8：补充资料加景区用户问答表（标回答年月、老的价格时间不当现在的说）；v7：用上携程资料（票价、优待政策、开放时间、官方电话、服务设施、景区介绍），有资料的设施类主题不再是引导型；v6：先正面回答游客这条问题、不整段照抄资料；资料没有的给咨询电话等能落地的办法；季节和会话日期一致；v5：闲聊进训练集，客服自然接话（多 2 种闲聊情境）；v4：资料有的要明确答、游客只问资料答得了的、条数按资料量封顶、推诿按设定限次（超了重写一次）
OUT_ROOT = cs_synth.OUT_ROOT

# 主题：用到景区表哪些字段、至少要有哪个字段才生成、参考真实对话的哪些意图、游客情境（让同一景区同一主题的几版不重样）
# 每个情境 S(情境, 一级, 二级) 都标了意图分类（services/synth/cs_intents.py），写进 source.intent_class；
# intent 是原始意图（参考真实对话用的 intent_type），when 是这个情境适用的景区（如有山才问索道）。
def S(text, l1, l2, intent=None, when=None, w=1):
    """w：抽中的权重（默认 1，同一主题里各情境等概率）；闲聊压到很低，是所有二级里占比最低的。"""
    assert cs_intents.valid(l1, l2), (l1, l2)
    return dict(text=text, l1=l1, l2=l2, intent=intent, when=when, w=w)


def _has(*words):
    """情境适用条件：景区资料（山水资源、主要景点、简介、类型）里出现这些字之一。"""
    cols = ("scenic_mountain_river", "scenic_core_spots", "scenic_desc", "scenic_main_type", "scenic_sub_type", "scenic_feature_tags", "_name")
    return lambda row: any(w in " ".join(str(row.get(c) or "") for c in cols) for w in words)


MOUNTAIN, WATER = _has("山", "峰", "岭", "崖"), _has("湖", "河", "江", "海", "溪", "潭", "水库", "湿地", "瀑")
PARK = _has("乐园", "游乐", "主题公园", "欢乐", "动物园", "海洋馆", "水上")

P, B, T = "价格咨询", "票务办理", "票务政策"


# ---------------------------------------------------------------- 景区票种价格（用户补充的资料）
# 资料目录下「景区票价*.csv / .xlsx」（模板 docs/模板/景区票价补充模板.csv）：一行一个票种。按景区ID 对，没填 ID 的按景区名对。
# 有了它，门票价格 / 预约购票 / 票务政策 / 综合咨询里客服能直接报价、推荐票型（团体票、亲子票、年卡…），不用再让游客打电话。
TICKET_COLS = {"scenic_id": ("景区ID", "景区id", "scenic_id"), "scenic_name": ("景区名称", "景区名", "scenic_name"), "name": ("票种", "票种名称", "ticket_name"),
               "price": ("价格", "售价", "价格（元）", "price"), "list_price": ("门市价", "原价", "门市价（元）", "list_price"),
               "who": ("适用人群", "适用条件", "适用人群 / 条件"), "min_people": ("最少人数", "起订人数"), "channel": ("购买渠道", "购买方式"),
               "advance": ("提前预约天数", "提前几天预约"), "include": ("包含项目", "包含内容"), "note": ("使用说明", "备注", "说明"),
               "updated": ("更新日期", "价格日期", "updated")}
TICKET_TOPICS = ("ticket", "booking", "policy")


def _cell(row, key):
    for k in TICKET_COLS[key]:
        v = row.get(k)
        if v is not None and str(v).strip() not in ("", "None", "nan"):
            return str(v).strip()
    return ""


def load_tickets(data_dir, log=print):
    """读补充的票种价格 → [{scenic_id, scenic_name, name, price, …}]；没有文件返回 []。"""
    d = Path(data_dir) if data_dir else None
    if not d or not d.exists():
        return []
    files = sorted({*d.rglob("景区票价*.csv"), *d.rglob("景区票价*.xlsx")})
    out = []
    for f in files:
        if f.suffix == ".csv":
            rows = list(csv.DictReader(f.open(encoding="utf-8-sig")))
        else:
            try:
                from openpyxl import load_workbook
            except ImportError:
                log(f"读 {f.name} 要 openpyxl（pip install openpyxl），先跳过；也可以另存为 CSV")
                continue
            ws = load_workbook(f, read_only=True, data_only=True).active
            it = ws.iter_rows(values_only=True)
            head = [str(h or "").strip() for h in next(it, [])]
            rows = [dict(zip(head, r)) for r in it]
        for r in rows:
            x = {k: _cell(r, k) for k in TICKET_COLS}
            if x["name"] and x["price"] and (x["scenic_id"] or x["scenic_name"]):
                x["price"] = _num(re.sub(r"[元¥￥\s]", "", x["price"]))
                x["list_price"] = _num(re.sub(r"[元¥￥\s]", "", x["list_price"])) if x["list_price"] else ""
                out.append(x)
    if files:
        log(f"补充票价：{len(files)} 个文件、{len(out)} 个票种（{'、'.join(f.name for f in files[:3])}）")
    return out


def attach_tickets(rows, tickets, log=print):
    """票种挂到景区行上（row["_tickets"]）：先按景区ID，没有 ID 的按景区名（核心词）唯一对上。"""
    by_id = {r["_id"]: r for r in rows}
    by_name = {}
    for r in rows:
        by_name.setdefault(cs_synth._core(r.get("_name") or ""), []).append(r)
    n, miss = 0, set()
    for t in tickets:
        r = by_id.get(t["scenic_id"]) or (lambda c: c[0] if len(c) == 1 else None)(by_name.get(cs_synth._core(t["scenic_name"]), []))
        if r is None:
            miss.add(t["scenic_id"] or t["scenic_name"])
            continue
        r.setdefault("_tickets", []).append(t)
        n += 1
    if tickets:
        log(f"补充票价对上 {len({id(r) for r in rows if r.get('_tickets')})} 个景区、{n} 个票种" + (f"；对不上的景区 {len(miss)} 个（如 {'、'.join(list(miss)[:3])}）" if miss else ""))


def ticket_text(tks):
    """票种 → 给模型看的一段资料（一行一个票种）。"""
    lines = []
    for t in tks:
        extra = [f"门市价 {t['list_price']} 元" if t["list_price"] and t["list_price"] != t["price"] else "", t["who"],
                 f"{t['min_people']} 人起" if t["min_people"] else "", f"购买：{t['channel']}" if t["channel"] else "",
                 f"需提前 {t['advance']} 天预约" if t["advance"] and _num(t["advance"]) not in ("0", "") else "",
                 f"含 {t['include']}" if t["include"] else "", t["note"]]
        extra = [x for x in extra if x]
        lines.append(f"{t['name']} {t['price']} 元" + (f"（{'；'.join(extra)}）" if extra else ""))
    return "\n  · " + "\n  · ".join(lines)


def _tk(pattern):
    """情境适用条件：补充的票种里有这类票（如 团体票）。"""
    rx = re.compile(pattern)
    return lambda row: any(rx.search(t["name"] + t["who"]) for t in row.get("_tickets") or [])


def _tk_many(row):
    return len(row.get("_tickets") or []) >= 3
TOPICS = {
    "ticket": dict(name="门票价格", intent="门票价格", scene="售前咨询", cat=(P, "门票价格"),
                   fields=["scenic_tel_consult", "is_free_flag", "ticket_adult_weekday_amt", "ticket_adult_peak_amt", "ticket_adult_low_amt", "ticket_preferential_amt",
                           "ticket_transit_amt", "ticket_combo_amt", "has_online_ticket_flag", "ctrip_preferential_policy", "ctrip_official_phone"],
                   need=["is_free_flag", "ticket_adult_weekday_amt", "ticket_adult_peak_amt"], refs=["门票价格", "门票"],
                   situations=[S("一家人周末去，想知道一共要花多少", P, "门票价格"), S("带老人和小孩，想问有没有优惠", P, "优惠价格"),
                               S("学生，想问学生能不能便宜", P, "优惠价格"), S("想问旺季淡季价格差多少", P, "门票价格"),
                               S("问网上买票和现场买票是不是一个价", P, "门票价格"), S("问门票里包不包含园内交通", T, "门票包含范围"),
                               S("朋友推荐来的，先问问票价", P, "门票价格"), S("问有没有联票 / 套票，买哪个划算", P, "联票套票"),
                               S("公司团建 / 学校组织二三十人来，问有没有团体票、怎么买", P, "优惠价格", when=_tk("团体|团队")),
                               S("一家人带老人小孩一起去，问买哪几种票最划算、一共多少钱", P, "门票价格", when=_tk_many),
                               S("常来的本地人，问有没有年卡 / 亲子票 / 夜场票", P, "联票套票", when=_tk("年卡|亲子|家庭|夜场|套票|联票"))]),
    "booking": dict(name="预约购票", intent="预约购票", scene="预订购票", cat=(T, "预约规则"),
                    fields=["has_online_ticket_flag", "ticket_advance_days_qty", "is_free_flag", "daily_capacity_max_qty", "scenic_official_appid",
                            "scenic_website_url"],
                    need=["has_online_ticket_flag", "ticket_advance_days_qty"], refs=["预约购票", "预约"],
                    situations=[S(x, T, "预约规则") for x in ["第一次去，不知道要不要提前预约", "下周想去，问最早能提前几天约", "节假日去，担心约不上",
                                                            "问在哪里能买票 / 预约", "不会用手机，问现场能不能买", "问免费景区还用不用预约"]]),
    "hours": dict(name="开放时间", intent="开放时间", scene="售前咨询", cat=("设施状态", "景区开放时间"),
                  fields=["scenic_tel_consult", "open_status_type", "open_time_peak", "close_time_peak", "open_time_low", "close_time_low", "last_entry_time", "special_open_rule_desc",
                          "ctrip_open_time", "ctrip_official_phone"],
                  need=["open_time_peak", "special_open_rule_desc"], refs=["开放时间"],
                  situations=[S("下午才到，担心进不去", "设施状态", "景区开放时间"), S("冬天去，问开放时间有没有变", "设施状态", "临时调整"),
                              S("想一早去，问几点开门", "设施状态", "景区开放时间"), S("问最晚几点入园", "设施状态", "景区开放时间"),
                              S("问下雨天 / 恶劣天气开不开", "设施状态", "临时调整"), S("节假日去，问会不会调整时间", "设施状态", "临时调整")]),
    "traffic": dict(name="交通停车", intent="交通", scene="售前咨询", cat=("导览路径", "到达景区"),
                    fields=["province_name", "city_name", "district_name", "scenic_address", "has_parking_flag", "parking_space_qty", "ctrip_fac_parking"],
                    need=["scenic_address"], refs=["交通"],
                    situations=[S("自驾过去，问能不能停车", "服务设施", "停车"), S("导航找不到，问具体地址", "导览路径", "到达景区"),
                                S("外地来的，问景区在哪个区", "导览路径", "到达景区"), S("问停车位多不多、好不好停", "服务设施", "停车"),
                                S("打车过去，问报哪个地址", "导览路径", "到达景区")]),
    "plan": dict(name="游玩建议", intent="游玩建议", scene="售前咨询", cat=("游玩咨询", "游玩建议"),
                 fields=["suggest_duration_desc", "best_season_desc", "scenic_core_spots", "scenic_feature_tags", "scenic_main_type", "scenic_sub_type"],
                 need=["suggest_duration_desc", "scenic_core_spots"], refs=["游玩建议"],
                 situations=[S(x, "游玩咨询", "游玩建议") for x in ["只有半天时间，问怎么安排", "第一次来，问必看的地方", "问什么季节来最好",
                                                               "带孩子去，问玩多久合适", "问景区主要是看什么的"]]),
    "contact": dict(name="咨询投诉电话", intent="其他", scene="售后服务", cat=("服务设施", "咨询电话"),
                    fields=["scenic_tel_consult", "scenic_tel_complaint", "scenic_operator_name", "ctrip_official_phone"],
                    need=["scenic_tel_consult", "scenic_tel_complaint"], refs=["其他"],
                    situations=[S(x, "服务设施", "咨询电话") for x in ["想打电话问问，要咨询电话", "游玩时体验不好，想投诉", "问景区是哪家单位在运营",
                                                               "团队出行，想电话沟通一下"]]),
    "guide": dict(name="讲解服务", intent="游玩建议", scene="售前咨询", cat=("服务设施", "讲解服务"),
                  fields=["has_guide_flag", "guide_language_type", "ctrip_fac_guide"], need=["has_guide_flag"], refs=["游玩建议", "其他"],
                  situations=[S(x, "服务设施", "讲解服务") for x in ["带外国朋友去，问有没有外语讲解", "想听讲解，问有没有讲解服务", "带孩子去，想找讲解了解历史"]]),
    "intro": dict(name="景区介绍", intent="游玩建议", scene="售前咨询", cat=("游玩咨询", "景区介绍"),
                  fields=["scenic_desc", "scenic_grade_level", "scenic_national_title", "scenic_heritage_cert", "scenic_area_mu", "scenic_mountain_river", "ctrip_intro"],
                  need=["scenic_desc"], refs=["游玩建议", "其他"],
                  situations=[S(x, "游玩咨询", "景区介绍") for x in ["还没决定去不去，先了解一下景区", "问景区是几A级", "问景区大不大", "问景区有什么特色 / 来历"]]),
}
# 政策类 / 办理类（校验报告 P1-1）：景区表里没有退改、实名等具体规则，所以资料里明确写「未收录」，客服只能引导到订单页说明或转人工，不能编规则
TOPICS["policy"] = dict(name="票务政策（退改 / 实名 / 包含范围 / 优惠证件 / 入园规则）", intent="退改规则", scene="售前咨询", cat=(T, "退改签规则"),
                        fields=["is_free_flag", "has_online_ticket_flag", "ticket_advance_days_qty", "ticket_preferential_amt", "ticket_transit_amt",
                                "ticket_combo_amt", "scenic_tel_consult", "ctrip_preferential_policy", "ctrip_official_phone"],
                        need=["has_online_ticket_flag", "is_free_flag"], refs=["退改规则", "退改", "门票", "预约购票"],
                        note=("政策说明", "资料里没有收录具体的退改、实名、门票包含范围、优惠凭证和入园携带规则，以购票页面（订单详情）里的说明为准"),
                        rule=("资料里没有具体的退改 / 实名 / 包含范围 / 入园规则：客服不能自己说能不能退、退多少、几天内、要不要实名、能不能带宠物，"
                              "只能说以购票页面（订单详情）里的说明为准，或帮游客提交申请 / 转人工核实。"),
                        situations=[S("买了票临时有事，问能不能退、扣不扣钱", T, "退改签规则", "退改规则"), S("问改游玩日期有没有手续费", T, "退改签规则", "退改规则"),
                                    S("问要不要实名、要不要带身份证", T, "实名制", "实名制"), S("问门票包不包含观光车 / 索道 / 园中园", T, "门票包含范围", "门票包含范围"),
                                    S("问老人、学生优惠要带什么证件", T, "优惠凭证", "优惠政策"), S("问能不能带宠物、能不能自带吃的进去", T, "入园规则", "入园规则"),
                                    S("问出园以后当天还能不能再进", T, "入园规则", "入园规则")])
TOPICS["transact"] = dict(name="订单办理（退票 / 改期 / 查订单 / 开发票）", intent="退票办理", scene="订单售后", order=True, cat=(B, "退票"),
                          fields=["has_online_ticket_flag", "ticket_advance_days_qty", "scenic_tel_consult", "scenic_tel_complaint"],
                          need=["has_online_ticket_flag"], require=("has_online_ticket_flag", "是"), refs=["退改规则", "退改", "预约购票", "预约"],
                          note=("办理说明", "资料里没有收录具体的退改费用、时限和开票方式；客服核对订单号、票种、张数、日期后，按订单页面规则帮游客提交申请或转人工处理，不承诺结果"),
                          rule=("资料里没有具体的退改费用、时限和开票方式：客服不能自己说能不能退、退多少、几天内、发票多久开好，只能说以购票页面（订单详情）里的说明为准，"
                                "或帮游客提交申请 / 转人工核实。"),
                          situations=[S("临时有事要退票", B, "退票", "退票办理"), S("想把游玩日期往后改几天", B, "改期", "改期办理"),
                                      S("买错了票种想换", B, "改签", "改签办理"), S("帮家人查一下订单出票了没有", B, "订单查询", "订单查询"),
                                      S("入园核销时提示订单无效", B, "订单异常", "订单异常"), S("要给单位报销，问能不能开发票、怎么开", B, "开发票", "开发票"),
                                      S("发票抬头开错了，问能不能重开", B, "开发票", "开发票")])
TOPICS["booking"]["order_rate"] = 0.4

# 景区表里没有园内数据的几类（园内交通、设施项目、项目实时状态、园内导览、厕所 / 寄存 / 母婴室 / 餐厅）：
# 照样生成，资料里写明「未收录」，客服只用景区表里有的（交通票价、开放时间、主要景点…），其余引导到现场公告 / 导览图或转人工，不编时间、价格、位置。
# 客户给了园内交通 / 项目 / 服务设施表后，把字段加进 fields、去掉 note 即可给出具体答案。
NO_DATA_RULE = ("资料里没有{what}：客服不能编{ban}。但不能只回一句「以公告为准」：先把资料里相关的信息答实（开放时间、特殊开放规则、主要景点等），"
                "再给能落地的办法——资料里有咨询电话就报号码，让游客打电话确认；没有电话才说到游客中心 / 入口问工作人员或转人工。")
TOPICS["inpark_transport"] = dict(
    name="园内交通（摆渡车 / 观光车 / 索道 / 游船）", intent="园内交通", scene="游中服务", cat=("园内交通", "观光车"),
    fields=["scenic_tel_consult", "ticket_transit_amt", "ticket_combo_amt", "scenic_core_spots", "scenic_mountain_river", "open_time_peak", "close_time_peak",
            "ctrip_fac_transport", "ctrip_official_phone"], need=[],
    refs=["交通", "游玩建议"],
    note=("园内交通资料", "资料里没有收录园内摆渡车、观光车、索道、游船的线路、班次、上车点和单独票价；「景区交通票」如有，是景区交通票的价格，不能说成某一种交通工具的价格"),
    rule=NO_DATA_RULE.format(what="园内交通的线路、班次、上车点和单独票价", ban="运营时间、站点、码头、单程往返价格"),
    situations=[S("从停车场到入口太远，问有没有摆渡车、在哪坐", "园内交通", "摆渡车"), S("问摆渡车几点开始、末班几点", "园内交通", "摆渡车"),
                S("带老人走不动，问观光车多少钱、到哪些地方", "园内交通", "观光车"), S("问观光车路线经过哪些景点", "园内交通", "观光车"),
                S("想坐索道上山，问几点开、单程往返多少钱", "园内交通", "索道", when=MOUNTAIN), S("问索道上下站在哪", "园内交通", "索道", when=MOUNTAIN),
                S("想坐船游湖，问游船多少钱、航线怎么走", "园内交通", "游船", when=WATER), S("问游船码头在哪、末班几点", "园内交通", "游船", when=WATER)])
TOPICS["facility_item"] = dict(
    name="设施项目（介绍 / 收费 / 身高年龄限制 / 适合人群）", intent="游玩项目", scene="售前咨询", cat=("设施项目", "项目介绍"),
    fields=["scenic_tel_consult", "scenic_core_spots", "scenic_feature_tags", "scenic_main_type", "scenic_sub_type", "ticket_combo_amt", "ctrip_official_phone"], need=[], refs=["游玩建议", "门票"],
    note=("项目资料", "资料里没有收录园内各项目的介绍、是否单独收费、身高年龄限制和适合人群"),
    rule=NO_DATA_RULE.format(what="各项目的介绍、单独收费、身高年龄限制", ban="项目名称、价格、身高年龄限制、时长"),
    situations=[S("问园里有什么好玩的体验项目", "设施项目", "项目介绍"), S("问热门项目玩一次要多久、刺不刺激", "设施项目", "项目介绍", when=PARK),
                S("问门票进去后里面的项目还要不要另外付钱", "设施项目", "是否收费"), S("问某个项目要不要单独买票", "设施项目", "是否收费", when=PARK),
                S("孩子 1 米 2，问哪些项目能玩、有没有身高限制", "设施项目", "身高年龄限制"), S("问项目有没有年龄限制", "设施项目", "身高年龄限制", when=PARK),
                S("带 70 岁的老人，问哪些项目老人能玩", "设施项目", "适合人群"), S("怀孕了，问有没有不能玩的项目", "设施项目", "适合人群", when=PARK)])
TOPICS["facility_status"] = dict(
    name="设施状态（是否开放 / 排队 / 维修）", intent="开放时间", scene="游中服务", cat=("设施状态", "是否开放"),
    fields=["scenic_tel_consult", "open_status_type", "special_open_rule_desc", "daily_capacity_max_qty", "scenic_core_spots", "open_time_peak", "close_time_peak",
            "ctrip_open_time", "ctrip_official_phone"], need=[],
    refs=["开放时间", "其他"],
    note=("实时状态", "资料里没有各景点 / 项目当天是否开放、实时排队人数和维修停运信息"),
    rule=NO_DATA_RULE.format(what="各景点 / 项目的实时开放、排队和维修信息", ban="排队时长、在园人数、维修原因和恢复日期"),
    situations=[S("到了景区，问某个景点今天开没开", "设施状态", "是否开放"), S("问晚上的演出今天有没有", "设施状态", "是否开放"),
                S("问现在热门景点排队要多久", "设施状态", "排队时长"), S("节假日去，问人多不多、要排多久", "设施状态", "排队时长"),
                S("听说有个景点在维修，问什么时候恢复", "设施状态", "维修停运"), S("下过雨，问有没有项目停了", "设施状态", "维修停运")])
TOPICS["inpark_guide"] = dict(
    name="园内导览（位置 / 路线 / 出入口）", intent="交通", scene="游中服务", cat=("导览路径", "位置"),
    fields=["scenic_tel_consult", "scenic_core_spots", "scenic_address", "has_parking_flag", "suggest_duration_desc", "ctrip_fac_guide",
            "ctrip_fac_parking", "ctrip_official_phone"], need=[], refs=["交通", "游玩建议"],
    note=("园内导览资料", "资料里没有收录园内地图、各景点位置、出入口和园内路线"),
    rule=NO_DATA_RULE.format(what="园内地图、景点位置、出入口和路线", ban="几号门、方位、步行时间、路线顺序"),
    situations=[S("问游客中心在哪", "导览路径", "位置"), S("问某个主要景点在园里哪个位置", "导览路径", "位置"),
                S("问从入口到主要景点怎么走、走多久", "导览路径", "路线"), S("时间不多，问怎么走能把主要景点看完", "导览路径", "路线"),
                S("自驾来的，问从哪个门进离停车场近", "导览路径", "出入口"), S("问出口在哪、能不能从另一个门出", "导览路径", "出入口")])
TOPICS["service"] = dict(
    name="服务设施（厕所 / 寄存 / 母婴室 / 餐厅）", intent="其他", scene="游中服务", cat=("服务设施", "厕所"),
    fields=["has_parking_flag", "has_guide_flag", "scenic_tel_consult", "ctrip_fac_service", "ctrip_official_phone"], need=[], refs=["其他", "游玩建议"],
    note=("服务设施资料", "资料里没有收录卫生间、寄存处、母婴室、餐厅的位置、数量、收费和营业时间"),
    rule=NO_DATA_RULE.format(what="卫生间、寄存、母婴室、餐厅的位置和营业信息", ban="位置、数量、寄存价格、餐厅名称和营业时间"),
    situations=[S("带孩子，问园里厕所多不多、在哪", "服务设施", "厕所"), S("问入口附近有没有卫生间", "服务设施", "厕所"),
                S("拖着行李箱，问有没有寄存的地方、要不要钱", "服务设施", "寄存"), S("带婴儿，问有没有母婴室", "服务设施", "母婴室"),
                S("问园里有没有吃饭的地方、几点关门", "服务设施", "餐厅"), S("问里面能不能买到水和吃的", "服务设施", "餐厅")])
TOPICS["complaint"] = dict(
    name="投诉建议", intent="其他", scene="售后服务", cat=("投诉建议", "投诉"),
    fields=["scenic_tel_complaint", "scenic_tel_consult", "scenic_operator_name", "ctrip_official_phone"], need=[], refs=["其他"],
    note=("投诉处理说明", "资料里没有投诉处理结果和补偿标准"),
    rule=("这是投诉 / 建议：客服先致歉或感谢，记录时间、地点、经过，给出资料里的投诉电话或转人工跟进；不承诺赔偿、退款和处理结果，"
          "不编处理时限。"),
    situations=[S("入口工作人员态度很差，要投诉", "投诉建议", "投诉"), S("园里设施坏了差点受伤，要投诉", "投诉建议", "投诉"),
                S("卫生间很脏，要反映", "投诉建议", "投诉"), S("排队被插队没人管，要投诉", "投诉建议", "投诉"),
                S("建议多设几个休息区和遮阳的地方", "投诉建议", "建议"), S("建议多加指示牌、多开几个检票口", "投诉建议", "建议")])
CHAT_W = 0.1 / 3  # 3 种闲聊合计权重 0.1：约占「无业务意图」的 3%（纯情绪 / 催单 / 辱骂各 1），所有二级里最少
TOPICS["no_intent"] = dict(
    name="无业务意图（纯情绪 / 催单 / 辱骂 / 闲聊）", intent="其他", scene="售后服务", cat=("无业务意图", "纯情绪"),
    fields=["scenic_tel_consult"], need=[], refs=["其他"],
    note=("对话说明", "这通对话游客没有具体业务诉求"),
    rule=("本主题例外于第 2 条：游客没有具体业务问题，只有情绪、催促、不满或闲聊；客服礼貌安抚、引导游客说出具体需要，不主动报任何景区信息，不编信息。"
          "游客言辞可以激烈，但不出现脏话和人身攻击。闲聊时客服要自然、友好地接一两句（回应寒暄、夸奖，被问是不是机器人就如实说是智能 / 在线客服），"
          "不生硬拒绝，也不编天气、实时人流这类信息，之后顺势问有没有需要帮忙的。"),
    situations=[S("游玩体验不好，只想发泄情绪，没有具体问题", "无业务意图", "纯情绪"), S("发了消息没人回，一直催「在吗」「人呢」", "无业务意图", "催单"),
                S("对客服很不满，言辞激烈地指责（不带脏话）", "无业务意图", "辱骂"), S("跟客服闲聊天气、寒暄，没有业务问题", "无业务意图", "闲聊", w=CHAT_W),
                S("好奇客服是真人还是机器人，随口聊两句", "无业务意图", "闲聊", w=CHAT_W),
                S("刚玩回来心情好，夸景区好看、跟客服聊两句", "无业务意图", "闲聊", w=CHAT_W)])

MIXED = dict(name="综合咨询", intent="其他", scene="售前咨询", situations=["出发前一次把想问的都问了", "边问边做攻略", "帮家里人问的，问得比较细"])
MIXED_OVER = dict(name="综合咨询·超限", intent="其他", scene="售前咨询", situations=["着急出发，一条消息连问好几件事", "替一家人问，一口气把问题都发过来"],
                  rule="游客第一条消息里一口气问 4 件事（上面每个主题各 1 件，一句话连着问），客服按顺序逐条回答。")
# 景点讲解 / 历史文化：事实来自景区讲解包（每条讲解一个单元）或 RedAttractionQA（能唯一对到景区的，每 5 条一个单元）
CULTURE = dict(name="景点讲解", intent="游玩建议", scene="售前咨询", refs=["游玩建议", "其他"],
               situations=["参观前想先了解一下这个地方", "带孩子来研学，想让孩子听懂", "听说很有名，想知道为什么", "到了现场，想知道有什么看点",
                           "对历史感兴趣，问得比较细", "带老人来，老人想多了解些过去的事", "想拍照打卡，顺便了解来历"])
ALL_TOPICS = list(TOPICS) + ["mixed", "mixed_over", "culture"]
REF_CACHE = cs_synth.OUT_ROOT / "cs_refs_cache"

LABELS = dict(ticket_products="票种与价格", is_free_flag="是否免费", ticket_adult_weekday_amt="成人票（平日）", ticket_adult_peak_amt="成人票（旺季）", ticket_adult_low_amt="成人票（淡季）",
              ticket_preferential_amt="优惠票", ticket_transit_amt="景区交通票", ticket_combo_amt="联票 / 套票", has_online_ticket_flag="能否线上购票",
              ticket_advance_days_qty="可提前预约天数", daily_capacity_max_qty="每日最大承载量", scenic_official_appid="官方小程序", scenic_website_url="官网",
              open_status_type="开放状态", open_time_peak="旺季开门", close_time_peak="旺季关门", open_time_low="淡季开门", close_time_low="淡季关门",
              last_entry_time="最晚入园", special_open_rule_desc="特殊开放规则", province_name="省份", city_name="城市", district_name="区县",
              scenic_address="地址", has_parking_flag="有无停车场", parking_space_qty="停车位", suggest_duration_desc="建议游玩时长",
              best_season_desc="最佳游玩季节", scenic_core_spots="主要景点", scenic_feature_tags="特色", scenic_main_type="景区类型", scenic_sub_type="细分类型",
              scenic_tel_consult="咨询电话", scenic_tel_complaint="投诉电话", scenic_operator_name="运营单位", has_guide_flag="有无讲解服务",
              guide_language_type="讲解语种", scenic_desc="景区简介", scenic_grade_level="等级", scenic_national_title="称号", scenic_heritage_cert="文保 / 遗产认定",
              scenic_area_mu="面积", scenic_mountain_river="山水资源", **scenic_ctrip.LABELS)
STATUS = dict(all="正常开放", seasonal="季节性开放", closed="暂停开放")
PRICE_FIELDS = {"ticket_adult_weekday_amt", "ticket_adult_peak_amt", "ticket_adult_low_amt", "ticket_preferential_amt"}


# ---------------------------------------------------------------- 景区资料
def _blank(v):
    return v is None or str(v).strip() in ("", "NULL", "null", "\\N", "None", "nan")


def _num(v):
    s = str(v).strip()
    return s[:-2] if s.endswith(".0") else s


TEL_RE = re.compile(r"_tel_|phone|电话")  # 电话类字段
BAD_TEL_RE = re.compile(r"^(?:\d{1,3}(?:,\d{3}){2,}|\d(?:\.\d+)?[eE]\+?\d+|\d{16,})$")
PLACEHOLDER_RE = re.compile(r"^(?:暂无|无|不详|未知|待定|待补充|空|null|none|n/?a|[-—/\\.。、0]+|详见.{0,12}|以.{0,12}为准|请咨询.{0,12})$", re.I)


def fmt_value(col, v):
    """景区表原值 → 给模型看的文字（不改数字，只加单位 / 把 0/1 变成是 / 否）。空值返回 None。"""
    if _blank(v):
        return None
    s = str(v).strip()
    if not col.endswith(("_flag", "_type", "_amt", "_qty")) and PLACEHOLDER_RE.match(s):  # 「暂无」「详见官网」「-」这类占位：不当事实
        return None
    if TEL_RE.search(col) and BAD_TEL_RE.match(s):  # 表格软件把电话当数字存坏了（8,578,899,018,170,030,000 / 8.57E+18）：不是能打的号码，不给
        return None
    if col.endswith("_flag"):
        return {"1": "是", "0": "否"}.get(_num(s), s)
    if col.endswith("_amt"):
        return f"{_num(s)} 元"
    if col in ("open_time_peak", "close_time_peak", "open_time_low", "close_time_low", "last_entry_time"):
        m = re.match(r"^(\d{1,2}):(\d{2})(?::00)?$", s)
        return f"{int(m.group(1))}:{m.group(2)}" if m else s
    if col == "open_status_type":
        return STATUS.get(s, s)
    if col.endswith("_qty") and _num(s) in ("0", "0.00"):  # 数量为 0 = 没填，不当事实
        return None
    if col == "ticket_advance_days_qty":
        return f"{_num(s)} 天"
    if col == "daily_capacity_max_qty":
        return f"{_num(s)} 人"
    if col == "parking_space_qty":
        return f"{_num(s)} 个"
    if col == "scenic_area_mu":
        return f"{_num(s)} 亩"
    if col == "scenic_website_url" and s.startswith("{"):
        try:
            return json.loads(s).get("link") or s
        except ValueError:
            return s
    return s


ROAD_RE = re.compile(r"([\u4e00-\u9fff]{2,10}?(?:路|街|巷|大道|胡同|大街))(\d+号)")


def _amt(row, c):
    try:
        return float(str(row.get(c)).strip())
    except (TypeError, ValueError):
        return None


def row_conflicts(row):
    """景区表一行里自相矛盾的字段（校验报告 P1-3 / P1-4）：票价倒挂、地址和简介里的地址不一致。返回 [{field, issue, detail}]，结果缓存在行上。"""
    if "_conflicts" in row:
        return row["_conflicts"]
    out = []
    pref = _amt(row, "ticket_preferential_amt")
    if pref:
        for c in ("ticket_adult_weekday_amt", "ticket_adult_peak_amt", "ticket_adult_low_amt"):
            a = _amt(row, c)
            if a is not None and 0 < a < pref:
                out.append(dict(field=c, issue="票价倒挂", detail=f"{LABELS[c]} {_num(a)} 元 低于 优惠票 {_num(pref)} 元"))
    peak, low = _amt(row, "ticket_adult_peak_amt"), _amt(row, "ticket_adult_low_amt")
    if peak and low and low > peak:
        out.append(dict(field="ticket_adult_low_amt", issue="淡季高于旺季", detail=f"淡季 {_num(low)} 元 高于 旺季 {_num(peak)} 元"))
    addr, desc = str(row.get("scenic_address") or ""), str(row.get("scenic_desc") or "")
    a, d = ROAD_RE.search(addr), ROAD_RE.search(desc)
    road = lambda m: re.sub(r".*(?:省|市|区|县|镇|乡|街道|地区|嘴|开发区|新区)", "", m.group(1))  # noqa: E731  只比路名本身
    ra, rd = (road(a), road(d)) if a and d else ("", "")
    if a and d and a.group(2) == d.group(2) and ra and rd and not (ra.endswith(rd) or rd.endswith(ra)):  # 门牌号相同、路名不同
        out.append(dict(field="scenic_address", issue="地址与简介不一致", detail=f"地址「{a.group(0)}」，简介「{d.group(0)}」"))
    row["_conflicts"] = out
    return out


def topic_facts(row, topic):
    """某个景区某个主题的资料 {字段: 文字}；必需字段全空 → None（这个景区不生成这个主题）。自相矛盾的字段不用。"""
    t = TOPICS[topic]
    tks = row.get("_tickets") if topic in TICKET_TOPICS else None
    has_ctrip = any(row.get(c) for c in t["fields"] if c.startswith("ctrip_"))  # 携程资料（介绍 / 开放时间 / 设施…）也算有资料
    if t["need"] and all(_blank(row.get(c)) for c in t["need"]) and not tks and not has_ctrip:  # need 为空 = 景区表本来就没有这类资料，靠 note 生成「引导型」对话
        return None
    if t.get("require") and fmt_value(t["require"][0], row.get(t["require"][0])) != t["require"][1]:
        return None
    free = fmt_value("is_free_flag", row.get("is_free_flag")) == "是"
    bad = {x["field"] for x in row_conflicts(row)}
    out = {}
    for c in t["fields"]:
        if (free and c in PRICE_FIELDS) or c in bad:  # 免费景区不给门票价；有矛盾的字段不给
            continue
        if c.endswith("_amt") and _amt(row, c) == 0:  # 金额 0 = 没填（收费景区成人票 0 元），不当价格
            continue
        v = fmt_value(c, row.get(c))
        if v is not None:
            out[c] = v
    if tks:
        out["ticket_products"] = ticket_text(tks)
    note = rich_meta(row, topic).get("note", t.get("note"))
    if not out and not note:
        return None
    if note:
        out[note[0]] = note[1]
    return out


# 资料里本来「未收录」的主题（带 note），携程补上了对应资料后不再是引导型：去掉「未收录」说明，按资料具体答；资料没写到的仍不能编。
RICH_RULE = ("资料里的「{label}」是这个景区真实的{what}信息：游客问到的就照它具体答（名称、位置、参考价格、开放时间、备注），不要说「资料里没有」「以现场为准」；"
             "它没写到的设施或细节不能编——资料里有电话就报号码，没有就说到游客中心问工作人员。")
RICH = {
    "service": ("ctrip_fac_service", dict(note=None, rule=RICH_RULE.format(label="服务设施", what="卫生间、寄存、母婴室、餐饮等服务设施"))),
    "inpark_transport": ("ctrip_fac_transport", dict(note=None, rule=RICH_RULE.format(label="园内交通", what="园内交通（观光车 / 索道 / 游船…）"))),
    "inpark_guide": ("ctrip_fac_guide", dict(
        note=("园内导览资料", "资料里除了「讲解 / 导览」写到的，没有收录各景点的具体位置、出入口和园内路线"),
        rule=RICH_RULE.format(label="讲解 / 导览", what="讲解、导览图") + "各景点具体位置、几号门、步行时间资料里没有，不能编。")),
    "policy": ("ctrip_preferential_policy", dict(
        note=("政策说明", "资料里除了「优待政策」，没有收录具体的退改、实名、门票包含范围和入园携带规则，以购票页面（订单详情）里的说明为准"),
        rule=("优惠人群、凭什么证件、免费还是半价，照「优待政策」具体答；退改、实名、门票包含范围、入园携带规则资料里没有：客服不能自己说能不能退、退多少、"
              "要不要实名、能不能带宠物，只能说以购票页面（订单详情）里的说明为准，或帮游客提交申请 / 转人工核实。"))),
}


def rich_meta(row, topic):
    """这个景区这个主题有携程补上的资料 → 覆盖 note / rule 的 dict；没有返回 {}。"""
    x = RICH.get(topic)
    return x[1] if x and row.get(x[0]) else {}


# 主题的核心资料：门票价格要有票价（免费景区除外），开放时间要有具体时间或特殊规则。没有核心资料的照样生成，用同景区的真实问答补充（见 thin）
CORE = {"ticket": ("ticket_products", "ticket_adult_weekday_amt", "ticket_adult_peak_amt", "ticket_adult_low_amt", "ticket_preferential_amt", "ticket_combo_amt"),
        "hours": ("open_time_peak", "close_time_peak", "open_time_low", "close_time_low", "last_entry_time", "special_open_rule_desc", "ctrip_open_time")}


def thin(topic, facts):
    """资料单薄：只有「是否免费：否」「开放状态：正常开放」这类答不到点上的资料。"""
    core = CORE.get(topic)
    return bool(core) and not any(c in facts for c in core) and not (topic == "ticket" and facts.get("is_free_flag") == "是")


MIX_TOPICS = [k for k, t in TOPICS.items() if not t.get("note")]  # 综合咨询只组合事实类主题（政策 / 办理类单独生成）


NO_DATA_TOPICS = ("policy", "transact", "inpark_transport", "facility_item", "facility_status", "inpark_guide", "service")
NO_DATA_RATE = 0.3  # 资料里没有答案的主题（客服只能引导）：选「全部主题」时只在 3 成景区生成，免得大量对话都答不上来；单独勾选这些主题时不打折


def _thin_pick(row, topic, rate=NO_DATA_RATE):
    """按景区 + 主题定一个 0~1 的数（同一景区每次一样），小于 rate 才生成。"""
    return int(hashlib.sha1(f"{row['_id']}|{topic}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF < rate


def available(row, topics, ctx=None):
    """这个景区能生成哪些主题（综合咨询要有至少 2 个主题有资料；景点讲解每条讲解资料一个，记作 culture@<单元ID>）。
    选了全部主题时，资料里没有答案的主题（NO_DATA_TOPICS）只在约 3 成景区生成。"""
    thin = set(TOPICS) <= set(topics)
    have = [t for t in topics if t in TOPICS and topic_facts(row, t)
            and not (thin and t in NO_DATA_TOPICS and not rich_meta(row, t) and not _thin_pick(row, t))]  # 携程补上了资料的不打折
    n_mix = len([t for t in MIX_TOPICS if topic_facts(row, t)])
    if "mixed" in topics and n_mix >= 2:
        have.append("mixed")
    if "mixed_over" in topics and n_mix >= 4:  # 多意图超限：一条消息连问 4 件事
        have.append("mixed_over")
    if "culture" in topics and ctx:
        have += [f"culture@{u['unit_id']}" for u in ctx["units"].get(row["_id"], [])]
    return have


def load_context(args, rows, log=print):
    """真实问法（包里客服对话 + RiSAWOZ / CrossWOZ 景点轮次）和讲解资料（景区讲解包 + RedAttractionQA）。"""
    own = load_tickets(args.data_dir, log)
    mine = {t["scenic_id"] for t in own if t["scenic_id"]}  # 自己补充了票种的景区以补充的为准，不再加携程的票价
    names = {cs_synth._core(t["scenic_name"]) for t in own if not t["scenic_id"]}
    mine |= {r["_id"] for r in rows if names and cs_synth._core(r.get("_name") or "") in names}
    ctrip = scenic_ctrip.attach(rows, args.data_dir, log, use_db=getattr(args, "ticket_db", True), skip_tickets=mine)  # 携程介绍 / 开放时间 / 优待政策 / 电话 / 设施
    attach_tickets(rows, own + ctrip, log)
    pool = ref_pool(args.data_dir, log)
    qa = map_qa(pool, rows)
    if qa:
        log(f"客服对话包的真实问答能对到本次景区的：{len(qa)} 个景区、{sum(len(v) for v in qa.values())} 通")
    if getattr(args, "scenic_qa", True):  # 景区用户问答表：按景区ID 直接对上，和包里同一问答（同 askId）不重复
        extra = scenic_qa.load(log, use_db=getattr(args, "ticket_db", True), ids=[r["_id"] for r in rows], cap=QA_CAP)
        n0 = sum(len(v) for v in qa.values())
        for sid, ts in extra.items():
            have = {s["id"] for s in qa.get(sid, [])}
            qa.setdefault(sid, []).extend(t for t in ts if scenic_qa.for_supplement(t) and t["id"] not in have)
        qa = {k: v for k, v in qa.items() if v}
        log(f"景区用户问答当补充资料：再加 {sum(len(v) for v in qa.values()) - n0} 条")
    if qa:
        log(f"真实问答能对到本次景区的：{len(qa)} 个景区、{sum(len(v) for v in qa.values())} 通（资料单薄时当补充资料）")
    cs_sources.build_cache(args.data_dir, REF_CACHE, log)
    woz = {}
    for r in cs_sources.load_woz_refs(REF_CACHE):
        r.update(attraction_name="", intent=r["dataset"], city="")
        for t in r["topics"] or ["plan"]:
            woz.setdefault(t, []).append(r)
    red = cs_sources.load_redqa(REF_CACHE)
    units = {}
    if "culture" in _topics(args):
        units = cs_sources.load_guide(args.data_dir, log)
        n_guide = sum(len(v) for v in units.values())
        for sid, us in cs_sources.map_redqa(red, rows, cs_synth._core).items():
            units.setdefault(sid, []).extend(us)
        n_red = sum(len(v) for v in units.values()) - n_guide
        if n_red:
            log(f"RedAttractionQA：能唯一对到景区的资料整理成 {n_red} 个讲解单元")
    by_id = {u["unit_id"]: u for us in units.values() for u in us}
    return dict(pool=pool, qa=qa, woz=woz, red_q=[x["q"] for x in red if x["q"] and not re.match(r"^(该|此|这|其)", x["q"])], units=units, by_id=by_id,
                stats=dict(woz={k: len(v) for k, v in woz.items()}, red=len(red), guide_units=sum(1 for u in by_id.values() if u["kind"] == "guide"),
                           red_units=sum(1 for u in by_id.values() if u["kind"] == "redqa"), culture_scenics=len(units)))


def load_scenics(args, log=print):
    """从 MySQL 客户景区表读景区（整行）。scenic：ID 或名称，逗号分隔；scenic_city：城市；grade：等级；only_approved：只要已审核的。"""
    from workbench.core import db
    from workbench.repositories import schema
    where, params = [], []
    only = [x.strip() for x in (getattr(args, "scenic", "") or "").split(",") if x.strip()]
    if only:
        where.append(f"({schema.C['id']} IN ({','.join(['%s'] * len(only))}) OR {schema.C['name']} IN ({','.join(['%s'] * len(only))}))")
        params += only + only
    cities = [x.strip() for x in (getattr(args, "scenic_city", "") or "").split(",") if x.strip()]
    if cities:
        where.append(f"{schema.C['city']} IN ({','.join(['%s'] * len(cities))})")
        params += cities
    grades = [x.strip() for x in (getattr(args, "grade", "") or "").split(",") if x.strip()]
    if grades:
        where.append(f"{schema.C['grade']} IN ({','.join(['%s'] * len(grades))})")
        params += grades
    if getattr(args, "only_approved", False):
        where.append(f"COALESCE({schema.APPROVAL}, 0) = 1")
    with db.cursor() as cur:
        cur.execute(f"SELECT * FROM {schema.SCENIC_TABLE}" + (" WHERE " + " AND ".join(where) if where else "") + f" ORDER BY {schema.C['id']}", params)
        rows = cur.fetchall()
    for r in rows:
        r["_id"], r["_name"], r["_city"] = str(r.get(schema.C["id"].strip("`"))), r.get(schema.C["name"].strip("`")), r.get(schema.C["city"].strip("`"))
    log(f"景区表 {schema.SCENIC_TABLE.strip('`')}：按条件取到 {len(rows)} 个景区")
    return rows


# ---------------------------------------------------------------- 参考对话（真实问法）
def ref_pool(data_dir, log=print, src=None):
    """包里的真实客服对话（只用 真实 + train），按意图分组；问机票 / 火车票之类的不要。"""
    src = src if src is not None else cs_synth.load_source(data_dir, log)
    pool = {}
    for s in src:
        if s["data_type"] != "真实" or s["split"] != "train" or not s["turns"] or cs_synth.off_topic(s, None):
            continue
        s["dataset"] = "客服对话包"
        pool.setdefault(s["intent"] or "其他", []).append(s)
    log("参考对话（真实 · train）按意图：" + "、".join(f"{k} {len(v)}" for k, v in sorted(pool.items(), key=lambda x: -len(x[1]))))
    return pool


QA_CAP = 20  # 景区用户问答：每个景区每种意图最多留几条（新的优先），当补充资料够用


def map_qa(pool, rows):
    """真实问答（pool 里的）→ 我们的景区：景点名的核心词和景区名 / 别名一致，同名多个时再按城市挑，唯一的才要。{景区ID: [问答…]}"""
    names = {}
    for r in rows:
        for n in [r.get("_name") or ""] + re.split(r"[,，、;；/]", str(r.get("scenic_alias") or "")):
            c = cs_synth._core(n.strip())
            if len(c) >= 3:
                names.setdefault(c, {})[r["_id"]] = r
    out = {}
    for s in (x for v in pool.values() for x in v):
        if s.get("dataset") != "客服对话包":
            continue
        cand = list(names.get(cs_synth._core(s["attraction_name"] or ""), {}).values())
        if len(cand) > 1:
            cand = [r for r in cand if cs_sources._place(r.get("city_name") or r.get("_city")) and cs_sources._place(r.get("city_name") or r.get("_city")) in (s["city"] or "")]
        if len(cand) == 1:
            out.setdefault(cand[0]["_id"], []).append(s)
    return out


def useful_qa(s):
    """有意义的问答才当补充资料：回答 4~150 字（太长的多是贴来的景区介绍，没答到点上），不是「不知道 / 不清楚」这类空话。"""
    ans = " ".join(t["text"] or "" for t in s["turns"] if t["role"] != "游客").strip()
    return 4 <= len(ans) <= 150 and not re.search(r"不知道|不清楚|没去过|不太了解|不记得|自己查", ans)


def pick_supp(ctx, row, intents, rnd, n=3):
    """本景区同类意图的真实问答（补充资料），最多 n 通。"""
    qa = [s for s in (ctx.get("qa") or {}).get(row["_id"], []) if s["intent"] in intents and useful_qa(s)]
    return rnd.sample(qa, min(n, len(qa))) if qa else []


def pick_refs(pool, intents, rnd, n=2, woz=None, topics=()):
    """参考对话：有 RiSAWOZ / CrossWOZ 时 1 通包里的真实客服对话 + 1 通对应主题的景点对话，没有就 2 通包里的。"""
    cands = [s for i in intents for s in pool.get(i, [])] or [s for v in pool.values() for s in v]
    wc = [r for t in topics for r in (woz or {}).get(t, [])]
    if wc and cands and n >= 2:
        return rnd.sample(cands, 1) + rnd.sample(wc, 1)
    return rnd.sample(cands, min(n, len(cands))) if cands else []


def _ref_text(s, max_turns=6, max_len=120):
    lines = []
    for t in s["turns"][:max_turns]:
        who = "游客" if t["role"] == "游客" else "客服"
        txt = re.sub(r"\s+", " ", t["text"] or "")
        lines.append(f"{who}：{txt[:max_len]}{'…' if len(txt) > max_len else ''}")
    return "\n".join(lines)


# ---------------------------------------------------------------- 提示词 / 质检
def plan_job(row, topic, variant, ctx, seed):
    """确定这一条用哪些资料、哪个人设 / 渠道 / 情境、参考哪几通真实对话（同一 key 每次都一样，可复现）。"""
    rnd = _seeded(seed, "expand", row["_id"], topic, variant)
    pool, woz = ctx["pool"], ctx.get("woz")
    if topic.startswith("culture@"):
        u = ctx["by_id"][topic.split("@", 1)[1]]
        facts, seen = {}, {}
        for f in u["facts"]:
            k = f["attr"] or "资料"
            seen[k] = seen.get(k, 0) + 1
            facts[k if seen[k] == 1 else f"{k}（{seen[k]}）"] = f["value"]
        meta = dict(CULTURE, name=f"景点讲解（{u['spot']}）")
        qs = rnd.sample(ctx["red_q"], min(3, len(ctx["red_q"]))) if ctx.get("red_q") else []
        out = dict(rnd=rnd, topic=topic, parts=["culture"], meta=meta, facts=facts, unit=u, persona=rnd.choice(PERSONAS), channel=rnd.choice(CHANNELS),
                   situation=rnd.choice(CULTURE["situations"]), refs=pick_refs(pool, CULTURE["refs"], rnd, 2), red_q=qs)
        snap = max(filter(None, [_snap(row), cs_synth._parse_day(u.get("version"))]), default=None)
        out["session"] = cs_synth.plan_session(_seeded(seed, "plan", row["_id"], topic, variant), False, snap, max_n=cs_synth.facts_cap(len(facts)))
        return out  # 讲解类不用 RiSAWOZ / CrossWOZ（那些是推荐 / 查询类对话）
    if topic in ("mixed", "mixed_over"):
        have = [t for t in MIX_TOPICS if topic_facts(row, t)]
        if topic == "mixed":
            parts = rnd.sample(have, min(len(have), rnd.choice([2, 2, 3])))
            meta = dict(MIXED, name="综合咨询（" + "、".join(TOPICS[p]["name"] for p in parts) + "）")
        else:
            parts = rnd.sample(have, 4)
            meta = dict(MIXED_OVER, name="综合咨询·超限（" + "、".join(TOPICS[p]["name"] for p in parts) + "）")
        facts = {}
        for p in parts:
            facts.update(topic_facts(row, p))
        refs_intents = [i for p in parts for i in TOPICS[p]["refs"]]
    else:
        parts, meta = [topic], dict(TOPICS[topic], **rich_meta(row, topic))
        facts = topic_facts(row, topic)
        refs_intents = meta["refs"]
    sits = [x for x in meta["situations"] if not isinstance(x, dict) or not x.get("when") or x["when"](row)]
    ws = [x.get("w", 1) if isinstance(x, dict) else 1 for x in sits]
    sit = rnd.choice(sits) if all(w == 1 for w in ws) else rnd.choices(sits, weights=ws)[0]  # 都等权时照旧，已有主题抽到的情境不变
    if isinstance(sit, dict):  # 情境带意图分类（一级 / 二级），政策 / 办理类还带具体的原始意图
        meta = dict(meta, intent=sit.get("intent") or meta["intent"])
        sit = sit["text"]
    order = bool(meta.get("order")) or rnd.random() < meta.get("order_rate", 0)
    tickets = [n for c, n in (("ticket_adult_weekday_amt", "成人票"), ("ticket_adult_peak_amt", "成人票"), ("ticket_preferential_amt", "优惠票"),
                              ("ticket_combo_amt", "联票 / 套票")) if c in facts] or ["门票"]
    tickets = [t for i, t in enumerate(tickets) if t not in tickets[:i]]
    session = cs_synth.plan_session(_seeded(seed, "plan", row["_id"], topic, variant), order, _snap(row), tickets, max_n=cs_synth.facts_cap(len(facts)))
    out = dict(rnd=rnd, topic=topic, parts=parts, meta=meta, facts=facts, persona=rnd.choice(PERSONAS), channel=rnd.choice(CHANNELS),
               situation=sit, refs=pick_refs(pool, refs_intents, rnd, 2, woz, parts), session=session)
    out["supp"] = pick_supp(ctx, row, refs_intents, _seeded(seed, "supp", row["_id"], topic, variant))  # 单独的随机数：不影响上面已定的情境 / 人设
    out["thin"] = any(thin(p, topic_facts(row, p) or {}) for p in parts) and not out["supp"]
    return out


def _snap(row):
    """景区资料的快照日（update_time）：会话不能早于它（校验报告 P2-4）。"""
    days = [cs_synth._parse_day(row.get("update_time"))] + [cs_synth._parse_day(t["updated"]) for t in row.get("_tickets") or []]
    if row.get("_ctrip") and any(row.get(c) for c in scenic_ctrip.FIELDS):  # 用了携程资料：会话不早于采集日
        days.append(cs_synth._parse_day(str(row["_ctrip"].get("ctrip_fetch_time") or "")[:10]))
    return max(filter(None, days), default=None)


def build_prompt(row, plan):
    name = row["_name"]
    place = []
    for x in [row.get("province_name"), row.get("city_name"), row.get("district_name")]:
        if not _blank(x) and str(x) not in place:  # 直辖市省 = 市，不重复
            place.append(str(x))
    place = "".join(place)
    facts = "\n".join(f"- {LABELS.get(k, k)}：{v}" for k, v in plan["facts"].items())
    refs = "\n\n".join(f"参考 {i}（{s.get('dataset') or ''} · {s['intent'] or '其他'}）：\n{_ref_text(s)}" for i, s in enumerate(plan["refs"], 1)) or "（无）"
    u = plan.get("unit")
    if u:
        head = f"本次主题：讲解「{u['spot']}」" + (f"（{u['relation']}）" if u.get("relation") else "") + (f"——{u['title'] or u['topic']}" if (u.get("title") or u.get("topic")) else "")
        facts_hd = "【讲解资料】（整理自官网、博物馆、政府等公开资料，客服回答只能用这里的信息）"
        extra = (f"\n范围说明：{u['scope']}" if u.get("scope") else "") + (
            "\n\n【游客可能这样问】（其他景点的真实提问，只学问法）\n" + "\n".join(f"- {q}" for q in plan.get("red_q") or []) if plan.get("red_q") else "")
        rule8 = ("\n8. 这是讲解类咨询：客服用自己的话把资料讲清楚、讲生动，可以分几条说；不要说「据某某文章 / 官网 / 报道」这类出处话术；"
                 "资料里的口径（「约」「五百多」「相传」）原样保留，不要改成确数，不要补充资料外的年代、尺寸、人物。")
    else:
        head, facts_hd, extra, rule8 = f"本次主题：{plan['meta']['name']}（游客意图：{plan['meta']['intent']}）", "【景区资料】（来自景区基础数据表，客服回答只能用这里的信息）", "", ""
    supp = plan.get("supp") or []
    supp_txt = ("\n\n【补充资料】（本景区的真实游客问答，回答来自其他游客 / 平台，口吻不是客服。可以用里面的具体信息补充上面景区资料没有的部分，"
                "改成客服口吻；和景区资料冲突时以景区资料为准；问答里提到的其他景区信息不用；回答时间较早的，价格、时间、开放情况可能已变，不要当成现在的说）\n"
                + "\n\n".join(f"问答 {i}（{s['intent'] or '其他'}{'，' + s['date'][:7] if s.get('date') else ''}）：\n{_ref_text(s, 4, 200)}"
                                for i, s in enumerate(supp, 1))) if supp else ""
    rule9 = ""
    if plan["meta"].get("rule"):  # 资料里「未收录」的主题、投诉、无业务意图、多意图超限各有一条专门的要求
        rule9 = "\n9. " + plan["meta"]["rule"] + ("办理类要先核对订单号、票种、张数、日期，再说明下一步。" if plan["meta"].get("order") else "")
    return f"""你在做「景区在线客服对话」训练数据。请为「{name}」（{place}）生成一通在线客服会话。

渠道：{plan['channel']}
{head}
游客人设：{plan['persona']}
游客情境：{plan['situation']}

{facts_hd}
{facts}{extra}{supp_txt}

【参考对话】（其他景区的真实客服对话，只学游客怎么问、怎么追问，客服怎么接话；里面的景区名、价格、时间、政策一律不能用）
{refs}

要求：
1. 客服说的每个事实（价格、时间、电话、地址、政策、设施、景点名、年代、尺寸…）都必须来自上面的资料，数字原样使用，不要编；资料里有的要明确、具体地答，不要说「没有详细信息」「以公告为准」「需要进一步确认」。
   每条回复先正面回答游客这一句问的（问「适合老人吗」先说适不适合、为什么；问「玩多久」先给时长），再从资料里挑 1～3 个和问题相关的细节，结合游客人设给具体建议；
   不要把资料整段照抄、不要把所有景点 / 标签罗列一遍，不要答非所问（问某个景点开没开，不要只回整个景区几点开门）。像真人客服一样说话，不要像在念资料。
   资料里有「票种与价格」时，问价就直接报对应票种的价格，不要让游客打电话；有多种票时按游客的人数、年龄、需求推荐最合适的（团体票看起订人数、亲子 / 家庭票看人员构成），
   说清为什么推荐；要算总价就按资料单价算清楚（如「成人票 120 元 × 2 + 儿童票 60 元 = 300 元」）。「线上购票起售价」是最低一档的价格，只能说「XX 元起」，不能当成人票价算总价。
   资料答不全的，可以给通用的出行建议（如带老人多安排休息、穿舒适的鞋、提前在官方渠道购票），让回答有用；但具体的价格、时间、电话、位置、规定只能来自资料。
2. 游客的问题围绕本次主题，只问资料答得了的：可以拆开问、换说法、追问资料里的细节、复述确认；不要为了凑条数加资料答不了的问题，条数不够就用寒暄、催促、确认、致谢、客服问「还有其他问题吗」补。不要问别的景区。
   推诿话术（「以景区官方公告为准」「帮您转人工」「暂时提供不了」「需要进一步确认」「到现场咨询」）：{cs_synth.deflect_rule(plan["session"], guided(plan))}
3. 游客口语化、贴合人设和情境，可以拆成多条消息、追问、催促（如「在吗」）、发表情；不要照抄参考对话的原句。
4. 客服用官方客服口吻（「您好」「亲」等），可以分几条说；游客第一条之后可以先由机器人（robot）接待，再由人工（human）回复，也可以全程机器人。
5. 资料里有票价时可以用一条 msg_type 为 card 的卡片消息，如「[门票卡片] 成人票 ¥60」，内容必须是资料里的。
6. 景区名写「{name}」；不要提「携程」「网友」「资料」「数据表」。
7. gap_sec 是这条消息距离上一条的秒数（游客 3～60 秒，客服 5～90 秒，第一条为 0）。{rule8}{rule9}

{cs_synth.plan_rules(plan["session"])}

只输出一个 JSON 对象，不要其他文字；字符串里需要引号时用「」，不要用英文双引号：
{cs_synth.SESSION_JSON}"""


NUM_UNIT_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:年|米|平方米|平方公里|亩|公里|千米|件|座|尊|层|窟|间|万|余|多)")
PHONE_RE = re.compile(r"\d{3,4}-?\d{7,8}|1\d{10}|400-?\d{3}-?\d{4}")


def _computed(m, prices, k_max=60):
    """金额是资料单价算出来的（推荐票型时算总价）：单价 × 张数，或两种票各若干张相加。"""
    try:
        v = float(m)
    except ValueError:
        return False
    for i, p in enumerate(prices):
        if p and v % p == 0 and v / p <= k_max:
            return True
        for q in prices[i + 1:]:
            if any(abs(v - p * a - q * b) < 0.01 for a in range(1, 21) for b in range(1, 21)):
                return True
    return False


def quality_flags(row, plan, rec):
    """客服说的金额 / 时间 / 电话，景区资料里没有 → 可能是编的；提到参考对话里的景区名 → 串了别的景区。"""
    facts_text = (" ".join(str(v) for v in plan["facts"].values()) + " " + " ".join(str(row.get(c) or "") for c in plan["facts"])
                  + " " + " ".join(t["text"] or "" for s in plan.get("supp") or [] for t in s["turns"] if t["role"] != "游客"))
    norm = lambda s: re.sub(r"\s|¥|￥|元", "", s)  # noqa: E731
    nums = set(re.findall(r"\d+(?:\.\d+)?", facts_text))
    prices = sorted({float(m) for m in re.findall(r"(\d+(?:\.\d+)?)\s*元", facts_text)})[:12]
    times = {m.replace("：", ":") for m in TIME_RE.findall(facts_text)}
    flags = []
    own = (row["_name"] or "") + " " + " ".join(str(v) for v in plan["facts"].values())
    others = {(s["attraction_name"], cs_synth._short(s.get("city"))) for s in plan["refs"]
              if s["attraction_name"] and s["attraction_name"] not in own}
    others |= {(n, "") for s in plan["refs"] for n in s.get("names") or [] if n and n not in own}
    oid = (plan.get("session") or {}).get("order") and plan["session"]["order"]["order_id"]
    for t in rec["turns"]:
        if oid:
            t = dict(t, text=t["text"].replace(oid, ""))  # 订单号不参与金额 / 电话检查
        for o, city in others:  # 游客、客服都不该提别的景区
            for core in {cs_synth._core(o), cs_synth._core(o, (city,))}:  # 「上海欢乐谷」也查「欢乐谷」
                if len(core) >= 3 and core in t["text"] and core not in own:
                    flags.append(f"提到了参考对话里的「{o}」")
        if t["role"] != "agent":
            continue
        for m in MONEY_RE.findall(t["text"]):
            if norm(m) not in nums and not _computed(norm(m), prices):
                flags.append(f"金额「{m.strip()}」资料里没有")
        for m in TIME_RE.findall(t["text"]):
            mm = m.replace("：", ":")
            if mm not in times and mm.lstrip("0") not in times:
                flags.append(f"时间「{m}」资料里没有")
        for m in PHONE_RE.findall(t["text"]):
            if m.replace("-", "") not in facts_text.replace("-", ""):
                flags.append(f"电话「{m}」资料里没有")
        if plan.get("unit"):  # 讲解类：年代、尺寸、数量这些数字也要在资料里
            for m in NUM_UNIT_RE.findall(t["text"]):
                num = re.match(r"\d+(?:\.\d+)?", m).group(0)
                if num not in nums:
                    flags.append(f"数字「{m}」资料里没有")
    return sorted(set(flags))


def guided(plan):
    """这个主题资料里本来就没有（政策、园内交通 / 设施 / 导览、投诉…，meta 带 note）：按规定引导算正常答复。"""
    parts = plan.get("parts") or []
    return (bool(plan["meta"].get("note")) or (len(parts) > 1 and any(bool((TOPICS.get(p) or {}).get("note")) for p in parts))
            or bool(plan.get("thin")))  # 资料单薄又没有真实问答可补：答不到点上的部分按引导处理


def deflect_flag(plan, rec):
    return cs_synth.deflect_flag(rec, plan["session"], guided(plan))


_LIST_SPLIT = re.compile(r"[、,，;；/]+")


def _list_items(v):
    """资料里可「罗列」的清单项：去重；纯数字 / 符号的（电话、编号拆出来的）不算；在资料里反复出现的（「免大门票」「索道半价」这类各项共用的结果）不算一项。"""
    raw = [x.strip(" ：:()（）") for x in _LIST_SPLIT.split(v)]
    raw = [x for x in raw if len(x) >= 2 and not re.fullmatch(r"[\d\s.\-+~—()（）]+", x)]
    return [x for x in dict.fromkeys(raw) if raw.count(x) == 1]


def dump_flag(plan, rec):
    """客服照抄资料：一条回复里原样搬了资料的一大段（≥ 36 字连续相同），或把资料里的清单罗列了 6 项以上（不同的项）。
    讲解类（资料就是要讲的内容）不查；电话类字段不查（报电话本来就要照资料说）。"""
    if plan.get("unit"):
        return None
    vals = [str(v) for k, v in plan["facts"].items() if isinstance(v, str) and k != "ticket_products" and not TEL_RE.search(k)]  # 报票价本来就要照资料说
    hits = []
    for t in rec["turns"]:
        if t["role"] != "agent":
            continue
        txt = t["text"]
        for v in vals:
            items = _list_items(v)
            got = sum(x in txt for x in items)
            if len(v) >= 36 and any(v[i:i + 36] in txt for i in range(0, len(v) - 35, 6)):
                hits.append(f"第 {t['turn']} 条照抄了资料「{v[:16]}…」")
            elif got >= 6:
                hits.append(f"第 {t['turn']} 条把资料「{v[:12]}…」罗列了 {got} 项")
    return ("客服照抄资料：" + "；".join(dict.fromkeys(hits))) if hits else None


def bad_flags(plan, rec):
    """推诿超标 / 照抄资料：先交回模型重写一次，还不合格的不入库、不进标注。"""
    return [f for f in (deflect_flag(plan, rec), dump_flag(plan, rec)) if f]


def assemble(row, plan, variant, js, cfg, table):
    meta, sp = plan["meta"], plan["session"]
    rec = cs_synth.build_session(js, plan["rnd"], f"expand|{row['_id']}|{plan['topic']}|{variant}", bool(sp["order"]), row["_id"], row["_name"],
                                 id_digits=10, plan=sp)
    flags = cs_synth.session_checks(sp, rec, js.get("coref")) + quality_flags(row, plan, rec)
    flags += bad_flags(plan, rec)
    rec["source"] = dict(generate_method="llm_expand", scenic_table=table, scenic_id=row["_id"], scenic_name=row["_name"], scenic_city=row["_city"],
                         scenic_update_time=str(row.get("update_time") or "") or None, topic=plan["topic"], topic_name=meta["name"],
                         intent_type=meta["intent"], scene_type=meta["scene"], fact_fields=list(plan["facts"]),
                         facts={LABELS.get(k, k): v for k, v in plan["facts"].items()},
                         style_refs=[dict(dialogue_id=s["id"], dataset=s.get("dataset"), attraction_name=s["attraction_name"] or None,
                                          intent_type=s["intent"]) for s in plan["refs"]],
                         situation=plan["situation"], intent_class=classify_plan(plan["topic"], plan["situation"], meta["name"], plan["parts"]),
                         variant=variant, model=cfg.get("ai_model"), prompt_version=PROMPT_VERSION,
                         generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"), is_resolved=sp["resolved"],
                         needs_review=bool(flags), check_flags=sorted(set(flags)), session_plan=cs_synth.plan_meta(sp, js.get("coref")),
                         fact_conflicts_excluded=row_conflicts(row) or None,
                         supplement_refs=[dict(dialogue_id=x["id"], intent_type=x["intent"], dataset=x.get("dataset") or "客服对话包") for x in plan.get("supp") or []] or None,
                         thin_facts=bool(plan.get("thin")) or None,
                         ticket_products=[t["name"] for t in row.get("_tickets") or []] if "ticket_products" in plan["facts"] else None)
    u = plan.get("unit")
    if u:  # 讲解类：用的是哪条讲解资料、哪几条事实、出处网址
        rec["source"].update(topic="culture", fact_fields=[f["seq"] for f in u["facts"]],
                             knowledge=dict(kind={"guide": "景区讲解包", "redqa": "RedAttractionQA"}[u["kind"]], unit_id=u["unit_id"], batch=u.get("batch"),
                                            spot=u["spot"], relation=u.get("relation"), title=u.get("title"), guide_topic=u.get("topic"),
                                            sources=u["sources"]),
                             example_questions=plan.get("red_q") or [])
    return rec


def classify_plan(topic, situation, topic_name=None, parts=None):
    """主题 + 情境 → 意图分类（一级 / 二级，多意图逐个列出）。生成时写进 source.intent_class；之前生成的数据也按这个补出来。"""
    topic = (topic or "").split("@")[0]
    if topic == "culture":
        return cs_intents.make([("游玩咨询", "景点讲解")])
    if topic in ("mixed", "mixed_over"):
        if parts is None:  # 老数据：从「综合咨询（门票价格、开放时间）」里认出各个主题
            names = re.sub(r"^[^（]*（|）$", "", topic_name or "").split("、")
            parts = [k for n in names for k, t in TOPICS.items() if t["name"] == n]
        return cs_intents.make([TOPICS[p]["cat"] for p in parts if p in TOPICS])  # 4 个及以上 → 多意图超限，items 只留前 3 个
    t = TOPICS.get(topic)
    if not t:
        return cs_intents.make([])
    hit = next((x for x in t["situations"] if isinstance(x, dict) and x["text"] == situation), None)
    return cs_intents.make([(hit["l1"], hit["l2"]) if hit else t["cat"]])


# ---------------------------------------------------------------- 预估 / 运行
def _topics(args):
    t = [x.strip() for x in (getattr(args, "topics", "") or "").split(",") if x.strip() in ALL_TOPICS]
    return t or ALL_TOPICS


def preview(args, log=print):
    """不调模型：多少景区、每个主题多少景区有资料（景点讲解为讲解资料条数）、按每主题几版一共能生成多少。"""
    rows = load_scenics(args, log)
    topics = _topics(args)
    ctx = load_context(args, rows, log)
    per = {t: 0 for t in topics}
    for r in rows:
        for t in available(r, topics, ctx):
            per[t.split("@")[0]] += 1
    pairs = sum(per.values())
    v = max(1, int(getattr(args, "variants", 1) or 1))
    total = pairs * v
    sample = None
    for r in rows:
        have = [t for t in available(r, topics, ctx) if not t.startswith("culture@")]
        if len(have) >= 3:
            sample = dict(scenic_id=r["_id"], scenic_name=r["_name"], city=r["_city"],
                          topics={TOPICS[t]["name"]: {LABELS.get(k, k): x for k, x in topic_facts(r, t).items()} for t in have if t in TOPICS})
            break
    lim = int(getattr(args, "limit", 0) or 0)
    conflicts = [r for r in rows if row_conflicts(r)]
    names = dict({k: x["name"] for k, x in TOPICS.items()}, mixed=MIXED["name"], mixed_over=MIXED_OVER["name"] + "（一条消息连问 4 件事）",
                 culture="景点讲解（讲解资料条数）")
    return dict(mode="expand", scenics=len(rows), by_topic=[dict(topic=t, name=names[t], scenics=per[t]) for t in topics],
                pairs=pairs, variants=v, total=total, this_run=min(total, lim) if lim else total, sample=sample, sources=ctx["stats"],
                conflict_scenics=len(conflicts), conflict_examples=[dict(scenic_id=r["_id"], scenic_name=r["_name"], **c) for r in conflicts[:20] for c in row_conflicts(r)][:20])


def _done_keys(out):
    """已生成的「景区|主题|版」：本次输出目录 + out/ 下所有 cs_expand_* 批次（跨天续跑不重复）。"""
    keys = set()
    for d in {out, *OUT_ROOT.glob("cs_expand_*")}:
        f = d / "done_keys.txt"
        if f.exists():
            keys.update(f.read_text(encoding="utf-8").split())
    return keys


def write_stats(out, stats):
    try:
        (out / "_stats.json").write_text(json.dumps(stats, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def run(args, cfg, log=print, should_stop=lambda: False, progress=lambda done, total: None, on_item=lambda item: None):
    from workbench.core import db
    from workbench.repositories import schema
    table = schema.SCENIC_TABLE.strip("`")
    rows = load_scenics(args, log)
    topics = _topics(args)
    ctx = load_context(args, rows, log)
    variants = max(1, int(args.variants or 1))
    out = Path(args.out) if args.out else OUT_ROOT / f"cs_expand_{time.strftime('%Y%m%d')}"
    out.mkdir(parents=True, exist_ok=True)
    done = _done_keys(out)
    run_id = watermark.new_run_id()
    if args.mysql:  # 断点以 MySQL 水印表为准（本机进度文件丢了、换了目录 / 电脑也不会重复调用模型）
        done |= watermark.resume_keys("cs_expand", done, log=log)
        log(f"断点续跑：水印表里客服对话（扩展）已完成 {len(done)} 个生成单元，本次任务 {run_id}")
    rnd0 = _seeded(args.seed, "order")
    rows = rows[:]
    rnd0.shuffle(rows)  # 限量时也能分散到各个景区
    avail = []
    for r in rows:  # 每个景区的主题顺序也打乱，避免前面全是同一类
        have = available(r, topics, ctx)
        _seeded(args.seed, "topics", r["_id"]).shuffle(have)
        avail.append((r, have))
    # 先每个（景区, 主题）各出第 1 版，再出第 2 版……：随时停下，覆盖面都是最广的
    # 轮流排：第 1 版里先每个景区各出 1 条，再各出第 2 条……（校验报告 P2-2：前几百条不会挤在两三个景区）
    width = max((len(h) for _, h in avail), default=0)
    plan_keys = [(r, have[k], v) for v in range(1, variants + 1) for k in range(width) for r, have in avail if k < len(have)]
    todo = [(r, t, v) for r, t, v in plan_keys if f"{r['_id']}|{t}|{v}" not in done]
    n_left = len(todo)
    target = int(args.limit or 0)  # 目标条数：不合格的用后面的候选补，补到条数为止
    total = min(target, len(todo)) if target else len(todo)
    log(f"可生成 {len(plan_keys)} 条（{len(rows)} 个景区 × 有资料的主题 × {variants} 版），已生成 {len(plan_keys) - n_left} 条，"
        f"本次目标 {total} 条（不合格的自动补），并发 {args.workers}，输出到 {out}")

    f_dlg, f_map, f_rej = out / "dialogs.jsonl", out / "mapping.csv", out / "rejected.jsonl"
    f_sc, f_src, f_done = out / "scenic_extract.jsonl", out / "source_extract.jsonl", out / "done_keys.txt"
    f_kn = out / "knowledge_extract.jsonl"
    have_kn = {json.loads(x)["unit_id"] for x in f_kn.read_text(encoding="utf-8").splitlines() if x.strip()} if f_kn.exists() else set()
    have_sc = {json.loads(x)["scenic_id"] for x in f_sc.read_text(encoding="utf-8").splitlines() if x.strip()} if f_sc.exists() else set()
    have_src = {json.loads(x)["dialogue_id"] for x in f_src.read_text(encoding="utf-8").splitlines() if x.strip()} if f_src.exists() else set()
    files = getattr(args, "files", True) or not args.mysql  # 只写库模式（工作台默认）：不写 dialogs / mapping / *_extract 文件
    new_map = not f_map.exists()
    fm = f_map.open("a", encoding="utf-8-sig" if new_map else "utf-8", newline="") if files else open(os.devnull, "w")
    mw = csv.writer(fm)
    if new_map and files:
        mw.writerow(["session_id", "scenic_id", "scenic_name", "topic", "variant", "style_ref_ids", "turns", "needs_review", "check_flags", "model", "generated_at",
                     "intent_level1", "intent_level2", "intent_items"])
    conn = None
    if args.mysql:
        cs_synth.mysql_check()
        watermark.ensure()

    def write_mysql(rec, cot_res=None):
        nonlocal conn
        import pymysql
        for attempt in (1, 2):
            try:
                if conn is None:
                    conn = pymysql.connect(**db.DB)
                with conn.cursor() as cur:
                    cs_synth.mysql_write(cur, rec)
                    g = rec["source"]  # 样本写进去之后紧跟着记水印
                    watermark.mark(cur, "cs_expand", g["watermark"]["key"], rec["session_id"], run_id, model=g.get("model"),
                                   needs_review=g.get("needs_review"))
                    cot_gen.save(cot_res, cur=cur, run_id=run_id)
                return None
            except Exception as e:  # noqa: BLE001
                conn = None
                if attempt == 2:
                    return f"{type(e).__name__}: {e}"

    stats = dict(ok=0, review=0, rejected=0, failed=0, cancelled=0, total=total, out=str(out), mode="expand")
    progress(0, total)
    lock = threading.Lock()

    def one(row, topic, v):
        if should_stop():
            return ("cancelled", row, topic, v, None, dict(error="已停止"), None)
        plan = plan_job(row, topic, v, ctx, args.seed)
        prompt = build_prompt(row, plan)
        ex_ = dict(prompt=prompt, persona=plan["persona"], channel=plan["channel"], situation=plan["situation"], started=time.strftime("%H:%M:%S"))
        t0 = time.time()
        try:
            text, elapsed, meta, js = llm.call_json(cfg, prompt)  # JSON 不合法会先修复，修不了重问一次
        except llm.JSONParseError as e:
            ex_.update(response=e.raw, elapsed=round(time.time() - t0, 1), request_id=e.request_id)
            return ("rejected", row, topic, v, plan, dict(error=str(e), raw=(e.raw or "")[:2000]), ex_)
        except llm.AIError as e:
            return ("failed", row, topic, v, plan, dict(error=str(e), http_status=e.http_status, request_id=e.request_id), dict(ex_, elapsed=round(time.time() - t0, 1)))
        ex_.update(response=text, elapsed=elapsed, request_id=meta.get("request_id"))
        try:
            rnd_state = plan["rnd"].getstate()
            rec = assemble(row, plan, v, js, cfg, table)
            bad = bad_flags(plan, rec)
            if bad and not should_stop():  # 推诿超标 / 照抄资料：把问题交回模型重写一次，取问题少的那版
                fix = (f"\n\n【上一版没通过：{'；'.join(bad)}】\n每条回复先正面回答游客这句问的，从资料里挑和问题相关的细节、用自己的话说，不要整段照抄或罗列资料；"
                       f"游客不要问资料答不了的；推诿话术{cs_synth.deflect_rule(plan['session'], guided(plan))}请按要求重写，输出完整 JSON。")
                try:
                    text2, el2, meta2, js2 = llm.call_json(cfg, prompt + fix)
                    st2 = plan["rnd"].getstate()
                    plan["rnd"].setstate(rnd_state)
                    rec2 = assemble(row, plan, v, js2, cfg, table)
                    ex_.update(retry_response=text2, retry_elapsed=el2)
                    score = lambda r: (len(bad_flags(plan, r)), len(cs_synth.deflections(r)))  # noqa: E731
                    if score(rec2) < score(rec):
                        rec, text, meta = rec2, text2, meta2
                    else:
                        plan["rnd"].setstate(st2)
                except (llm.AIError, ValueError) as e:
                    ex_.update(retry_error=f"{type(e).__name__}: {e}")
                bad = bad_flags(plan, rec)
                if bad and getattr(args, "self_fix", True) and not should_stop():  # 重写后还不合格：再让模型自查自修（只改客服那几条），修好了照常入库
                    ex_["self_fix"] = self_fix.run(rec, self_fix.ref_from_facts(rec["source"].get("facts")), lambda r: (
                        self_fix.session_flags(r) + quality_flags(row, plan, r) + bad_flags(plan, r)), cfg)
                    bad = bad_flags(plan, rec)
                if bad:  # 自修后还不合格：不入库、不写思维链（下次跑任务会重新生成）
                    return ("rejected", row, topic, v, plan, dict(error="重写后仍不合格：" + "；".join(bad), raw=text[:2000]), ex_)
            watermark.stamp(rec["source"], "cs_expand", f"{row['_id']}|{topic}|{v}", run_id)
            rec["channel"] = plan["channel"]
            rec = {k: rec[k] for k in ["session_id", "channel", "visitor_id", "scenic_id", "scenic_name", "start_time", "related_order_id", "turns",
                                       "end_type", "satisfaction_score", "session_duration_sec", "source"]}
            rec["source"].update(persona=plan["persona"], elapsed=round(time.time() - t0, 1), request_id=meta.get("request_id"))
            if rec["source"].get("needs_review") and "self_fix" not in ex_ and getattr(args, "self_fix", True) and not should_stop():  # 质检没过：模型自查自修
                ex_["self_fix"] = self_fix.run(rec, self_fix.ref_from_facts(rec["source"].get("facts")), lambda r: (
                    self_fix.session_flags(r) + quality_flags(row, plan, r) + bad_flags(plan, r)), cfg)
            cot_gen.safe_attach("cs", rec, cfg, run_id, getattr(args, "cot", True), log)  # 附带多模态思维链（再调一次模型）
            return ("ok", row, topic, v, plan, rec, ex_)
        except Exception as e:  # noqa: BLE001
            return ("rejected", row, topic, v, plan, dict(error=f"{type(e).__name__}: {e}", raw=text[:2000]), ex_)

    def handle(n, res):
        kind, row, topic, v, plan, rec, ex_ = res
        if kind == "cancelled":
            stats["cancelled"] += 1
            return kind
        cot_res = cot_gen.take(rec)
        key = f"{row['_id']}|{topic}|{v}"
        if kind == "ok" and args.mysql:  # 先写库；只写库模式下写库失败 = 没存下来，算调用失败，下次重跑
            err = write_mysql(rec, cot_res)
            if err:
                log(f"  写 MySQL 失败 {rec['session_id']}：{err}")
                if not files:
                    kind, rec = "failed", dict(error=f"写 MySQL 失败：{err}")
        if kind == "ok" and files:
            if row["_id"] not in have_sc:  # 用到的景区表整行，每个景区写一次
                with f_sc.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(dict(scenic_id=row["_id"], table=table, row={k: (str(x) if x is not None else None) for k, x in row.items()
                                                                                       if not k.startswith("_")}), ensure_ascii=False) + "\n")
                have_sc.add(row["_id"])
            for s in plan["refs"]:  # 参考的真实对话，每通写一次
                if s["id"] not in have_src:
                    with f_src.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(dict(dialogue_id=s["id"], dataset=s.get("dataset"), row=s.get("row"), turns=s["turns"]), ensure_ascii=False) + "\n")
                    have_src.add(s["id"])
            u = plan.get("unit")
            if u and u["unit_id"] not in have_kn:  # 用到的讲解资料（事实 + 出处），每条写一次
                with f_kn.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(dict(u, scenic_id=row["_id"]), ensure_ascii=False) + "\n")
                have_kn.add(u["unit_id"])
            with f_dlg.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            cot_gen.save(cot_res, out_dir=out)
            g = rec["source"]
            mw.writerow([rec["session_id"], rec["scenic_id"], rec["scenic_name"], g["topic_name"], v, ",".join(x["dialogue_id"] for x in g["style_refs"]),
                         len(rec["turns"]), int(g["needs_review"]), "；".join(g["check_flags"]), g["model"], g["generated_at"], *cs_synth._ic_cols(g)])
            fm.flush()
        if kind == "ok":
            g = rec["source"]
            with f_done.open("a", encoding="utf-8") as f:  # 进度（断点续跑用，很小）
                f.write(key + "\n")
            stats["ok"] += 1
            stats["review"] += int(g["needs_review"])
            stats["self_fixed"] = stats.get("self_fixed", 0) + int((g.get("self_fix") or {}).get("status") == "fixed")
            cot_gen.count(stats, cot_res)
            if cot_res and ex_ is not None:
                ex_["cot"] = dict(status=cot_res["status"], problems=cot_res["problems"][:10], elapsed=cot_res.get("elapsed"),
                                     fixed=cot_res.get("fixed") or [], attempts=cot_res.get("attempts"))
        else:
            with f_rej.open("a", encoding="utf-8") as f:
                f.write(json.dumps(dict(key=key, scenic_id=row["_id"], topic=topic, variant=v, kind=kind, **rec), ensure_ascii=False) + "\n")
            stats[kind] += 1
            log(f"  [{n}] {row['_name']} {topic} 第 {v} 版 {'调用失败' if kind == 'failed' else '不合格'}：{rec.get('error')}")
        src_view = dict(mode="expand", scenic_id=row["_id"], scenic_name=row["_name"], city=row["_city"], topic=topic,
                        topic_name=plan["meta"]["name"] if plan else topic, facts={LABELS.get(k, k): x for k, x in (plan["facts"] if plan else {}).items()},
                        refs=[dict(dialogue_id=s["id"], attraction_name=s["attraction_name"] or s.get("dataset"), intent=s["intent"], turns=s["turns"][:8])
                              for s in (plan["refs"] if plan else [])],
                        knowledge=(dict(spot=plan["unit"]["spot"], title=plan["unit"].get("title"), sources=plan["unit"]["sources"])
                                   if plan and plan.get("unit") else None),
                        red_q=(plan.get("red_q") if plan else None),
                        dialogue_id=row["_id"], attraction_name=row["_name"], intent=plan["meta"]["name"] if plan else topic)
        on_item(dict(kind=kind, variant=v, source=src_view, exchange=ex_, record=rec if kind == "ok" else None,
                     error=None if kind == "ok" else rec.get("error"), mysql=bool(args.mysql)))
        return kind

    def handle_one(n, res):
        with lock:
            kind = handle(n, res)
            progress(min(stats["ok"], total) if target else n, total)
            if n % 20 == 0:
                write_stats(out, stats)
            if n % 50 == 0:
                log(f"  进度：处理 {n} 条，成功 {stats['ok']}（需复核 {stats['review']}，自修好 {stats.get('self_fixed', 0)}），不合格 {stats['rejected']}，调用失败 {stats['failed']}")
        return kind

    r = refill.until(todo, one, handle_one, target=target, workers=args.workers, should_stop=should_stop, log=log)
    if should_stop() and target:
        stats["cancelled"] = max(stats["cancelled"], total - stats["ok"])
    stats["tried"] = r["tried"]
    fm.close()
    if conn is not None:
        conn.close()
    write_stats(out, stats)
    log(f"完成：成功 {stats['ok']}（其中需复核 {stats['review']}），不合格 {stats['rejected']}，调用失败 {stats['failed']}"
        + (f"，停止前未处理 {stats['cancelled']}" if stats["cancelled"] else "") + "。" + cot_gen.summary(stats) + f"\n  输出：{out}")
    return stats


def conflict_report(args, log=print):
    """景区表里自相矛盾的字段清单（给数据负责人修正源表）：[{scenic_id, scenic_name, city, field, issue, detail}]。"""
    rows = load_scenics(args, log)
    return [dict(scenic_id=r["_id"], scenic_name=r["_name"], city=r["_city"], field=c["field"], field_name=LABELS.get(c["field"], c["field"]),
                 issue=c["issue"], detail=c["detail"]) for r in rows for c in row_conflicts(r)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(cs_synth.DATA_DIR), help="资料目录（客服对话包、讲解包、RedAttractionQA、对话数据集提取），默认仓库里的 data/")
    ap.add_argument("--out", default="", help="输出目录，默认 out/cs_expand_<今天>（断点续跑要用同一个目录）")
    ap.add_argument("--topics", default="", help="主题，逗号分隔：" + ",".join(ALL_TOPICS) + "；默认全部")
    ap.add_argument("--scenic", default="", help="只要这些景区（景区ID 或名称，逗号分隔）")
    ap.add_argument("--scenic-city", default="", help="只要这些城市的景区（如 北京市）")
    ap.add_argument("--grade", default="", help="只要这些等级（如 5A,4A）")
    ap.add_argument("--only-approved", action="store_true", help="只要已审核（approval=1）的景区")
    ap.add_argument("--variants", type=int, default=1, help="每个景区每个主题生成几版，默认 1")
    ap.add_argument("--no-scenic-qa", dest="scenic_qa", action="store_false", help="不用景区用户问答表（ods_opr_scenic_qa_detail_di）当补充资料")
    ap.add_argument("--limit", type=int, default=20, help="本次目标生成几条（不合格的自动换后面的资料补到条数；0 = 全部），默认 20")
    ap.add_argument("--workers", type=int, default=3, help="并发请求数，默认 3")
    ap.add_argument("--mysql", action="store_true", help=f"同时写进 MySQL：{cs_synth.SESSION_TABLE} / {cs_synth.TURN_TABLE}")
    ap.add_argument("--preview", action="store_true", help="只预估能生成多少，不调模型")
    ap.add_argument("--fact-check", default="", help="只输出景区表自相矛盾字段的清单 CSV（票价倒挂、地址与简介不一致），生成时这些字段不用")
    ap.add_argument("--profile", default=str(settings.rel(settings.browser.profile_dir)), help="读 AI 设置的浏览器目录（数据库里有设置时以数据库为准）")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--no-self-fix", dest="self_fix", action="store_false",
                    help="质检没过的不做自检自修（默认会：设定改成实际 + 模型自查自修 + 核对改动，修好的不再标需复核）")
    ap.add_argument("--no-cot", dest="cot", action="store_false",
                    help="不附带多模态思维链（默认每条生成后再调一次模型写感知 + 五步推理，存进思维链表 / 批次目录 cot_std.jsonl）")
    args = ap.parse_args(argv)
    if args.fact_check:
        rows = conflict_report(args)
        with open(args.fact_check, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["scenic_id", "scenic_name", "city", "field", "field_name", "issue", "detail"])
            w.writeheader()
            w.writerows(rows)
        print(f"{len(rows)} 处矛盾（{len({r['scenic_id'] for r in rows})} 个景区）→ {args.fact_check}")
        return 0
    if args.preview:
        import sys
        print(json.dumps(preview(args, log=lambda m: print(m, file=sys.stderr)), ensure_ascii=False, indent=2))
        return 0
    from workbench.repositories import settings as settings_repo
    cfg = llm.config(settings_repo.DbPrefs(Path(args.profile) / "hq_prefs.json", readonly=True))
    if not cfg.get("ai_api_key"):
        raise SystemExit("没有 AI 的 API Key：在工作台「设置 → AI 判断」里填，或设置环境变量 ARK_API_KEY")
    stats = run(args, cfg, log=lambda m: print(m, flush=True))
    return 0 if stats["ok"] or not stats["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
