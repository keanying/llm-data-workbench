"""命令行入口层：run.py 的子命令都在这里登记，按需 import 对应模块（不用的模块不加载）。

每个命令 = (模块, 入口函数, 说明)。入口函数接收参数列表 argv（不含命令名本身）。
"""
import importlib
import sys

COMMANDS = {
    # 名称: (模块, 函数, 说明)
    "serve": ("workbench.api.app", "main", "启动数据工作台（网页 + 接口）；直接 python run.py 就是它"),
    "review": ("workbench.services.poi.review", "main", "景区 ↔ 携程 POI 核对：run 交互核对 / prefetch 预搜索 / auto 自动审核 / images 采集点评图片 / export 导出"),
    "faces": ("workbench.services.poi.face_mask", "main", "人脸打码：检测图片库点评图片里的人脸、记下打码区（本地模型，不调 AI）；--file 单张试"),
    "dump-page": ("workbench.services.poi.dump_page", "cli", "抓携程 POI 主页结构（采集规则对不上时排查用）"),
    "cs-rewrite": ("workbench.services.synth.cs_synth", "main", "智能客服对话：大模型改写真实客服问答"),
    "cs-expand": ("workbench.services.synth.cs_expand", "main", "智能客服对话：按景区表真实字段扩展（百万级）"),
    "cs-sources": ("workbench.services.synth.cs_sources", "cli", "扩展用外部资料：export-refs 从 RiSAWOZ / CrossWOZ 提取景点对话"),
    "guide": ("workbench.services.synth.guide_synth", "main", "讲解类训练数据：讲解内容评价 / 子景点个性化讲解"),
    "cot-fill": ("workbench.services.labeling.cot_gen", "main", "已生成的客服 / 讲解数据补写多模态思维链（感知 + 五步推理，存思维链表）"),
    "cot": ("workbench.services.labeling.cot", "main", "CoT 标注协议 v1.2：check 三层质检 / render 渲染训练样本（inline / field）/ clean 输入清洗 / new 空白骨架"),
    "label": ("workbench.services.labeling.img_label", "main", "AI 标注 · 景点图像识别：img 标注 / export 导出（完整结构、微调样本、四张表 CSV）"),
    "fix": ("workbench.services.fix.data_fix", "main", "已交付数据修正（客服会话 / 个性化讲解）"),
    "import-scenic": ("workbench.services.importers.import_scenic", "main", "把客户景区表 CSV 导进 MySQL（只插入没有的）"),
    "import-master": ("workbench.services.importers.import_ctrip_master", "cli", "导入携程景区主档（补地址 / 等级）"),
    "import-ticket-price": ("workbench.services.importers.import_ticket_price", "cli", "导入景区携程门票价格维表 dim_prd_scenic_ctrip_ticket_price_f（客服扩写报价用）"),
    "import-scenic-qa": ("workbench.services.importers.import_scenic_qa", "cli", "导入景区用户问答明细 ods_opr_scenic_qa_detail_di（data/qa 的 ZIP / CSV，携程问答）"),
    "import-candidates": ("workbench.services.importers.import_candidates", "cli", "导入离线规则匹配的候选 CSV"),
    "field-guide": ("workbench.services.labeling.field_guide_html", "main", "字段手册导出成单个 HTML（离线可看，默认 docs/字段手册.html）"),
    "migrate": ("workbench.services.ops.db_migrate", "main", "数据库迁移：把现有库的表和数据迁到另一个 MySQL 实例 / 库（自动建库建表、分批推数、核对行数、可断点续推）"),
    "schema-sql": ("workbench.services.ops.table_ddl", "main", "重新生成 sql/schema.sql、sql/schema_ref.sql（全部 39 张表的建表语句，注释取 table_docs）"),
    "ensure-tables": ("workbench.services.ops.table_sync", "main", "补齐工作台的表：缺的按项目建表语句建，空表从 data/ 补数据（--comments 同步注释）"),
    "import-delivery": ("workbench.services.importers.import_delivery", "main", "前身项目的交付数据入库：客服会话 / 个性化讲解 / 讲解内容评价 / 游客反馈情感 / 景区景点图片"),
    "import-ref": ("workbench.services.importers.import_ref_data", "main", "参考资料入库：客服对话包 / 讲解包 / RedAttractionQA / WOZ"),
}


def run(name, argv):
    mod, fn, _ = COMMANDS[name]
    sys.argv = [f"run.py {name}"] + list(argv)  # 让各命令的 argparse 用法提示显示成 run.py <命令>
    return getattr(importlib.import_module(mod), fn)(list(argv))


def usage():
    w = max(len(k) for k in COMMANDS)
    lines = [f"  {k.ljust(w)}  {v[2]}" for k, v in COMMANDS.items()]
    return "\n".join(lines)
